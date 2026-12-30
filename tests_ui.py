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

    def test_auto_and_context_preserve_privacy(self):
        from unittest.mock import Mock
        w=self.w
        original=[v.isChecked() for v in (w.source_mic,w.source_app,w.source_screen,w.source_shots)]
        w.speaker_limit.setCurrentIndex(2)
        with patch.object(w,"_needs_window",return_value=True),patch.object(w,"_selected_window",
                return_value=Mock(title="Interview on YouTube",exe="chrome.exe",label="Interview")):
            w.auto_mode.click()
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

    def test_compact(self):
        self.w.resize(780, 560)
        self.w._set_recording_ui(True)
        self.app.processEvents()
        self.assertTrue(self.w.stop_btn.isVisible())
        self.assertGreater(self.w.transcript.height(), 90)
        self.w.live_tabs.setCurrentIndex(2)
        self.app.processEvents()
        self.assertGreater(self.w.live_tabs.currentWidget().verticalScrollBar().maximum(), 0)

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
