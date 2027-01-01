"""Library questions, project digests and source-linked learning views."""
import threading
from PySide6.QtCore import Qt, QDate, Signal
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,
    QDateEdit,QListWidget,QListWidgetItem,QPushButton,QTextEdit,QWidget,QFrame)
from . import memory


class Explore(QDialog):
    ready = Signal(int,object)
    sources = Signal(int,object)

    def __init__(self,parent,scope="all",current=None,filtered=None):
        super().__init__(parent)
        self.setWindowTitle("Ask Momento")
        self.resize(760,590)
        self.ticket = 0
        self.finished.connect(self.invalidate)
        self.selection = None
        self.rows = []
        layout = QVBoxLayout(self)
        filters = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItems(["Ask memory","Daily digest","Project timeline","Compare last two","Visual history","Meeting prep","Collections"])
        self.scope=QComboBox()
        self.scope.setAccessibleName("Recordings to search")
        self.scope.addItem("All recordings",None)
        if current:
            self.scope.addItem("This recording",frozenset([current]))
        if filtered is not None:
            self.scope.addItem(f"Selected results ({len(filtered)})",frozenset(filtered))
        self.scope.setCurrentIndex(self.scope.count()-1 if scope=="filtered" and filtered is not None else
                                   1 if scope=="recording" and current else 0)
        self.day = QDateEdit(QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("dd MMM yyyy")
        self.project = QComboBox()
        self.project.addItem("All projects","")
        self.project.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.project.setMinimumContentsLength(14)
        for w in (self.mode,self.scope,self.day,self.project):
            filters.addWidget(w)
        layout.addLayout(filters)
        hint = QLabel("Choose the sources to include. Group recordings with tags under More → Tags and favorite.")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        layout.addWidget(hint)
        row = QHBoxLayout()
        self.question = QLineEdit()
        self.question.setPlaceholderText("What did we decide about the release?")
        self.question.setMaxLength(400)
        self.question.returnPressed.connect(self.run)
        row.addWidget(self.question,1)
        self.go = QPushButton("Ask")
        self.go.clicked.connect(self.run)
        row.addWidget(self.go)
        self.stop_waiting=QPushButton("Stop waiting")
        self.stop_waiting.setToolTip("Keep any sources found. A running model request may finish in the background.")
        self.stop_waiting.setAutoDefault(False)
        self.stop_waiting.clicked.connect(self.cancel)
        row.addWidget(self.stop_waiting)
        layout.addLayout(row)
        self.body = QTextEdit()
        self.body.setReadOnly(True)
        self.body.setPlaceholderText("Answers reference numbered sources. Double-click a source to review it.")
        layout.addWidget(self.body,1)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.itemActivated.connect(self.open_item)
        layout.addWidget(self.list,2)
        footer = QHBoxLayout()
        copy = QPushButton("Copy with sources")
        copy.clicked.connect(self.copy)
        footer.addWidget(copy)
        self.track=QPushButton("Add follow-up")
        self.track.clicked.connect(self.track_source)
        self.track.setAutoDefault(False)
        footer.addWidget(self.track)
        safe=QPushButton("Review redactions")
        safe.clicked.connect(lambda:self.copy(redact=True))
        safe.setAutoDefault(False)
        footer.addWidget(safe)
        self.open_btn = QPushButton("Open at timestamp")
        self.open_btn.clicked.connect(self.open_item)
        footer.addWidget(self.open_btn)
        layout.addLayout(footer)
        for control in (self.go,copy,self.open_btn):
            control.setAutoDefault(False)
        self.ready.connect(self.display)
        self.sources.connect(self.preview)
        self.scope.currentIndexChanged.connect(self.change)
        self.mode.currentIndexChanged.connect(self.change)
        self.project.currentIndexChanged.connect(self.change)
        self.day.dateChanged.connect(self.change)
        self.question.textEdited.connect(self.change)
        self.change()
        def tags():
            try:
                values = sorted({t for _,m,_ in memory.recordings() for t in memory.projects(m)},key=str.casefold)
                self.ready.emit(-1,values)
            except RuntimeError:
                pass
        threading.Thread(target=tags,daemon=True).start()

    def invalidate(self,*_):
        self.ticket+=1

    def cancel(self):
        self.invalidate()
        self.stop_waiting.hide()
        self.go.setEnabled(True)
        self.body.setPlainText("Stopped waiting. You can still open the sources below." if self.rows else "Search stopped.")

    def preview(self,ticket,rows):
        if ticket==self.ticket:
            self.display(ticket,("Sources ready. Open a passage below while local AI drafts an answer…",rows),partial=True)

    def change(self,*_):
        self.stop_waiting.hide()
        self.ticket+=1
        self.body.clear()
        self.list.clear()
        self.rows = []
        self.open_btn.setEnabled(False)
        index = self.mode.currentIndex()
        self.track.setVisible(index in (5,6))
        query=index in (0,4)
        self.scope.setVisible(query)
        self.project.setVisible(not query or self.scope.currentIndex()==0)
        self.question.setPlaceholderText("Search charts, slides or visible words. Leave empty to browse." if index==4 else "What did we decide about the release?")
        self.day.setVisible(index==1)
        self.question.setVisible(query)
        self.question.setEnabled(query)
        self.go.setText(["Ask","Refresh digest","Refresh timeline","Compare","Find frames","Prepare","Group highlights"][index])
        self.go.setEnabled(True)
        if not query:
            self.run()

    def run(self):
        if not self.go.isEnabled():
            return
        index = self.mode.currentIndex()
        text = self.question.text().strip()
        if not index and not text:
            self.question.setFocus()
            return
        day = self.day.date().toString("yyyy-MM-dd") if index==1 else ""
        folders = self.scope.currentData()
        project = self.project.currentData() if index not in (0,4) or folders is None else ""
        self.ticket+=1
        ticket = self.ticket
        self.go.setEnabled(False)
        self.stop_waiting.show()
        self.body.setPlainText("Checking saved sources on this device…")
        self.list.clear()
        self.rows = []
        self.open_btn.setEnabled(False)
        def work():
            try:
                if index in (5,6):
                    data=memory.briefing(project,index==6,lambda:ticket!=self.ticket)
                elif index==4:
                    data=memory.visual_search(text,project,folders,lambda:ticket!=self.ticket)
                elif index==3:
                    data=memory.compare_recent(project)
                else:
                    data = memory.digest(day,project) if index else memory.answer(text,project,lambda:ticket!=self.ticket,folders,
                        on_sources=lambda rows:self.sources.emit(ticket,rows))
            except Exception:
                data = ("Unable to read the selected recordings.",[])
            try:
                self.ready.emit(ticket,data)
            except RuntimeError:
                pass
        threading.Thread(target=work,daemon=True).start()

    def display(self,ticket,data,partial=False):
        if ticket==-1:
            for tag in data:
                self.project.addItem(tag,tag)
            return
        if ticket!=self.ticket:
            return
        if not partial:
            self.stop_waiting.hide()
            self.go.setEnabled(True)
        summary,rows=data
        self.body.setPlainText(summary)
        if self.rows and (rows is self.rows or not rows):
            return
        self.list.clear()
        self.rows=rows
        self.body.setMaximumHeight(175 if self.mode.currentIndex() else 300)
        for i,r in enumerate(self.rows,1):
            item = QListWidgetItem(f'[{i}]  {r["date"]}   ·   {r["title"]}   ·   {memory.clock(r["start"])}   ·   {r.get("speaker","")}\n{r["text"][:300]}')
            if r.get("preview"):
                from PySide6.QtGui import QPixmap,QIcon
                from PySide6.QtCore import QSize
                pix=QPixmap()
                pix.loadFromData(r["preview"])
                self.list.setIconSize(QSize(150,90))
                item.setIcon(QIcon(pix))
            item.setToolTip(r["text"])
            self.list.addItem(item)
        if self.rows:
            self.list.setCurrentRow(0)
            self.open_btn.setEnabled(True)

    def open_item(self,*_):
        i = self.list.currentRow()
        if 0<=i<len(self.rows):
            self.selection = self.rows[i]
            self.accept()

    def track_source(self):
        from . import moments
        i=self.list.currentRow()
        if not 0<=i<len(self.rows):
            return
        row=self.rows[i]
        if row.get("speaker")=="Open reminder":
            return
        due=self.parent()._ask_reminder_due()
        if due is not None:
            moments.save_reminder(row["text"],row["title"],row["started"],row["capture_id"],row["start"],due)
            self.run()

    def copy(self,checked=False,*,redact=False):
        text = self.body.toPlainText()
        for i,r in enumerate(self.rows,1):
            text+=f'\n\n[{i}] {r["title"]} · {r["date"]} · {memory.clock(r["start"])}\n{r["text"]}'
        if redact:
            from PySide6.QtWidgets import QInputDialog
            text,ok=QInputDialog.getMultiLineText(self,"Review before copying",
                "Check names and private details. Only common emails, links and long numbers are masked.",memory.redact_copy(text))
            if not ok:
                return
        self.parent()._copy_text(text)


def guide_panel(owner,view,study):
    panel = QWidget()
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0,0,0,0)
    examples = memory.guide(view,study)
    header = QHBoxLayout()
    label = QLabel("Recall practice" if study else "Walkthrough")
    label.setObjectName("cardTitle")
    header.addWidget(label,1)
    layout.addLayout(header)
    if not examples:
        layout.addWidget(QLabel("No study sentences found." if study else "No instructions or described frames found."))
        return panel
    copy = QPushButton("Copy cards" if study else "Copy guide")
    copy.clicked.connect(lambda: owner._copy_text("\n\n".join(
        f"{i}. [{memory.clock(t)}] {p}"+(f"\n{a}" if study else "") for i,(t,p,a,_) in enumerate(examples,1))))
    header.addWidget(copy)
    for i,(t,prompt,answer,frame) in enumerate(examples,1):
        card = QFrame()
        card.setObjectName("speechCard")
        block = QVBoxLayout(card)
        top = QHBoxLayout()
        jump = QPushButton(f"{i:02}   ·   {memory.clock(t)}")
        jump.clicked.connect(lambda _,t=t: owner._jump(t))
        top.addWidget(jump)
        top.addStretch()
        if frame is not None:
            image = QPushButton("View frame")
            image.clicked.connect(lambda _,i=frame: owner._open_library_shot(i))
            top.addWidget(image)
        if study:
            reveal = QPushButton("Reveal answer")
            reveal.setCheckable(True)
            reveal.toggled.connect(lambda checked,b=reveal,a=answer: b.setText(a if checked else "Reveal answer"))
            top.addWidget(reveal)
        block.addLayout(top)
        content = QLabel(prompt)
        content.setTextFormat(Qt.PlainText)
        content.setWordWrap(True)
        content.setTextInteractionFlags(Qt.TextSelectableByMouse)
        block.addWidget(content)
        if frame is not None and not study:
            shot=view["shots"][frame]
            key=str(shot["path"])
            thumbnail=QLabel("Loading frame…")
            thumbnail.setFixedSize(300,169)
            thumbnail.setAlignment(Qt.AlignCenter)
            thumbnail.setObjectName("preview")
            entry=owner.strip_icons.get(key)
            if entry and not entry.icon().isNull():
                thumbnail.setPixmap(entry.icon().pixmap(thumbnail.size()))
            owner.guide_images.setdefault(key,[]).append(thumbnail)
            block.addWidget(thumbnail)
            description = shot.get("description")
            if description and description != prompt:
                detail = QLabel("On screen · "+description)
                detail.setTextFormat(Qt.PlainText)
                detail.setWordWrap(True)
                detail.setObjectName("muted")
                block.addWidget(detail)
        layout.addWidget(card)
    return panel
