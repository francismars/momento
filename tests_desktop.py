"""Regression tests. No real app audio, microphone, desktop frames or model requests."""
from pathlib import Path
from unittest.mock import patch, Mock
import threading
import tempfile
import unittest
import wave
import zipfile

from PIL import Image
import numpy as np
from meetings import audio, catalog, export, history, intelligence, live_mind, moments
from meetings import screen, session, store, transcribe, edits, benchmark


class Desktop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(store, "MEETINGS_DIR", self.root / "library"))
        self.enterContext(patch.object(moments, "REMINDERS_PATH", self.root / "tasks.json"))
        self.folder = store.new_meeting_dir("Test")
        self.meta = self.folder / "meeting.json"
        store.write_json(self.meta, dict(id="test", title="Example", write_notes=False, schema=2))
        self.rows = [dict(start=0, end=2, text="Send the draft on Monday", speaker="Sam")]

    def test_catalog_keeps_transcripts_off_disk(self):
        store.write_text(self.folder / "transcript.txt", "oranges and cherries")
        self.assertTrue(catalog.search("cherries"))
        self.assertFalse((store.meetings_dir() / "_catalog.sqlite3").exists())
        with catalog.LOCK:
            db = catalog._open()
            self.assertEqual(db.execute("pragma database_list").fetchone()[2], "")
            self.assertEqual(db.execute("pragma temp_store").fetchone()[0], 2)

    def test_mode_sources_and_limits(self):
        from meetings.companion import suggest, configure
        self.assertEqual(suggest("A podcast interview - YouTube"),"Interview")
        self.assertEqual(suggest("How to use layers - YouTube"),"Screen review")
        self.assertEqual(suggest("Lecture - YouTube"),"Lecture")
        self.assertEqual(suggest("",mic_only=True),"Voice note")
        tracker = Mock()
        configure(tracker,dict(expected_speakers=2))
        self.assertEqual(tracker.max_speakers,2)
        self.assertFalse(tracker.narrator)
        configure(tracker,dict(single_voice=True,expected_speakers=4))
        self.assertEqual(tracker.max_speakers,1)

    def test_correct_live_cluster_and_match_final_by_time(self):
        from meetings.companion import carry_names
        s = session.MeetingSession(None,Mock(),Mock(),Mock(),{})
        s._stable_lines = ["[00:02] Speaker 1: Welcome today.", "[00:05] Speaker 2: Hello everyone."]
        s._draft_lines = ["[00:10] Speaker 1: Good afternoon."]
        s.correct_name("Speaker 1","Kim")
        self.assertIn("Kim:",s.corrected_lines()[0])
        self.assertIn("Kim:",s.live_lines[-1])
        final = [dict(start=2,end=4,speaker="Speaker 2"),dict(start=6,end=7,speaker="Speaker 1")]
        carry_names(final,s._stable_lines,s.name_overrides)
        self.assertEqual([r["speaker"] for r in final],["Kim","Speaker 1"])
        s.correct_name("Speaker 2","Kim")
        self.assertTrue(all("Kim:" in line for line in s.live_lines))

    def test_recording_health_and_uncertainty(self):
        from meetings.companion import health
        s = session.MeetingSession(None,Mock(),Mock(),Mock(),{})
        s.recorder=Mock()
        s.recorder.sample_count.return_value=160000
        self.assertIn("behind",health(s,"",.5,0)[0])
        self.assertTrue(health(s,"",0,10)[1])
        s._draft_lines=["[00:01] Sam: We will not release this on Friday."]
        sample = np.zeros(96000)
        s.recorder.snapshot.return_value=(sample,sample,sample)
        with patch.object(session,"has_speech",return_value=False):
            s._correct_span(0,96000)
        self.assertEqual(s._uncertain,{1})
        self.assertIn("not release",s.live_lines[0])

    def test_rewind_is_opt_in_and_respects_pause(self):
        s=session.MeetingSession(None,Mock(),Mock(),Mock(),{})
        s.running=True
        s.recorder=Mock()
        s.recorder.sample_count.return_value=16000*150
        s.recorder.snapshot.side_effect=lambda start:(None,None,np.zeros(16000*150-start+100))
        self.assertIsNone(s.rewind_audio())
        for seconds in (30,60,120):
            s.options["rewind"]=seconds
            at,clip=s.rewind_audio()
            self.assertEqual(at,150-seconds)
            self.assertEqual(len(clip),16000*seconds)
        s.pause()
        self.assertIsNone(s.rewind_audio())
        s.resume()
        self.assertIsNone(s.rewind_audio())
        s.recorder.sample_count.return_value+=32000
        s.recorder.snapshot.side_effect=lambda start:(None,None,np.zeros(32000))
        self.assertEqual(s.rewind_audio()[0],150)

    def test_video_sidebar_and_visual_selection(self):
        from meetings.enrich import representative
        from PIL import ImageDraw
        keeper=screen.ScreenshotKeeper(self.folder,0,{"video_like":True})
        keeper.clock=Mock(side_effect=[0,60,120])
        image=Image.new("RGB",(960,540),"white")
        self.assertIsNotNone(keeper.consider(image,"change"))
        ImageDraw.Draw(image).rectangle((780,0,960,540),fill="black")
        self.assertIsNone(keeper.consider(image,"change"))
        ImageDraw.Draw(image).rectangle((50,140,600,500),fill="blue")
        self.assertIsNotNone(keeper.consider(image,"change"))
        shots=[dict(time=0,fingerprint="000"),dict(time=3,fingerprint="111"),
               dict(time=8,reason="bookmark",fingerprint="000")]
        self.assertEqual([r["time"] for r in representative(shots,2)],[8,3])
        aligned=screen.attach_shot_context([dict(time=4)],[dict(start=0,end=3,text="Previous"),dict(start=4,end=6,text="Now")])
        self.assertEqual(aligned[0]["speech"],"Now")

    def test_memory_spans_library_and_keeps_source_id(self):
        from meetings import memory, semantic
        store.write_json(self.folder/"transcript.json",self.rows)
        for i in range(14):
            d=store.new_meeting_dir("ZZZ"+str(i))
            store.write_json(d/"meeting.json",dict(title="Other"))
            store.write_json(d/"transcript.json",[dict(start=0,text="Discuss other items",end=4)])
        with patch.object(semantic,"vector",return_value=None),patch.object(intelligence,"claims",
                return_value=[dict(source=0,text="Monday")]):
            reply,rows=memory.answer("draft")
        self.assertIn("[1] Example",reply)
        self.assertIn("Send the draft on Monday",reply)
        self.assertEqual(rows[0]["folder"],self.folder)

    def test_digest_filters_and_study_cards(self):
        from meetings import memory
        meta=dict(title="Planning",started="2026-10-10 15:10",tags=["Orchard","favorite"],
                  moments=[dict(time=20,text="Check the draft",kind="note")])
        store.write_json(self.meta,meta)
        rows=[dict(start=0,end=4,text="We agreed to launch Friday.",speaker="Sam"),
              dict(start=30,end=35,text="Select the button marked Publish.",speaker="Lee")]
        store.write_json(self.folder/"transcript.json",rows)
        summary,items=memory.digest("2026-10-10","orchard")
        self.assertIn("1 decision",summary)
        self.assertEqual([r["speaker"] for r in items],["Decision","My note"])
        self.assertFalse(memory.digest("2026-10-11")[1])
        self.assertFalse(memory.digest(project="Other")[1])
        view=dict(segments=rows,shots=[dict(time=31)])
        self.assertEqual(memory.guide(view,False)[0][-1],0)
        self.assertEqual(memory.guide(view,True)[0][2],"Friday")

    def test_short_revision_and_capped_voice(self):
        from meetings import captions, speakers, voices, inference
        for before,after in [("Do not ship","Do ship"),("Pay 15","Pay 50"),("We can’t sign","We can sign")]:
            draft=["[00:00] A: "+before]
            self.assertEqual(captions.safe_revision(draft,["[00:00] A: "+after]),draft)
        self.assertEqual(captions.safe_revision(["A: Thanks"],["A: Thanks!"]),["A: Thanks!"])
        tracker=speakers.SpeakerTracker()
        tracker.net=object()
        tracker.max_speakers=2
        vectors=[np.array(v) for v in [(1.,0.,0.),(0.,1.,0.),(.36,0.,.933)]]
        with patch.object(voices,"embed",side_effect=vectors):
            self.assertEqual([tracker._remote_label(np.ones(48000)) for _ in range(3)],
                             ["Speaker 1","Speaker 2","Speaker 1"])
        with inference.decoding(),self.assertRaises(TimeoutError),inference.slot(background=True):
            pass

    def test_visual_chapter_evidence(self):
        from meetings import enrich
        meta={"title":"Test","screenshots":[dict(time=62,description="Pricing options and annual cost")]}
        rows=[dict(start=i*30,end=i*30+6,text=t,speaker="A") for i,t in enumerate(
            ["Training starts today.","Review training steps.","Moving on to pricing options.","Compare annual cost."])]
        with patch.object(enrich,"generate",return_value=dict(title="Test title",
                chapters=[dict(row=0,title="Overview",summary="All topics")])) as gen:
            enrich.outline(meta,rows)
        self.assertIn("Pricing options and annual cost",gen.call_args.args[0])
        self.assertEqual([t["start"] for t in meta["live_mind"]["topics"]],[0,60])
        self.assertIn("pricing",meta["live_mind"]["topics"][1]["title"].lower())

    def test_encrypted_reuse_and_invalidation(self):
        from meetings import semantic, vault
        path=self.folder/".momento-vectors"
        def run(words,save=True):
            return list(semantic.block_vectors(self.folder,words,save,lambda:False))
        with patch.object(semantic,"vector",return_value=np.ones(384,dtype="<f4")) as model:
            run(["one"],False)
            self.assertFalse(path.exists())
            run(["one","two"])
            self.assertTrue(path.read_bytes().startswith(vault.MAGIC))
            model.reset_mock()
            run(["one","three"])
            model.assert_called_once_with("three")
            path.write_bytes(b"corrupt")
            run(["one"])
            self.assertTrue(path.read_bytes().startswith(vault.MAGIC))

    def test_compare_project(self):
        from meetings import memory
        for i in range(4):
            f=store.new_meeting_dir("Test")
            store.write_json(f/"meeting.json",dict(title=str(i),started=f"2026-01-0{i+1}",
                tags=["A" if i<3 else "B"],highlights=[dict(time=i,kind="Decision",text=f"Release {i}")]))
        _,rows=memory.compare_recent("A")
        self.assertEqual([(r["title"],r["start"]) for r in rows],[("2",2),("1",1)])

    def test_update_channels(self):
        from meetings import updates
        self.assertTrue(updates.newer("1.0.0-rc.1","v1.0.0"))
        self.assertTrue(updates.newer("0.9.0","v0.10.0"))
        for tag in ("v0.6.0","v1.0.0","v2.0.0-rc.1","../../example"):
            self.assertFalse(updates.newer("1.0.0",tag))

    def test_final_voice_review_and_dictionary(self):
        from meetings import captions,speakers
        a,b=np.eye(2)
        rows=[dict(speaker="Speaker 1",text="Moment oh, not moment ohs!") for _ in range(3)]
        speakers.refine_turns(rows,[[b],[a,b],[a]],[a,b])
        self.assertEqual(rows[0]["speaker"],"Speaker 2")
        self.assertTrue(rows[1]["review_voice"])
        self.assertEqual(rows[2]["speaker"],"Speaker 1")
        captions.apply_vocabulary(rows,"moment oh = Momento")
        self.assertEqual(rows[0]["text"],"Momento, not moment ohs!")
        self.assertEqual(rows[0]["original_text"],"Moment oh, not moment ohs!")
        with self.assertRaises(ValueError):
            captions.vocabulary("invalid")

    def test_passive_backoff(self):
        from meetings import inference
        with patch.object(inference,"_cooldown",0):
            with self.assertRaises(ValueError),inference.slot(background=True):
                self.assertEqual(inference.snapshot()["task"],"Passive analysis")
                raise ValueError()
            with self.assertRaises(TimeoutError),inference.slot(background=True):
                pass
            with inference.interactive(),inference.slot():
                self.assertEqual(inference.snapshot()["task"],"Live question")
            self.assertFalse(inference.snapshot()["task"])

    def test_visual_scope_and_ocr(self):
        from meetings import memory,semantic
        store.write_json(self.meta,dict(title="Slides",screenshots=[
            dict(time=8,description="A bar chart",ocr="Orchard results"),
            dict(time=9,speech="Orchard results")]))
        with patch.object(semantic,"vector",return_value=None):
            rows=memory.visual_search("Orchard")[1]
            self.assertEqual([r["start"] for r in rows],[8])
            self.assertFalse(memory.visual_search("Orchard",folders=set())[1])
            self.assertEqual(len(memory.visual_search("")[1]),2)

    def test_sustained_topic_change(self):
        from meetings.enrich import semantic_chapters
        from meetings.insights import style_for
        rows=[dict(start=i*15,text="Pricing" if i<4 else "Accessibility") for i in range(8)]
        a,b=np.eye(2)
        topics=semantic_chapters(rows,lambda t:a if "Pricing" in t else b)
        self.assertEqual([r["start"] for r in topics],[0,60])
        self.assertFalse(semantic_chapters(rows,lambda t:a))
        self.assertEqual(style_for({"mode":"Interview"}),"Interview highlights")
        self.assertEqual(style_for({"mode":"Interview","summary_style":"Study notes"}),"Study notes")

    def test_preparation_links(self):
        from meetings import memory
        for i,day in enumerate(("Monday","Friday")):
            folder=store.new_meeting_dir(day)
            store.write_json(folder/"meeting.json",dict(id=day,title=day,started=f"2026-03-0{i+1}",
                tags=["Launch"],highlights=[dict(time=10,kind="Decision",text=f"We agreed to launch {day}.")]))
        summary,rows=memory.briefing("Launch")
        self.assertIn("Check dates",summary)
        self.assertEqual(rows[0]["capture_id"],"Friday")
        moments.save_reminder("Check launch","Friday","","Friday",10)
        self.assertEqual(memory.briefing("Launch")[1][0]["speaker"],"Open reminder")
        self.assertEqual(memory.redact_copy("a@example.com https://example.com +1 212 555 1234"),"[email] [link] [number]")

    def test_revision_and_overlap(self):
        from meetings import captions
        self.assertEqual(captions.trim_overlap("the signed draft.", "Signed draft arrived."), "arrived.")
        draft=["[00:02] Sam: We will not ship 12 units today"]
        for altered in ["We will ship 12 units today", "We will not ship 120 units today", "We will"]:
            self.assertEqual(captions.safe_revision(draft,["[00:02] Sam: "+altered]),draft)

    def test_correction_finishes_once(self):
        s=session.MeetingSession(None,Mock(),Mock(),Mock(),{"keep_audio":False})
        s.recorder=Mock()
        s.recorder.sample_count.return_value=96000
        with patch.object(s,"_correct_span") as span:
            s._correct_ready(final=True)
            s._correct_ready(final=True)
            span.assert_called_once_with(0,96000)

    def test_mixed_evidence(self):
        from meetings.insights import combined_sources
        meta=dict(moments=[dict(kind="note",time=5,text="Check budget")],
                  screenshots=[dict(time=3,description="A rising chart",ocr="Noise")])
        sources=combined_sources(self.rows,meta)
        self.assertEqual([x["origin"] for x in sources],["Speech","Screen","My note"])
        self.assertEqual(sources[1]["text"],"A rising chart")

    def test_highlight_precision(self):
        from meetings.insights import highlights
        rows=[dict(start=i*30,text=t,speaker="Sam") for i,t in enumerate([
            "Can you hear me?", "If approved we will send a draft",
            "We agreed to launch on Tuesday", "We agreed to launch on Tuesday"])]
        self.assertEqual([h["time"] for h in highlights(rows,[])],[60])

    def test_background_skips_busy_queue(self):
        from meetings import inference
        with inference.slot(), self.assertRaises(TimeoutError), inference.slot(background=True):
            self.fail("Background job entered occupied queue")

    def test_local_semantic_ranking(self):
        from meetings import semantic
        if not semantic.model():
            self.skipTest("Requires provisioned MiniLM weights")
        rows=[]
        for i,title in enumerate(["fixing a broken automobile","recipe for apple pie"]):
            d=self.root/str(i)
            d.mkdir()
            store.write_json(d/"meeting.json",dict(title=title,id=str(i)))
            rows.append(dict(folder=d,title=title,tags=""))
        hits=semantic.rank("car repair",semantic.enrich_rows(rows))
        self.assertEqual([r["title"] for r in hits],["fixing a broken automobile"])

    def test_chapter_without_pause(self):
        before = ["Rocket engines require liquid fuel and oxygen."] * 9
        after = ["Harvesting ripe apples in orchards.", "Fruit baskets for picking pears.", "Trees need pruning during winter."]
        lines = [f"[00:{i*4:02}] Sam: {line}" for i, line in enumerate(before + after)]
        topics = live_mind.build_topics(live_mind.build_thoughts(lines))
        self.assertEqual([x["start"] for x in topics], [0,36])

    def test_title_and_timed_chapters(self):
        from meetings import enrich
        rows = [dict(start=i*20,text="Example") for i in range(3)]
        data = dict(title="Budget and hiring", chapters=[
            dict(row=i,title=f"Heading {i}",summary="Summary") for i in (0,1,2,100)])
        with patch.object(enrich,"generate",return_value=data):
            for auto in (True,False):
                meta = dict(auto_title=auto,title="Mine")
                enrich.outline(meta,rows)
                self.assertEqual(meta["title"],data["title"] if auto else "Mine")
                self.assertEqual([c["start"] for c in meta["live_mind"]["topics"]],[0,40])

    def test_no_ai_preserves_manual_title(self):
        from meetings import enrich
        meta = dict(title="(467) My demo - YouTube - Google Chrome",write_notes=False)
        with patch.object(enrich,"generate") as request:
            enrich.outline(meta,self.rows)
            self.assertTrue(meta["title"].startswith("(467)"))
            meta["auto_title"] = True
            enrich.outline(meta,self.rows)
            self.assertEqual(meta["title"],"My demo")
            request.assert_not_called()

    def test_pixel_description_and_search(self):
        from meetings import enrich
        root = self.folder/"screenshots"
        root.mkdir(exist_ok=True)
        Image.new("RGB",(300,200),"green").save(root/"frame.png")
        shots = [dict(file="frame.png",time=0,ocr="unrelated tab")]
        with patch.object(enrich,"generate",return_value=dict(description="Green rectangle")) as request:
            enrich.describe_batch(self.folder,shots)
            enrich.describe_batch(self.folder,shots)
            request.assert_called_once()
            self.assertTrue(request.call_args.args[2][0])
        store.write_json(self.meta,dict(title="Example", screenshots=shots))
        self.assertEqual(len(catalog.search("rectangle")),1)
        with self.assertRaises(ValueError):
            enrich.describe(self.folder,dict(file="../outside.png"))

    def test_speaker_turns_and_narrator(self):
        from meetings import speakers, voices
        tracker = speakers.SpeakerTracker()
        tracker.net = object()
        x = np.ones(48000,dtype="f")*.1
        a,b = np.eye(2)
        with patch.object(voices,"embed",side_effect=[a,a,b,b,a]):
            labels = [tracker.label_range(x*0,x,0,len(x)) for _ in range(5)]
            self.assertEqual(labels,["Speaker 1","Speaker 1","Speaker 2","Speaker 2","Speaker 1"])
            tracker.max_speakers = 1
            self.assertEqual(tracker.label(x*0,x),"Speaker 1")
        self.assertEqual(voices.features(x).shape,(1,298,80))

    def test_live_catchup_and_fallback(self):
        from meetings.insights import live_answer
        lines = ["[00:00] Lee: Old plan","[01:58] Lee: July deadline"]
        with patch.object(intelligence,"claims",side_effect=RuntimeError()) as request:
            reply = live_answer(lines,"Catch up",True)
            self.assertIn("[01:58] July deadline",reply)
            self.assertNotIn("Old plan",reply)
            self.assertEqual(len(request.call_args.args[0]),1)

    def test_highlight_spacing_and_quote(self):
        from meetings.insights import highlights
        rows = [dict(start=i,text=text) for i,text in [(0,"The reason is cost."),(4,"We agreed to wait."),(50,"Sales rose 45%.")]]
        result = highlights(rows,[])
        self.assertEqual([r["time"] for r in result],[4,50])
        with patch.object(intelligence,"_request",return_value=[dict(source=0,kind="Quote",text="invented wording")]):
            facts = intelligence.claims(rows)
            self.assertEqual(facts[0]["text"],rows[0]["text"])

    def test_style_and_focus(self):
        meta = dict(summary_style="Research brief",note_focus="sampling",title="Project")
        with patch.object(intelligence,"_request",return_value=[dict(source=0,kind="Finding",text="Draft due Monday")]) as request:
            notes = intelligence.compose(meta,self.rows,[],"")
            self.assertIn("sampling",request.call_args.args[0])
            self.assertIn("counterarguments",request.call_args.args[0])
            self.assertIn("Findings and limitations",notes)
            self.assertEqual(meta["highlights"][0]["source"],0)

    def test_connections_after_trash(self):
        from meetings.insights import connections
        peer = store.new_meeting_dir("Project firefly")
        for path in (peer,self.folder):
            store.write_text(path/"transcript.txt","Firefly prototype testing in Lisbon")
        self.assertEqual(connections(self.folder,catalog.search(force=True))[0][1]["folder"],peer)
        peer.rename(peer.parent/"_trash")
        self.assertEqual(connections(self.folder,catalog.search(force=True)),[])

    def test_timeline(self):
        from meetings.insights import sequence
        view = dict(meta=dict(highlights=[dict(time=12,kind="Decision",text="Go")]),
                    shots=[dict(time=4)],moments=[dict(time=7,text="Check")],
                    live_mind=dict(topics=[dict(start=0,title="Test")]))
        self.assertEqual([e[0] for e in sequence(view)],[0,4,7,12])
        view["meta"]["notes_stale"]=True
        self.assertEqual([e[0] for e in sequence(view)],[4,7])

    def test_repeat_scene_and_manual_override(self):
        keeper = screen.ScreenshotKeeper(self.folder,0)
        first = Image.new("RGB",(150,80),"white")
        other = Image.new("RGB",(150,80),"blue")
        self.assertIsNotNone(keeper.consider(first,"change"))
        self.assertIsNotNone(keeper.consider(other,"change"))
        self.assertIsNone(keeper.consider(first,"change"))
        self.assertIsNotNone(keeper.bookmark(first))
        keeper.policy["smart_frames"]=False
        self.assertIsNotNone(keeper.consider(first,"change"))

    def test_voice_templates_ambiguous_and_unknown(self):
        from meetings.profiles import match
        a,b = np.eye(2)
        self.assertEqual(match(a,{"A":a,"B":b}),"A")
        self.assertEqual(match(a,{"A":a,"B":a}),"")
        self.assertEqual(match(a,{"B":b}),"")

    def test_voice_labels_opt_in(self):
        from meetings import speakers,voices
        tracker = speakers.SpeakerTracker()
        tracker.net = object()
        x = np.ones(32000,dtype="f")*.1
        a,b = np.eye(2)
        with patch.object(voices,"embed",return_value=a):
            for _ in range(3):
                self.assertEqual(tracker.label(x*0,x),"Speaker 1")
            tracker.templates = {"Lee":a}
            self.assertEqual(tracker.label(x*0,x),"Speaker 1 (Lee?)")

    def test_context_samples_changes_and_pauses(self):
        from meetings.context import ScreenContext, evidence
        s = Mock(running=True,paused=False,profile={},meta={})
        s.latest_image.side_effect = lambda: Image.new("RGB",(640,360),"green")
        s.elapsed.return_value = 23
        c = ScreenContext()
        with patch("meetings.ocr.read_image_text",return_value="Renewals") as read, patch("meetings.enrich.generate",return_value={"description":"Increasing bars"}):
            c.sample(s)
            c.sample(s)
            read.assert_called_once()
            rows,_ = c.snapshot()
            self.assertEqual(len(rows),1)
            note = evidence(rows[0],["[00:02] Sam: unrelated","[00:20] Lee: Growth"])
            self.assertIn("Lee",note)
            self.assertIn("Increasing bars",note)
            self.assertNotIn("unrelated",note)
            c.clear()
            s.paused=True
            c.sample(s)
            self.assertEqual(c.snapshot()[0],[])
            self.assertEqual(s.latest_image.call_count,2)

    def test_context_ignores_late_results(self):
        from meetings.context import ScreenContext
        c = ScreenContext()
        s = Mock(running=True,paused=False,profile={},meta={})
        s.latest_image.return_value = Image.new("RGB",(300,200),"white")
        s.elapsed.return_value = 10
        def delayed(*args,**kwargs):
            c.clear()
            return dict(description="Stale frame")
        with patch("meetings.ocr.read_image_text",return_value="Test"), patch("meetings.enrich.generate",side_effect=delayed):
            c.sample(s)
        self.assertFalse(c.snapshot()[0])

    def test_screen_observations_are_separate_sources(self):
        from meetings.insights import live_answer
        with patch.object(intelligence,"claims",return_value=[]) as claims:
            live_answer(["[00:01] Sam: Sales"],"What changed?",False,[dict(time=3,ocr="Revenue")])
            sample=claims.call_args.args[0]
            self.assertEqual(sample[0]["speaker"],"Sam")
            self.assertEqual(sample[1]["speaker"],"Screen observation")
            self.assertIn("Revenue",sample[1]["text"])

    def test_no_system_capture(self):
        with patch.object(audio.cspa, "default_output") as system, patch.object(
                audio.cspa, "process", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                audio.meeting_target(123)
            system.assert_not_called()

    def test_partial_start_closes_mic(self):
        with patch.object(audio.cspa, "microphone"), patch.object(audio.cspa, "process"):
            r = audio.MeetingRecorder(10, self.folder)
        r.mic, r.app = Mock(), Mock()
        r.app.start.side_effect = RuntimeError()
        with patch.object(audio.cspa, "default_output") as default:
            with self.assertRaises(RuntimeError):
                r.start()
            default.assert_not_called()
        r.mic.stop.assert_called_once()

    def test_stop_discards_inflight_input(self):
        with patch.object(audio.cspa, "microphone"):
            r = audio.MeetingRecorder(0, self.folder, mic_only=True)
        r.mic = Mock(rate=16000)
        def last_block():
            r.request_stop()
            return np.ones(640)
        r.mic.read.side_effect = last_block
        r.start()
        self.assertTrue(r._stop.wait(2))
        r.stop()
        self.assertEqual(r.sample_count(), 0)

    def test_recovery(self):
        store.write_json(self.meta, dict(schema=2, state="recording", keep_audio=True))
        (self.folder / "mic.pcm").write_bytes(bytes(32000))
        self.assertTrue(history.startup_recovery())
        with wave.open(str(self.folder / "mixed.wav")) as wav:
            self.assertEqual(wav.getnframes(), 16000)
        self.assertFalse(history.startup_recovery())
        store.write_json(self.meta, dict(schema=2, state="recording", keep_audio=False))
        history.startup_recovery()
        self.assertIsNone(audio.kept_audio_path(self.folder))

    def test_session_lifetime(self):
        options = dict(capture_mic=True, capture_app=False, capture_screen=False,
                       live_captions=False, live_ai=False, write_notes=False, keep_audio=False)
        s = session.MeetingSession(None, Mock(), Mock(), Mock(), options)
        entered = threading.Event()
        class TestStream:
            rate = 16000
            def __init__(self, target):
                self.first = True
            def start(self):
                pass
            def stop(self):
                self.closed = True
            def read(self):
                if self.first:
                    self.first = False
                    return np.ones(32000, dtype=np.float32) * .1
                entered.set()
                s.recorder._stop.wait(.1)
                return np.empty(0)
        def decode(*args, **kwargs):
            self.assertTrue(s.recorder.mic.closed)
            return self.rows
        with patch.object(audio, "CaptureStream", TestStream), patch.object(audio.cspa, "microphone"), patch.object(
                session, "warmup"), patch.object(session, "transcribe_segments", side_effect=decode):
            s.start()
            self.assertTrue(entered.wait(2))
            s.pause()
            s.add_moment("note", "Check cost")
            s.resume()
            folder = s.stop()
        meta = store.read_json(folder / "meeting.json")
        self.assertEqual(meta["state"], "ready")
        self.assertEqual(meta["duration_seconds"], 2)
        self.assertEqual(meta["moments"][0]["time"], 2)
        self.assertIn("Monday", store.read_text(folder / "transcript.txt"))
        self.assertIsNone(audio.kept_audio_path(folder))

    def test_error_cleanup(self):
        s = session.MeetingSession(None, Mock(), Mock(), Mock(), {"keep_audio": False})
        s.folder = self.folder
        for name in ("mic.pcm", "mixed.wav", "encoding.m4a"):
            (s.folder / name).write_bytes(b"test")
        with patch.object(s, "_finish", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                s.stop()
        self.assertEqual([p for p in s.folder.iterdir() if p.is_file()], [self.meta])

    def test_retranscribe_empty(self):
        original = self.folder / "transcript.txt"
        original.write_text("Corrected")
        audio.write_wav(self.folder / "mixed.wav", np.zeros(16000))
        with patch.object(session, "warmup"), patch.object(session, "transcribe_segments", return_value=[]):
            with self.assertRaises(ValueError):
                session.retranscribe_capture(self.folder, preview=True)
        self.assertEqual(store.read_text(original), "Corrected")

    def test_rollback_and_disabled_ai(self):
        original = self.folder / "transcript.txt"
        original.write_text("Corrected")
        with patch.object(intelligence, "_request") as ask:
            session.apply_revision(self.folder, self.rows)
            ask.assert_not_called()
        version = next((self.folder / "_history").iterdir())
        history.restore(self.folder, version)
        self.assertEqual(store.read_text(original), "Corrected")

    def test_unique_shots(self):
        k = screen.ScreenshotKeeper(self.folder, 0)
        k.clock = lambda: 5.2
        paths = {k.bookmark(Image.new("RGB", (240,160), color)).path for color in ("red","green")}
        self.assertEqual(len(paths), 2)
        self.assertFalse(any(s.image for s in k.saved))
        self.assertIsNone(k.bookmark(None))

    def test_search_trash_and_restore(self):
        edits.save_capture_segments(self.folder, self.rows)
        self.assertTrue(catalog.search("draft"))
        self.assertTrue(catalog.search("Mo"))
        store.delete_meeting(self.folder)
        self.assertFalse(catalog.search("draft"))
        store.restore_capture(next((store.MEETINGS_DIR / "_trash").iterdir()))
        self.assertEqual(catalog.search("monday")[0]["title"], "Example")

    def test_storage_and_backup(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"audio.wav").write_bytes(b"abc")
            (root/"_trash").mkdir()
            (root/"_trash"/"a.jpg").write_bytes(b"ab")
            self.assertEqual(store.capture_usage(root),dict(audio=3,trash=2,other=0,images=0))
            with zipfile.ZipFile(root/"bad.zip","w") as archive:
                archive.writestr("meeting.json",'{"screenshots":[{"file":"missing.png"}]}')
            with self.assertRaises(ValueError):
                export.check_backup(root/"bad.zip")

    def test_archive(self):
        edits.save_capture_segments(self.folder, self.rows)
        for name in ("app.pcm", "mixed.wav", "internal.log"):
            (self.folder / name).write_bytes(b"ignore")
        dest = export.export_capture(self.folder)
        with zipfile.ZipFile(dest) as z:
            self.assertEqual(set(z.namelist()), set(export.DOCUMENTS))
        with self.assertRaises(FileExistsError):
            export.export_capture(self.folder)
        export.check_backup(dest)
        new = export.restore_archive(dest)
        self.assertEqual(edits.load_capture_segments(new), self.rows)
        with zipfile.ZipFile(dest, "a") as z:
            z.writestr("../outside", "invalid")
        with self.assertRaises(ValueError):
            export.restore_archive(dest)

    def test_ai_watermark(self):
        mind = live_mind.LiveMind()
        lines = [f"[00:0{i}] You: Discuss item number {i} today." for i in range(4)]
        mind.ingest(lines[:2])
        def delayed(*args, **kwargs):
            mind.ingest(lines)
            return {"whole": "First two"}
        with patch.object(live_mind, "_ask_ollama", delayed):
            mind.update_with_ai()
        self.assertTrue(mind.needs_ai())

    def test_evidence(self):
        output = [dict(kind="Action", text="Draft", source=i) for i in (-1, 0, 3)]
        with patch.object(intelligence, "_request", return_value=output):
            facts = intelligence.claims(self.rows)
        self.assertEqual([r["quote"] for r in facts], [self.rows[0]["text"]])

    def test_reminders(self):
        for i in range(81):
            moments.save_reminder(str(i))
        self.assertEqual(len(moments.load_reminders()), 81)

    def test_device_choice(self):
        self.assertEqual(benchmark.recommend_devices({"GPU.0":.1}, {"GPU.0":.2,"CPU":3})["final"], "GPU.0")

    def test_timestamp_offsets(self):
        path = self.folder / "mixed.wav"
        t = np.arange(16000 * 30) / 16000
        env = 0.35 + 0.65 * (0.5 * (1 + np.sin(2 * np.pi * 4.2 * t)))
        speech = (env * (0.07 * np.sin(2 * np.pi * 520 * t) + 0.04 * np.sin(2 * np.pi * 1480 * t))).astype(np.float32)
        audio.write_wav(path, speech)
        with patch.object(transcribe, "probe_language", return_value="en"), patch.object(
            transcribe, "timed_decode", return_value=([(1, 2, "Speech")], "en")
        ), patch.object(transcribe, "has_speech", return_value=True):
            rows = transcribe.transcribe_segments(path)
        self.assertEqual([r["start"] for r in rows], [1, 23.8])

    def test_expiry_and_export_exclusion(self):
        store.write_json(self.meta, dict(schema=2, state="ready", audio_expires=123,
                                         keep_audio=True, audio_kept=True))
        audio.write_wav(self.folder / "mixed.wav", np.ones(16000))
        self.assertFalse(history.expire_audio(self.folder, now=122))
        with zipfile.ZipFile(export.export_capture(self.folder)) as z:
            self.assertNotIn("mixed.wav", z.namelist())
        self.assertTrue(history.expire_audio(self.folder, now=124))
        self.assertIsNone(audio.kept_audio_path(self.folder))

    def test_pause_frozen_audio(self):
        with patch.object(audio.cspa, "microphone"):
            r = audio.MeetingRecorder(0, self.folder, mic_only=True)
        r.mic = Mock(rate=16000)
        reads = iter(["ok", "pause", "resume", "stop"])
        def block():
            state = next(reads)
            if state == "pause":
                r.pause()
            elif state == "resume":
                r.resume()
            elif state == "stop":
                r.request_stop()
            return np.ones(320)
        r.mic.read.side_effect = block
        r.start()
        self.assertTrue(r._stop.wait(2))
        r.stop()
        self.assertEqual(r.sample_count(), 640)
        self.assertEqual(r.elapsed(), .04)
        self.assertEqual(len(r.snapshot(320)[2]), 320)

    def test_explicit_purge_only_inside_trash(self):
        with self.assertRaises(ValueError):
            store.purge_trash_item(self.folder)
        self.assertTrue(self.folder.exists())
        store.delete_meeting(self.folder)
        trash = store.MEETINGS_DIR / "_trash"
        store.purge_trash_item(next(trash.iterdir()))
        self.assertFalse(list(trash.iterdir()))

    def test_checkpoint_removal_during_recovery(self):
        store.write_json(self.meta, dict(schema=2, state="processing", keep_audio=True))
        audio.write_wav(self.folder / "mixed.wav", np.ones(16000))
        (self.folder / "mix.complete").touch()
        (self.folder / "app.pcm").write_bytes(b"12")
        history.startup_recovery()
        self.assertEqual(len(audio.read_wav(self.folder / "mixed.wav")[0]), 16000)

    def test_tag_lookup(self):
        store.write_json(self.meta, dict(title="Review", tags=["favorite", "Lisboa"]))
        self.assertTrue(catalog.search("Lisboa")[0]["favorite"])
