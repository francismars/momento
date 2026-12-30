"""Home, reminders and review actions shared by the desktop views."""
import threading
from datetime import datetime, timedelta
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QFrame, QVBoxLayout, QHBoxLayout,
    QPushButton, QListWidget, QListWidgetItem, QMessageBox, QInputDialog, QTextEdit,
    QFileDialog, QDialog, QDialogButtonBox)
from . import store, moments, history
from .audio import kept_audio_path
from .timeline import format_transcript
from .session import apply_revision


def button(text, fn, primary=False):
    b = QPushButton(text)
    if primary:
        b.setObjectName("primary")
    b.clicked.connect(fn)
    return b


def label(text, style="muted"):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    w.setWordWrap(True)
    return w


class Banner(QFrame):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.width() < 750:
            return
        from PySide6.QtGui import QPainter, QColor
        import math
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        for i in range(32):
            h = int(5 + (24 + 70 * math.sin(i * .15)**2) * math.cos(i * .43)**2)
            painter.setBrush(QColor("#ffbc91" if i == 30 else "#94d4ae"))
            painter.drawRoundedRect(self.width()-310+i*9, (self.height()-h)//2, 5, h, 2, 2)
        painter.end()


class Workspace:
    def _home_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(30, 26, 30, 26)
        layout.setSpacing(14)
        layout.addWidget(label("Home", "pageTitle"))
        hero = Banner()
        hero.setObjectName("hero")
        panel = QVBoxLayout(hero)
        panel.setContentsMargins(26, 22, 26, 22)
        panel.setSpacing(12)
        panel.addWidget(label("MOMENTO   /   ON THIS DEVICE", "eyebrow"))
        self.home_title = label("Capture a conversation", "heroTitle")
        panel.addWidget(self.home_title)
        row = QHBoxLayout()
        self.new_capture = button("New capture", lambda: self._show_page(0))
        self.new_capture.setObjectName("accent")
        row.addWidget(self.new_capture)
        row.addWidget(button("Voice note", self._voice_note))
        row.addWidget(button("Import", self._import))
        row.addStretch()
        panel.addLayout(row)
        layout.addWidget(hero)
        title = QHBoxLayout()
        title.addWidget(label("Recent captures", "cardTitle"), 1)
        title.addWidget(button("Today’s digest", lambda: self._explore_memory(daily=True)))
        title.addWidget(button("Ask memory", self._explore_memory))
        title.addWidget(button("View library", lambda: self._show_page(1)))
        layout.addLayout(title)
        self.recent = QListWidget()
        self.recent.itemClicked.connect(self._open_recent)
        self.recent.itemActivated.connect(self._open_recent)
        layout.addWidget(self.recent, 1)
        self.home_tasks = button("Reminders", lambda: self._show_page(4))
        layout.addWidget(self.home_tasks)
        return page

    def _refresh_home(self):
        self.home_title.setText("Recording in progress" if self.session and self.session.running else
                                "Working on your capture" if self._busy else "Capture a conversation")
        self.new_capture.setText("Return to capture" if self.session else "New capture")
        self.recent.clear()
        for folder in store.list_meetings()[:8]:
            if self.session and folder == self.session.folder:
                continue
            try:
                row = store.meeting_summary(folder)
                item = QListWidgetItem(row["title"] + "    ·    " + "   ".join(
                    str(v) for v in (row["mode"], row["started"], row["duration"]) if v))
                item.setData(Qt.UserRole, str(folder))
                self.recent.addItem(item)
            except Exception:
                continue
        if not self.recent.count():
            self.recent.addItem("Record a short voice note or import audio to get started.")
        count = sum(not r.get("done") for r in moments.load_reminders())
        self.home_tasks.setText(f"Reminders    ·    {count} open")

    def _open_recent(self, item):
        self._pending_selection = item.data(Qt.UserRole)
        self.library_search.clear()
        self.library_mode.setCurrentIndex(0)
        self._show_page(1)

    def _voice_note(self):
        if not self.session and not self._busy:
            self._set_mode("Voice note")
        self._show_page(0)

    def _tasks_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.addWidget(label("Reminders", "pageTitle"))
        layout.addWidget(label("Notifications run while Momento is open. Times are local."))
        self.tasks = QListWidget()
        self.tasks.setWordWrap(True)
        self.tasks.itemDoubleClicked.connect(lambda *_: self._task("Edit"))
        layout.addWidget(self.tasks)
        controls = QHBoxLayout()
        for action in ("Add", "Edit", "Due", "Snooze", "Done / reopen", "Source"):
            controls.addWidget(button(action, lambda _, k=action: self._task(k), action == "Add"))
        layout.addLayout(controls)
        self.due_timer = QTimer(self)
        self.due_timer.timeout.connect(self._notify)
        self.due_timer.start(30000)
        self._notified = set()
        return page

    def _schedule_expiry(self, folder=None):
        if not hasattr(self, "_expiry"):
            self._expiry = {}
        root = store.meetings_dir() / "_trash"
        candidates = [folder] if folder else store.list_meetings() + list(root.glob("*"))
        for path in candidates:
            try:
                if path.is_symlink() or path.is_junction():
                    continue
                meta = store.read_json(path / "meeting.json")
                if meta.get("audio_expires"):
                    self._expiry[path] = float(meta["audio_expires"])
            except (OSError, ValueError, AttributeError, TypeError):
                continue

    def _notify(self):
        import time
        if not self._busy:
            for folder, deadline in list(self._expiry.items()):
                if time.time() >= deadline:
                    try:
                        if self._audio_player and folder == self._library_folder:
                            self._audio_player.stop()
                            self._audio_player.setSource(QUrl())
                        if history.expire_audio(folder) and folder == self._library_folder:
                            self._render_library_view(folder)
                        self._expiry.pop(folder, None)
                    except OSError:
                        self.set_status("Temporary audio cleanup failed. Retrying.")
        for row in moments.load_reminders():
            due = row.get("due")
            key = (due, row.get("text"))
            if due and not row.get("done") and due <= datetime.now().strftime("%Y-%m-%d %H:%M") and key not in self._notified:
                preview = " ".join(str(row.get("text") or "").split())[:140]
                self.tray.showMessage("Momento", preview or "A reminder is due. Open Reminders to review it.")
                self._notified.add(key)

    def _refresh_tasks(self):
        self.tasks.clear()
        for i, row in enumerate(moments.load_reminders()):
            state = "Done" if row.get("done") else row.get("due") or "Open"
            item = QListWidgetItem(f"{state}    {row.get('capture', '')}\n{row.get('text','')}")
            item.setData(Qt.UserRole, i)
            self.tasks.addItem(item)

    def _task(self, action):
        item = self.tasks.currentItem()
        if not item and action != "Add":
            return
        rows = moments.load_reminders()
        if action == "Add":
            text, ok = QInputDialog.getMultiLineText(self, action, "Reminder")
            if ok and text.strip():
                due = ""
                if hasattr(self, "_ask_reminder_due"):
                    chosen = self._ask_reminder_due()
                    if chosen is None:
                        return
                    due = chosen
                moments.save_reminder(text, due=due)
        else:
            index = item.data(Qt.UserRole)
            if index >= len(rows):
                return self._refresh_tasks()
            row = rows[index]
            if action == "Source":
                for folder in store.list_meetings():
                    if self.session and folder == self.session.folder:
                        continue
                    try:
                        data = store.read_json(folder / "meeting.json")
                    except (ValueError, OSError):
                        continue
                    if row.get("capture_id") and data.get("id") == row["capture_id"]:
                        self.library_search.clear()
                        self.library_mode.setCurrentIndex(0)
                        self._pending_selection = folder
                        self._library_folder = None
                        self._show_page(1)
                        return
                self.set_status("Source unavailable for this reminder.")
                return
            if action == "Edit":
                value, ok = QInputDialog.getMultiLineText(self, action, "Reminder", row["text"])
                if not ok or not value.strip():
                    return
                row["text"] = value.strip()
            elif action == "Due":
                if hasattr(self, "_ask_reminder_due"):
                    chosen = self._ask_reminder_due()
                    if chosen is None:
                        return
                    row["due"] = chosen
                    row["done"] = False
                else:
                    value, ok = QInputDialog.getText(self, action, "YYYY-MM-DD HH:MM or blank to clear", text=row.get("due",""))
                    if not ok:
                        return
                    try:
                        row["due"] = datetime.strptime(value, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M") if value else ""
                        row["done"] = False
                    except ValueError:
                        QMessageBox.warning(self, "Reminders", "Use YYYY-MM-DD HH:MM.")
                        return
            elif action == "Snooze":
                row.update(due=(datetime.now()+timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M"), done=False)
            else:
                row["done"] = not row.get("done")
            store.write_json(moments.REMINDERS_PATH, rows)
        self._refresh_tasks()

    def _save_moment(self):
        text = self.manual_note.toPlainText().strip()
        if text and self.session and self.session.running:
            self.session.add_moment("note", text)
            self.manual_note.clear()
            self.set_status("Note saved at the current timestamp.")

    def _quit_when_idle(self):
        if self.session or self._busy:
            self.show_normal()
            QMessageBox.information(self, "Momento", "Finish the current job before quitting.")
        else:
            QApplication.quit()

    def _run_job(self, work):
        self._busy = True
        def run():
            try:
                work()
            except Exception as exc:
                self.bridge.error.emit(str(exc))
        threading.Thread(target=run, daemon=True).start()

    def _failed_job(self, reason):
        self._busy = self._library_retranscribe = False
        if self.session and self.session.folder:
            self._schedule_expiry(self.session.folder)
        self.nav_capture.setText("Capture")
        self.session = None
        self._set_recording_ui(False)
        self.set_status(reason)
        self.show_normal()
        QMessageBox.warning(self, "Needs attention", reason)

    def _review_revision(self, path, segments):
        folder = Path(path)
        dialog = QDialog(self)
        dialog.setWindowTitle("Compare transcripts")
        dialog.resize(940, 620)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Replacing the transcript rebuilds notes. Your current version stays in Revision history."))
        row = QHBoxLayout()
        old = folder / "transcript.txt"
        from meetings.store import read_text

        for text in (read_text(old) if old.exists() else "No current transcript.", format_transcript(segments)):
            viewer = QTextEdit()
            viewer.setReadOnly(True)
            viewer.setPlainText(text)
            row.addWidget(viewer)
        layout.addLayout(row)
        controls = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        controls.accepted.connect(dialog.accept)
        controls.rejected.connect(dialog.reject)
        layout.addWidget(controls)
        if not dialog.exec():
            self._busy = self._library_retranscribe = False
            self.set_status("Original preserved.")
            return
        def publish():
            apply_revision(folder, segments)
            self.bridge.finished.emit(path)
        self._run_job(publish)

    def _history(self):
        folder = self._selected_library_folder()
        if not folder:
            return
        choices = sorted((p.name for p in (folder / "_history").glob("*") if (p / "complete").exists()), reverse=True)
        if not choices:
            QMessageBox.information(self, "History", "No earlier versions.")
            return
        value, ok = QInputDialog.getItem(self, "History", "Restore this version and archive the current version", choices, 0, False)
        if ok:
            history.restore(folder, folder / "_history" / value)
            history.expire_audio(folder)
            self._schedule_expiry(folder)
            self._render_library_view(folder)

    def _trash(self):
        root = store.meetings_dir() / "_trash"
        paths = sorted(p for p in root.glob("*") if p.is_dir() and not p.is_symlink() and not p.is_junction())
        if not paths:
            QMessageBox.information(self, "Trash", "Trash is empty.")
            return
        choices = [f"{i+1}. {p.name[33:]}" for i, p in enumerate(paths)]
        value, ok = QInputDialog.getItem(self, "Trash", "Choose a capture", choices, 0, False)
        if ok:
            path = paths[choices.index(value)]
            action, ok = QInputDialog.getItem(self, "Trash", value, ["Restore", "Permanently delete"], 0, False)
            if not ok:
                return
            if action == "Permanently delete":
                if QMessageBox.warning(self, "Permanently delete?",
                        f"{value}\nThis erases audio, text, images and all revisions. This cannot be undone. Exports and reminders stay.",
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                    store.purge_trash_item(path)
                    self._expiry.pop(path, None)
                return
            self._pending_selection = store.restore_capture(path)
            history.expire_audio(self._pending_selection)
            self._schedule_expiry(self._pending_selection)
            self.library_search.clear()
            self.refresh_library()

    def _position(self, pos):
        if not self.seek_bar.isSliderDown():
            self.seek_bar.setValue(pos)
        for card, chapter in getattr(self, "_chapter_widgets", []):
            active = chapter["start"] <= pos / 1000 < chapter["end"]
            if bool(card.property("playing")) != active:
                card.setProperty("playing", active)
                card.setStyleSheet("QFrame#speechCard { border: 2px solid #19705b; }" if active else "")

    def _play_state(self, state):
        self.play_btn.setText("Pause" if state == self._audio_player.PlayingState else "Play audio")

    def _jump(self, seconds):
        folder = self._selected_library_folder()
        if not folder:
            return
        if hasattr(self,"review_mode"):
            self.review_mode.setCurrentIndex(0)
        chapters = getattr(self,"_chapter_widgets",[])
        if chapters:
            card, _ = min(chapters,key=lambda pair: (max(pair[1]["start"]-seconds,seconds-pair[1]["end"],0),
                                                      abs(pair[1]["start"]-seconds)))
            self.library_preview.ensureWidgetVisible(card)
        if kept_audio_path(folder):
            if not self._audio_player or self._audio_player.source() != QUrl.fromLocalFile(str(kept_audio_path(folder))):
                self._play_library_audio()
            if self._audio_player:
                self._audio_player.setPosition(int(seconds * 1000))
                self._audio_player.play()

    def _receipt(self, view):
        meta = view["meta"]
        folder = self._library_folder
        audio = kept_audio_path(folder)
        lines = [f"Audio: {audio.name if audio else 'none'}", str(meta.get("notes_engine", "Saved notes"))]
        if meta.get("audio_expires"):
            lines.append("Recovery until " + datetime.fromtimestamp(meta["audio_expires"]).strftime("%b %d %H:%M"))
        if meta.get("evidence") and meta.get("applied_style"):
            lines.append(meta["applied_style"])
        if meta.get("partial"):
            lines.append("Partial transcript" if meta.get("transcript_words") else "No transcript recovered")
        if meta.get("speaker_error"):
            lines.append("Speaker labels unavailable")
        if meta.get("notes_stale"):
            lines.append("Transcript edited. Earlier summaries may be out of date.")
        if meta.get("state") in {"interrupted", "recording", "processing", "cleanup_pending"}:
            lines.append("Interrupted. Check files before continuing.")
        self.library_layout.addWidget(label("   ·   ".join(lines)))
        if meta.get("tags"):
            self.library_layout.addWidget(label("   ".join("#" + t for t in meta["tags"])))
        if not meta.get("notes_stale"):
            for fact in meta.get("evidence", []):
                t = fact["time"]
                line = QFrame()
                line.setObjectName("speechCard")
                row = QVBoxLayout(line)
                head = QHBoxLayout()
                control = button(f"{int(t)//60:02}:{int(t)%60:02}   {fact['kind']}",
                                 lambda _, stamp=t: self._jump(stamp))
                head.addWidget(control)
                head.addStretch()
                if fact["kind"] == "Action":
                    head.addWidget(button("Add reminder", lambda _, r=fact: self._remind_fact(r)))
                row.addLayout(head)
                row.addWidget(label(fact["text"], "summary"))
                row.addWidget(label("“" + fact["quote"] + "”"))
                self.library_layout.addWidget(line)

    def _remind_fact(self, fact):
        meta = self._library_view["meta"]
        moments.save_reminder(fact["text"], meta.get("title", ""), meta.get("started", ""),
                              meta.get("id", ""), fact["time"])
        self.set_status("Saved to Reminders.")

    def _organize(self):
        folder = self._selected_library_folder()
        if not folder:
            return
        meta = store.read_json(folder / "meeting.json")
        text, ok = QInputDialog.getText(self, "Organize", "Tags separated by commas. Use favorite to pin.",
                                        text=", ".join(meta.get("tags", [])))
        if ok:
            meta["tags"] = list(dict.fromkeys(t.strip()[:48] for t in text.split(",") if t.strip()))
            store.write_json(folder / "meeting.json", meta)
            self._render_library_view(folder)
            self.refresh_library()

    def _edit_personal(self):
        folder = self._selected_library_folder()
        if not folder:
            return
        path = folder / "meeting.json"
        meta = store.read_json(path)
        notes = meta.get("moments", [])
        old = next((r for r in notes if r.get("kind") == "personal"), None)
        value, ok = QInputDialog.getMultiLineText(self, "My notes", "Personal notes for this capture",
                                                  old["text"] if old else "")
        if ok:
            history.checkpoint(folder)
            if old:
                notes.remove(old)
            if value.strip():
                notes.append(dict(kind="personal", time=0, text=value.strip()))
            meta.update(moments=notes, notes_stale=True)
            store.write_json(path, meta)
            self._render_library_view(folder)
            self.refresh_library()

    def _describe_shots(self, filename=None):
        folder = self._selected_library_folder()
        if not folder or self.session:
            return
        path = folder / "meeting.json"
        meta = store.read_json(path)
        if self._busy:
            return
        shots = [s for s in meta.get('screenshots', []) if not filename or s.get('file') == filename]
        count = sum(bool(s.get("file") and not s.get("blank") and not s.get("description")) for s in shots)
        if not count:
            QMessageBox.information(self, "Screenshots", "No saved screenshots need descriptions.")
            return
        if not filename and QMessageBox.question(self, "Describe screenshots",
                f"Analyze {count} screenshots with local Ollama? This may take several minutes.") != QMessageBox.Yes:
            return
        def generate():
            from .enrich import describe_batch
            describe_batch(folder, shots, count)
            latest = store.read_json(path)
            captions = {s["file"]: s["description"] for s in shots if s.get("description")}
            for item in latest.get("screenshots", []):
                if item.get("file") in captions:
                    item["description"] = captions[item["file"]]
            history.checkpoint(folder)
            store.write_json(path, latest)
            self.bridge.finished.emit(str(folder))
        self.set_status("Describing screenshots locally…")
        self._run_job(generate)

    def _regenerate(self):
        folder = self._selected_library_folder()
        if not folder or self.session:
            return
        from .insights import STYLES
        styles = list(STYLES)
        style,ok = QInputDialog.getItem(self,"Regenerate notes","Summary style",styles,styles.index(self.settings["summary_style"]),False)
        if not ok:
            return
        focus = self.settings["note_focus"]
        if QMessageBox.question(self, "Update notes",
                "Generate new notes locally from the current transcript and archive the previous version?") != QMessageBox.Yes:
            return
        def generate():
            from .intelligence import compose
            from .edits import load_capture_segments
            from .notes import write_notes
            from .screen import attach_shot_context
            rows = load_capture_segments(folder)
            path = folder / "meeting.json"
            meta = store.read_json(path)
            shots = attach_shot_context(meta.get("screenshots", []), rows, meta.get("window", ""))
            meta.update(write_notes=True, notes_stale=False, screenshots=shots, summary_style=style, note_focus=focus)
            from .enrich import outline
            meta["auto_title"] = False
            outline(meta, rows)
            text = compose(meta, rows, shots, format_transcript(rows))
            if not meta.get("evidence"):
                raise RuntimeError("No verifiable AI result. Check Ollama. The existing notes were preserved.")
            revision = history.checkpoint(folder)
            try:
                store.write_json(path, meta)
                write_notes(folder, text, shots)
            except Exception:
                history.restore(folder, revision)
                raise
            self.bridge.finished.emit(str(folder))
        self.set_status("Regenerating notes…")
        self._run_job(generate)

    def _ask_results(self):
        if self._busy or self.session:
            return
        folders = [Path(self.library_list.item(i).data(Qt.UserRole)) for i in range(self.library_list.count())]
        self._ask_folders(folders[:12])

    def _ask_folders(self,folders):
        if not folders or self._busy or self.session:
            return
        question, ok = QInputDialog.getText(self, "Ask matching captures",
            f"Question for local AI across the {min(len(folders), 12)} selected transcripts")
        if not ok or not question.strip():
            return
        def answer():
            from .intelligence import claims, stamp
            from .edits import load_capture_segments
            import re
            tokens = set(re.findall(r"\w{3,}", question.casefold()))
            sample = []
            for folder in folders[:12]:
                turns = load_capture_segments(folder)
                metadata = store.read_json(folder / "meeting.json") if (folder / "meeting.json").exists() else {}
                from .insights import combined_sources
                turns = combined_sources(turns,metadata)
                title = str(metadata.get("title") or folder.name) + " · " + str(metadata.get("started",""))
                rank = lambda r: len(tokens.intersection(re.findall(r"\w+", r["text"].casefold())))
                top = sorted(turns,key=rank, reverse=True)[:max(1,45//len(folders))]
                for r in sorted(top,key=lambda r:r["start"]):
                    sample.append(dict(r,title=title,speaker=title+" / "+str(r.get("speaker",""))))
            facts = claims(sample, question)
            lines = [f"{r['text']}\n{sample[r['source']]['title']} [{stamp(r)}] {r['quote']}" for r in facts]
            self.bridge.answer.emit("Selected excerpts only.\n\n" + ("\n\n".join(lines) or "No supporting passage found."))
        self.set_status("Checking matching captures…")
        self._run_job(answer)

    def _ask(self):
        folder = self._selected_library_folder()
        if not folder or self.session:
            return
        question, ok = QInputDialog.getText(self, "Ask this capture", "Question for local AI")
        if ok and question.strip():
            from .intelligence import ask
            self.set_status("Checking the transcript…")
            self._run_job(lambda: self.bridge.answer.emit(ask(folder, question)))

    def _answer_ready(self, text):
        self._busy = False
        self.set_status("Ready")
        dialog = QDialog(self)
        dialog.setWindowTitle("Local answer · verify against the transcript")
        layout = QVBoxLayout(dialog)
        body = QTextEdit()
        body.setReadOnly(True)
        body.setPlainText(text)
        layout.addWidget(body)
        layout.addWidget(button("Close", dialog.accept))
        dialog.resize(640, 480)
        dialog.exec()

    def _import(self):
        if self.session or self._busy:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import recording", "", "Recordings (*.wav *.ogg *.flac *.mp3 *.m4a *.mp4 *.webm *.mkv *.zip)")
        if not path:
            return
        from .export import import_file
        options = dict(self.settings)
        if not path.lower().endswith(".zip") and QMessageBox.question(self, "Import",
            "Transcribe locally? Original file stays in place. " + ("A replay copy will be kept." if options["keep_audio"] else "Temporary audio will be removed.")) != QMessageBox.Yes:
            return
        self.set_status("Importing…")
        self._run_job(lambda: self.bridge.finished.emit(str(import_file(Path(path), options))))

    def _save_export(self, folder):
        from .export import export_selected
        options = {"Notes (*.md)": ".md", "Transcript (*.txt)": ".txt", "Subtitles (*.srt)": ".srt",
                   "Portable capture with images and replay audio (*.zip)": ".zip"}
        path, choice = QFileDialog.getSaveFileName(self, "Export a copy", folder.name, ";;".join(options))
        if path:
            dest = Path(path)
            if not dest.suffix:
                dest = dest.with_suffix(options[choice])
            if dest.suffix.lower() == ".zip" and QMessageBox.question(self, "Private archive",
                    "Export current text, full meeting metadata, on-screen text, images and retained replay audio? "
                    "The ZIP is unencrypted. Temporary recovery audio and previous revisions are excluded.",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            try:
                export_selected(folder, dest)
                self.set_status(f"Exported {dest.name}")
            except Exception as exc:
                QMessageBox.warning(self, "Export", str(exc))
