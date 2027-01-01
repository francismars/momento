"""Shared surfaces for the desktop shell. Recording logic lives in session.py."""
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QSize, QTimer
from PySide6.QtGui import QPixmap, QColor, QShortcut, QKeySequence
from PySide6.QtWidgets import (QFrame,QLabel,QHBoxLayout,QVBoxLayout,QPushButton,QWidget,
    QComboBox,QSizePolicy,QStyle,QStyledItemDelegate,QApplication,QProgressBar)
from .brand import BRAND_DIR


def theme(dark=False):
    bg,fg,muted,edge,soft,tint,accent,brand,hover,note,warning = (
        ("#151d1c","#ecf3ef","#abc0b8","#364742","#202c29","#203f36","#83dbbb","#19654f","#2b3935","#40321e","#ffd391")
        if dark else
        ("#ffffff","#1c2927","#596b66","#dfe7e4","#f4f7f6","#e5f3ed","#10614f","#10614f","#edf3f0","#fff5df","#844f12"))
    css = """
    QWidget { color: FG; font: 14px "Segoe UI"; }
    QMainWindow,QDialog,QMenu,QMessageBox,#shell,QScrollArea,QAbstractScrollArea>QWidget>QWidget,
    QComboBox QAbstractItemView,QTabWidget::pane { background: BG; }
    QLabel,QFrame#speechCard,QCheckBox,QTabBar,QScrollArea>QWidget {background: transparent;}
    QFrame#speechCard {border-left:3px solid transparent;}
    QFrame#speechCard[playing="true"] {border-left:3px solid BRAND;background:TINT;}
    #top { background: BG; border-bottom: 1px solid EDGE; }
    #wordmark { font: bold 20px "Segoe UI"; letter-spacing: -0.5px; }
    #pageTitle { font: bold 26px "Segoe UI"; letter-spacing: -0.6px; }
    #cardTitle { font: bold 16px "Segoe UI"; }
    QCheckBox::indicator:unchecked { border:1px solid MUTED; border-radius:4px; background:BG; width:15px; height:15px; }
    #muted,#statusPill { color: MUTED; font-size: 13px; }
    #eyebrow {color: ACCENT; font-size: 12px; font-weight: bold; letter-spacing: 1px;}
    #timer {font: bold 21px "Segoe UI";}
    #recordPill {background:#af322e;color:white;font-weight:600;padding:5px 10px;border-radius:12px;}
    #card,#shotCard {background:BG; border:1px solid EDGE;border-radius:12px;}
    #preview,#summary {background:SOFT;color:MUTED;border-radius:8px;padding:5px;}
    #annotation,#myAnnotation {background:TINT;color:ACCENT;border-radius:6px;padding:8px;}
    #myAnnotation {background:NOTE;color:WARNING;}
    #reading {font:16px "Segoe UI";}
    QPushButton,QToolButton {background:SOFT; border:1px solid transparent; padding:7px 12px; border-radius:8px;font-weight:500;}
    QPushButton#nav,QPushButton#link,QToolButton {background:transparent;}
    QPushButton#link,QToolButton {color:ACCENT;padding:5px 6px;}
    QPushButton:hover,QToolButton:hover {background:HOVER;}
    QPushButton#primary,QPushButton#accent {background:BRAND;color:white;font-weight:600;padding:8px 17px;}
    QPushButton#primary:hover,QPushButton#accent:hover {background:#22795f;}
    QPushButton#danger {background:#b73131;color:white;font-weight:600;}
    QPushButton#danger:hover {background:#992828;}
    QPushButton#source,QPushButton#chip {background:BG;border:1px solid EDGE;}
    QPushButton#source:checked,QPushButton#chip:checked,QPushButton#nav:checked {background:TINT;color:ACCENT;font-weight:600;}
    QPushButton#goal {text-align:left;padding:11px 14px;}
    QPushButton#goal:checked {background:TINT;color:ACCENT;border:1px solid ACCENT;font-weight:600;}
    QPushButton#source:checked {border:1px solid ACCENT;}
    QPushButton:disabled,QPushButton#primary:disabled,QPushButton#danger:disabled,QComboBox:disabled {background:SOFT;color:MUTED;border:1px solid EDGE;}
    QPushButton:focus,QToolButton:focus,QComboBox:focus,QLineEdit:focus,QTextEdit:focus,QListWidget:focus {border:1px solid ACCENT;}
    QScrollArea,QTabWidget::pane {border:0;}
    QTabBar::tab {padding:9px 12px;border-bottom:2px solid EDGE;color:MUTED;}
    QTabBar::tab:selected {border-bottom:2px solid ACCENT;color:ACCENT;font-weight:600;}
    QLineEdit,QComboBox,QTextEdit,QDateEdit,QListWidget,QTreeWidget {background:BG;border:1px solid EDGE;border-radius:8px;padding:7px;selection-background-color:BRAND;selection-color:white;}
    QTextEdit#captions {border:0;padding:10px;font:16px "Segoe UI";}
    QListWidget::item,QTreeWidget::item,QMenu::item {padding:8px 11px;}
    QListWidget::item:selected,QTreeWidget::item:selected,QMenu::item:selected {background:TINT;color:FG;}
    QListWidget::item:hover {background:HOVER;}
    QListWidget#recordings {padding:0;border:0;}
    QProgressBar {background:SOFT;border:1px solid EDGE;border-radius:5px;text-align:center;min-height:18px;font-size:12px;}
    QProgressBar::chunk {background:METER;border-radius:5px;}
    QScrollBar:vertical {background:transparent;width:10px;margin:0;}
    QScrollBar::handle:vertical {background:HANDLE;border-radius:4px;min-height:28px;}
    QScrollBar::sub-line:vertical,QScrollBar::add-line:vertical {height:0;}
    QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:none;}
    QMenu {padding:5px;border:1px solid EDGE;}
    QToolTip {color:FG;background:BG;border:1px solid EDGE;padding:5px;}
    #hud {background:#153e34;border-radius:14px;}
    #hud QLabel {color:white;} #hud QPushButton {background:#285a4d;color:white;}
    #hudClock {font:bold 17px "Segoe UI";} #recDot {color:#ffaaa2;}
    """
    for key,value in dict(BG=bg,FG=fg,MUTED=muted,EDGE=edge,SOFT=soft,TINT=tint,ACCENT=accent,BRAND=brand,
                          HOVER=hover,NOTE=note,WARNING=warning,METER="#245b4a" if dark else "#b1e6d3",
                          HANDLE="#556961" if dark else "#b3c4bd").items():
        css=css.replace(key,value)
    return css


