"""Interactive tools for the recording and Library views."""
import threading
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPainter, QPixmap, QColor, QFont
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLineEdit, QTextEdit,
    QPushButton, QLabel, QMessageBox, QInputDialog, QComboBox, QListWidget, QListWidgetItem)
from . import profiles, insights


def btn(text, fn):
    control = QPushButton(text)
    control.clicked.connect(fn)
    return control


def marker(kind,stamp,group):
    canvas = QPixmap(256,144)
    canvas.fill(Qt.transparent)
    paint = QPainter(canvas)
    paint.setRenderHint(QPainter.Antialiasing)
    paint.setPen(Qt.NoPen)
    paint.setBrush(QColor({1:"#f8dbc1",2:"#174238",4:"#dceee4"}[group]))
    paint.drawRoundedRect(0,0,256,144,16,16)
    paint.setPen(QColor("#ffffff" if group==2 else "#183d34"))
    paint.setFont(QFont("Segoe UI",13,QFont.DemiBold))
    paint.drawText(20,43,kind.upper())
    paint.setFont(QFont("Segoe UI",24,QFont.Bold))
    paint.drawText(18,108,stamp)
    paint.end()
    return QIcon(canvas)


class Review:
    def _context_panel(self):
        panel = self.context_panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0,0,0,0)
        self.context_heading = QLabel("Live screen context")
        self.context_heading.setWordWrap(True)
        self.context_body = QTextEdit()
        self.context_body.setReadOnly(True)
        self.context_body.setMaximumHeight(140)
        self.context_body.setMinimumHeight(65)
        self.context_save = btn("Save screen note", self._save_screen_note)
        self.screen_history=QComboBox()
        self.screen_history.setAccessibleName("Recent screen observations")
        self.screen_history.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.screen_history.activated.connect(lambda:self._refresh_context())
        self.screen_history.hide()
        layout.addWidget(self.context_heading)
        layout.addWidget(self.screen_history)
        layout.addWidget(self.context_body)
        layout.addWidget(self.context_save,alignment=Qt.AlignLeft)
        panel.hide()
        return panel

    def _refresh_context(self):
        from .context import evidence
        s = self.session
        if not s or not s.options.get("screen_context"):
            return
        items,status = s.screen.snapshot()
        self.context_heading.setText("Paused" if s.paused else status)
        text = ""
        from .context import stamp
        selected=self.screen_history.currentData()
        times=[r["time"] for r in reversed(items)] if not s.paused else []
        if times!=[self.screen_history.itemData(i) for i in range(1,self.screen_history.count())]:
            self.screen_history.clear()
            self.screen_history.addItem("Follow latest scene",None)
            for when in times:
                self.screen_history.addItem("Revisit scene · "+stamp(when),when)
            if selected in times:
                self.screen_history.setCurrentIndex(self.screen_history.findData(selected))
        self.screen_history.setVisible(len(times)>1)
        if items and not s.paused:
            latest=next((r for r in items if r["time"]==self.screen_history.currentData()),items[-1])
            text = evidence(latest,s.corrected_lines() or s.live_lines)
            self._screen_stamp = latest["time"]
        if self.context_body.toPlainText()!=text:
            self.context_body.setPlainText(text)
        self.context_save.setEnabled(bool(text) and bool(latest["vision"] or latest["ocr"]))

    def _save_screen_note(self):
        s = self.session
        if s and s.running and not s.paused and self.context_save.isEnabled():
            s.add_moment("screen",self.context_body.toPlainText(),when=self._screen_stamp)
            self.set_status("Saved screen note to Marked moments.")

    def _ask_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0,0,0,0)
        self.assistant_scope = QLabel("Uses recent captions and saved notes")
        self.assistant_scope.setObjectName("muted")
        self.assistant_scope.setWordWrap(True)
        layout.addWidget(self.assistant_scope)
        self.question = QLineEdit()
        self.question.setMaxLength(400)
        self.question.setPlaceholderText("Ask about the conversation so far")
        self.question.returnPressed.connect(self._ask_live)
        self.send_question = btn("Ask", self._ask_live)
        row = QHBoxLayout()
        row.addWidget(self.question, 1)
        row.addWidget(self.send_question)
        self.ask_frame = btn("Ask screen",lambda: self._ask_live(frame=True))
        self.ask_frame.setToolTip("Use the current frame and recent captions. Leave the question blank for an explanation.")
        self.ask_frame.hide()
        row.addWidget(self.ask_frame)
        layout.addLayout(row)
        quick = QHBoxLayout()
        quick.addWidget(btn("Catch me up", lambda: self._ask_live("Summarize what happened in the last 90 seconds.")))
        quick.addWidget(btn("Explain that", lambda: self._ask_live("Explain the last point in simple terms.")))
        self.mode_action = btn("Next steps",lambda: self._ask_live(self.mode_prompt))
        self._assistant_mode("Meeting",False)
        quick.addWidget(self.mode_action)
        quick.addStretch()
        layout.addLayout(quick)
        self.suggested = btn("",self._save_suggestion)
        self.suggested.hide()
        self.suggestion_seen=set()
        layout.addWidget(self.suggested)
        self.live_reply = QTextEdit()
        self.live_reply.setReadOnly(True)
        self.live_reply.setMinimumHeight(190)
        self.live_reply.setPlaceholderText("Local AI uses selected captions. Check the quotes before relying on an answer.")
        layout.addWidget(self.live_reply,1)
        self.pin_answer = btn("Save answer to moments",self._pin_answer)
        self.pin_answer.setEnabled(False)
        layout.addWidget(self.pin_answer,alignment=Qt.AlignLeft)
        return page

    def _suggest_moment(self, lines, cutoff, uncertain):
        from .live_mind import parse_caption
        from .insights import highlights
        rows=[parse_caption(line) for line in lines[-24:]]
        stable=[dict(r,start=r["time"]) for r in rows
                if cutoff-45 <= r["time"] < cutoff and r["time"] not in uncertain]
        self.suggestion=next((h for h in reversed(highlights(stable,[]))
            if h["kind"] in {"Decision","Action"} and h["quote"] not in self.suggestion_seen),None)
        self.suggested.setVisible(bool(self.suggestion))
        if self.suggestion:
            item=self.suggestion
            self.suggested.setText(f"Save {item['kind'].lower()} · {item['quote'][:26]}"+("…" if len(item["quote"])>26 else ""))
            self.suggested.setToolTip(item["quote"])

    def _save_suggestion(self):
        if self.session and self.session.running and not self.session.paused and self.suggestion:
            item=self.suggestion
            self.session.add_moment("note",item["quote"],when=item["time"])
            self.suggestion_seen.add(item["quote"])
            self.suggestion=None
            self.suggested.hide()

    def _assistant_mode(self,mode,screen):
        title,self.mode_prompt = {
            "Lecture":("Key concepts","Explain the key concepts and quote the examples."),
            "Screen review":("Steps so far","Which steps have been demonstrated, in order?"),
            "Interview":("Key quotes","Which quotes best explain the guest's main points?"),
            "Voice note":("Organize ideas","Group my ideas and list explicit tasks."),
        }.get(mode,("Next steps","What did we agree to do and who owns each action?"))
        self.mode_action.setText(title)
        self.assistant_scope.setText("Uses captions and saved notes"+(" plus recent screen changes" if screen else "")+" · Check the quotes")

    def _ask_live(self, preset=None, frame=False):
        session = self.session
        if not session or not session.running or self._busy or not self.send_question.isEnabled():
            return
        text = preset if isinstance(preset,str) else self.question.text().strip()
        use_screen = getattr(session,"options",{}).get("screen_context") is True
        if use_screen and session.paused:
            self.live_reply.setPlainText("Resume recording to use live context.")
            return
        if frame and not use_screen:
            return
        if frame and not text:
            text = "Explain what is on screen and how it relates to what was just said."
        if not text:
            return
        epoch = session.screen.epoch if use_screen else None
        observations = session.screen.snapshot()[0][-8:] if use_screen else []
        lines = []
        getter = getattr(session, "corrected_lines", None)
        if callable(getter):
            try:
                lines = [str(line) for line in (getter() or [])]
            except TypeError:
                lines = []
        if not lines:
            try:
                lines = [str(line) for line in (session.live_lines or [])]
            except TypeError:
                lines = []
        if not frame and isinstance(getattr(session,"moments",None),list):
            for m in session.moments[-20:]:
                if m.get("kind") in ("personal","note") and m.get("text"):
                    t = int(m.get("time",0))
                    lines.append(f"[{t//60:02}:{t%60:02}] My note: "+m["text"][:500])
        if not lines and not observations and not frame:
            self.live_reply.setPlainText("Waiting for captions, a saved note or a readable screen.")
            return
        self.question.setText(text)
        self.question.setEnabled(False)
        self.send_question.setEnabled(False)
        self.pin_answer.setEnabled(False)
        self.ask_frame.setEnabled(False)
        self.live_reply.setPlainText("Reading the selected window…" if frame else "Checking local sources…")
        def answer():
            try:
                if frame:
                    reply = session.screen.explain(session,text,lines)
                else:
                    reply = insights.live_answer(lines,text,text.startswith(("Summarize what happened in the last","Explain the last point")),observations)
            except Exception:
                reply = "Could not read the captions. Try again."
            self.bridge.live_answer.emit(session,(epoch,text),reply)
        threading.Thread(target=answer,daemon=True).start()

    def _show_reply(self,session,text,reply):
        if self.session is not session or self._busy:
            return
        self.question.setEnabled(True)
        self.send_question.setEnabled(True)
        self.ask_frame.setEnabled(True)
        if isinstance(text,tuple):
            epoch,text = text
            if epoch is not None and epoch != session.screen.epoch:
                self.live_reply.clear()
                return
        self.live_reply.setPlainText(text+"\n\n"+reply)
        self.pin_answer.setEnabled(True)

    def _pin_answer(self):
        if self.session and self.session.running and not self._busy and self.pin_answer.isEnabled():
            self.session.add_moment("answer",self.live_reply.toPlainText(),"")
            self.pin_answer.setEnabled(False)
            self.set_status("Answer saved to Marked moments.")

    def _remember_voice(self):
        if self._busy or not self.session or not self.session.running:
            return
        tracker = self.session.speakers
        choices = {f"Speaker {i+1}": v.copy() for i,v in enumerate(list(tracker._centroids))
                   if tracker.net is not None and i < len(tracker._counts) and tracker._counts[i]>=3}
        if not choices:
            QMessageBox.information(self,"Remember a voice","Wait for at least three consistent voice samples from app audio. Use automatic speaker labels and turn off One narrator.")
            return
        speaker,ok = QInputDialog.getItem(self,"Remember a voice","Which app speaker have you confirmed?",list(choices),0,False)
        if not ok:
            return
        name,ok = QInputDialog.getText(self,"Remember a voice","Name for "+speaker)
        if not ok:
            return
        if QMessageBox.question(self,"Save a voice profile?",
            f"Do you have {name}’s permission to remember this voice? Momento will store a voice signature under your Windows account until you forget it in Settings. Future matches are estimates. No audio is stored in this profile.",
            QMessageBox.Yes | QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            profiles.enroll(name,choices[speaker])
            self.set_status("Voice saved. Enable matching in Capture options for future recordings.")
        except Exception as exc:
            QMessageBox.warning(self,"Voice profile",str(exc))

    def _forget_voice(self):
        if self._busy or self.session:
            self.set_status("Finish recording before changing saved voices.")
            return
        try:
            data = profiles.load()
            if not data:
                QMessageBox.information(self,"Voice profiles","No voices saved on this device.")
                return
            name,ok = QInputDialog.getItem(self,"Voice profiles","Choose a profile to forget",list(data),0,False)
            if ok and QMessageBox.question(self,"Forget voice?",f"Remove {name}’s voice signature? Existing transcript labels will stay.") == QMessageBox.Yes:
                del data[name]
                profiles.save(data)
                self.set_status("Voice profile removed.")
        except Exception as exc:
            QMessageBox.warning(self,"Voice profiles",str(exc))

    def _review_strip(self,view,folder):
        from .catalog import search
        token = self._thumb_token
        if not view["meta"].get("notes_stale") and "highlights" not in view["meta"]:
            view["meta"]["highlights"] = insights.highlights(view["segments"],view["meta"].get("evidence",[]))
        events = insights.sequence(view)
        self.strip = None
        self.strip_icons = {}
        if events:
            self.timeline_header = QWidget()
            header = QHBoxLayout(self.timeline_header)
            header.setContentsMargins(0,0,0,0)
            title = QLabel("Timeline")
            title.setObjectName("cardTitle")
            header.addWidget(title)
            header.addStretch()
            kinds = QComboBox()
            kinds.addItems(["All moments","Highlights","Chapters","Screenshots","Marked"])
            header.addWidget(kinds)
            self.library_layout.addWidget(self.timeline_header)
            strip = self.strip = QListWidget()
            strip.setFlow(QListWidget.LeftToRight)
            strip.setWrapping(False)
            strip.setViewMode(QListWidget.IconMode)
            strip.setMovement(QListWidget.Static)
            strip.setWrapping(False)
            strip.setResizeMode(QListWidget.Adjust)
            strip.setHorizontalScrollMode(QListWidget.ScrollPerPixel)
            strip.setIconSize(QSize(128,72))
            strip.setGridSize(QSize(170,134))
            strip.setFixedHeight(160)
            strip.setWordWrap(True)
            for t,kind,text,index in events:
                group = {"Chapter":2,"Frame":3,"Bookmark":3,"Marked":4}.get(kind,1)
                stamp = f"{int(t)//60:02}:{int(t)%60:02}"
                snippet = " ".join(text.split())
                item = QListWidgetItem(f"{stamp}  {kind}\n"+(snippet[:32]+"…" if len(snippet)>32 else snippet))
                if index is None:
                    item.setIcon(marker(kind,stamp,group))
                    item.setText(snippet[:44]+"…" if len(snippet)>44 else snippet)
                item.setData(Qt.UserRole,(t,group,index))
                item.setToolTip(snippet[:450])
                strip.addItem(item)
                if index is not None:
                    key = str(view["shots"][index]["path"])
                    self.strip_icons[key] = item
            def activate(item):
                t,group,index = item.data(Qt.UserRole)
                self.library_find.clear()
                if group == 3:
                    self._open_library_shot(index)
                else:
                    self._jump(t)
            strip.itemClicked.connect(activate)
            strip.itemActivated.connect(lambda item: activate(item) if not strip.underMouse() else None)
            def filter_items(index):
                shown = 0
                for i in range(strip.count()):
                    item = strip.item(i)
                    hide = index != 0 and item.data(Qt.UserRole)[1] != index
                    item.setHidden(hide)
                    shown += not hide
                strip.horizontalScrollBar().setValue(0)
                title.setText(f"Timeline  ·  {shown}")
            kinds.currentIndexChanged.connect(filter_items)
            self.library_layout.addWidget(strip)
        self.related_panel = QWidget()
        self.related_panel.setVisible(False)
        self.related_layout = QVBoxLayout(self.related_panel)
        self.related_layout.setContentsMargins(0,0,0,0)
        self.library_layout.addWidget(self.related_panel)
        exclude = self.session.folder if self.session else None
        def find():
            try:
                rows = search(exclude=exclude,cancelled=lambda:token!=self._thumb_token)
                from .semantic import enrich_rows
                matches = insights.connections(folder,enrich_rows(rows,lambda:token!=self._thumb_token))
                self.bridge.related.emit(token,matches)
            except (OSError,RuntimeError,ValueError):
                return
        self._load_related=lambda:threading.Thread(target=find,daemon=True).start()

    def _related_ready(self,token,matches):
        if token != self._thumb_token or not matches:
            return
        if self.related_layout.count():
            return
        self.related_panel.setVisible(self.review_mode.currentIndex()==1)
        title = QLabel("Related recordings")
        title.setObjectName("cardTitle")
        row = QHBoxLayout()
        row.addWidget(title)
        row.addStretch()
        folders = [self._library_folder]+[r["folder"] for _,r,_ in matches[:3]]
        row.addWidget(btn("Ask across these",lambda: self._explore_memory(scope="filtered",selection=folders)))
        self.related_layout.addLayout(row)
        for _,row,terms in matches[:3]:
            link = btn(row["title"][:42]+"   ·   "+", ".join(terms[:2]),lambda _, f=row["folder"]:self._open_related(f))
            link.setToolTip(row["title"]+"\nShared terms · "+", ".join(terms))
            self.related_layout.addWidget(link)

    def _open_related(self,folder):
        self._pending_selection = folder
        self.library_search.clear()
        self.library_mode.setCurrentIndex(0)
        self.refresh_library()
