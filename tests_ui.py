"""Qt integration without real sources, device access or user storage."""
import sys
import time
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
from meetings import app as m, settings, session, store, audio, moments


class DesktopUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = m.QApplication.instance() or m.QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "MEETINGS_DIR", folder / "captures"))
        self.enterContext(patch.object(moments, "REMINDERS_PATH", folder / "tasks.json"))
        self.enterContext(patch.object(settings, "SETTINGS_PATH", folder / "prefs.json"))
        self.enterContext(patch.object(m.QSystemTrayIcon, "show", lambda *_: None))
        for name in ("refresh_windows", "_start_hotkeys", "_warmup_speech", "_refresh_setup_preview"):
            self.enterContext(patch.object(m.MainWindow, name, lambda *_: None))
        self.w = m.MainWindow()
        self.w.setAttribute(m.Qt.WA_DontShowOnScreen)
        self.w.show()
        self.addCleanup(self.w.deleteLater)

    def test_first_run_preview_and_return(self):
        w=self.w
        self.assertEqual(w.pages.currentWidget(),w.guide)
        self.assertFalse(w.source_mic.isChecked() or w.source_screen.isChecked())
        for size in ((780,560),(1200,820)):
            w.resize(*size)
            for i in range(5):
                w.guide.goals.button(i).click()
                self.app.processEvents()
                self.assertEqual(w.guide.horizontalScrollBar().maximum(),0)
                self.assertIsNone(w.session)
                self.assertFalse(w.source_mic.isChecked() or w.source_screen.isChecked())
        w.guide.review.click()
        self.assertEqual(w.mode,"Voice note")
        self.assertFalse(w._needs_window())
        self.assertTrue(w.plan_card.isVisible())
        self.assertIn("Mic on",w.capture_summary.text())
        self.assertTrue(settings.load_settings()["guide_seen"])
        w.nav_guide.click()
        w.guide.configure(3)
        self.assertEqual(w.settings_group.currentIndex(),3)
        self.assertTrue(w.write_notes.isVisible())
        w.write_notes.setChecked(False)
        w.save_preferences.click()
        self.assertEqual(w.pages.currentWidget(),w.guide)
        self.assertIn("Notes after Stop off",w.guide.links[2].text())

    def test_guide_sources_and_session_snapshot(self):
        from unittest.mock import Mock
        w=self.w
        for i,expected in enumerate(((0,1,0,0),(1,1,0,0),(0,1,0,0),(0,1,1,1),(1,0,0,0))):
            w.nav_guide.click()
            w.guide.goals.button(i).click()
            w.guide.review.click()
            self.assertEqual(tuple(b.isChecked() for b in (w.source_mic,w.source_app,w.source_screen,w.source_shots)),expected)
            self.assertIsNone(w.session)
        w._set_mode("Screen review")
        w.screen_context.setChecked(True)
        self.assertIn("screen context",w.plan_detail.text())
        w.source_screen.setChecked(False)
        self.assertNotIn("screen context",w.plan_detail.text())
        w.nav_guide.click()
        w.guide.goals.button(3).click()
        self.assertIn("Window off",w.guide.inputs.text())
        w.guide.review.click()
        self.assertFalse(w.source_screen.isChecked())
        session=Mock(options=dict(capture_screen=True,screen_context=True,capture_mic=True,keep_audio=True),paused=True)
        with patch.object(w,"session",session),patch("meetings.inference.snapshot",
                return_value=dict(speech=1,task="Live question",elapsed=2)):
            w._usage_details()
            self.assertFalse(w.activity_panel.isModal())
            text=" ".join(item.text() for item in w.activity_panel.findChildren(m.QLabel))
            self.assertIn("Live question",text)
            self.assertIn("Transcribing",text)
            w.activity_panel.close()
            self.assertIsNone(w.activity_panel)
            for part in ("Paused","Live screen context  ·  On","Keep replay audio","Mic on"):
                self.assertIn(part,text)

    def test_guide_local_model_check(self):
        guide=self.w.guide
        for ready,expected in ((False,"Basic notes"),(True,"Test notes")):
            with patch("meetings.notes.ollama_status",return_value=(ready,"")):
                guide.check_model.click()
                for _ in range(100):
                    self.app.processEvents()
                    if guide.check_model.isEnabled():
                        break
                    time.sleep(.01)
                self.assertIn(expected,guide.model_status.text())

    def test_auto_and_context_preserve_privacy(self):
        from unittest.mock import Mock
        w=self.w
        original=[v.isChecked() for v in (w.source_mic,w.source_app,w.source_screen,w.source_shots)]
        w.speaker_limit.setCurrentIndex(2)
        with patch.object(w,"_needs_window",return_value=True),patch.object(w,"_selected_window",
                return_value=Mock(title="Interview on YouTube",exe="chrome.exe",label="Interview")):
            w.mode_select.activated.emit(0)
            w._suggest_window_mode()
            self.assertEqual(w._active_mode(),"Interview")
        self.assertEqual(w.speaker_limit.currentData(),2)
        self.assertEqual(w.rewind.currentData(),0)
        self.assertEqual(original,[v.isChecked() for v in (w.source_mic,w.source_app,w.source_screen,w.source_shots)])
        self.assertFalse(w.screen_context.isChecked())
        w._assistant_mode("Screen review",True)
        self.assertEqual(w.mode_action.text(),"Steps so far")
        self.assertEqual(w.live_tabs.tabText(2),"Assistant")
        w.replace_transcript(dict(lines=["[00:02] Lee: Launch Friday."],draft_from=6,uncertain=[2]))
        self.assertIn("check wording",w.transcript.toPlainText())

    def test_rewind_file_export(self):
        from unittest.mock import Mock
        import wave
        w=self.w
        w.session=Mock(running=True)
        w.session.rewind_audio.return_value=(12,np.zeros(24000))
        path=store.meetings_dir().parent/"sample.wav"
        with patch.object(m.QFileDialog,"getSaveFileName",return_value=("", "")):
            w._save_rewind()
        w.session.add_moment.assert_not_called()
        with patch.object(m.QFileDialog,"getSaveFileName",return_value=(str(path),"")):
            w._save_rewind()
        with wave.open(str(path)) as clip:
            self.assertEqual(clip.getnframes(),24000)
        self.assertEqual(w.session.add_moment.call_args.kwargs["when"],12)
        w.session=None

    def test_learning_views_and_digest_navigation(self):
        from meetings.explore import Explore
        w=self.w
        f=store.new_meeting_dir("Test")
        store.write_json(f/"meeting.json",dict(mode="Screen review",title="Test",started="2026-10-10 12:00",tags=["Orchard"]))
        store.write_json(f/"transcript.json",[dict(start=12,end=16,speaker="Lee",text="Select Publish in the menu.")])
        w._render_library_view(f)
        self.assertEqual(w.review_mode.currentIndex(),2)
        w.review_mode.setCurrentIndex(3)
        reveal=next(b for b in w.guide_panels[3].findChildren(m.QPushButton) if b.text()=="Reveal answer")
        reveal.click()
        self.assertEqual(reveal.text(),"Publish")
        dialog=Explore(w)
        dialog.mode.setCurrentIndex(2)
        for _ in range(100):
            self.app.processEvents()
            if dialog.rows and dialog.project.count()>1:
                break
            time.sleep(.01)
        self.assertEqual(dialog.project.itemText(1),"Orchard")
        dialog.open_item()
        self.assertEqual(dialog.selection["folder"],f)
        self.assertEqual(dialog.selection["start"],12)
        dialog.deleteLater()

    def test_scoped_ask(self):
        from meetings.explore import Explore
        from meetings import memory
        folders=[]
        for title in ("First","Second"):
            f=store.new_meeting_dir(title)
            folders.append(f)
            store.write_json(f/"meeting.json",dict(title=title,started="2026-10-10 12:00"))
            store.write_json(f/"transcript.json",[dict(start=i,end=i+1,speaker="Lee",text=f"Draft {title} {i}") for i in range(21)])
        dialog=Explore(self.w,"filtered",folders[0],[folders[1]])
        with patch.object(memory.semantic,"vector",return_value=None):
            rows=memory.retrieve("draft",folders=dialog.scope.currentData())
            self.assertEqual({r["folder"] for r in rows},{folders[1]})
            dialog.scope.setCurrentIndex(1)
            rows=memory.retrieve("Summarize this recording",folders=dialog.scope.currentData())
            self.assertEqual({r["folder"] for r in rows},{folders[0]})
            self.assertEqual((rows[0]["start"],rows[-1]["start"]),(0,20))
            self.assertFalse(memory.retrieve("draft",folders=frozenset()))
        dialog.deleteLater()

    def test_reader_and_theme(self):
        w=self.w
        f=store.new_meeting_dir("Test")
        store.write_json(f/"meeting.json",dict(title="Test",duration_seconds=30,started="2026-10-10 12:00",
                         moments=[dict(time=14,kind="note",text="Check draft")]))
        store.write_json(f/"transcript.json",[dict(start=12,end=16,speaker="Lee",text="Check the draft.")])
        w.resize(780,560)
        w.nav_library.click()
        for _ in range(100):
            self.app.processEvents()
            if w.library_list.count():
                break
            time.sleep(.01)
        w._show_library_item(w.library_list.item(0))
        for _ in range(200):
            self.app.processEvents()
            if w._library_folder==f:
                break
            time.sleep(.01)
        self.app.processEvents()
        self.assertEqual(w.library_stack.currentIndex(),1)
        self.assertTrue(w._chapter_widgets[0][0].isVisible())
        self.assertEqual(w.library_preview.horizontalScrollBar().maximum(),0)
        self.assertFalse(w.context_rail.isVisible())
        w.review_mode.setCurrentIndex(4)
        self.assertTrue(w.strip.isVisible())
        w.review_mode.setCurrentIndex(0)
        w.resize(1200,820)
        self.app.processEvents()
        self.assertTrue(w.context_rail.isVisible())
        w.dark_toggle.setChecked(True)
        self.assertTrue(w.settings["dark"])
        w._browse()
        self.assertEqual(w.library_stack.currentIndex(),0)

    def test_mark_without_screen(self):
        from unittest.mock import Mock
        w=self.w
        w.session=Mock(running=True,paused=False)
        w.session.elapsed.return_value=23
        w._mark_now()
        w.session.paused=True
        w._mark_now()
        w.session.add_moment.assert_called_once_with("note","Marked moment",when=23)
        w.session=None

    def test_suggest_only_confirmed(self):
        from unittest.mock import Mock
        w=self.w
        lines=["[00:02] Lee: We agreed to launch Friday."]
        w._suggest_moment(lines,1,set())
        self.assertIsNone(w.suggestion)
        w._suggest_moment(lines,5,{2})
        self.assertIsNone(w.suggestion)
        w._suggest_moment(lines,5,set())
        w.session=Mock(running=True,paused=False)
        w._save_suggestion()
        w.session.add_moment.assert_called_once_with("note","We agreed to launch Friday.",when=2)
        w._suggest_moment(lines,5,set())
        self.assertIsNone(w.suggestion)
        w.session=None

    def test_review_sync(self):
        from PIL import Image
        f=store.new_meeting_dir("Test")
        shots=[dict(file=f"{t}.png",time=t,description=f"Slide {t}") for t in (20,0)]
        (f/"screenshots").mkdir(exist_ok=True)
        for shot in shots:
            Image.new("RGB",(80,60),"green").save(f/"screenshots"/shot["file"])
        store.write_json(f/"meeting.json",dict(title="Test",duration_seconds=40,screenshots=shots,
            live_mind=dict(topics=[dict(start=0,title="Intro"),dict(start=18,title="Results")])))
        store.write_json(f/"transcript.json",[dict(start=1,end=6,speaker="Lee",text="Opening remarks.")])
        w=self.w
        with patch.object(w,"_load_library_thumbs"):
            w._render_library_view(f)
            for seconds,frame,chapter in [(0,0,0),(19,0,1),(24,20,1),(4,0,0)]:
                w._position(seconds*1000)
                self.assertEqual(w.frame_text.text(),f"Slide {frame}")
                self.assertEqual(w.chapter_picker.currentIndex(),chapter)
                if w.play_trace:
                    self.assertEqual(w.play_trace.rootObject().property("position"),seconds)

    def test_playback_state_labels(self):
        from PySide6.QtMultimedia import QMediaPlayer
        states=QMediaPlayer.PlaybackState
        for state,text in [(states.PlayingState,"Pause"),(states.PausedState,"Play audio"),
                           (states.StoppedState,"Play audio")]:
            self.w._play_state(state)
            self.assertEqual(self.w.play_btn.text(),text)

    def test_paged_reader_full_search_and_seek(self):
        w=self.w
        f=store.new_meeting_dir("Test")
        store.write_json(f/"meeting.json",dict(title="Test",duration_seconds=3000,highlights=[]))
        store.write_json(f/"transcript.json",[dict(start=i*30,end=i*30+6,speaker="Lee",text=f"Item {i}.") for i in range(100)])
        w._search_id+=1
        w._render_library_view(f)
        self.app.processEvents()
        self.assertIsNotNone(w.reader)
        root=w.reader.rootObject()
        self.assertEqual(root.property("total"),100)
        self.assertFalse(w._chapter_widgets)
        w._position(2850000)
        self.assertEqual(root.property("current"),95)
        w.library_find.setText("Item 95.")
        self.assertEqual(w.reader.rows.entry(0)[0]["body"],"Item 95.")
        self.assertEqual(root.property("total"),1)
        w.library_find.clear()
        w.page_choice.setChecked(True)
        self.assertGreater(len(w._chapter_starts),w._page_size)
        self.assertEqual(len(w._chapter_widgets),w._page_size)
        w.next_part.click()
        self.assertEqual(w._page_number,1)
        card=w._chapter_widgets[0][0]
        self.assertEqual(card.turns[0][2].text(),"Item 12.")
        with patch.object(w,"_jump") as seek:
            card.turns[0][1].click()
            seek.assert_called_once_with(360)
        w.library_find.setText("Item 95.")
        self.assertEqual(len(w._matches),1)
        self.assertEqual(w._chapter_widgets[0][1]["start"],2850)
        w.library_find.setText("Missing")
        self.assertFalse(w._chapter_widgets)
        w._reveal_chapter(42)
        self.assertIn(42,w._page_keys)
        self.assertFalse(w.library_find.text())
        w._position(100)
        self.assertEqual(w._page_number,0)
        w.follow_playback.setChecked(False)
        w._position(2850000)
        self.assertEqual(w._page_number,0)

    def test_loading_cancel_discards_stale_reader(self):
        import threading
        w=self.w
        w._search_id+=1
        item=m.QListWidgetItem("Slow")
        item.setData(m.Qt.UserRole,str(store.new_meeting_dir("Slow")))
        w.library_list.addItem(item)
        release=threading.Event()
        stopped=threading.Event()
        def slow(*args,**kwargs):
            release.wait(2)
            stopped.set()
            raise ValueError("Stale result")
        with patch.object(m,"build_timeline",side_effect=slow):
            w._show_library_item(item)
            self.assertFalse(stopped.is_set())
            w._cancel_reader()
            release.set()
            self.assertTrue(stopped.wait(1))
            self.app.processEvents()
            self.assertIsNone(w._opening)
            self.assertEqual(w.library_stack.currentIndex(),0)

    def test_incremental_revisions_match_full_render(self):
        w=self.w
        lines=[f"[00:{i*5:02}] Lee: Test {i}." for i in range(10)]
        for current in (lines[:6],lines[:8],lines,lines[:5],lines[:4]+["[00:20] Sam: Corrected."],[]):
            data=dict(lines=current,draft_from=30)
            w.replace_transcript(data)
            result=w.transcript.toPlainText()
            w._caption_blocks=[]
            w.replace_transcript(data)
            self.assertEqual(result,w.transcript.toPlainText())

    def test_saving_does_not_replace_open_reader(self):
        from unittest.mock import Mock
        w=self.w
        w._search_id+=1
        f=store.new_meeting_dir("Existing")
        store.write_json(f/"meeting.json",dict(title="Review"))
        w._render_library_view(f)
        new=store.new_meeting_dir("New")
        store.write_json(new/"meeting.json",dict(title="New"))
        w.session=Mock(running=False)
        w._busy=True
        w._on_finished(str(new))
        self.assertEqual(w._library_folder,f)
        self.assertEqual(w.library_stack.currentIndex(),1)
        self.assertFalse(w.save_timer.isActive())

    def test_sources_before_generation_and_cancel(self):
        from meetings.explore import Explore
        from meetings import memory,intelligence
        import threading
        dialog=Explore(self.w)
        row=dict(folder=Path("test"),start=1,date="Today",title="Review",text="Launch on Friday.")
        done=threading.Event()
        gate=threading.Event()
        def slow(*args,**kwargs):
            gate.wait(3)
            done.set()
            return []
        with patch.object(memory,"retrieve",return_value=[row]),patch.object(intelligence,"claims",side_effect=slow):
            dialog.question.setText("When?")
            dialog.run()
            for _ in range(100):
                self.app.processEvents()
                if dialog.rows:
                    break
                time.sleep(.01)
            self.assertEqual(dialog.rows,[row])
            self.assertFalse(done.is_set())
            self.assertTrue(dialog.open_btn.isEnabled())
            dialog.cancel()
            gate.set()
            self.assertTrue(done.wait(1))
            self.app.processEvents()
            self.assertIn("Stopped waiting",dialog.body.toPlainText())
            self.assertEqual(dialog.list.count(),1)
        dialog.deleteLater()

    def test_declined_backup_writes_nothing(self):
        folder=store.new_meeting_dir("Test")
        output=folder.parent/"declined.zip"
        with patch.object(m.QFileDialog,"getSaveFileName",return_value=(str(output),"")), \
                patch.object(m.QMessageBox,"question",return_value=m.QMessageBox.No) as confirm:
            self.w._save_export(folder,backup=True)
            confirm.assert_called_once()
            self.assertIsNone(self.w._exporting)
            self.assertFalse(output.exists())

    def test_background_export_and_audio(self):
        import threading,zipfile
        from meetings import export
        w=self.w
        folder=store.new_meeting_dir("Test")
        store.write_json(folder/"meeting.json",dict(audio_kept=True))
        (folder/"audio.m4a").write_bytes(b"fixture"*128)
        output=folder.parent/"test.zip"
        release=threading.Event()
        real=export.export_selected
        def delayed(*args):
            release.wait(2)
            return real(*args)
        with patch.object(m.QFileDialog,"getSaveFileName",return_value=(str(output),"")), \
                patch.object(m.QMessageBox,"question",return_value=m.QMessageBox.Yes), \
                patch.object(export,"export_selected",side_effect=delayed):
            w._save_export(folder)
            self.assertEqual(w._exporting,folder)
            self.assertFalse(output.exists())
            release.set()
            for _ in range(150):
                self.app.processEvents()
                if not w._exporting:
                    break
                time.sleep(.01)
            self.assertIsNone(w._exporting)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(archive.getinfo("audio.m4a").compress_type,zipfile.ZIP_STORED)
            self.assertEqual(archive.read("audio.m4a"),b"fixture"*128)

    def test_compact(self):
        self.w.resize(780, 560)
        self.w._set_recording_ui(True)
        self.app.processEvents()
        self.assertTrue(self.w.stop_btn.isVisible())
        self.assertGreater(self.w.transcript.height(), 90)
        self.w.live_tabs.setCurrentIndex(2)
        self.app.processEvents()
        self.assertGreater(self.w.assistant_scroll.verticalScrollBar().maximum(), 0)

    def test_grouped_captions_and_recap(self):
        from meetings.live_mind import LiveMind
        w = self.w
        lines = ["[00:00] Sam: We launch Friday.", "[00:02] Sam: Bring the draft.", "[00:05] Lee: Yes."]
        for line in lines:
            w.add_transcript(line)
        self.assertEqual(w.transcript.toPlainText().count("Sam:"),1)
        self.assertIn("Lee:", w.transcript.toPlainText())
        w.replace_transcript({"lines": ["[00:02] Sam: Bring the draft.", "[00:12] Lee: Yes."], "draft_from": 10})
        shown = w.transcript.toPlainText()
        self.assertIn("Bring the draft.", shown)
        self.assertIn("draft", shown.lower())
        self.assertIn("Yes.", shown)
        w._apply_live_mind(LiveMind().ingest(lines))
        self.assertIn("Friday", w.live_result.toPlainText())
        w._select_live_outline(3)
        self.assertEqual(w.live_topic_index,0)
        w._select_live_outline(1)
        self.assertEqual(w.live_scope,"whole")

    def test_live_question_nonblocking(self):
        from unittest.mock import Mock
        w = self.w
        active = Mock(running=True,live_lines=["[00:12] Alex: Friday."])
        w.session = active
        with patch("meetings.insights.live_answer",return_value="Friday [00:12]"):
            w.question.setText("When?")
            w.send_question.click()
            for _ in range(30):
                self.app.processEvents()
                if w.pin_answer.isEnabled():
                    break
                time.sleep(.01)
            self.assertIn("Friday",w.live_reply.toPlainText())
            w.pin_answer.click()
            active.add_moment.assert_called_once()
            w._show_reply(object(),"stale","answer")
            self.assertNotIn("stale",w.live_reply.toPlainText())
        w.session = None

    def test_voice_enrollment_cancel(self):
        from unittest.mock import Mock
        w = self.w
        w.session = Mock(running=True,speakers=Mock(_centroids=[np.ones(2)],_counts=[4],net=object()))
        with patch.object(m.QInputDialog,"getItem",return_value=("Speaker 1",True)), patch.object(m.QInputDialog,"getText",return_value=("Sam",True)), patch.object(m.QMessageBox,"question",return_value=m.QMessageBox.No), patch("meetings.profiles.enroll") as save:
            w._remember_voice()
            save.assert_not_called()
        w.session = None

    def test_context_controls_and_pause(self):
        from unittest.mock import Mock
        from meetings.context import ScreenContext
        w = self.w
        self.assertFalse(w.screen_context.isChecked())
        c = ScreenContext()
        c.items.append(dict(time=4,until=5,ocr="July",vision="A release chart"))
        w.session = Mock(running=True,paused=False,options={"screen_context":True},screen=c)
        w.session.corrected_lines.return_value = ["[00:04] Sam: July release"]
        w._refresh_context()
        self.assertIn("Sam",w.context_body.toPlainText())
        self.assertIn("A release chart",w.context_body.toPlainText())
        w.context_save.click()
        self.assertEqual(w.session.add_moment.call_args.kwargs["when"],4)
        w.session.paused = True
        c.clear()
        w._refresh_context()
        self.assertFalse(w.context_save.isEnabled())
        self.assertEqual(w.context_body.toPlainText(),"")
        w.session = None

    def test_record_stop_save_search(self):
        w, a = self.w, self.app
        errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda *exc: errors.append(str(exc[1]))))
        w._show_page(0)
        w._set_mode('Meeting')
        w.source_screen.setChecked(False)
        w._set_mode('Voice note')
        w._set_mode('Meeting')
        assert not w.source_screen.isChecked()
        w._voice_note()
        assert w.start_btn.isEnabled()
        w.keep_audio.setChecked(False)
        w.live_captions.setChecked(False)
        w.live_ai.setChecked(False)
        w.write_notes.setChecked(False)
        w.show_hud.setChecked(False)
        w._save_settings()
        w.capture_project.setText('Orchard')
        w.title_edit.setText('Release planning')
        class Stream:
         rate=16000
         def __init__(self,*args):pass
         def read(self):
          time.sleep(.02)
          return np.full(320,.15)
         def start(self): pass
         def stop(self):pass
        def wait(predicate):
         start=time.monotonic()
         while not predicate() and time.monotonic()-start<5:
          a.processEvents()
          time.sleep(.02)
         assert predicate(),errors
        with patch.object(audio,'CaptureStream',Stream),patch.object(audio.cspa,'microphone'),patch.object(session,'warmup'),patch.object(session,'transcribe_segments',return_value=[dict(start=0,end=.2,text='Sam will send the draft on Thursday.',speaker='Sam')]),patch.object(m.QMessageBox,'question',return_value=m.QMessageBox.Yes),patch.object(m.QMessageBox,'warning',side_effect=lambda *args:errors.append(args[-1])),patch.object(m.QMessageBox,'critical',side_effect=lambda *args:errors.append(args[-1])):
         w.start_btn.click()
         wait(lambda:not w._starting)
         assert w.session, errors
         self.assertEqual(w.session.meta["tags"],["Orchard"])
         wait(lambda: w.session.elapsed()>.25)
         w.pause_btn.click()
         assert w.session.paused
         w.pause_btn.click()
         w.manual_note.setPlainText('Check release date')
         w.stop_btn.click()
         wait(lambda:w.library_list.count()==1 and w._library_folder is not None)
         self.assertEqual(w.pages.currentIndex(),1)
         w.library_search.setText('Sam')
         wait(lambda:not w.library_search_timer.isActive())
         for _ in range(12):a.processEvents();time.sleep(.02)
         assert w.library_list.count()==1
        
         w._show_page(3)
        
         assert not errors,errors