def button(text, fn, style="link"):
    b=QPushButton(text)
    b.setObjectName(style)
    b.clicked.connect(fn)
    return b


class RecordingRows(QStyledItemDelegate):
    """Paint only visible library rows, including long titles and metadata."""
    def sizeHint(self,option,index):
        return QSize(100,82)

    def paint(self,p,option,index):
        p.save()
        dark=self.parent().window().dark
        rect=option.rect
        active=option.state & (QStyle.State_Selected|QStyle.State_MouseOver)
        fg,sub,edge,tint=("#ecf3ef","#abc0b8","#364742","#203f36") if dark else ("#1c2927","#596b66","#e3eae6","#edf7f2")
        if active:
            p.fillRect(rect,QColor(tint))
        p.setPen(QColor(edge))
        p.drawLine(rect.bottomLeft(),rect.bottomRight())
        title,_,detail=index.data().partition("\n")
        font=p.font()
        font.setPixelSize(16)
        font.setWeight(font.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(fg))
        p.drawText(rect.left()+15,rect.top()+32,p.fontMetrics().elidedText(title,Qt.ElideRight,rect.width()-62))
        font.setPixelSize(13)
        font.setWeight(font.Weight.Normal)
        p.setFont(font)
        p.setPen(QColor(sub))
        p.drawText(rect.left()+15,rect.top()+56,p.fontMetrics().elidedText(detail,Qt.ElideRight,rect.width()-62))
        p.drawText(rect.right()-28,rect.top()+44,"›")
        p.restore()


class Shell:
    def _top(self):
        top=QFrame()
        top.setObjectName("top")
        row=QHBoxLayout(top)
        row.setContentsMargins(23,10,23,10)
        row.setSpacing(5)
        mark=QLabel()
        mark.setPixmap(QPixmap(str(BRAND_DIR/"momento-icon.png")).scaled(34,34,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        row.addWidget(mark)
        name=QLabel("Momento")
        name.setObjectName("wordmark")
        row.addWidget(name)
        row.addSpacing(20)
        self.nav_capture=button("+ Record",lambda:self._show_page(0),"primary")
        self.nav_library=button("Library",self._browse,"nav")
        self.nav_ask=button("Ask",self._ask_context,"nav")
        self.nav_tasks=button("Follow-ups",lambda:self._show_page(4),"nav")
        self.nav_settings=button("Settings",lambda:self._show_page(2),"nav")
        self.nav_guide=button("Guide",lambda:self._show_page(5),"nav")
        self.navigation=[self.nav_capture,self.nav_library,self.nav_settings,self.nav_ask,self.nav_tasks,self.nav_guide]
        for control in (self.nav_library,self.nav_ask,self.nav_tasks,self.nav_settings,self.nav_guide):
            control.setCheckable(control!=self.nav_ask)
            row.addWidget(control)
        row.addStretch()
        self.side_status=QLabel("Ready")
        self.side_status.setObjectName("muted")
        self.side_status.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.side_status.setMaximumWidth(185)
        row.addWidget(self.side_status,1)
        row.addWidget(self.nav_capture)
        for key,fn in [("Ctrl+N",lambda:self._show_page(0)),("Ctrl+K",self._ask_context),
                       ("Ctrl+L",self._browse),("Ctrl+F",self._find),("Alt+Left",self._browse),("Esc",self._cancel_reader)]:
            shortcut=QShortcut(QKeySequence(key),self)
            shortcut.activated.connect(fn)
        return top

    def _find(self):
        if self.pages.currentIndex()!=1:
            self._browse()
        if self.library_stack.currentIndex() and self._library_folder:
            self.review_mode.setCurrentIndex(0)
            field=self.library_find
        else:
            field=self.library_search
        field.setFocus()
        field.selectAll()

    def _browse(self):
        self._cancel_reader()
        self.library_stack.setCurrentIndex(0)
        if self._audio_player:
            self._audio_player.stop()
        self._show_page(1)

    def _ask_context(self):
        if self.session and self.session.running:
            self._show_page(0)
            if not self.live_tabs.isTabEnabled(2):
                self.statusBar().showMessage("Enable live captions or screen context before recording to use Ask.",5000)
                return
            self.focus_mode.setChecked(False)
            if self.live_tabs.isTabVisible(2):
                self.live_tabs.setCurrentIndex(2)
            else:
                self.live_tabs.setCurrentIndex(0)
            self.question.setFocus()
            return
        review=self.pages.currentIndex()==1 and self.library_stack.currentIndex()==1
        self._explore_memory(scope="recording" if review else "all")

    def _apply_theme(self,dark):
        self.dark=bool(dark)
        self.settings["dark"]=self.dark
        if getattr(self,"_library_folder",None) and getattr(self,"reader",None):
            self.reader.rootObject().setProperty("dark",self.dark)
        self.setStyleSheet(theme(self.dark))
        self.hud.setStyleSheet(theme(self.dark))
        if self.live_trace:
            self.live_trace.rootObject().setProperty("dark",self.dark)
        if self.context_rail.widget():
            chart=self.context_rail.widget().findChild(QWidget,"activity")
            if chart:
                chart.rootObject().setProperty("dark",self.dark)
        if self.session:
            self.replace_transcript(dict(lines=self.session.live_lines,draft_from=self.session._corrected_until,
                                         uncertain=self.session._uncertain))

    def _settings_groups(self,layout,outer,scroll,save,test_all):
        cards=[layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget()]
        bar=QHBoxLayout()
        group=QComboBox()
        group.setAccessibleName("Settings section")
        group.addItems(["Privacy & appearance","Audio & screen","Captions & speakers","AI notes","Diagnostics"])
        bar.addWidget(group)
        bar.addStretch()
        usage=button("Check storage",self._check_storage)
        self.usage_button=usage
        self.bridge.usage_ready.connect(self._display_usage)
        bar.addWidget(usage)
        bar.addWidget(test_all)
        bar.addWidget(save)
        outer.addLayout(bar)
        self.settings_group=group
        def display(i):
            for j,card in enumerate(cards):
                card.setVisible(j in ((0,),(1,2,3),(4,5,6),(7,),(8,9,10))[i])
            test_all.setVisible(i==4)
            usage.setVisible(i==4)
            scroll.verticalScrollBar().setValue(0)
        group.currentIndexChanged.connect(display)
        display(0)

    def _check_storage(self):
        import threading
        from .store import capture_usage, meetings_dir
        self.usage_button.setEnabled(False)
        self.usage_button.setText("Counting…")
        def measure():
            try:
                totals=capture_usage(meetings_dir())
                text="Capture folder including Trash · %.1f MiB\n"%(sum(totals.values())/1048576)
                text+="\n".join(f"{key.title()}   {size/1048576:.1f} MiB" for key,size in totals.items())
            except OSError:
                text="Some files are unavailable. Try again after saving."
            self.bridge.usage_ready.emit(text)
        threading.Thread(target=measure,daemon=True).start()

    def _display_usage(self,text):
        from PySide6.QtWidgets import QMessageBox
        self.usage_button.setEnabled(True)
        self.usage_button.setText("Check storage")
        QMessageBox.information(self,"Recording storage",text+"\n\nBack up a recording from More. Restore its ZIP with Library → Import.")

    def _layout_live(self):
        wide=self.width()>=1060 and not self.focus_mode.isChecked() and self.live_tabs.isTabEnabled(2)
        if wide != self.assistant_docked:
            self.assistant_docked=wide
            if wide:
                if self.live_tabs.currentIndex()==2:
                    self.live_tabs.setCurrentIndex(0)
                self.live_tabs.setTabVisible(2,False)
                self.live_body.addWidget(self.assistant_scroll, 4)
                self.assistant_scroll.show()
            else:
                self.assistant_holder.layout().addWidget(self.assistant_scroll)
                self.live_tabs.setTabVisible(2,True)
                self.assistant_scroll.show()
        focus=self.focus_mode.isChecked()
        if focus:
            self.live_tabs.setCurrentIndex(0)
        self.live_tabs.tabBar().setVisible(not focus)
        self.live_status.setVisible(not focus)
        self.shortcut_hint.setVisible(not focus and self.height()>=690)
        self.record_target.setVisible(not focus and self.height()>=650)
        self.fix_voice.setVisible(not focus and bool(self.session and self.settings["speaker_labels"] and self.settings["live_captions"]))
        self.remember_voice.setVisible(not focus and bool(self.session and self.session.options.get("capture_app") and self.settings["speaker_labels"] and self.settings["live_captions"] and not self.session.options.get("single_voice")))

    def _build_rail(self,view):
        self.frame_index=-1
        self.play_trace=None
        rail=QWidget()
        layout=QVBoxLayout(rail)
        layout.setContentsMargins(20,18,8,12)
        layout.setSpacing(12)
        def heading(text):
            label=QLabel(text)
            label.setObjectName("eyebrow")
            layout.addWidget(label)
        def passage(t,text):
            label=QLabel(text)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(label)
            link=button(f"View source  ·  {int(t)//60:02}:{int(t)%60:02}",lambda:self._jump(t))
            layout.addWidget(link,alignment=Qt.AlignLeft)
        meta=view["meta"]
        duration=float(meta.get("duration_seconds") or 0)
        if duration and view["segments"]:
            trace=signal_strip(True)
            if trace:
                heading("SPEECH ACTIVITY")
                self.play_trace=trace
                trace.setObjectName("activity")
                bins=[0.]*80
                for r in view["segments"]:
                    start=float(r.get("start",0))
                    end=float(r.get("end") or start+1)
                    for i in range(max(0,int(start*80/duration)),min(80,int(end*80/duration)+1)):
                        bins[i]+=max(0,min(i+1,end*80/duration)-max(i,start*80/duration))
                trace.rootObject().setProperty("samples",bins)
                trace.rootObject().setProperty("dark",self.dark)
                trace.rootObject().setProperty("duration",duration)
                trace.rootObject().seek.connect(self._jump)
                layout.addWidget(trace)
        if not meta.get("notes_stale"):
            for h in [h for h in meta.get("highlights",[]) if h.get("kind") in ("Decision","Action","Finding")][:2]:
                heading(h["kind"].upper())
                passage(h["time"],h["text"][:230])
        for item in [m for m in view.get("moments",[]) if m.get("kind") in ("note","personal")][:2]:
            heading("MY NOTE")
            passage(item.get("time",0),item.get("text","")[:260])
        if view["shots"]:
            heading("ON SCREEN")
            self.rail_image=QLabel()
            self.rail_image.setFixedSize(230,130)
            self.rail_image.setAlignment(Qt.AlignCenter)
            self.rail_image.setObjectName("preview")
            layout.addWidget(self.rail_image)
            self.frame_link=button("Open frame",lambda:self._open_library_shot(self.frame_index))
            layout.addWidget(self.frame_link,alignment=Qt.AlignLeft)
            self.frame_text=QLabel()
            self.frame_text.setTextFormat(Qt.PlainText)
            self.frame_text.setWordWrap(True)
            layout.addWidget(self.frame_text)
            layout.addWidget(button("View source",lambda:self._jump(self._library_shots[self.frame_index]["time"])),
                             alignment=Qt.AlignLeft)
            self._sync_review(0)
        self.has_rail=bool(layout.count())
        layout.addStretch()
        self.context_rail.setWidget(rail)

    def _rail_visibility(self):
        if hasattr(self,"context_rail") and self._library_folder and hasattr(self,"review_mode"):
            visible=self.width()>=1030 and self.has_rail and self.review_mode.currentIndex()==0
            self.context_rail.setVisible(visible)
            for frame in getattr(self,"inline_frames",[]):
                frame.setVisible(not visible)

def signal_strip(review=False):
    """Qt Quick is optional. The accessible meters and time buttons work without it."""
    try:
        from PySide6.QtQuickWidgets import QQuickWidget
        chart=QQuickWidget()
        chart.setResizeMode(QQuickWidget.SizeRootObjectToView)
        chart.setClearColor(QColor(Qt.transparent))
        chart.setSource(QUrl.fromLocalFile(str(Path(__file__).with_name("SignalStrip.qml"))))
        if chart.rootObject() is None:
            chart.deleteLater()
            return None
        chart.rootObject().setProperty("review",review)
        chart.setFixedHeight(34 if review else 26)
        chart.setMinimumWidth(210 if review else 95)
        chart.setAccessibleName("Jump by speech activity" if review else "Recent audio levels")
        chart.setToolTip("Speech activity · click to jump" if review else "Input level over the last six seconds")
        return chart
    except (ImportError,RuntimeError):
        return None


from PySide6.QtCore import QObject, Slot


class VisibleEntries(QObject):
    def __init__(self,parent,chapters,numbers):
        super().__init__(parent)
        self.chapters=chapters
        self.numbers=numbers
        self.keys=[]

    @Slot(int,result="QVariantList")
    def entry(self,index):
        if not 0<=index<len(self.keys):
            return []
        chapter=self.chapters[self.keys[index]]
        result=[]
        for row in chapter.get("speech",[]):
            speaker=row.get("speaker") or "Voice"
            if row.get("review_voice"):
                speaker+=" · check voice"
            if result and speaker==result[-1]["speaker"]:
                result[-1]["body"]+=" "+row.get("text","")
            else:
                result.append(dict(speaker=speaker,body=row.get("text",""),seconds=row.get("start",chapter["start"]),image=-1))
        for shot in chapter.get("shots",[]):
            result.append(dict(speaker="Screen",body=shot.get("description") or (shot.get("ocr") or "")[:160],
                               seconds=shot["time"],image=self.numbers[shot["file"]]-1))
        for item in result:
            seconds=int(item["seconds"])
            item["stamp"]=f"{seconds//60:02}:{seconds%60:02}"
            item["dot"]=["#159975","#ab72de","#4286cf","#db8653","#c55077"][sum(map(ord,item["speaker"]))%5]
        return sorted(result,key=lambda r:r["seconds"])


def continuous_reader(owner,chapters):
    try:
        from PySide6.QtQuickWidgets import QQuickWidget
        surface=QQuickWidget()
        surface.rows=VisibleEntries(surface,chapters,owner._shot_number)
        surface.rootContext().setContextProperty("sourceRows",surface.rows)
        surface.setResizeMode(QQuickWidget.SizeRootObjectToView)
        surface.setSource(QUrl.fromLocalFile(str(Path(__file__).with_name("Reader.qml"))))
        root=surface.rootObject()
        if root is None:
            surface.deleteLater()
            return None
        root.setProperty("dark",owner.dark)
        root.seek.connect(owner._jump)
        root.correct.connect(owner._edit_library_transcript)
        root.frame.connect(owner._open_library_shot)
        root.manualScroll.connect(lambda:owner.follow_playback.setChecked(False))
        surface.setAccessibleName("Continuous transcript")
        surface.setMinimumHeight(190)
        return surface
    except (ImportError,RuntimeError):
        return None
