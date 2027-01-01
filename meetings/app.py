from __future__ import annotations

import sys
import os
import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QTextEdit,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
    QMenu, QTabWidget, QFileDialog, QSlider,
    QLayout,
)
from pynput import keyboard

from meetings.design import Shell, RecordingRows, button as control, theme, signal_strip
from meetings.workspace import Workspace
from meetings.review import Review
from meetings.insights import STYLES
from meetings.brand import APP_ID, APP_LINE, APP_NAME, BRAND_DIR, app_icon
from meetings.audio import kept_audio_path
from meetings.edits import load_capture_segments, merge_speakers, rename_speaker, save_capture_segments, speaker_names
from meetings.export import export_capture
from meetings.session import MeetingSession, retranscribe_capture
from meetings.settings import DEVICE_LABELS, device_label, load_settings, save_settings
from meetings.notes import render_notes_html
from meetings.store import delete_meeting, open_folder, rename_meeting, search_meetings
from meetings.thumbs import ensure_thumb
from meetings.timeline import build_timeline, shot_reason
from meetings.screen import preview_window
from meetings.windows import WindowInfo, list_windows, restore_window

MODES = [
    ("Meeting", "Team calls • Use Microphone and App audio to hear both sides."),
    ("Interview", "Questions and answers • Use for interviews and guest conversations."),
    ("Lecture", "Videos and classes • Enable Window and Auto screenshots to keep slides."),
    ("Voice note", "For spoken ideas • Only Microphone is needed."),
    ("Screen review", "Demos and walkthroughs • Check the window more often for visual changes."),
]


def _clock_label(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def pixmap_from_image(image) -> QPixmap:
    rgb = image.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimage = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimage.copy())


def pixmap_from_path(path) -> QPixmap:
    try:
        from meetings.vault import open_image

        return pixmap_from_image(open_image(Path(path)))
    except Exception:
        return QPixmap()


class FlowLayout(QLayout):
    def __init__(self, parent=None, spacing: int = 8) -> None:
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations()

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect, test_only: bool) -> int:
        x = rect.x()
        y = rect.y()
        line_height = 0
        space = self.spacing()
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + space
            if next_x - space > rect.right() and line_height > 0:
                x = rect.x()
                y = y + line_height + space
                next_x = x + hint.width() + space
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y()


class Bridge(QObject):
    reader_ready = Signal(int,object,object,str)
    export_done = Signal(str,str)
    usage_ready = Signal(str)
    windows_ready = Signal(object,str)
    capture_started = Signal(object,str)
    release_checked = Signal(str,bool)
    status = Signal(str)
    transcript = Signal(str)
    captions = Signal(object)
    caption = Signal(str)
    shot = Signal(object)
    results = Signal(int, object)
    candidate = Signal(str, object)
    error = Signal(str)
    live_answer = Signal(object, object, str)
    related = Signal(int, object)
    hotkey_shot = Signal()
    hotkey_pause = Signal()
    hotkey_stop = Signal()
    finished = Signal(str)
    preview = Signal(int, object, str)
    check = Signal(str, str)
    check_done = Signal()
    thumb = Signal(int, str, object)
    live_result = Signal(str, str)
    live_mind = Signal(object)
    hotkey_remember = Signal()


class RecordHud(QWidget):
    def __init__(self, owner: "MainWindow") -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.owner = owner
        self.setAttribute(Qt.WA_TranslucentBackground)
        wrap = QHBoxLayout(self)
        wrap.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("hud")
        row = QHBoxLayout(card)
        self.dot = QLabel("⠿  ●")
        self.dot.setToolTip("Drag to move")
        self.dot.setCursor(Qt.SizeAllCursor)
        self.dot.mousePressEvent=lambda e:self.windowHandle().startSystemMove() if e.button()==Qt.LeftButton else None
        self.dot.setObjectName("recDot")
        self.clock = QLabel("00:00")
        self.clock.setObjectName("hudClock")
        pause = QPushButton("Pause")
        shot = QPushButton("Screenshot")
        self.shot = shot
        keep = QPushButton("Save recap")
        stop = QPushButton("Stop")
        pause.clicked.connect(owner.toggle_pause)
        shot.clicked.connect(owner.bookmark)
        keep.clicked.connect(lambda: owner.run_live_action("remember"))
        stop.clicked.connect(owner.stop_recording)
        for widget in (self.dot, self.clock, pause, shot, keep, stop):
            row.addWidget(widget)
        wrap.addWidget(card)
        self.pause_btn = pause
        self.resize(400, 64)

    def place(self) -> None:
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.right() - self.width() - 24, screen.bottom() - self.height() - 24)

    def set_paused(self, paused: bool) -> None:
        self.pause_btn.setText("Resume" if paused else "Pause")
        self.dot.setText("⠿  ❚❚" if paused else "⠿  ●")


class MainWindow(Shell, Review, Workspace, QMainWindow):
    def __init__(self, expiry=None) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {APP_LINE}")
        self.setWindowIcon(app_icon())
        self.resize(1180, 780)
        self.setMinimumSize(780, 560)
        self.bridge = Bridge()
        self.session: MeetingSession | None = None
        self.windows: list[WindowInfo] = []
        self._window_signature: tuple | None = None
        self._window_query = ""
        self.settings = load_settings()
        self._env_offline = os.environ.get("HF_HUB_OFFLINE", "0")
        self._set_offline()
        self._busy = False
        self._search_id = 0
        self._pending_selection = None
        self._listener = None
        self.mode = "Auto"
        self.dark = self.settings.get("dark",False)
        self.speech_device = "standby"
        self._library_shots = []
        self._check_busy = False
        self.check_results: dict[str, QLabel] = {}
        self.check_buttons: list[QPushButton] = []
        self._reader_ticket=0
        self._opening=None
        self._exporting=None
        self._windows_pending=False
        self._starting=False
        self._thumb_token = 0
        self._thumb_labels: dict[str, list[QLabel]] = {}
        self._library_folder: Path | None = None
        self.library_search_timer = QTimer(self)
        self.library_search_timer.setSingleShot(True)
        self.library_search_timer.timeout.connect(lambda: self.refresh_library(force=False))
        self.hud = RecordHud(self)
        self.hud.setStyleSheet(theme(self.dark))

        shell = QWidget()
        shell.setObjectName("shell")
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        shell_layout.addWidget(self._top())
        self.pages = QStackedWidget()
        self.pages.addWidget(self._capture_page())
        self.pages.addWidget(self._library_page())
        self.pages.addWidget(self._settings_page())
        self.pages.addWidget(QWidget())  # Reserved page index for legacy links.
        self.pages.addWidget(self._tasks_page())
        from .guidance import Guide
        self.guide=Guide(self)
        self.pages.addWidget(self.guide)
        self._return_to_guide=False
        self.bridge.reader_ready.connect(self._reader_ready)
        self.bridge.export_done.connect(self._export_done)
        self.bridge.windows_ready.connect(self._windows_ready)
        self.bridge.capture_started.connect(self._capture_started)
        self.bridge.release_checked.connect(self._release_checked)
        self.bridge.results.connect(self._display_results)
        self.bridge.candidate.connect(self._review_revision)
        self.bridge.error.connect(self._failed_job)
        self.bridge.live_answer.connect(self._show_reply)
        self.bridge.related.connect(self._related_ready)
        shell_layout.addWidget(self.pages, 1)
        self.setCentralWidget(shell)
        self.setStyleSheet(theme(self.dark))

        self.bridge.status.connect(self.set_status)
        self.bridge.transcript.connect(self.add_transcript)
        self.bridge.captions.connect(self.replace_transcript)
        self.bridge.caption.connect(self.set_caption_status)
        self.bridge.shot.connect(self.add_shot)
        self.bridge.hotkey_shot.connect(self.bookmark)
        self.bridge.hotkey_pause.connect(self.toggle_pause)
        self.bridge.hotkey_stop.connect(self.stop_recording)
        self.bridge.finished.connect(self._on_finished)
        self.bridge.preview.connect(self._apply_setup_preview)
        self.bridge.check.connect(self._apply_check_result)
        self.bridge.check_done.connect(self._check_finished)
        self.bridge.thumb.connect(self._apply_thumb)
        self.bridge.live_result.connect(self._apply_live_result)
        self.bridge.live_mind.connect(self._apply_live_mind)
        self.bridge.hotkey_remember.connect(lambda: self.run_live_action("remember"))
        self.live_scope = "topic"
        self.live_depth = "brief"
        self.live_topic_index = None
        self.live_thought_index = None
        self._preview_busy = False
        self._preview_wanted = 0
        self._setup_preview_pix = QPixmap()
        self._live_preview_pix = QPixmap()

        self.tray = QSystemTrayIcon(app_icon(False), self)
        menu = QMenu()
        show_action = QAction(f"Open {APP_NAME}", self)
        show_action.triggered.connect(self.show_normal)
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self._quit_when_idle)
        menu.addAction(show_action)
        menu.addAction(quit_action)
        self._tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.setToolTip(f"{APP_NAME} {APP_LINE}")
        self.tray.activated.connect(lambda _: self.show_normal())
        self.tray.show()

        self.clock = QTimer(self)
        self.clock.timeout.connect(self._tick)
        self.window_clock = QTimer(self)
        self.window_clock.timeout.connect(self.refresh_windows)
        self.window_clock.start(1500)
        self.preview_clock = QTimer(self)
        self.preview_clock.timeout.connect(self._refresh_setup_preview)
        self.live_preview_clock = QTimer(self)
        self.live_preview_clock.timeout.connect(self._refresh_live_preview)
        self._live_preview_generation = -1
        self._set_recording_ui(False)
        self._adapt_layout()
        self.set_status("Ready")
        self._show_page(1)
        if not self.settings["guide_seen"]:
            self._show_page(5)
        self._expiry=expiry if expiry is not None else {}
        self._schedule_expiry(trash_only=expiry is not None)
        QTimer.singleShot(800, self._warmup_speech)
        if self.settings["check_updates"] and not self.settings["offline"]:
            QTimer.singleShot(2500,lambda:self._check_release(False))

    def _check_release(self,manual):
        from . import updates, __version__
        if self.offline.isChecked():
            if manual:
                self.statusBar().showMessage("Offline mode is enabled.",4000)
            return
        if not self.update_button.isEnabled() or (not manual and not self.auto_updates.isChecked()):
            return
        self.update_button.setEnabled(False)
        def work():
            try:
                tag=updates.check(__version__)
            except Exception:
                tag="error"
            try:
                self.bridge.release_checked.emit(tag,manual)
            except RuntimeError:
                pass
        threading.Thread(target=work,daemon=True).start()

    def _release_checked(self,tag,manual):
        from .updates import RELEASES
        from PySide6.QtGui import QDesktopServices
        self.update_button.setEnabled(True)
        if tag in ("","error"):
            if manual:
                self.statusBar().showMessage("Unable to reach GitHub." if tag else "No newer stable release.",5000)
            return
        if manual:
            if QMessageBox.question(self,"Momento",f"Open the release page for {tag}?")==QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl(RELEASES+"/tag/"+tag))
        else:
            self.statusBar().showMessage(f"Momento {tag} available. Check for updates in Settings.",15000)

    def _capture_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        self.capture_stack = QStackedWidget()
        self.capture_stack.addWidget(self._setup_panel())
        self.capture_stack.addWidget(self._recording_panel())
        self.capture_stack.addWidget(self._processing_panel())
        layout.addWidget(self.capture_stack)
        return page

    def _setup_panel(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        header = QHBoxLayout()
        page_title = QLabel("New recording")
        page_title.setObjectName("pageTitle")
        self.banner = QLabel("Choose a window. During the call you can keep the important parts.")
        self.banner.setObjectName("statusPill")
        self.banner.setWordWrap(True)
        header.addWidget(page_title)
        header.addWidget(control("Voice note",self._voice_note))
        header.addStretch(1)
        header.addWidget(self.banner, 2)
        layout.addLayout(header)

        self.mode_select = QComboBox()
        self.mode_select.setAccessibleName("Recording format")
        self.mode_select.addItems(["Auto"]+[name for name,_ in MODES])
        self.mode_select.activated.connect(lambda i:self._set_mode(self.mode_select.itemText(i)))
        self.mode_hint=QLabel()
        self.mode_hint.setObjectName("muted")
        self.mode_hint.setWordWrap(True)
        source_card = QFrame()
        source_card.setObjectName("card")
        source_layout = QVBoxLayout(source_card)
        source_layout.setContentsMargins(14, 12, 14, 12)
        source_title = QLabel("What to record")
        source_title.setObjectName("cardTitle")
        source_help = QLabel()
        source_help.setObjectName("muted")
        source_help.setWordWrap(True)
        source_row = FlowLayout(spacing=8)
        self.source_mic = QPushButton("Microphone")
        self.source_app = QPushButton("App audio")
        self.source_screen = QPushButton("Window")
        self.source_shots = QPushButton("Auto screenshots")
        for button, key in (
            (self.source_mic, "capture_mic"),
            (self.source_app, "capture_app"),
            (self.source_screen, "capture_screen"),
            (self.source_shots, "auto_screenshots"),
        ):
            button.setObjectName("source")
            button.setCheckable(True)
            button.setChecked(bool(self.settings.get(key, True)))
            button.toggled.connect(self._save_capture_options)
            source_row.addWidget(button)

        test_inputs = QPushButton("Test levels")
        test_inputs.clicked.connect(self._preflight)
        source_row.addWidget(test_inputs)
        self.preflight_display = QLabel("")
        self.preflight_display.setWordWrap(True)
        self.preflight_display.hide()
        source_layout.addWidget(source_title)
        source_layout.addLayout(source_row)
        source_help.setText("App audio can include other tabs. Window enables preview and manual shots. Enable Auto screenshots to save scene changes.")
        source_layout.addWidget(source_help)
        self.screen_context = QCheckBox("Let local AI read this window for live answers · this recording only")
        source_layout.addWidget(self.screen_context)
        source_layout.addWidget(self.preflight_display)
        self.source_card=source_card

        self.plan_card = QFrame()
        self.plan_card.setObjectName("card")
        plan = QVBoxLayout(self.plan_card)
        plan.setContentsMargins(14, 10, 14, 10)
        plan.setSpacing(4)
        self.capture_summary = QLabel("")
        self.capture_summary.setObjectName("summary")
        self.capture_summary.setWordWrap(True)
        self.plan_detail = QLabel("")
        self.plan_detail.setObjectName("muted")
        self.plan_detail.setWordWrap(True)
        plan.addWidget(self.capture_summary)
        plan.addWidget(self.plan_detail)
        self.capture_summary.setTextFormat(Qt.PlainText)

        form = QHBoxLayout()
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Leave blank for an AI title" if self.settings["write_notes"] else "Title (optional)")
        self.window_filter = QLineEdit()
        self.window_filter.setPlaceholderText("Which window do you want to record?")
        self.window_filter.textChanged.connect(lambda: self._populate_windows(self.windows))
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh_windows)

        form.addWidget(self.window_filter, 2)
        form.addWidget(self.refresh_btn)
        layout.addLayout(form)

        self.setup_splitter = QSplitter(Qt.Horizontal)
        list_card = QFrame()
        list_card.setObjectName("card")
        list_layout = QVBoxLayout(list_card)
        list_title = QLabel("Windows")
        list_title.setObjectName("cardTitle")
        self.window_list = QListWidget()
        self.window_list.setMinimumWidth(200)
        self.window_list.setAccessibleName("Windows available to record")
        self.window_list.setMinimumHeight(94)
        self.window_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.window_list.setTextElideMode(Qt.ElideRight)
        self.window_list.currentItemChanged.connect(lambda *_: self._refresh_setup_preview())
        self.window_list.itemSelectionChanged.connect(self._refresh_setup_preview)
        self.window_list.currentItemChanged.connect(lambda *_: self._refresh_capture_summary())
        self.window_list.itemClicked.connect(lambda *_: self._refresh_setup_preview())
        self.window_list.currentItemChanged.connect(lambda *_: self._suggest_window_mode())
        list_layout.addWidget(list_title)
        self.call_hint = QLabel("")
        self.call_hint.setObjectName("muted")
        self.call_hint.setWordWrap(True)
        self.call_hint.hide()
        list_layout.addWidget(self.call_hint)
        self.chrome_hint = QLabel("")
        self.chrome_hint.setObjectName("muted")
        self.chrome_hint.setWordWrap(True)
        self.chrome_hint.hide()
        list_layout.addWidget(self.chrome_hint)
        list_layout.addWidget(self.window_list, 1)
        self.setup_splitter.addWidget(list_card)

        preview_card = QFrame()
        preview_card.setObjectName("card")
        preview_layout = QVBoxLayout(preview_card)
        preview_title = QLabel("Window preview")
        preview_title.setObjectName("cardTitle")
        self.preview_target = QLabel("Select a window to see it here.")
        self.preview_target.setObjectName("muted")
        self.preview_target.setWordWrap(True)
        self.preview_image = QLabel("No window selected")
        self.preview_image.setObjectName("preview")
        self.preview_image.setAlignment(Qt.AlignCenter)
        self.preview_image.setMinimumHeight(80)
        self.preview_image.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.preview_note = QLabel("")
        self.preview_note.setObjectName("muted")
        self.preview_note.setWordWrap(True)
        preview_layout.addWidget(preview_title)
        preview_layout.addWidget(self.preview_target)
        preview_layout.addWidget(self.preview_image, 1)
        preview_layout.addWidget(self.preview_note)
        self.setup_preview_card=preview_card
        self.setup_splitter.addWidget(preview_card)
        self.setup_splitter.setStretchFactor(0, 2)
        self.setup_splitter.setStretchFactor(1, 3)
        self.setup_splitter.setSizes([300, 540])
        self.setup_splitter.setMinimumHeight(172)
        self.setup_splitter.setMaximumHeight(310)
        layout.addWidget(self.setup_splitter, 1)
        layout.addWidget(source_card)
        fmt=QHBoxLayout()
        fmt.addWidget(QLabel("Format"))
        fmt.addWidget(self.mode_select)
        fmt.addWidget(self.mode_hint,1)
        layout.addLayout(fmt)

        self.more_btn = QToolButton()
        self.more_btn.setText("Capture options")
        self.more_btn.setCheckable(True)
        self.more_btn.setArrowType(Qt.RightArrow)
        self.more_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.more_btn.toggled.connect(self._toggle_more_options)
        layout.addWidget(self.more_btn, alignment=Qt.AlignLeft)

        self.more_panel = QFrame()
        self.more_panel.setObjectName("card")
        more = QVBoxLayout(self.more_panel)
        more.setContentsMargins(14, 12, 14, 12)
        self.capture_keep_audio = QCheckBox("Keep a compressed audio copy after notes")
        self.capture_hud = QCheckBox("Show the floating recording bar")
        self.capture_ai = QCheckBox("Summarize live captions with local AI")
        self.capture_ai.setChecked(self.settings.get("live_ai", True))
        self.capture_keep_audio.setChecked(self.settings["keep_audio"])
        self.capture_hud.setChecked(self.settings["show_hud"])
        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel("Language"))
        self.capture_language = QComboBox()
        self.capture_language.addItem("Automatic", "auto")
        self.capture_language.addItem("English", "en")
        self.capture_language.addItem("Portuguese", "pt")
        self.capture_language.addItem("Spanish", "es")
        self.capture_language.setCurrentIndex(max(0, self.capture_language.findData(self.settings["language"])))
        lang_row.addWidget(self.capture_language)
        lang_row.addStretch(1)
        more.addWidget(self.title_edit)
        more.addWidget(self.capture_keep_audio)
        more.addWidget(self.capture_hud)
        more.addWidget(self.capture_ai)
        self.speaker_limit = QComboBox()
        self.speaker_limit.addItem("App speakers · detect automatically", 0)
        for count in range(1,9):
            self.speaker_limit.addItem("One narrator" if count==1 else f"Up to {count} app speakers", count)
        self.speaker_limit.setToolTip("Speaker limit for app audio. Your microphone is separate.")
        more.addWidget(self.speaker_limit)
        self.rewind = QComboBox()
        self.rewind.addItem("Time machine · off", 0)
        for seconds in (30,60,120):
            self.rewind.addItem(f"Time machine · save last {seconds}s of audio",seconds)
        self.rewind.setToolTip("During recording only. Export recent audio as a separate unprotected WAV file.")
        more.addWidget(self.rewind)
        self.capture_project = QLineEdit()
        self.capture_project.setMaxLength(48)
        self.capture_project.setPlaceholderText("Project tag (optional) · group recordings in Memory")
        more.addWidget(self.capture_project)
        self.match_voices = QCheckBox("Match saved voices for this recording (with permission)")
        self.speaker_limit.currentIndexChanged.connect(lambda i:self.match_voices.setEnabled(i!=1))
        more.addWidget(self.match_voices)
        self.capture_style = QComboBox()
        self.capture_style.addItems(list(STYLES))
        self.capture_style.setCurrentText(self.settings["summary_style"])
        more.addWidget(QLabel("AI notes for this recording"))
        more.addWidget(self.capture_style)
        more.addLayout(lang_row)
        self.more_help = QLabel("These options apply to the next capture.")
        self.more_help.setObjectName("muted")
        self.more_help.setWordWrap(True)
        more.addWidget(self.more_help)
        self.more_panel.hide()
        layout.addWidget(self.more_panel)
        layout.addStretch(1)
        for widget in (self.capture_keep_audio, self.capture_hud, self.capture_ai):
            widget.toggled.connect(self._save_capture_options)
        self.capture_language.currentIndexChanged.connect(self._save_capture_options)

        self.setup_scroll=scroll
        self.screen_context.toggled.connect(self._refresh_capture_summary)
        self.source_screen.toggled.connect(lambda _: self._refresh_setup_preview())
        self.plan_button=control("What will be used?",self._usage_details)
        header.addWidget(self.plan_button)
        scroll.setWidget(body)
        outer.addWidget(scroll,1)
        outer.addWidget(self.plan_card)
        self.start_btn = QPushButton("Start capture")
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(self.start_recording)
        outer.addWidget(self.start_btn)
        self._sync_source_ui()
        self._refresh_capture_summary()
        return page

    def _recording_panel(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        header = QHBoxLayout()
        title_col = QVBoxLayout()
        pill_row = QHBoxLayout()
        self.record_banner = QLabel("Recording")
        self.record_banner.setObjectName("recordPill")
        pill_row.addWidget(self.record_banner)
        pill_row.addWidget(control("What’s in use?",self._usage_details))
        self.health_label = QLabel()
        self.health_label.setWordWrap(True)
        pill_row.addWidget(self.health_label,1)
        self.rewind_btn = QPushButton()
        self.rewind_btn.hide()
        self.rewind_btn.clicked.connect(self._save_rewind)
        pill_row.addWidget(self.rewind_btn)
        self.record_target = QLabel("")
        self.record_target.setObjectName("muted")
        self.record_target.setWordWrap(True)
        title_col.addLayout(pill_row)
        title_col.addWidget(self.record_target)
        header.addLayout(title_col, 1)
        self.level_history=[]
        self.live_trace=signal_strip()
        if self.live_trace:
            self.live_trace.setFixedWidth(118)
            self.live_trace.rootObject().setProperty("dark",self.dark)
            header.addWidget(self.live_trace)
        self.timer_label = QLabel("00:00")
        self.timer_label.setObjectName("timer")
        header.addWidget(self.timer_label)
        layout.addLayout(header)

        controls = QHBoxLayout()
        self.mic_meter = QProgressBar()
        self.app_meter = QProgressBar()
        self.mic_meter.setFormat("Microphone")
        self.app_meter.setFormat("App audio")
        self.mic_meter.setRange(0, 100)
        self.app_meter.setRange(0, 100)
        self.pause_btn = QPushButton("Pause")
        self.shot_btn = QPushButton("Screenshot")
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("danger")
        self.pause_btn.clicked.connect(self.toggle_pause)
        self.shot_btn.clicked.connect(self.bookmark)
        self.stop_btn.clicked.connect(self.stop_recording)
        controls.addWidget(self.mic_meter, 1)
        controls.addWidget(self.app_meter, 1)
        self.focus_mode=QPushButton("Focus")
        self.focus_mode.setCheckable(True)
        self.focus_mode.setObjectName("chip")
        self.focus_mode.setToolTip("Show only live captions and recording controls")
        self.focus_mode.toggled.connect(self._layout_live)
        controls.addWidget(self.focus_mode)
        controls.addWidget(self.pause_btn)
        self.mark_btn = control("Mark", lambda: self._mark_now(), "secondary")
        self.mark_btn.setToolTip("Save the current time without capturing a screenshot")
        controls.addWidget(self.mark_btn)
        controls.addWidget(self.shot_btn)
        controls.addWidget(self.stop_btn)
        layout.addLayout(controls)

        action_card = QFrame()
        action_card.setObjectName("card")
        action_layout = QVBoxLayout(action_card)
        action_layout.setContentsMargins(14, 12, 14, 12)
        action_title = QLabel("Assistant")
        action_layout.addWidget(action_title)
        action_layout.addWidget(self._ask_tab())
        toggle = QPushButton("Live recap and reminders")
        toggle.setCheckable(True)
        toggle.setObjectName("chip")
        action_layout.addWidget(toggle)
        recap = QWidget()
        recap.hide()
        toggle.toggled.connect(recap.setVisible)
        action_layout.addWidget(recap)
        action_layout.addStretch()
        action_layout = QVBoxLayout(recap)
        action_layout.setContentsMargins(0,0,0,0)
        action_title.setObjectName("cardTitle")
        self.mind_status = QLabel("Waiting for speech. A short recap will appear here.")
        self.mind_status.setObjectName("muted")
        self.mind_status.setWordWrap(True)
        self.topic_list = QComboBox()
        self.topic_list.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.topic_list.setPlaceholderText("Current chapter  ·  live")
        self.topic_list.activated.connect(self._select_live_outline)
        self.live_result = QTextEdit()
        self.live_result.setReadOnly(True)
        self.live_result.setPlaceholderText("Your recap updates as people speak.")
        self.live_result.setMinimumHeight(98)
        self.live_result.setMaximumHeight(380)
        self.live_result.setSizeAdjustPolicy(QScrollArea.AdjustIgnored)
        actions = FlowLayout(spacing=8)
        self.live_action_buttons = []
        for kind, label in (("remember", "Save recap"), ("copy", "Copy recap"), ("remind", "Create reminder")):
            button = QPushButton(label)
            button.clicked.connect(lambda _=False, k=kind: self.run_live_action(k))
            actions.addWidget(button)
            self.live_action_buttons.append(button)
        more_actions = QPushButton("More")
        menu = QMenu(more_actions)
        menu.addAction("Copy all captions", lambda: self.run_live_action("captions"))
        menu.addAction("Copy recap as a prompt", lambda: self.run_live_action("prompt"))
        more_actions.setMenu(menu)
        actions.addWidget(more_actions)
        self.include_shot = QCheckBox("Attach a screenshot when saving a recap or reminder")
        action_layout.addWidget(self.mind_status)
        action_layout.addWidget(self.topic_list)
        self.live_depth_box = QComboBox()
        self.live_depth_box.addItem("Brief recap", "brief")
        self.live_depth_box.addItem("Organized recap", "organized")
        self.live_depth_box.currentIndexChanged.connect(self._set_live_depth)
        action_layout.addWidget(self.live_depth_box)
        action_layout.addLayout(actions)
        action_layout.addWidget(self.live_result, 1)
        action_layout.addWidget(self.include_shot)
        self.live_tabs = QTabWidget()

        self.record_splitter = QSplitter(Qt.Horizontal)
        preview_card = QFrame()
        preview_card.setObjectName("card")
        preview_layout = QVBoxLayout(preview_card)
        live_title = QLabel("Live window")
        live_title.setObjectName("cardTitle")
        self.live_preview = QLabel("Waiting for the first frame.")
        self.live_preview.setObjectName("preview")
        self.live_preview.setAlignment(Qt.AlignCenter)
        self.live_preview.setMinimumHeight(120)
        self.live_preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        preview_layout.addWidget(live_title)
        preview_layout.addWidget(self.live_preview, 1)
        preview_layout.addWidget(self._context_panel())
        self.record_splitter.addWidget(preview_card)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        caption_title = QLabel("Live captions")
        caption_title.setObjectName("cardTitle")
        self.live_status = QLabel("Waiting for speech. Fast captions appear first, then a 6-second pass corrects them.")
        self.live_status.setObjectName("muted")
        self.live_status.setWordWrap(True)
        self.transcript = QTextEdit()
        self.transcript.setObjectName("captions")
        self.transcript.setReadOnly(True)
        self.transcript.setContextMenuPolicy(Qt.CustomContextMenu)
        self.transcript.customContextMenuRequested.connect(self._caption_menu)
        self.transcript.setPlaceholderText("Captions will appear here.")
        voice_row = QHBoxLayout()
        voice_row.addWidget(caption_title)
        voice_row.addStretch()
        self.remember_voice = QPushButton("Remember voice…")
        self.remember_voice.clicked.connect(self._remember_voice)
        self.fix_voice = QPushButton("Correct speaker")
        self.fix_voice.clicked.connect(self._correct_speaker)
        voice_row.addWidget(self.fix_voice)
        voice_row.addWidget(self.remember_voice)
        side_layout.addLayout(voice_row)
        side_layout.addWidget(self.live_status)
        side_layout.addWidget(self.transcript, 2)
        shots_title = QLabel("Saved screenshots")
        shots_title.setObjectName("cardTitle")
        self.shots_help = QLabel("Select Screenshot to save the current frame.")
        self.shots_help.setObjectName("muted")
        self.shots_help.setWordWrap(True)
        self.shots = QListWidget()
        self.shots.setObjectName("shots")
        self.shots.setViewMode(QListWidget.IconMode)
        self.shots.setIconSize(QPixmap(180, 102).size())
        self.shots.setResizeMode(QListWidget.Adjust)
        self.shots.setMovement(QListWidget.Static)
        self.shots.setSpacing(8)
        self.shots.itemClicked.connect(self._open_shot)
        gallery = QWidget()
        gallery_layout = QVBoxLayout(gallery)
        gallery_layout.addWidget(shots_title)
        gallery_layout.addWidget(self.shots_help)
        gallery_layout.addWidget(self.shots, 1)
        self.record_splitter.addWidget(gallery)
        self.record_splitter.setSizes([480, 340])
        actions_scroll = QScrollArea()
        actions_scroll.setWidgetResizable(True)
        actions_scroll.setWidget(action_card)
        self.live_tabs.addTab(side, "Transcript")
        self.live_tabs.addTab(self.record_splitter, "Screen")
        self.assistant_scroll=actions_scroll
        self.assistant_holder=QWidget()
        holder=QVBoxLayout(self.assistant_holder)
        holder.setContentsMargins(0,0,0,0)
        holder.addWidget(actions_scroll)
        self.live_tabs.addTab(self.assistant_holder, "Assistant")
        manual = QWidget()
        manual_layout = QVBoxLayout(manual)
        self.manual_note = QTextEdit()
        self.manual_note.setPlaceholderText("Your own notes. Save each thought at the current recording time.")
        manual_layout.addWidget(self.manual_note)
        save_note = QPushButton("Save moment")
        save_note.clicked.connect(self._save_moment)
        manual_layout.addWidget(save_note)
        self.live_tabs.addTab(manual, "My notes")

        self.live_tabs.tabBar().setUsesScrollButtons(True)
        self.assistant_docked=False
        self.live_body=QHBoxLayout()
        self.live_body.addWidget(self.live_tabs,6)
        layout.addLayout(self.live_body,1)

        hint = self.shortcut_hint = QLabel("")
        hint.setObjectName("muted")
        self._wrap_label(hint)
        layout.addWidget(hint)
        return page

    def _processing_panel(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        title = QLabel("Saving capture")
        title.setObjectName("pageTitle")
        self.process_banner = QLabel("The call is stopped. You can open Library while Momento finishes the transcript and notes.")
        self.process_banner.setObjectName("muted")
        self.process_banner.setWordWrap(True)
        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        self.process_elapsed=QLabel("Elapsed 00:00")
        self.process_elapsed.setObjectName("muted")
        self.save_timer=QTimer(self)
        self.save_timer.setInterval(1000)
        self.save_timer.timeout.connect(self._saving_time)
        self.process_steps = QLabel("Stopping audio and screenshots…")
        self.process_steps.setWordWrap(True)
        self.process_bar = QProgressBar()
        self.process_bar.setRange(0, 0)
        card_layout.addWidget(self.process_steps)
        card_layout.addWidget(self.process_elapsed)
        card_layout.addWidget(self.process_bar)
        open_library = QPushButton("Open Library")
        open_library.clicked.connect(lambda: self._show_page(1))
        layout.addWidget(title)
        layout.addWidget(self.process_banner)
        layout.addWidget(card)
        layout.addWidget(open_library, alignment=Qt.AlignLeft)
        layout.addStretch(1)
        return page

    def _library_page(self) -> QWidget:
        self.library_stack = QStackedWidget()
        page = QWidget()
        self.reader_page = QWidget()
        self.library_stack.addWidget(page)
        self.library_stack.addWidget(self.reader_page)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(38,22,38,22)
        layout.setSpacing(14)
        header = QHBoxLayout()
        title = QLabel("Library")
        title.setObjectName("pageTitle")
        self.library_count = QLabel("")
        self.library_count.setObjectName("muted")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.library_count)
        from meetings.store import DATA_ROOT, meetings_dir

        self.library_path = QLabel(str(meetings_dir()))
        self.library_path.setObjectName("muted")
        self.library_path.setWordWrap(True)
        self.library_path.setToolTip(str(DATA_ROOT))
        header.addWidget(control("Today’s digest",lambda:self._explore_memory(daily=True)))
        header.addWidget(control("Import", self._import,"secondary"))
        header.addWidget(control("Trash",self._trash))
        layout.addLayout(header)
        self.library_path.hide()
        title.setToolTip(self.library_path.text())
        search_row = QHBoxLayout()
        self.library_search = QLineEdit()
        self.library_search.setPlaceholderText("Search tags, transcripts and screen text")
        self.library_search.textChanged.connect(self._cancel_reader)
        self.library_search.textChanged.connect(lambda _: self.library_search_timer.start(180))
        self.library_mode = QComboBox()
        self.library_mode.addItem("All", "")
        self.library_mode.addItem("Import", "Import")
        for name, _hint in MODES:
            self.library_mode.addItem(name, name)
        self.library_mode.currentIndexChanged.connect(self.refresh_library)
        self.by_meaning = QPushButton("By meaning")
        self.by_meaning.setObjectName("chip")
        self.by_meaning.setCheckable(True)
        self.by_meaning.setToolTip("Look for related ideas with the local MiniLM model")
        self.by_meaning.toggled.connect(self.refresh_library)
        search_row.addWidget(self.library_search, 1)
        search_row.addWidget(self.by_meaning)
        search_row.addWidget(self.library_mode)
        self.search_ask = control("Ask results",lambda:self._explore_memory(scope="filtered"))
        self.search_ask.hide()
        self.library_search.textChanged.connect(lambda text:self.search_ask.setVisible(bool(text.strip())))
        search_row.addWidget(self.search_ask)
        layout.addLayout(search_row)
        self.reminders_label = QLabel("")
        self.reminders_label.setObjectName("muted")
        self.reminders_label.setWordWrap(True)
        self.reminders_label.hide()
        layout.addWidget(self.reminders_label)
        body = QHBoxLayout()
        self.library_list = QListWidget()
        self.library_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.library_list.setTextElideMode(Qt.ElideRight)
        self.library_list.setObjectName("recordings")
        self.library_list.setAccessibleName("Saved recordings")
        self.library_list.setUniformItemSizes(True)
        self.library_list.setMouseTracking(True)
        self.library_list.setItemDelegate(RecordingRows(self.library_list))
        self.library_list.itemClicked.connect(self._show_library_item)
        self.library_list.itemActivated.connect(self._show_library_item)
        self.empty_library = QWidget()
        empty = QVBoxLayout(self.empty_library)
        empty.addStretch()
        self.empty_title = QLabel("Record your first conversation")
        self.empty_title.setObjectName("pageTitle")
        empty.addWidget(self.empty_title,alignment=Qt.AlignCenter)
        self.empty_help=QLabel()
        self.empty_help.setObjectName("muted")
        self.empty_help.setWordWrap(True)
        empty.addWidget(self.empty_help,alignment=Qt.AlignCenter)
        self.empty_start=control("Choose what to record",lambda:self._show_page(5),"primary")
        empty.addWidget(self.empty_start,alignment=Qt.AlignCenter)
        empty.addStretch()
        layout.addWidget(self.empty_library,1)
        self.empty_library.hide()
        self.library_preview = QScrollArea()
        self.library_preview.setWidgetResizable(True)
        self.library_preview.setObjectName("reader")
        self.library_body = QWidget()
        self.library_layout = QVBoxLayout(self.library_body)
        self.library_layout.setContentsMargins(16, 16, 16, 16)
        self.library_layout.setSpacing(10)
        self.library_preview.setWidget(self.library_body)
        layout.addWidget(self.library_list,1)
        layout = QVBoxLayout(self.reader_page)
        layout.setContentsMargins(30,10,30,10)
        actions = QHBoxLayout()
        actions.addWidget(control("‹  Library",self._browse))
        actions.addStretch()
        play_btn = QPushButton("Play audio")
        export_btn = QPushButton("Export")

        play_btn.clicked.connect(self._play_library_audio)
        export_btn.clicked.connect(self._export_library_item)
        self.play_btn = play_btn
        self.more_library = QPushButton("More")
        menu = QMenu(self.more_library)
        for label, fn in [
            ("Back up recording…", self._backup_recording),
            ("Copy transcript", self._copy_library_transcript), ("Edit transcript", self._edit_library_transcript),
            ("Tags and favorite", self._organize), ("Rename", self._rename_library_item), ("Transcribe again", self._retranscribe_library_item),
            ("Describe screenshots", self._describe_shots), ("Regenerate notes and chapters", self._regenerate), ("Edit my notes", self._edit_personal),
            ("Revision history", self._history), ("Open notes", self._open_library_notes),
            ("Open folder", self._open_library_folder), ("Move to Trash", self._delete_library_item)]:
            action = menu.addAction(label, fn)
            if label == "Transcribe again":
                self.redo_btn = action
        self.more_library.setMenu(menu)
        menu.addAction("Copy briefing",self._copy_library_briefing)
        self.chapter_picker=QComboBox()
        self.chapter_picker.setAccessibleName("Jump to chapter")
        self.chapter_picker.setMaximumWidth(195)
        self.chapter_picker.setMinimumWidth(135)
        self.chapter_picker.setMinimumContentsLength(19)
        self.chapter_picker.currentTextChanged.connect(self.chapter_picker.setToolTip)
        self.chapter_picker.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.chapter_picker.activated.connect(lambda i:self._jump(self.chapter_picker.itemData(i)))
        actions.addWidget(self.chapter_picker)
        actions.addWidget(control("Ask this recording",lambda:self._explore_memory(scope="recording")))
        for b in (play_btn,export_btn,self.more_library):
            actions.addWidget(b)
        self.seek_bar = QSlider(Qt.Horizontal)
        self.seek_bar.setAccessibleName("Audio position")
        self.seek_bar.hide()
        self.seek_bar.sliderMoved.connect(lambda pos: self._audio_player.setPosition(pos))
        layout.addLayout(actions)
        playback=QHBoxLayout()
        self.follow_playback=QCheckBox("Follow speech")
        self.follow_playback.setChecked(True)
        self.follow_playback.hide()
        playback.addWidget(self.seek_bar,1)
        playback.addWidget(self.follow_playback)
        layout.addLayout(playback)
        self.pager=QWidget()
        row=QHBoxLayout(self.pager)
        row.setContentsMargins(0,0,0,0)
        self.previous_part=control("‹ Previous",lambda:self._turn_page(-1))
        self.next_part=control("Next ›",lambda:self._turn_page(1))
        self.page_range=QLabel()
        self.page_range.setAlignment(Qt.AlignCenter)
        self.page_range.setObjectName("muted")
        row.addWidget(self.previous_part)
        row.addWidget(self.page_range,1)
        row.addWidget(self.next_part)
        self.pager.hide()
        layout.addWidget(self.pager)
        self.reader_body=QHBoxLayout()
        self.reader_body.addWidget(self.library_preview,1)
        self.context_rail=QScrollArea()
        self.context_rail.setWidgetResizable(True)
        self.context_rail.setFixedWidth(290)
        self.context_rail.hide()
        self.reader_body.addWidget(self.context_rail)
        layout.addLayout(self.reader_body,1)
        self._audio_player = None
        self._audio_output = None
        self._clear_library_view("Select a capture.")
        return self.library_stack

    def _settings_page(self) -> QWidget:
        page = QWidget()
        page.setMinimumWidth(0)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(28, 24, 28, 24)
        outer.setSpacing(12)
        title = QLabel("Settings")
        title.setObjectName("pageTitle")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setMinimumWidth(0)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        hardware = QFrame()
        hardware.setObjectName("card")
        hardware_layout = QVBoxLayout(hardware)
        hardware_layout.setContentsMargins(16, 14, 16, 14)
        hardware_title = QLabel("This computer")
        hardware_title.setObjectName("cardTitle")
        hardware_help = QLabel(
            "Benchmark measures live captions and the saved transcript on each chip, then recommends where each job should run. "
            "Use it on this PC, and again if someone else installs Momento."
        )
        hardware_help.setObjectName("muted")
        self._wrap_label(hardware_help)
        self.benchmark_result = QLabel("")
        self.benchmark_result.setObjectName("muted")
        self._wrap_label(self.benchmark_result)
        bench_row = QHBoxLayout()
        self.benchmark_btn = QPushButton("Benchmark this computer")
        self.benchmark_btn.setObjectName("primary")
        self.benchmark_btn.clicked.connect(self._run_benchmark)
        self.apply_benchmark_btn = QPushButton("Use recommendation")
        self.apply_benchmark_btn.clicked.connect(self._apply_benchmark)
        bench_row.addWidget(self.benchmark_btn)
        bench_row.addWidget(self.apply_benchmark_btn)
        bench_row.addStretch(1)
        self.batch_cancel=None
        self.batch_status=""
        self.job_status=QLabel()
        self.job_status.setWordWrap(True)
        self.job_status.setTextFormat(Qt.PlainText)
        self.job_timer=QTimer(self)
        self.job_timer.timeout.connect(self._display_jobs)
        self.job_timer.start(1000)
        hardware_layout.addWidget(QLabel("Processing center"))
        hardware_layout.addWidget(self.job_status)
        self.stop_batch=control("Stop after current frame",self._stop_batch)
        self.stop_batch.hide()
        hardware_layout.addWidget(self.stop_batch)
        hardware_layout.addWidget(hardware_title)
        hardware_layout.addWidget(hardware_help)
        hardware_layout.addLayout(bench_row)
        hardware_layout.addWidget(self.benchmark_result)
        from meetings.benchmark import format_benchmark, load_benchmark

        self.benchmark_result.setText(format_benchmark(load_benchmark()))
        self.check_buttons.append(self.benchmark_btn)

        layout.addWidget(self._step_card(
            "1. Microphone",
            "Speak while the test runs.",
            "mic",
            "Test microphone",
            self._test_microphone,
        ))
        layout.addWidget(self._step_card(
            "2. App audio",
            "Play audio in the window selected on Capture.",
            "app",
            "Test app audio",
            self._test_app_audio,
        ))

        shots = self._step_card(
            "3. Screenshots",
            "Keeps a frame when the window changes, and fewer frames when the picture is moving video.",
            "shots",
            "Test screenshot",
            self._test_screenshot,
        )
        self.auto_shots = QCheckBox("Capture screenshots when the window changes")
        self.auto_shots.setChecked(self.settings["auto_screenshots"])
        self.read_screenshots = QCheckBox("Read text from screenshots")
        self.read_screenshots.setChecked(self.settings.get("read_screenshots", True))
        shots.layout().insertWidget(2, self.auto_shots)
        shots.layout().insertWidget(3, self.read_screenshots)
        self.describe_images = QCheckBox("Describe up to 6 screenshots with local AI after Stop")
        self.describe_images.setChecked(self.settings.get("describe_images", False))
        shots.layout().addWidget(self.describe_images)
        self.smart_frames = QCheckBox("Skip repeated scenes and small movements")
        self.smart_frames.setChecked(self.settings["smart_frames"])
        shots.layout().addWidget(self.smart_frames)
        ocr_btn = QPushButton("Test screenshot text")
        ocr_btn.clicked.connect(self._test_ocr)
        self.check_buttons.append(ocr_btn)
        shots.layout().insertWidget(4, ocr_btn)
        layout.addWidget(shots)

        live = self._step_card(
            "4. Live captions",
            "Automatic uses NPU, then GPU, then CPU. Fast captions use Whisper Small. A 6-second pass then corrects them with Whisper Medium.",
            "live",
            "Test live captions",
            self._test_live_captions,
        )
        self.live_captions = QCheckBox("Show live captions while recording")
        self.live_captions.setChecked(self.settings["live_captions"])
        live.layout().insertWidget(2, self.live_captions)
        live.layout().insertLayout(3, self._device_row("Live device", "live_device_box", self.settings["live_device"]))
        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel("Language"))
        self.language = QComboBox()
        self.language.addItem("Automatic", "auto")
        self.language.addItem("English", "en")
        self.language.addItem("Portuguese", "pt")
        self.language.addItem("Spanish", "es")
        self.language.setCurrentIndex(max(0, self.language.findData(self.settings["language"])))
        lang_row.addWidget(self.language)
        lang_row.addStretch(1)
        live.layout().insertLayout(4, lang_row)
        layout.addWidget(live)

        speakers = self._step_card(
            "5. Speaker labels",
            "Microphone speech is labeled You. App voices are estimates. For one presenter, choose One narrator in Capture options.",
            "speakers",
            "Test speaker labels",
            self._test_speakers,
        )
        self.speaker_labels = QCheckBox("Label who is talking")
        self.speaker_labels.setChecked(self.settings["speaker_labels"])
        speakers.layout().insertWidget(2, self.speaker_labels)
        speakers.layout().insertWidget(3,control("Personal dictionary…",self._dictionary))
        forget = QPushButton("Manage saved voices")
        forget.clicked.connect(self._forget_voice)
        speakers.layout().addWidget(forget)
        layout.addWidget(speakers)

        final = self._step_card(
            "6. Final transcript",
            "Automatic uses Whisper Medium on the GPU, then NPU, then CPU. After Stop, this pass writes the Library transcript. During recording, Medium also corrects live captions about 6 seconds behind.",
            "final",
            "Test final transcript",
            self._test_final_transcript,
        )
        final.layout().insertLayout(2, self._device_row("Final device", "final_device_box", self.settings["final_device"]))
        layout.addWidget(final)

        notes = self._step_card(
            "7. Notes",
            "AI notes require Ollama with qwen3.5:9b on this PC. Start Ollama and run ollama pull qwen3.5:9b in a terminal to download it. Test notes sends a sample. Basic notes work without it.",
            "notes",
            "Test notes",
            self._test_notes,
        )
        self.write_notes = QCheckBox("Write AI notes after Stop")
        self.write_notes.setChecked(self.settings["write_notes"])
        self.live_ai = QCheckBox("Summarize live captions with local AI")
        self.live_ai.setChecked(self.settings.get("live_ai", True))
        notes.layout().insertWidget(2, self.write_notes)
        notes.layout().insertWidget(3, self.live_ai)
        self.note_focus = QLineEdit(self.settings.get("note_focus", ""))
        self.note_focus.setPlaceholderText("Optional focus for notes, e.g. deadlines and risks")
        self.note_focus.setMaxLength(300)
        self.summary_style = QComboBox()
        self.summary_style.addItems(list(STYLES))
        self.summary_style.setCurrentText(self.settings["summary_style"])
        notes.layout().addWidget(QLabel("Default AI summary style"))
        notes.layout().addWidget(self.summary_style)
        notes.layout().addWidget(self.note_focus)
        layout.addWidget(notes)

        after = QFrame()
        after.setObjectName("card")
        after_layout = QVBoxLayout(after)
        after_layout.setContentsMargins(16, 14, 16, 14)
        after_title = QLabel("Privacy and shortcuts")
        after_title.setObjectName("cardTitle")
        after_help = QLabel("Choose how long to keep audio. Windows account protection applies to saved text and images. Replay audio and exported files stay unprotected.")
        after_help.setObjectName("muted")
        self._wrap_label(after_help)
        self.keep_audio = QCheckBox("Keep a compressed audio copy after notes are written")
        self.show_hud = QCheckBox("Show the floating recording bar")
        self.keep_audio.setChecked(self.settings["keep_audio"])
        self.show_hud.setChecked(self.settings["show_hud"])
        after_layout.addWidget(after_title)
        self.dark_toggle=QCheckBox("Dark appearance")
        self.dark_toggle.setChecked(self.dark)
        self.dark_toggle.toggled.connect(self._apply_theme)
        after_layout.addWidget(self.dark_toggle)
        after_layout.addWidget(after_help)
        after_layout.addWidget(self.keep_audio)
        self.temporary_audio = QCheckBox("When replay is off, keep recovery audio for 24 hours")
        self.temporary_audio.setChecked(self.settings.get("temporary_audio", False))
        self.temporary_audio.setEnabled(not self.keep_audio.isChecked())
        self.keep_audio.toggled.connect(lambda checked: self.temporary_audio.setEnabled(not checked))
        after_layout.addWidget(self.temporary_audio)
        self.protect_library = QCheckBox("Protect saved text and images with my Windows account")
        self.protect_library.setChecked(self.settings.get("protect_library", True))
        after_layout.addWidget(self.protect_library)
        self.persist_vectors=QCheckBox("Keep encrypted search vectors with recordings for faster repeat questions")
        self.persist_vectors.setChecked(self.settings.get("persist_vectors",False))
        self.persist_vectors.setToolTip("Turning this off stops reuse. Existing caches stay with each recording until permanently deleted.")
        after_layout.addWidget(self.persist_vectors)
        expiry = QLabel("Recovery audio is removed in the app or on the next launch after expiry.")
        expiry.setWordWrap(True)
        expiry.setObjectName("muted")
        after_layout.addWidget(expiry)
        after_layout.addWidget(self.show_hud)
        self.offline = QCheckBox("Offline only · prevent speech model downloads")
        self.offline.setChecked(self.settings["offline"])
        after_layout.addWidget(self.offline)
        self.auto_updates=QCheckBox("Check GitHub for stable releases on launch")
        self.auto_updates.setChecked(self.settings.get("check_updates",False))
        after_layout.addWidget(self.auto_updates)
        from . import __version__
        self.update_button=control("Check for updates  ·  "+__version__,lambda:self._check_release(True))
        after_layout.addWidget(self.update_button)
        self.shortcut_fields = []
        shortcuts = FlowLayout(spacing=8)
        for key, name in zip(self.settings["shortcuts"], ("Screenshot", "Save recap", "Pause", "Stop")):
            edit = QLineEdit(key.upper())
            edit.setMaxLength(1)
            edit.setFixedWidth(40)
            edit.setAccessibleName(name + " hotkey")
            self.shortcut_fields.append(edit)
            shortcuts.addWidget(QLabel(name))
            shortcuts.addWidget(edit)
        after_layout.addWidget(QLabel("Shortcuts while recording   ·   Ctrl + Shift + letter"))
        after_layout.addLayout(shortcuts)
        layout.insertWidget(0, after)
        layout.addWidget(hardware)

        actions = QHBoxLayout()
        save = QPushButton("Save settings")
        self.save_preferences=save
        save.setObjectName("primary")
        save.clicked.connect(self._save_settings)
        test_all = QPushButton("Test all steps")
        test_all.clicked.connect(self._test_all_steps)
        self.check_buttons.append(test_all)

        self.all_check_result = QLabel("")
        self.all_check_result.setObjectName("muted")
        self._wrap_label(self.all_check_result)
        layout.addWidget(self.all_check_result)
        note = QLabel(
            "Momento stays on this device. Recording other people still needs their consent.\n"
            "Protected windows may appear blank. Use audio only if needed."
        )
        note.setObjectName("muted")
        self._wrap_label(note)
        layout.addWidget(note)
        self._settings_groups(layout,outer,scroll,save,test_all)
        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        return page

    def _wrap_label(self, label: QLabel) -> None:
        label.setWordWrap(True)
        label.setMinimumWidth(1)
        label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def _step_card(self, title: str, help_text: str, key: str, button_text: str, handler) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        help_label = QLabel(help_text)
        help_label.setObjectName("muted")
        self._wrap_label(help_label)
        result = QLabel("Not tested yet.")
        result.setObjectName("muted")
        self._wrap_label(result)
        button = QPushButton(button_text)
        button.clicked.connect(handler)
        self.check_results[key] = result
        self.check_buttons.append(button)
        layout.addWidget(heading)
        layout.addWidget(help_label)
        layout.addWidget(button, alignment=Qt.AlignLeft)
        layout.addWidget(result)
        return card

    def _device_row(self, label: str, attr: str, current: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel(label))
        box = QComboBox()
        for value, text in DEVICE_LABELS.items():
            box.addItem(text, value)
        box.setCurrentIndex(max(0, box.findData(current)))
        setattr(self, attr, box)
        row.addWidget(box)
        row.addStretch(1)
        return row

    def _show_page(self, index: int) -> None:
        if self._starting and index!=0:
            self.statusBar().showMessage("Connecting devices. Recording controls will appear shortly.",3500)
            return
        if index==3:
            index=1
        if index!=1:
            self._cancel_reader()
        if index != 1 and self._audio_player:
            self._audio_player.stop()
        if self.pages.currentIndex()==5 and index!=5 and not self.settings["guide_seen"]:
            self.settings["guide_seen"]=True
            save_settings(self.settings)
        if index!=2:
            self._return_to_guide=False
            self.save_preferences.setText('Save settings')
        if index==5:
            self.guide.refresh()
        self.pages.setCurrentIndex(index)
        for i, button in enumerate(self.navigation):
            button.setChecked(i == index)
        if index == 1:
            self.refresh_library()
        elif index == 4:
            self._refresh_tasks()
        if index == 0:
            self.refresh_windows()
            self._refresh_setup_preview()

    def _set_mode(self, name: str) -> None:
        self._remember_sources()
        self.mode = name
        self.mode_select.setCurrentText(name)
        self.setup_scroll.verticalScrollBar().setValue(0)
        if name == "Auto":
            self.mode_hint.setText("Match the window to a recording style. Your sources stay unchanged.")
            self._refresh_capture_summary()
            return
        hint = next(text for mode, text in MODES if mode == name)
        self.mode_hint.setText(hint)
        for button in (self.source_mic, self.source_app, self.source_screen, self.source_shots):
            button.blockSignals(True)
        from .guidance import GOALS
        defaults=next(goal[2] for goal in GOALS if goal[1]==name)
        values = self.settings["source_presets"].get(name, defaults)
        for widget, enabled in zip((self.source_mic, self.source_app, self.source_screen, self.source_shots), values):
            widget.setChecked(bool(enabled))
        for button in (self.source_mic, self.source_app, self.source_screen, self.source_shots):
            button.blockSignals(False)
        self._save_capture_options()
        if not self.title_edit.text():
            self.title_edit.setPlaceholderText("Leave blank for an AI title" if self.settings["write_notes"] else "Title (optional)")
        self._refresh_setup_preview()
        self._refresh_capture_summary()

    def show_normal(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.refresh_windows()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if hasattr(self, "preview_clock") and not self.preview_clock.isActive():
            self.preview_clock.start(1000)
            self._refresh_setup_preview()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._adapt_layout()
        self._rescale_previews()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if not hasattr(self, "window_list"):
            return
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and not self.session:
            self.refresh_windows()

    def refresh_windows(self) -> None:
        if self.session or not hasattr(self, "window_list") or (hasattr(self, "pages") and self.pages.currentIndex() not in (0, 2)):
            return
        if self.pages.currentIndex()==0 and not self._needs_window():
            return
        if self._windows_pending or self.isMinimized():
            return
        self._windows_pending=True
        if not self.windows:
            self.window_filter.setPlaceholderText("Looking for open windows…")
        def scan():
            try:
                windows,error=list_windows(),""
            except Exception as exc:
                windows,error=[],str(exc)
            try:
                self.bridge.windows_ready.emit(windows,error)
            except RuntimeError:
                pass
        threading.Thread(target=scan,daemon=True).start()

    def _windows_ready(self,windows,error):
        self._windows_pending=False
        self.window_filter.setPlaceholderText("Which window do you want to record?")
        if self.session or self._starting:
            return
        if error:
            self.set_status("Could not refresh windows. "+error)
            return
        self._populate_windows(windows)

    def _populate_windows(self,windows):
        current = self.window_list.currentItem()
        selected_items = self.window_list.selectedItems()
        selected_item = selected_items[0] if selected_items else current
        selected = selected_item.data(Qt.UserRole) if selected_item else None
        query = self.window_filter.text().strip().lower()
        signature = tuple((window.hwnd, window.title, window.exe, window.minimized) for window in windows)
        if signature == self._window_signature and query == self._window_query:
            self.windows = windows
            return
        self._window_signature = signature
        self._window_query = query
        self.windows = windows
        scroll = self.window_list.verticalScrollBar().value()
        self.window_list.clear()
        for window in self.windows:
            if query and query not in window.label.lower():
                continue
            item = QListWidgetItem(window.label)
            item.setData(Qt.UserRole, window.hwnd)
            self.window_list.addItem(item)
            if selected and window.hwnd == selected:
                self.window_list.setCurrentItem(item)
        if selected and self.window_list.currentRow() < 0:
            self.set_status('Select a window to continue.')
        self.window_list.verticalScrollBar().setValue(scroll)
        self._refresh_setup_preview()
        self._refresh_capture_summary()
        self._suggest_window_mode()

    def _explore_memory(self,checked=False,*,daily=False,projects=False,scope="all",selection=None):
        if self.session or self._busy:
            self.set_status("Finish the current capture or task before searching memory.")
            return
        from .explore import Explore
        folders=[Path(self.library_list.item(i).data(Qt.UserRole)) for i in range(self.library_list.count())]
        current=self._library_folder if self.library_stack.currentIndex() else None
        if scope=="recording" and not current:
            self.set_status("Open a recording first.")
            return
        if selection is None and (scope=="filtered" or self.library_search.text() or self.library_mode.currentData()):
            selection=folders
        dialog = Explore(self,scope,current,selection)
        if projects:
            dialog.mode.setCurrentIndex(2)
        if daily:
            dialog.mode.setCurrentIndex(1)
        if dialog.exec() and dialog.selection:
            row = dialog.selection
            self._memory_jump = row["folder"],row["start"]
            self.library_search_timer.stop()
            self._show_page(1)
            self._open_related(row["folder"])
        dialog.deleteLater()

    def refresh_library(self, *args, force=True) -> None:
        if not hasattr(self, "library_list"):
            return
        from meetings.catalog import search
        self._search_id += 1
        ticket = self._search_id
        mode = self.library_mode.currentData()
        query = self.library_search.text()
        by_meaning = self.by_meaning.isChecked() and bool(query.strip())
        exclude = self.session.folder if self.session else None

        def work():
            try:
                from .semantic import enrich_rows, rank, model
                semantic = by_meaning and model() is not None
                if by_meaning and not semantic:
                    self.bridge.status.emit("MiniLM unavailable. Using text search.")
                cancelled = lambda: ticket != self._search_id
                rows = search("" if semantic else query, mode, exclude, cancelled, force=force)
                if semantic:
                    rows = rank(query,enrich_rows(rows,cancelled))
                if ticket==self._search_id:
                    self.bridge.results.emit(ticket, rows)
            except Exception as exc:
                if ticket==self._search_id:
                    try:
                        self.bridge.status.emit(f"Library unavailable: {exc}")
                    except RuntimeError:
                        pass

        threading.Thread(target=work, daemon=True).start()

    def _display_results(self, ticket, rows):
        if ticket != self._search_id:
            return
        current = self.library_list.currentItem().data(Qt.UserRole) if self.library_list.currentItem() else None
        requested=bool(self._pending_selection)
        if self._pending_selection:
            current = str(self._pending_selection)
            self._pending_selection = None
        if self.session:
            rows = [r for r in rows if r["folder"] != self.session.folder]
        self.library_list.blockSignals(True)
        self.library_list.clear()
        for row in rows:
            frames = "1 frame" if row["shot_count"] == 1 else f"{row['shot_count']} frames"
            extra = " · ".join(part for part in (row["started"], row["duration"], frames) if part)
            if row.get("state") in ("unreadable", "interrupted", "cleanup_pending", "recording", "processing"):
                extra = "Needs attention · " + extra
            star = "★ " if row.get("favorite") else ""
            detail="  ·  ".join(v for v in (row["mode"],extra,row.get("tags","")) if v)
            item = QListWidgetItem(f"{star}{row['title']}\n{detail}")
            item.setToolTip(row["title"])
            item.setData(Qt.UserRole, str(row["folder"]))
            self.library_list.addItem(item)
            if current and str(row["folder"]) == current:
                self.library_list.setCurrentItem(item)
        self.library_list.blockSignals(False)
        self._refresh_reminders()
        self.more_library.setEnabled(bool(self.library_list.count()))
        if hasattr(self, "library_count"):
            count = self.library_list.count()
            self.library_count.setText("1 capture" if count == 1 else f"{count} captures")
        self.library_list.setVisible(bool(rows))
        self.empty_library.setVisible(not rows)
        filtered=bool(self.library_search.text().strip() or self.library_mode.currentData())
        self.empty_title.setText("No matching recordings" if filtered else "Record your first conversation")
        self.empty_help.setText("Try another search or clear the filters." if filtered else
            "Choose a window or your microphone. Import existing audio from the toolbar.")
        self.empty_start.setVisible(not filtered)
        if not self.library_list.currentItem():
            self.library_stack.setCurrentIndex(0)
        elif requested or self.library_stack.currentIndex()==1:
            self._show_library_item(self.library_list.currentItem())
        if not self._opening:
            self._finish_memory_jump()
        if not self.library_list.count():
            if self._audio_player:
                self._audio_player.stop()
            self.seek_bar.hide()
            self._chapter_widgets = []
            self._library_folder = None
            self._clear_library_view("No captures yet." if not self.library_search.text().strip() else "No matching captures.")

    def start_recording(self) -> None:
        if self.session or self._busy or self._check_busy:
            self.set_status("Wait for the current task to finish.")
            return
        self._save_capture_options()
        import shutil
        from meetings.store import meetings_dir
        if shutil.disk_usage(meetings_dir()).free < 256 * 1024**2:
            QMessageBox.warning(self, APP_NAME, "Less than 256 MiB available. Free disk space before recording.")
            return
        capture_mic = bool(self.settings.get("capture_mic", True))
        capture_app = bool(self.settings.get("capture_app", True))
        capture_screen = bool(self.settings.get("capture_screen", True))
        if not capture_mic and not capture_app:
            QMessageBox.warning(self, APP_NAME, "Turn on Microphone or App audio.")
            return
        need_window = capture_app or capture_screen
        window = None
        if need_window:
            window = self._selected_window()
            if window is None:
                QMessageBox.warning(self, APP_NAME, "Choose a window first.")
                return
            restore_window(window.hwnd)
        sources = []
        if capture_mic:
            sources.append("your microphone")
        if capture_app:
            sources.append("audio from the app process tree (may include other tabs)")
        if capture_screen:
            sources.append("screenshots of that window")
        mode = self._active_mode()
        use_context = capture_screen and self.screen_context.isChecked()
        match = bool(capture_app and self.settings["speaker_labels"] and self.match_voices.isChecked() and self.speaker_limit.currentData()!=1)
        temporary = self.settings["temporary_audio"] and not self.settings["keep_audio"]
        consent = QMessageBox.question(
            self,
            "Recording consent",
            f"{mode} · Momento will capture " + ", ".join(sources) + ".\n\n"
            + (f"Window: {window.label}\n" if window else "")
            + ("Keep recovery audio for 24 hours from start. Cleanup on expiry or next launch.\n" if temporary else "Keep replay audio.\n" if self.settings["keep_audio"] else "Delete temporary audio after processing, even if transcription fails.\n")
            + ("Local AI will describe up to six screenshots.\n" if capture_screen and self.settings.get("describe_images") else "")
            + ("Live screen context uses local OCR and Ollama on the selected window, including visible private details. Context stays in memory unless you save a moment. Screenshot settings are separate.\n" if use_context else "")
            + (f"Time machine lets you export up to {self.rewind.currentData()}s of recent audio as an unprotected WAV that survives audio deletion.\n" if self.rewind.currentData() else "")
            + ("Compare app voices to saved profiles. Confirm permission. Suggested names appear in saved transcripts.\n" if match else "")
            + "Saved text and screenshots stay on this computer. Obtain consent from everyone.\n\nStart capture?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if consent != QMessageBox.Yes:
            return
        self.live_tabs.setTabEnabled(1, capture_screen)
        self.live_tabs.setCurrentIndex(0)
        self.manual_note.clear()
        title = self.title_edit.text().strip() or (window.title if window else "Voice note")
        self.transcript.clear()
        self.shots.clear()
        if hasattr(self, "live_result"):
            self.live_result.clear()
        if hasattr(self, "topic_list"):
            self.topic_list.clear()
        self.live_scope = "topic"
        self.live_depth = "brief"
        self.live_topic_index = None
        self.live_thought_index = None
        self._live_mind_state = None
        self.mind_status.setText("Waiting for captions…")
        if hasattr(self, "include_shot"):
            self.include_shot.setEnabled(capture_screen)
            self.include_shot.setChecked(False)
        self.session = MeetingSession(
            window,
            on_status=self.bridge.status.emit,
            on_transcript=self.bridge.transcript.emit,
            on_shot=self.bridge.shot.emit,
            options={
                "title": title,
                "auto_title": not self.title_edit.text().strip(),
                "single_voice": self.speaker_limit.currentData()==1,
                "expected_speakers": self.speaker_limit.currentData(),
                "project": self.capture_project.text().strip(),
                "rewind": self.rewind.currentData(),
                "screen_context": use_context,
                "match_voices": match,
                "smart_frames": self.settings["smart_frames"],
                "summary_style": self.capture_style.currentText(),
                "describe_images": self.settings.get("describe_images", False),
                "mode": mode,
                "keep_audio": self.settings["keep_audio"] or temporary,
                "temporary_audio": temporary,
                "note_focus": self.settings["note_focus"],
                "language": self.settings["language"],
                "auto_screenshots": self.settings["auto_screenshots"] and capture_screen,
                "capture_mic": capture_mic,
                "capture_app": capture_app,
                "capture_screen": capture_screen,
                "live_captions": self.settings["live_captions"],
                "speaker_labels": self.settings["speaker_labels"],
                "write_notes": self.settings["write_notes"],
                "read_screenshots": self.settings.get("read_screenshots", True),
                "live_device": self.settings["live_device"],
                "final_device": self.settings["final_device"],
                "live_ai": self.settings.get("live_ai", True),
            },
            on_caption=self.bridge.caption.emit,
            on_captions=self.bridge.captions.emit,
            on_mind=self.bridge.live_mind.emit,
        )
        session=self.session
        self._starting=self._busy=True
        self.capture_stack.widget(0).setEnabled(False)
        self.start_btn.setText("Connecting recording devices…")
        self.nav_capture.setText("Starting…")
        self.set_status("Starting capture. Wait for the recording timer before speaking.")
        def connect_sources():
            error=""
            try:
                if window and not any(w.hwnd==window.hwnd and w.pid==window.pid and w.title==window.title
                                      for w in list_windows()):
                    raise RuntimeError("The selected target changed. Check the preview and try again.")
                session.start()
            except Exception as exc:
                error=str(exc) or type(exc).__name__
                try:
                    session.abort()
                except Exception as cleanup:
                    error+=f" Cleanup failed: {cleanup}"
            self.bridge.capture_started.emit(session,error)
        threading.Thread(target=connect_sources,name="capture-start",daemon=True).start()

    def _capture_started(self,session,error):
        if self.session is not session:
            return
        self._starting=self._busy=False
        self.capture_stack.widget(0).setEnabled(True)
        self.start_btn.setText("Start capture")
        if error:
            self.nav_capture.setText("+ Record")
            self.session=None
            self._set_recording_ui(False)
            self.set_status("Could not start recording.")
            QMessageBox.critical(self, APP_NAME, f"Could not start capture:\n{error}")
            return
        window=session.window
        options=session.options
        capture_app=options["capture_app"]
        capture_screen=options["capture_screen"]
        capture_mic=options["capture_mic"]
        use_context=options["screen_context"]
        mode=options["mode"]
        target = window.label if window else "No window"
        self.record_target.setTextFormat(Qt.PlainText)
        from .guidance import sources
        self.record_target.setText(f"{mode} · {target} · "+sources([capture_mic,capture_app,capture_screen,options["auto_screenshots"]]))
        self._set_recording_ui(True)
        self.screen_context.setChecked(False)
        self.match_voices.setChecked(False)
        self.remember_voice.setVisible(bool(capture_app and self.settings["speaker_labels"] and self.settings["live_captions"] and self.speaker_limit.currentData()!=1))
        self.fix_voice.setVisible(bool(self.settings["speaker_labels"] and self.settings["live_captions"]))
        self.live_reply.setPlaceholderText("Your recap will appear as people speak.")
        self.live_depth_box.setCurrentIndex(0)
        self.health_label.clear()
        self._last_sound = 0
        self.level_history=[]
        if self.live_trace:
            self.live_trace.rootObject().setProperty("samples",[])
        self.rewind_btn.setVisible(bool(self.rewind.currentData()))
        self.rewind_btn.setText(f"Save last {self.rewind.currentData()}s")
        self.question.clear()
        self.question.setEnabled(True)
        self.send_question.setEnabled(True)
        self.live_reply.clear()
        self.pin_answer.setEnabled(False)
        self.live_tabs.setTabEnabled(2,self.settings["live_captions"] or use_context)
        self._assistant_mode(mode,use_context)
        self.focus_mode.setChecked(False)
        self._layout_live()
        self.context_panel.setVisible(use_context)
        self.ask_frame.setEnabled(True)
        self.ask_frame.setVisible(use_context)
        self.context_body.clear()
        self.context_save.setEnabled(False)
        self.context_heading.setText("Waiting for the selected window…")
        self.nav_capture.setText("● Recording")
        self.mic_meter.setVisible(capture_mic)
        self.app_meter.setVisible(capture_app)
        if self.settings["live_captions"]:
            self.live_status.setText("Listening. The first live caption appears after a short stretch of speech.")
        else:
            self.live_status.setText("Live captions are off. The full transcript is written after Stop.")
        self.set_status("Recording. Keep Momento running.")
        self.pause_btn.setText("Pause")
        self.hud.set_paused(False)
        self._start_hotkeys()
        self.clock.start(250)
        self._live_preview_generation = -1
        self._refresh_live_preview()
        self.live_preview_clock.start(80)
        if self.settings["show_hud"]:
            self.hud.shot.setVisible(bool(self.session.grabber))
            self.hud.adjustSize()
            self.hud.place()
            self.hud.setVisible(not self.isActiveWindow())

    def toggle_pause(self) -> None:
        if not self.session or self._busy:
            return
        if self.session.paused:
            self.session.resume()
            self.pause_btn.setText("Pause")
            self.hud.set_paused(False)
            self.tray.setIcon(app_icon(True))
        else:
            self.session.pause()
            if self.session.options.get("screen_context"):
                self._refresh_context()
                self.live_reply.clear()
                self.pin_answer.setEnabled(False)
            self.pause_btn.setText("Resume")
            self.hud.set_paused(True)
            self.tray.setIcon(app_icon(False))
            self.live_preview.clear()
            self._live_preview_pix = QPixmap()
            self.live_preview.setText("Paused")

    def _save_rewind(self):
        session = self.session
        clip = session.rewind_audio() if session and not self._busy else None
        if clip is None:
            self.set_status("Wait for a second of audio after starting or resuming.")
            return
        start, data = clip
        path, _ = QFileDialog.getSaveFileName(self,"Export unprotected audio · kept separately",
            f"Momento-{int(start)}s.wav","Wave audio (*.wav)")
        if not path:
            return
        from .audio import write_wav
        try:
            write_wav(Path(path),data)
            if self.session is session and session.running and not self._busy:
                session.add_moment("note", f"Saved {len(data)/16000:.0f}s audio clip separately",when=start)
            self.set_status("Audio clip exported.")
        except OSError as exc:
            QMessageBox.warning(self,"Audio clip",str(exc))

    def _correct_speaker(self):
        from .timeline import parse_live_lines
        session = self.session
        if not session or self._busy:
            return
        names = speaker_names(parse_live_lines("\n".join(session.live_lines)))
        if not names:
            self.set_status("Wait for a speaker label first.")
            return
        old,ok = QInputDialog.getItem(self,"Correct speaker","Change all turns from",names,0,False)
        if not ok:
            return
        target,ok = QInputDialog.getItem(self,"Rename or merge",
            "Enter a name or select another speaker. Final audio is matched by time. Review after Stop.",
            [old]+[n for n in names if n!=old],0,True)
        target = target.strip()
        if ok and target and target!=old and self.session is session and session.running and not self._busy:
            if len(target)>40 or any(c in target for c in ":[]\r\n"):
                QMessageBox.warning(self,"Speaker","Use a short name without brackets or colons.")
                return
            session.correct_name(old,target)

    def _mark_now(self, text="Marked moment"):
        if self.session and self.session.running and not self.session.paused:
            when=self.session.elapsed()
            self.session.add_moment("note", text, when=when)
            self.statusBar().showMessage(f"Saved at {_clock_label(when)}", 2500)

    def _caption_menu(self, pos):
        menu=self.transcript.createStandardContextMenu()
        text=self.transcript.textCursor().selectedText().replace("\u2029"," ").strip()
        if self.session and self.session.running and not self.session.paused:
            menu.addSeparator()
            if text:
                menu.addAction("Save selection as note now", lambda: self._mark_now(text))
                if self.live_tabs.isTabEnabled(2) and self.send_question.isEnabled():
                    def explain():
                        self._ask_context()
                        self._ask_live("Explain this excerpt in context: " + text[:500])
                    menu.addAction("Explain selection", explain)
            if self.settings["speaker_labels"]:
                menu.addAction("Correct speaker…", self._correct_speaker)
        menu.exec(self.transcript.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def bookmark(self) -> None:
        if self.session and not self._busy:
            shot = self.session.bookmark()
            self.set_status("Screenshot saved." if shot else "No current frame available.")

    def _set_live_depth(self) -> None:
        self.live_depth = self.live_depth_box.currentData() or "brief"
        self._refresh_live_understanding()

    def _ask_reminder_due(self) -> str | None:
        choices = ["In 15 minutes", "In 1 hour", "Tomorrow 09:00", "No due time"]
        choice, ok = QInputDialog.getItem(self, APP_NAME, "When should this reminder appear?", choices, 0, False)
        if not ok:
            return None
        from datetime import datetime, timedelta

        now = datetime.now()
        if choice == "In 15 minutes":
            return (now + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M")
        if choice == "In 1 hour":
            return (now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
        if choice == "Tomorrow 09:00":
            return (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M")
        return ""

    def _suggest_window_mode(self) -> None:
        if not hasattr(self, "window_list") or self.session:
            return
        window = self._selected_window()
        calls = [
            row for row in getattr(self, "windows", [])
            if any(token in f"{row.title} {row.exe}".lower() for token in ("jitsi", "signal"))
        ]
        if hasattr(self, "call_hint"):
            if calls:
                self.call_hint.setText("A call window is open: " + calls[0].label + ". Select it to record. Momento will not start by itself.")
                self.call_hint.show()
            else:
                self.call_hint.hide()
        if hasattr(self, "chrome_hint"):
            chrome = bool(window and "chrome" in (window.exe or "").lower())
            self.chrome_hint.setVisible(chrome)
            if chrome:
                self.chrome_hint.setText("Chrome app audio and screenshots can include other tabs. OCR focuses on the video or page area.")
        self._refresh_capture_summary()

    def _active_mode(self):
        if self.mode != "Auto":
            return self.mode
        from .companion import suggest
        w = self._selected_window() if self._needs_window() else None
        return suggest(w.title if w else "", (w.exe or "") if w else "", not self._needs_window())

    def _select_live_outline(self, index):
        self.live_scope = ("topic", "whole", "thought")[index] if index < 3 else "topic"
        self.live_topic_index = index - 3 if index >= 3 else None
        self._refresh_live_understanding()

    def _apply_live_mind(self, state: object) -> None:
        if not isinstance(state, dict):
            return
        self._live_mind_state = state
        self._refresh_live_understanding(state)

    def _refresh_live_understanding(self, state: dict | None = None) -> None:
        if not hasattr(self, "live_result"):
            return
        state = state or getattr(self, "_live_mind_state", None)
        if not state and self.session:
            state = self.session.mind.snapshot()
        if not state:
            return
        topics = state.get("topics") or []
        labels = ["Current chapter  ·  live", "Everything so far", "Last remark"]
        labels += [f"{_clock_label(t.get('start', 0))}   {t['title']}" for t in topics]
        if labels != [self.topic_list.itemText(i) for i in range(self.topic_list.count())]:
            self.topic_list.clear()
            self.topic_list.addItems(labels)
        index = (self.live_topic_index + 3 if self.live_topic_index is not None
                 else {"topic": 0, "whole": 1, "thought": 2}[self.live_scope])
        if index >= len(labels):
            index = 0
            self.live_topic_index = None
        self.topic_list.setCurrentIndex(index)
        from meetings.live_mind import render_scope

        index = self.live_thought_index if self.live_scope == "thought" else self.live_topic_index
        text = render_scope(state, self.live_scope, self.live_depth, index)
        self.live_result.setPlainText(text)
        method = (f"AI recap through caption {state.get('ai_coverage', 0)} of {len(state.get('lines', []))}"
                  if state.get("ai_ready") else "Caption excerpts")
        if not self.live_reply.toPlainText() and text:
            self.live_reply.setPlaceholderText(text[:440])
        self.mind_status.setText(f"{method}   ·   Saved recaps appear in Library → Marked moments.")

    def run_live_action(self, kind: str) -> None:
        if not self.session or self._busy or not self.session.running:
            return
        from meetings.live_mind import render_scope
        from meetings.moments import save_reminder

        screenshot = ""
        corrected = self.session.corrected_lines()
        if not corrected and kind != "captions":
            self.set_status("Wait for a corrected caption first.")
            return
        if kind == "captions" and not self.session.live_lines:
            self.set_status("Wait for a caption first.")
            return
        if kind in {"remember", "remind"} and self.include_shot.isChecked() and self.session.grabber:
            shot = self.session.bookmark()
            if shot:
                screenshot = shot.path.name if shot.path else ""
            else:
                self.set_status("No current frame. No screenshot was attached.")
        if kind == "captions":
            text = "\n".join(self.session.live_lines) or "No captions yet."
        else:
            index = self.live_thought_index if self.live_scope == "thought" else self.live_topic_index
            text = render_scope(
                self.session.mind.snapshot(),
                self.live_scope,
                self.live_depth,
                index,
            )
        if screenshot:
            text = f"{text}\n\nScreenshot: {screenshot}"
        if kind == "prompt":
            text = (
                "Use this conversation summary as source material. Keep names, numbers, dates, and decisions exact.\n\n"
                + text
            )
        if kind in {"remember", "remind"}:
            self.session.add_moment(kind, text, screenshot)
            if kind == "remind":
                due = self._ask_reminder_due()
                if due is None:
                    return
                save_reminder(text, self.session.meta.get("title") or "", self.session.meta.get("started") or "",
                              self.session.meta.get("id", ""), self.session.elapsed(), due=due)
                self._refresh_tasks()
        if kind in {"copy", "captions", "prompt"}:
            QApplication.clipboard().setText(text)
        if kind == "copy":
            self.set_status("Copied the recap.")
        elif kind == "captions":
            self.set_status("Captions copied.")
        elif kind == "remember":
            self.set_status("Saved the recap.")
        elif kind == "remind":
            self.set_status("Reminder saved.")
        else:
            self.set_status("Prompt copied.")

    def _apply_live_result(self, kind: str, text: str) -> None:
        if hasattr(self, "live_result"):
            self.live_result.setPlainText(text)

    def _copy_live_result(self) -> None:
        text = self.live_result.toPlainText().strip() if hasattr(self, "live_result") else ""
        if not text:
            self.set_status("Nothing to copy yet.")
            return
        QApplication.clipboard().setText(text)
        self.set_status("Copied.")

    def stop_recording(self) -> None:
        if not self.session or self._busy:
            return
        if getattr(self,"activity_panel",None):
            self.activity_panel.close()
        self.session.request_stop()
        self.context_body.clear()
        self.live_reply.clear()
        self.fix_voice.setVisible(bool(self.settings["speaker_labels"] and self.settings["live_captions"]))
        self.live_reply.setPlaceholderText("Your recap will appear as people speak.")
        self.live_depth_box.setCurrentIndex(0)
        self.health_label.clear()
        self._last_sound = 0
        self.level_history=[]
        if self.live_trace:
            self.live_trace.rootObject().setProperty("samples",[])
        self.rewind_btn.setVisible(bool(self.rewind.currentData()))
        self.rewind_btn.setText(f"Save last {self.rewind.currentData()}s")
        self.question.clear()
        self.nav_capture.setText("+ Record")
        if self._listener:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
        self._busy = True
        self.clock.stop()
        self.live_preview_clock.stop()
        self.hud.hide()
        self.session.running = False
        self._set_recording_ui(False)
        from time import monotonic
        self.save_started=monotonic()
        self._saving_time()
        self.save_timer.start()
        self.set_status("Stopping devices and saving the last captions…")
        session = self.session
        draft = self.manual_note.toPlainText().strip()

        def work() -> None:
            try:
                if draft:
                    session.moments.append(dict(kind="note", time=session.elapsed(), text=draft, screenshot=""))
                folder = session.stop()
                self.bridge.finished.emit(str(folder))
            except Exception as exc:
                self.bridge.error.emit(f"Could not finish the capture: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _saving_time(self):
        from time import monotonic
        if not self._busy or not self.session:
            self.save_timer.stop()
            return
        elapsed=_clock_label(int(monotonic()-self.save_started))
        self.nav_capture.setText("Saving · "+elapsed)
        self.process_elapsed.setText("Elapsed "+elapsed+"   ·   You can browse other recordings while this finishes.")

    def set_status(self, text: str) -> None:
        self.banner.setText(text)
        if hasattr(self, "record_banner") and self.session and self.session.running:
            self.record_banner.setText("Paused" if self.session.paused else "Recording")
        if hasattr(self, "process_steps") and self._busy:
            self.process_steps.setText(text)
        self.side_status.setText(self.side_status.fontMetrics().elidedText(text,Qt.ElideRight,180))
        self.side_status.setToolTip(text)
        if text and text!="Ready" and not self.session and self.isVisible():
            self.statusBar().showMessage(text,4500)
        self.tray.setToolTip(text)
        self._refresh_capture_summary()

    def set_caption_status(self, text: str) -> None:
        if hasattr(self, "live_status"):
            self.live_status.setText(text)

    def add_transcript(self, line: str) -> None:
        from .live_mind import parse_caption
        row = parse_caption(line)
        speaker = row["speaker"]
        same = not self.transcript.document().isEmpty() and getattr(self, "_caption_speaker", None) == speaker
        if same and row["time"] - self._caption_start < 14:
            cursor = self.transcript.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            cursor.insertText(" " + row["text"])
        else:
            cursor = self.transcript.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            if not self.transcript.document().isEmpty():
                cursor.insertBlock()
            cursor.insertText(line)
            self._caption_start = row["time"]
        bar = self.transcript.verticalScrollBar()
        if bar.maximum() - bar.value() < 65:
            bar.setValue(bar.maximum())
        self._caption_speaker = speaker
        if hasattr(self, "live_status"):
            self.live_status.setText("Live captions are updating.")

    def replace_transcript(self, payload) -> None:
        from html import escape
        from .live_mind import parse_caption

        if isinstance(payload, dict):
            lines = list(payload.get("lines") or [])
            uncertain = set(payload.get("uncertain",[]))
            draft_from = float(payload.get("draft_from") or 0)
        else:
            lines = [str(payload)]
            uncertain = set()
            draft_from = 0.0
        self._suggest_moment(lines,draft_from,uncertain)
        bar = self.transcript.verticalScrollBar()
        pos=bar.value()
        follow=bar.maximum()-pos<55
        self._caption_speaker = None
        self._caption_start = 0
        blocks: list[str] = []
        current_speaker = None
        current_start = 0
        current_parts: list[str] = []
        current_draft = False
        current_uncertain = False

        def flush() -> None:
            if not current_parts:
                return
            stamp = f"{int(current_start)//60:02d}:{int(current_start)%60:02d}"
            body = escape(" ".join(current_parts))
            label = escape(current_speaker or "Voice")
            color = ("#abc0b8" if current_draft else "#ecf3ef") if self.dark else ("#596b66" if current_draft else "#1c2927")
            suffix = " · draft" if current_draft else " · check wording" if current_uncertain else ""
            if current_uncertain:
                color = "#ffd391" if self.dark else "#93410d"
            blocks.append(
                f"<p style='margin:0 0 14px 0; color:{color};'><b>{label}</b> &nbsp; <small>{stamp}{suffix}</small><br>{body}</p>"
            )

        for line in lines:
            row = parse_caption(line)
            speaker = row["speaker"]
            draft = row["time"] + 0.01 >= draft_from
            check = row["time"] in uncertain
            same = current_uncertain == check and current_parts and current_speaker == speaker and row["time"] - current_start < 14 and current_draft == draft
            if same:
                current_parts.append(row["text"])
                continue
            flush()
            current_speaker = speaker
            current_start = row["time"]
            current_parts = [row["text"]]
            current_draft = draft
            current_uncertain = check
        flush()
        # Replace only the changed suffix so an earlier selection survives new speech.
        doc=self.transcript.document()
        previous=getattr(self,"_caption_blocks",[])
        shared=0
        if not doc.isEmpty() and doc.blockCount()==len(previous):
            for old,new in zip(previous,blocks):
                if old!=new:
                    break
                shared+=1
        if shared==0:
            self.transcript.setHtml("".join(blocks))
        elif shared<len(blocks) or shared<len(previous):
            from PySide6.QtGui import QTextCursor
            shared=min(shared,len(blocks)-1,len(previous)-1)
            cursor=QTextCursor(doc.findBlockByNumber(shared))
            cursor.beginEditBlock()
            cursor.movePosition(QTextCursor.End,QTextCursor.KeepAnchor)
            cursor.insertHtml("".join(blocks[shared:]))
            cursor.endEditBlock()
        self._caption_blocks=blocks
        bar = self.transcript.verticalScrollBar()
        bar.setValue(bar.maximum() if follow else pos)
        if hasattr(self, "live_status") and lines:
            if draft_from:
                self.live_status.setText("Draft lines update as speech continues.")
            else:
                self.live_status.setText("Listening · Checking the most recent words…")

    def add_shot(self, shot) -> None:
        stamp = f"{int(shot.time)//60:02d}:{int(shot.time)%60:02d}"
        item = QListWidgetItem(f"{stamp}  {shot.reason}")
        if shot.path and shot.path.exists():
            item.setIcon(QIcon(pixmap_from_path(shot.path)))
            item.setData(Qt.UserRole, str(shot.path))
        elif shot.image is not None:
            item.setIcon(QIcon(pixmap_from_image(shot.image)))
        self.shots.addItem(item)
        self.shots.scrollToBottom()
        self.shots.setCurrentItem(item)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._starting:
            event.ignore()
            self.statusBar().showMessage("Connecting devices. Stop the capture before closing.",4000)
            return
        if (self.session and self.session.running) or self._busy or self._exporting:
            event.ignore()
            self.hide()
            self.tray.showMessage(APP_NAME, "Momento is still working. Use the tray to open it again.")
            return
        self.hud.close()
        event.accept()

    def _stop_batch(self):
        if self.batch_cancel:
            self.batch_cancel.set()
            self.stop_batch.setEnabled(False)
            self.statusBar().showMessage("Finishing the current frame and keeping completed descriptions.",5000)

    def _display_jobs(self):
        if not self.job_status.isVisible():
            return
        from .inference import snapshot
        stats=snapshot()
        status=stats["task"] or "Idle"
        if stats["task"]:
            status+=f" · {stats['elapsed']:.0f}s"
        lines=[f"Speech decoders active · {stats['speech']}     Local AI · {status}",
               f"Last request · {stats['last']:.1f}s     Background requests deferred · {stats['skipped']}"]
        if stats["delay"]:
            lines.append(f"Passive analysis cooling down for {stats['delay']:.0f}s. Questions still work.")
        if self._exporting:
            lines.append("Export in progress")
        if self._busy:
            lines.append(self.side_status.toolTip())
        if self.batch_status:
            lines.append(self.batch_status)
        self.job_status.setText("\n".join(lines))
        self.stop_batch.setVisible(self.batch_cancel is not None)

    def _on_finished(self, folder: str) -> None:
        self.batch_cancel=None
        self.save_timer.stop()
        self.nav_capture.setText("+ Record")
        browsing=bool(self.session and self.pages.currentIndex()!=0)
        self.session = None
        self._busy = False
        self._set_recording_ui(False)
        self.refresh_windows()
        if not browsing:
            self._library_folder = None
        self._library_retranscribe = False
        if folder:
            self._schedule_expiry(Path(folder))
        if not browsing:
            self.library_search.clear()
            self.library_mode.setCurrentIndex(0)
        self.title_edit.clear()
        self.speaker_limit.setCurrentIndex(0)
        self.rewind.setCurrentIndex(0)
        self.capture_project.clear()
        self.capture_style.setCurrentText(self.settings["summary_style"])
        self.transcript.clear()
        self.shots.clear()
        if hasattr(self, "live_result"):
            self.live_result.clear()
        if folder:
            if not browsing:
                self._pending_selection = folder
                self._show_page(1)
            elif self.pages.currentIndex()==1 and self.library_stack.currentIndex()==0:
                self.refresh_library()
            from meetings.store import read_json
            meta = read_json(Path(folder) / "meeting.json")
            if meta.get("partial") or meta.get("interruption"):
                self.set_status("Needs attention. Review the saved transcript.")
                QMessageBox.warning(self, APP_NAME, "The capture was interrupted or transcription was incomplete. "
                                    + ("Replay audio is available." if meta.get("audio_kept") else "No replay audio remains."))
            else:
                audio = "Replay audio kept." if meta.get("audio_kept") else "Temporary audio deleted. Retranscribe needs a kept audio copy."
                shots = meta.get("screenshot_count") or 0
                words = meta.get("transcript_words") or 0
                self.set_status(f"Saved to Library. {words} words, {shots} screenshots. {audio}")
        else:
            self._show_page(0)
            self.set_status("Capture ended. Choose a window to start another one.")

    def _set_recording_ui(self, recording: bool) -> None:
        if recording:
            self.suggestion_seen.clear()
            self.suggested.hide()
            self.capture_stack.setCurrentIndex(1)
        elif self._busy and not getattr(self, "_library_retranscribe", False):
            self.capture_stack.setCurrentIndex(2)
        else:
            self.capture_stack.setCurrentIndex(0)
        self.start_btn.setEnabled(not recording and not self._busy)
        self.pause_btn.setEnabled(recording)
        self.mark_btn.setEnabled(recording and not (self.session and self.session.paused))
        self.shot_btn.setEnabled(recording and bool(self.session and self.session.grabber))
        self.shot_btn.setVisible(bool(self.session and self.session.grabber))
        self.stop_btn.setEnabled(recording)
        for button in getattr(self, "live_action_buttons", []):
            button.setEnabled(recording)
        self.include_shot.setVisible(bool(self.session and self.session.grabber))
        self.window_list.setEnabled(not recording and self._needs_window())
        self.title_edit.setEnabled(not recording)
        self.tray.setIcon(app_icon(recording))
        self.setWindowIcon(app_icon(recording))
        if recording:
            self.setWindowTitle(f"● RECORDING · {APP_NAME}")
        elif self._busy:
            self.setWindowTitle(f"Saving · {APP_NAME}")
        else:
            self.setWindowTitle(f"{APP_NAME} {APP_LINE}")
        if recording:
            self._show_page(0)
        elif self._busy and not getattr(self, "_library_retranscribe", False):
            self._show_page(0)
            self.hud.hide()
        else:
            self.timer_label.setText("00:00")
            self.mic_meter.setValue(0)
            self.app_meter.setValue(0)
            self.live_preview.setText("Waiting for the first frame.")
            self.live_preview.setPixmap(QPixmap())
            if hasattr(self, "live_preview_clock"):
                self.live_preview_clock.stop()
            self.hud.hide()

    def _tick(self) -> None:
        if not self.session or self._busy:
            return
        warning = self.session.recorder.health()
        if warning:
            self.live_status.setText(warning)
        if self.session.recorder.errors:
            self.stop_recording()
            return
        if self.session.grabber and self.session.grabber.closed:
            self.stop_recording()
            self.set_status("Selected window closed. Saving the capture.")
            return
        seconds = int(self.session.elapsed())
        stamp = f"{seconds // 60:02d}:{seconds % 60:02d}"
        self.nav_capture.setText("Paused" if self.session.paused else "● Recording")
        self.timer_label.setText(stamp)
        if self.settings["show_hud"] and self.session and self.session.running and not self._busy:
            self.hud.setVisible(not self.isActiveWindow())
        self.hud.clock.setText(stamp)
        self._refresh_context()
        mic, app = self.session.levels()
        from .companion import health
        peak = max(mic,app)
        if self.live_trace and not self.session.paused:
            self.level_history=(self.level_history+[peak])[-24:]
            self.live_trace.rootObject().setProperty("samples",[0.]*(24-len(self.level_history))+self.level_history)
        self.mark_btn.setEnabled(not self.session.paused)
        if peak >= .03 or self.session.paused:
            self._last_sound = seconds
        message, alert = health(self.session,warning,peak,seconds-getattr(self,"_last_sound",0))
        self.health_label.setText(message)
        self.health_label.setStyleSheet(("color:#ffd391" if self.dark else "color:#98420b") if alert else "")
        self.rewind_btn.setEnabled(not self.session.paused and seconds>=1)
        self.mic_meter.setValue(int(mic * 100))
        self.app_meter.setValue(int(app * 100))
        if (
            seconds >= 4
            and hasattr(self, "live_status")
            and self.transcript.document().isEmpty() and not self.session.paused and not warning
            and mic < 0.03
            and app < 0.03
        ):
            self.live_status.setText("No audio detected yet. Make sure the call or video is playing.")

    def _collect_settings(self) -> dict:
        data = dict(self.settings)
        if hasattr(self, "keep_audio"):
            data.update(
                {
                    "keep_audio": self.keep_audio.isChecked(),
                    "language": self.language.currentData(),
                    "show_hud": self.show_hud.isChecked(),
                    "live_captions": self.live_captions.isChecked(),
                    "speaker_labels": self.speaker_labels.isChecked(),
                    "write_notes": self.write_notes.isChecked(),
                    "read_screenshots": self.read_screenshots.isChecked(),
                    "describe_images": self.describe_images.isChecked(),
                    "live_device": self.live_device_box.currentData(),
                    "final_device": self.final_device_box.currentData(),
                    "live_ai": self.live_ai.isChecked() if hasattr(self, "live_ai") else self.settings.get("live_ai", True),
                    "capture_mic": self.source_mic.isChecked() if hasattr(self, "source_mic") else self.settings.get("capture_mic", True),
                    "capture_app": self.source_app.isChecked() if hasattr(self, "source_app") else self.settings.get("capture_app", True),
                    "capture_screen": self.source_screen.isChecked() if hasattr(self, "source_screen") else self.settings.get("capture_screen", True),
                    "auto_screenshots": self.source_shots.isChecked() if hasattr(self, "source_shots") else self.auto_shots.isChecked(),
                    "protect_library": self.protect_library.isChecked() if hasattr(self, "protect_library") else self.settings.get("protect_library", True),
                }
            )
        return data

    def _dictionary(self):
        from . import settings, captions, vault
        try:
            text,ok=QInputDialog.getMultiLineText(self,"Personal dictionary",
                "New recordings only. One exact phrase per line, for example  moment oh = Momento.\nOriginal wording remains in recording metadata.",settings.saved_vocabulary())
            if ok:
                captions.vocabulary(text)
                vault.write_bytes(settings.vocabulary_path(),text.encode(),protect=True)
                self.set_status("Personal dictionary saved for future recordings.")
        except Exception as exc:
            QMessageBox.warning(self,"Dictionary",str(exc))

    def _save_settings(self) -> None:
        previous_live = self.settings.get("live_device")
        letters = [edit.text().lower() for edit in self.shortcut_fields]
        if len(set(letters)) != 4 or not all(k.isascii() and k.isalpha() for k in letters):
            QMessageBox.warning(self, APP_NAME, "Choose four different letters for shortcuts.")
            return
        self.settings["shortcuts"] = letters
        self.settings["persist_vectors"] = self.persist_vectors.isChecked()
        self.settings["check_updates"] = self.auto_updates.isChecked()
        self.settings["offline"] = self.offline.isChecked()
        self.settings["temporary_audio"] = self.temporary_audio.isChecked()
        self.settings["note_focus"] = self.note_focus.text().strip()
        self.settings["smart_frames"] = self.smart_frames.isChecked()
        self.settings["summary_style"] = self.summary_style.currentText()
        self.capture_style.setCurrentText(self.settings["summary_style"])
        self._set_offline()
        self.source_shots.blockSignals(True)
        self.source_shots.setChecked(self.auto_shots.isChecked() and self.source_screen.isChecked())
        self.source_shots.blockSignals(False)
        self._remember_sources()
        self.settings = self._collect_settings()
        save_settings(self.settings)
        self._sync_capture_options()
        self._refresh_capture_summary()
        from meetings.transcribe import configure_devices

        configure_devices(self.settings["live_device"], self.settings["final_device"])
        if previous_live != self.settings["live_device"]:
            self._warmup_speech()
        self.set_status("Settings saved.")
        if self._return_to_guide:
            self._show_page(5)

    def _selected_library_folder(self) -> Path | None:
        item = self.library_list.currentItem()
        if self._busy:
            self.set_status("Wait for the current job to finish.")
            return None
        folder = Path(item.data(Qt.UserRole)) if item else None
        if folder and folder==self._exporting:
            self.statusBar().showMessage("This recording is being exported. Other recordings remain available.",4000)
            return None
        if folder and self.session and folder == self.session.folder:
            return None
        return folder

    def _show_library_item(self, current: QListWidgetItem | None, _previous=None) -> None:
        if not current:
            return
        self.library_list.setCurrentItem(current)
        folder = Path(current.data(Qt.UserRole))
        if folder==self._opening:
            return
        self._reader_ticket+=1
        ticket=self._reader_ticket
        if folder==self._library_folder:
            self._opening=None
            self._reset_opening_status()
            self.library_stack.setCurrentIndex(1)
            self._finish_memory_jump()
            return
        self._opening=folder
        self.library_stack.setCurrentIndex(0)
        self.library_count.setText("Opening…")
        self.statusBar().showMessage("Preparing transcript and timeline…  ·  Esc to cancel")
        def prepare():
            try:
                view=build_timeline(folder,persist=False)
                meta=view["meta"]
                if ticket!=self._reader_ticket:
                    return
                if not meta.get("notes_stale") and "highlights" not in meta:
                    from .insights import highlights
                    meta["highlights"]=highlights(view["segments"],meta.get("evidence",[]))
                error=""
            except Exception as exc:
                view,error=None,str(exc)
            try:
                self.bridge.reader_ready.emit(ticket,folder,view,error)
            except RuntimeError:
                pass
        threading.Thread(target=prepare,daemon=True).start()

    def _cancel_reader(self):
        if self._opening:
            self._reader_ticket+=1
            self._opening=None
            self._memory_jump=None
            self._reset_opening_status()

    def _reset_opening_status(self):
        self.statusBar().clearMessage()
        count=self.library_list.count()
        self.library_count.setText("1 capture" if count==1 else f"{count} captures")

    def _reader_ready(self,ticket,folder,view,error):
        if ticket!=self._reader_ticket or folder!=self._opening:
            return
        self._opening=None
        self._reset_opening_status()
        item=self.library_list.currentItem()
        if not item or Path(item.data(Qt.UserRole))!=folder:
            self._memory_jump=None
            return
        if view is None:
            self._memory_jump=None
            self.set_status("Cannot open recording. "+error)
            return
        self._render_library_view(folder,view)
        self._finish_memory_jump()

    def _finish_memory_jump(self):
        if getattr(self,"_memory_jump",None):
            folder,t=self._memory_jump
            self._memory_jump=None
            if folder==self._library_folder:
                self.library_find.clear()
                QTimer.singleShot(0,lambda:self._jump(t) if folder==self._library_folder and
                                  self.library_stack.currentIndex()==1 and self.pages.currentIndex()==1 else None)

    def _clear_library_view(self, message: str = "") -> None:
        if message:
            self.context_rail.hide()
            self.has_rail=False
            self._thumb_token += 1
        while self.library_layout.count():
            item = self.library_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
            elif item.layout():
                nested = item.layout()
                while nested.count():
                    child = nested.takeAt(0).widget()
                    if child:
                        child.hide()
                        child.deleteLater()
                nested.deleteLater()
        if message:
            empty = QLabel(message)
            empty.setObjectName("muted")
            empty.setWordWrap(True)
            self.library_layout.addWidget(empty)
            self.library_layout.addStretch(1)

    def _render_library_view(self, folder: Path, view=None) -> None:
        self._cancel_reader()
        if self._audio_player:
            self._audio_player.stop()
            self._audio_player.setSource(QUrl())
        self.seek_bar.hide()
        self.follow_playback.hide()
        try:
            if view is None:
                view = build_timeline(folder, persist=False)
        except Exception as exc:
            self._library_folder = None
            self.library_stack.setCurrentIndex(0)
            self.set_status(f"Cannot load this capture. {exc}")
            self._clear_library_view(f"Cannot load this capture. {exc}")
            return
        details = view["details"]
        self._library_folder = folder
        self._library_shots = view["shots"]
        self._library_view = view
        self._thumb_labels = {}
        self.guide_images={}
        self._thumb_token += 1
        token = self._thumb_token
        self._clear_library_view()
        self.library_stack.setCurrentIndex(1)
        self.library_preview.verticalScrollBar().setValue(0)
        title = QLabel(details["title"])
        title.setTextFormat(Qt.PlainText)
        title.setObjectName("pageTitle")
        title.setWordWrap(True)
        self.library_layout.addWidget(title)
        meta = " · ".join(
            part
            for part in (
                details.get("mode"),
                details.get("started"),
                details.get("duration"),
                details.get("app"),
                "1 frame" if details.get("screenshots")==1 else f"{details.get('screenshots') or 0} frames",
            )
            if part and part!="Unknown app"
        )
        meta_label = QLabel(meta)
        meta_label.setObjectName("muted")
        meta_label.setWordWrap(True)
        speakers = speaker_names(view["segments"])
        if speakers:
            meta_label.setText(meta+"  ·  "+str(len(speakers))+" speaker labels")
        tags = [t for t in view["meta"].get("tags",[]) if t.casefold()!="favorite"]
        if tags:
            meta_label.setTextFormat(Qt.PlainText)
            meta_label.setText(meta_label.text()+"  ·  "+", ".join(tags))
        self.library_layout.addWidget(meta_label)
        self.library_find = QLineEdit()
        self.library_find.setPlaceholderText("Find in transcript or screen text · Enter for next")
        self.library_find.textChanged.connect(self._filter_library_chapters)
        self.library_find.returnPressed.connect(self._next_match)
        self._match_index = -1

        if hasattr(self,"review_mode"):
            self.review_mode.deleteLater()
        self.review_mode = QComboBox(self.library_body)
        self.review_mode.addItems(["Transcript","Summary","Tutorial","Study cards","Moments"])
        self.review_mode.hide()
        tools=QHBoxLayout()
        self.review_buttons=[]
        for i in (0,1,4):
            b=control(self.review_mode.itemText(i),lambda _,i=i:self.review_mode.setCurrentIndex(i),"nav")
            b.setCheckable(True)
            self.review_buttons.append((i,b))
            tools.addWidget(b)
        tools.addWidget(self.library_find,1)
        self.library_find.setPlaceholderText("Find in recording")
        study=QPushButton("Learn")
        learning=QMenu(study)
        for i in (2,3):
            learning.addAction(self.review_mode.itemText(i),lambda _,i=i:self.review_mode.setCurrentIndex(i))
        study.setMenu(learning)
        tools.addWidget(study)
        self.learning_button=study
        self.library_layout.addLayout(tools)
        self._review_strip(view,folder)
        self.chapter_picker.clear()
        for topic in view["meta"].get("live_mind",{}).get("topics",[]):
            start=topic.get("start",0)
            self.chapter_picker.addItem(_clock_label(start)+"  "+topic.get("title","Chapter"),start)
        self.chapter_picker.setVisible(self.chapter_picker.count()>1)
        self._build_rail(view)
        from .insights import align
        align(view)
        self.empty_moments=QLabel("Mark a moment, add a note or save a frame to find it here.")
        self.library_layout.addWidget(self.empty_moments)
        self.guide_panels = {}
        self.guide_slot = self.library_layout.count()
        overview_start = self.library_layout.count()
        self._receipt(view)
        sections = view.get("sections") or {}
        summary_text = sections.get("summary") or view.get("summary") or ""
        if summary_text and not view["meta"].get("evidence"):
            summary = QLabel(summary_text)
            summary.setWordWrap(True)
            summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.library_layout.addWidget(summary)
        for label, key in (("Decisions", "decisions"), ("Action items", "actions"), ("Outline", "outline")):
            if view["meta"].get("evidence"):
                continue
            text = (sections.get(key) or "").strip()
            if not text:
                continue
            heading = QLabel(label)
            heading.setObjectName("cardTitle")
            body = QLabel(text)
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.library_layout.addWidget(heading)
            self.library_layout.addWidget(body)
        bookmarks = view.get("bookmarks") or []
        if bookmarks:
            marks = QLabel("Saved screenshots: " + ", ".join(_clock_label(shot.get("time") or 0) for shot in bookmarks))
            marks.setObjectName("muted")
            marks.setWordWrap(True)
            self.library_layout.addWidget(marks)
        for label, key in (("Important facts", "facts"), ("Reusable briefing", "briefing"), ("Personal or side talk", "personal")):
            if view["meta"].get("notes_engine", "").startswith("Simple notes") or view["meta"].get("evidence"):
                continue
            text = (sections.get(key) or "").strip()
            if not text:
                continue
            heading = QLabel(label)
            heading.setObjectName("cardTitle")
            body = QLabel(text)
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.library_layout.addWidget(heading)
            self.library_layout.addWidget(body)
        live_mind = view.get("live_mind") or {}
        topics = [] if view["meta"].get("notes_stale") else live_mind.get("topics") or []
        if topics:
            heading = QLabel("Chapters  ·  Select a time to jump")
            heading.setObjectName("cardTitle")
            self.library_layout.addWidget(heading)
            for topic in topics:
                card = QFrame()
                card.setObjectName("speechCard")
                card_layout = QVBoxLayout(card)
                title = QPushButton(_clock_label(topic.get("start", 0)) + "   " + str(topic.get("title") or "Chapter"))
                title.clicked.connect(lambda _=False, t=topic.get("start", 0): self._jump(t))
                card_layout.addWidget(title, alignment=Qt.AlignLeft)
                summary = topic.get("ai_summary") or topic.get("brief") or topic.get("summary") or ""
                if summary:
                    body = QLabel(summary)
                    body.setTextFormat(Qt.PlainText)
                    body.setWordWrap(True)
                    body.setTextInteractionFlags(Qt.TextSelectableByMouse)
                    card_layout.addWidget(body)
                self.library_layout.addWidget(card)
        moments = view.get("moments") or []
        if moments:
            heading = QLabel("Marked moments")
            heading.setObjectName("cardTitle")
            self.library_layout.addWidget(heading)
            for item in moments:
                card = QFrame()
                card.setObjectName("speechCard")
                card_layout = QVBoxLayout(card)
                stamp = QLabel(f"{_clock_label(item.get('time') or 0)} · {item.get('kind') or 'moment'}")
                stamp.setObjectName("muted")
                body = QLabel(str(item.get("text") or ""))
                body.setTextFormat(Qt.PlainText)
                body.setWordWrap(True)
                body.setTextInteractionFlags(Qt.TextSelectableByMouse)
                copy = QPushButton("Copy moment")
                copy.clicked.connect(lambda _=False, t=str(item.get("text") or ""): self._copy_text(t))
                card_layout.addWidget(stamp)
                card_layout.addWidget(body)
                card_layout.addWidget(copy, alignment=Qt.AlignLeft)
                self.library_layout.addWidget(card)
        self.overview_widgets = [self.library_layout.itemAt(i).widget() for i in range(overview_start,self.library_layout.count())]
        audio = kept_audio_path(folder)
        if hasattr(self, "play_btn"): 
            self.play_btn.setVisible(audio is not None)
            self.play_btn.setEnabled(audio is not None)
            self.play_btn.setText("Play audio" if audio is not None else "No audio kept")
        self.redo_btn.setEnabled(audio is not None)
        if any(segment.get("estimated") for segment in view["segments"]):
            estimate = QLabel("Times on this older capture are estimated.")
            estimate.setObjectName("muted")
            self.library_layout.addWidget(estimate)
        if not view["chapters"]:
            empty = QLabel("Nothing was saved for this capture.")
            empty.setObjectName("muted")
            self.library_layout.addWidget(empty)
        self._shot_number={shot["file"]:i+1 for i,shot in enumerate(view["shots"])}
        self.inline_frames=[]
        self._chapter_widgets=[]
        self._chapter_starts=[c["start"] for c in view["chapters"]]
        self._page_keys=None
        self._page_number=0
        self._filter_text=None
        self._page_size=12
        self._page_container=QWidget()
        self._page_layout=QVBoxLayout(self._page_container)
        self._page_layout.setContentsMargins(0,0,0,0)
        from .design import continuous_reader
        self.reader=continuous_reader(self,view["chapters"]) if len(self._chapter_starts)>12 else None
        self.page_choice=QCheckBox("Pages")
        self.page_choice.toggled.connect(lambda:self._review_section(self.review_mode.currentIndex()))
        tools.addWidget(self.page_choice)
        self.library_layout.addWidget(self._page_container)
        if self.reader:
            self.library_layout.addWidget(self.reader,1)
        else:
            self.library_layout.addStretch(1)
        self.review_mode.currentIndexChanged.connect(self._review_section)
        default = {"Screen review":2,"Lecture":3}.get(view["meta"].get("mode"),0)
        if default:
            from .memory import guide
            if not guide(view,default==3):
                default = 0
        self.review_mode.setCurrentIndex(default if view["chapters"] else 1)
        self._review_section(self.review_mode.currentIndex())
        self._load_library_thumbs(token, view["shots"])

    def _review_section(self,index):
        for i,button in self.review_buttons:
            button.setChecked(i==index)
        self.learning_button.setText(self.review_mode.itemText(index) if index in (2,3) else "Learn")
        if index==1 and self._load_related:
            self._load_related()
            self._load_related=None
        self.related_panel.setVisible(index==1 and self.related_layout.count()>0)
        self.empty_moments.setVisible(index==4 and self.strip is None)
        if index in (2,3) and index not in self.guide_panels:
            from .explore import guide_panel
            panel = guide_panel(self,self._library_view,index==3)
            self.guide_panels[index] = panel
            self.library_layout.insertWidget(self.guide_slot,panel)
        for i,panel in self.guide_panels.items():
            panel.setVisible(index==i)
        if self.strip is not None:
            self.strip.setVisible(index==4)
            self.timeline_header.setVisible(index==4)
        self.library_preview.verticalScrollBar().setValue(0)
        for widget in self.overview_widgets:
            if widget:
                widget.setVisible(index==1)
        self.library_find.setVisible(index==0)
        self._rail_visibility()
        self.page_choice.setVisible(index==0 and self.reader is not None)
        if self.reader:
            self.reader.setVisible(index==0 and self._continuous())
        self._page_container.setVisible(index==0 and not self._continuous())
        if index:
            self.pager.hide()
        else:
            self._filter_library_chapters(self.library_find.text())

    def _chapter_card(self, chapter: dict, shot_number: dict, shot_total: int, reuse=None) -> QWidget:
        runs=[]
        for segment in chapter.get("speech",[]):
            name=segment.get("speaker") or "Voice"
            if segment.get("review_voice"):
                name+=" · check voice"
            if runs and runs[-1][0]==name:
                runs[-1][1]+=" "+segment.get("text","")
            else:
                runs.append([name,segment.get("text",""),segment.get("start",chapter["start"])])
        if (reuse is not None and runs and len(runs)==len(reuse.turns)
                and not chapter.get("shots") and not reuse.has_frames):
            for (name,text,seconds),(speaker,stamp,body) in zip(runs,reuse.turns):
                speaker.setText(name)
                stamp.setText(_clock_label(seconds))
                stamp.seconds=seconds
                body.setText(text)
            if reuse.property("playing"):
                reuse.setProperty("playing",False)
                reuse.style().unpolish(reuse)
                reuse.style().polish(reuse)
            return reuse
        card = QFrame()
        card.setObjectName("speechCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(4, 4, 8, 8)
        start = _clock_label(chapter.get("start") or 0)
        card.turns=[]
        card.has_frames=bool(chapter.get("shots"))
        if not runs:
            layout.addWidget(control(start,lambda:self._jump(chapter["start"])),alignment=Qt.AlignLeft)
        for name,text,seconds in runs:
            speaker=control(name,self._edit_library_transcript)
            speaker.setToolTip("Edit speaker names or correct this transcript")
            line=QHBoxLayout()
            line.addWidget(speaker)
            stamp=QPushButton(_clock_label(seconds))
            stamp.setObjectName("link")
            stamp.seconds=seconds
            stamp.clicked.connect(lambda _,b=stamp:self._jump(b.seconds))
            line.addWidget(stamp)
            line.addStretch()
            layout.addLayout(line)
            body=QLabel(text)
            body.setTextFormat(Qt.PlainText)
            body.setObjectName("reading")
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(body)
            card.turns.append((speaker,stamp,body))
        shots = chapter.get("shots") or []
        if shots:
            flow = FlowLayout(spacing=8)
            for shot in shots:
                frame=self._shot_card(shot, shot_number.get(shot["file"], 0), shot_total)
                if shot_number.get(shot["file"])==1:
                    self.inline_frames.append(frame)
                flow.addWidget(frame)
            layout.addLayout(flow)
        return card

    def _shot_card(self, shot: dict, number: int, total: int) -> QWidget:
        card = QFrame()
        card.setObjectName("shotCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        thumb = QLabel()
        thumb.setFixedSize(120, 68)
        thumb.setAlignment(Qt.AlignCenter)
        thumb.setObjectName("preview")
        entry=self.strip_icons.get(str(shot["path"]))
        if entry and not entry.icon().isNull():
            thumb.setPixmap(entry.icon().pixmap(120,68))
        else:
            thumb.setText("…")
        self._thumb_labels.setdefault(str(shot["path"]), []).append(thumb)
        thumb.setCursor(Qt.PointingHandCursor)
        stamp = _clock_label(shot.get("time") or 0)
        caption = QLabel(f"{number} · {stamp}")
        caption.setObjectName("muted")
        layout.addWidget(thumb)
        layout.addWidget(caption)
        ocr = (shot.get("ocr") or "").strip()
        description = shot.get("description", "").strip()
        if description:
            snippet = QLabel(description)
            snippet.setTextFormat(Qt.PlainText)
            snippet.setMaximumWidth(195)
            snippet.setObjectName("muted")
            snippet.setWordWrap(True)
            layout.addWidget(snippet)
        index = max(0, number - 1)
        card.mousePressEvent = lambda _event, i=index: self._open_library_shot(i)
        thumb.mousePressEvent = lambda _event, i=index: self._open_library_shot(i)
        tip = f"{number} of {total} · {stamp} · {shot_reason(shot.get('reason') or '')}"
        if shot.get("speech"):
            tip += f"\n{shot.get('speech')}"
        if ocr:
            tip += f"\n{ocr[:240]}"
        card.setToolTip(tip)
        return card

    def _open_library_shot(self, index: int) -> None:
        shots = getattr(self, "_library_shots", [])
        if not shots:
            return
        index = max(0, min(index, len(shots) - 1))
        dialog = QDialog(self)
        dialog.resize(980, 640)
        layout = QVBoxLayout(dialog)
        image = QLabel()
        image.setAlignment(Qt.AlignCenter)
        caption = QLabel()
        caption.setObjectName("muted")
        buttons = QHBoxLayout()
        previous = QPushButton("Previous")
        nxt = QPushButton("Next")
        buttons.addWidget(previous)
        buttons.addStretch(1)
        describe = QPushButton("Describe this image with local AI")
        def analyze():
            filename = shots[dialog._index]["file"]
            dialog.accept()
            self._describe_shots(filename)
        describe.clicked.connect(analyze)
        buttons.addWidget(describe)
        buttons.addWidget(nxt)
        compare = QCheckBox("Compare with previous frame")
        buttons.insertWidget(1,compare)
        before = QLabel()
        before.setAlignment(Qt.AlignCenter)
        frames = QHBoxLayout()
        frames.addWidget(before,1)
        frames.addWidget(image,1)
        layout.addLayout(frames,1)
        layout.addWidget(caption)
        layout.addLayout(buttons)

        def show(current: int) -> None:
            shot = shots[current]
            stamp = _clock_label(shot.get("time") or 0)
            dialog.setWindowTitle(f"Screenshot {current + 1} of {len(shots)}")
            pix = pixmap_from_path(shot["path"])
            compare.setEnabled(current>0)
            paired = current>0 and compare.isChecked()
            before.setVisible(paired)
            if paired:
                prior=shots[current-1]
                before.setPixmap(pixmap_from_path(prior["path"]).scaled(450,520,Qt.KeepAspectRatio,Qt.SmoothTransformation))
                stamp=_clock_label(prior.get("time") or 0)+"  →  "+stamp
            image.setPixmap(pix.scaled(450 if paired else 920, 520, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            extra = shot.get("description") or shot.get("speech") or shot.get("ocr") or ""
            caption.setTextFormat(Qt.PlainText)
            caption.setText(
                f"{current + 1} of {len(shots)}  ·  {stamp}  ·  {shot_reason(shot.get('reason') or '')}"
                + (f"\n{extra[:280]}" if extra else "")
            )
            caption.setWordWrap(True)
            describe.setVisible(not shot.get("description") and not self.session and not self._busy)
            previous.setEnabled(current > 0)
            nxt.setEnabled(current < len(shots) - 1)
            dialog._index = current

        compare.toggled.connect(lambda: show(dialog._index))
        previous.clicked.connect(lambda: show(dialog._index - 1))
        nxt.clicked.connect(lambda: show(dialog._index + 1))

        def on_key(event) -> None:
            if event.key() == Qt.Key_Left and dialog._index > 0:
                show(dialog._index - 1)
            elif event.key() == Qt.Key_Right and dialog._index < len(shots) - 1:
                show(dialog._index + 1)
            else:
                QDialog.keyPressEvent(dialog, event)

        dialog.keyPressEvent = on_key
        show(index)
        dialog.exec()

    def _load_library_thumbs(self, token: int, shots: list[dict]) -> None:
        paths = [Path(shot["path"]) for shot in shots]
        folder = self._library_folder

        def work() -> None:
            for path in paths:
                if token != self._thumb_token:
                    return
                current = path if path.exists() else path.with_suffix(".jpg")
                try:
                    from .vault import read_bytes
                    thumb = QImage.fromData(read_bytes(ensure_thumb(current)))
                except Exception:
                    continue
                try:
                    self.bridge.thumb.emit(token,str(path),thumb)
                except RuntimeError:
                    return

        threading.Thread(target=work, daemon=True).start()

    def _apply_thumb(self, token: int, source: str, thumb: QImage) -> None:
        if token != self._thumb_token:
            return
        pix = QPixmap.fromImage(thumb)
        if pix.isNull():
            return
        if self._library_shots and self.frame_index>=0 and source==str(self._library_shots[self.frame_index]["path"]):
            self.rail_image.setPixmap(pix.scaled(self.rail_image.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
        if source in self.strip_icons:
            self.strip_icons[source].setIcon(QIcon(pix))
        for label in self._thumb_labels.get(source, [])+self.guide_images.get(source,[]):
            label.setText("")
            label.setPixmap(pix.scaled(label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _library_matches(self, query: str) -> list[tuple]:
        needle = query.strip().lower()
        matches = []
        if not needle:
            return matches
        for card, chapter in enumerate(self._library_view["chapters"]):
            for t,kind,text in chapter.get("annotations",[]):
                if needle in text.lower():
                    matches.append((card,t,text))
            for segment in chapter.get("speech") or []:
                text = f"{segment.get('speaker') or ''} {segment.get('text') or ''}".strip()
                if needle in text.lower():
                    matches.append((card, float(segment.get("start") or segment.get("time") or 0), text))
            for shot in chapter.get("shots") or []:
                blob = f"{shot.get('description') or ''} {shot.get('ocr') or ''} {shot.get('speech') or ''}"
                if needle in blob.lower():
                    matches.append((card, float(shot.get("time") or 0), blob.strip()[:180]))
        return matches

    def _next_match(self):
        if not self._matches:
            return
        self._match_index=(self._match_index+1)%len(self._matches)
        key,stamp,snippet=self._matches[self._match_index]
        self._reveal_chapter(key)
        self._jump(stamp)
        self.set_status(f"Match {self._match_index+1} of {len(self._matches)} · {_clock_label(stamp)} · {snippet[:90]}")

    def _continuous(self):
        return self.reader is not None and not self.page_choice.isChecked()

    def _filter_library_chapters(self,query):
        needle=query.strip().lower()
        if needle!=self._filter_text:
            self._filter_text=needle
            self._match_index=-1
            self._matches=self._library_matches(needle)
            self._filtered_keys=(list(dict.fromkeys(k for k,_,_ in self._matches))
                                 if needle else list(range(len(self._chapter_starts))))
            self._page_number=0
        if self._continuous():
            self.pager.setVisible(bool(needle))
            self.previous_part.hide()
            self.next_part.hide()
            self.page_range.setText(f"{len(self._matches)} results")
            self.reader.rows.keys=self._filtered_keys
            root=self.reader.rootObject()
            root.setProperty("total",len(self._filtered_keys))
            root.refresh()
            return
        self.previous_part.show()
        self.next_part.show()
        self._show_part(self._page_number)

    def _turn_page(self,step):
        if self._audio_player and self._audio_player.isPlaying():
            self.follow_playback.setChecked(False)
        self._show_part(self._page_number+step)
        self.library_preview.verticalScrollBar().setValue(0)

    def _reveal_chapter(self,key):
        if key not in self._filtered_keys:
            self.library_find.clear()
        if self._continuous():
            self.reader.rootObject().reveal(self._filtered_keys.index(key))
            return
        if key not in self._page_keys:
            self._show_part(self._filtered_keys.index(key)//self._page_size)
        card=self._chapter_widgets[self._page_keys.index(key)][0]
        self.library_preview.ensureWidgetVisible(card)
        QTimer.singleShot(0,lambda: self.library_preview.ensureWidgetVisible(card)
                          if any(c is card for c,_ in self._chapter_widgets) else None)

    def _show_part(self,number):
        # Keep the search index for the entire timeline, but bound the Qt widget tree.
        total=len(self._filtered_keys)
        last=max(0,(total-1)//self._page_size)
        self._page_number=max(0,min(last,number))
        start=self._page_number*self._page_size
        keys=self._filtered_keys[start:start+self._page_size]
        chapters=self._library_view["chapters"]
        self.pager.setVisible(bool(last or self._filter_text))
        self.previous_part.setEnabled(start>0)
        self.next_part.setEnabled(self._page_number<last)
        caption="No matches"
        if keys:
            caption=_clock_label(chapters[keys[0]]["start"])+" – "+_clock_label(chapters[keys[-1]]["end"])
            if last:
                caption+=f"    ·    Part {self._page_number+1} of {last+1}"
            if self._filter_text:
                caption+=f"    ·    {len(self._matches)} matches"
        self.page_range.setText(caption)
        if keys==self._page_keys:
            return
        previous=self._chapter_widgets
        self._page_keys=keys
        self._chapter_widgets=[]
        self.inline_frames=[]
        self._thumb_labels={}
        for i,key in enumerate(keys):
            chapter=chapters[key]
            old=previous[i][0] if i<len(previous) else None
            card=self._chapter_card(chapter,self._shot_number,len(self._library_shots),old)
            self._chapter_widgets.append((card,chapter))
            if card is not old:
                if old is not None:
                    self._page_layout.removeWidget(old)
                    old.hide()
                    old.deleteLater()
                self._page_layout.insertWidget(i,card)
        for card,_ in previous[len(keys):]:
            self._page_layout.removeWidget(card)
            card.hide()
            card.deleteLater()
        self._rail_visibility()

    def _edit_library_transcript(self) -> None:
        folder = self._selected_library_folder()
        if not folder:
            return
        segments = load_capture_segments(folder)
        if not segments:
            self.set_status("No transcript to edit.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit transcript")
        dialog.resize(760, 640)
        layout = QVBoxLayout(dialog)
        rename_row = QHBoxLayout()
        speaker_box = QComboBox()
        for name in speaker_names(segments):
            speaker_box.addItem(name)
        new_name = QLineEdit()
        new_name.setPlaceholderText("New speaker name")
        rename_btn = QPushButton("Rename speaker")
        merge_box = QComboBox()
        for name in speaker_names(segments):
            merge_box.addItem(name)
        merge_btn = QPushButton("Merge into selected")
        rename_row.addWidget(speaker_box)
        rename_row.addWidget(new_name, 1)
        rename_row.addWidget(rename_btn)
        rename_row.addWidget(merge_box)
        rename_row.addWidget(merge_btn)
        layout.addLayout(rename_row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        rows = QVBoxLayout(body)
        editors: list[tuple[dict, QComboBox, QTextEdit]] = []
        names = speaker_names(segments) or ["Speaker 1"]
        for segment in segments:
            card = QFrame()
            card.setObjectName("speechCard")
            card_layout = QVBoxLayout(card)
            head = QHBoxLayout()
            stamp = QLabel(_clock_label(segment.get("start") or 0))
            stamp.setObjectName("muted")
            speaker = QComboBox()
            speaker.setEditable(True)
            for name in names:
                speaker.addItem(name)
            current = str(segment.get("speaker") or "")
            if current and speaker.findText(current) < 0:
                speaker.addItem(current)
            speaker.setCurrentText(current)
            head.addWidget(stamp)
            head.addWidget(speaker, 1)
            text = QTextEdit()
            text.setPlainText(str(segment.get("text") or ""))
            text.setFixedHeight(72)
            card_layout.addLayout(head)
            card_layout.addWidget(text)
            rows.addWidget(card)
            editors.append((segment, speaker, text))
        rows.addStretch(1)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        buttons = QHBoxLayout()
        save = QPushButton("Save")
        save.setObjectName("primary")
        cancel = QPushButton("Cancel")
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        def change_name(target):
            old = speaker_box.currentText()
            target = target.strip()
            if old and target:
                for _, speaker, _ in editors:
                    if speaker.currentText() == old:
                        speaker.setCurrentText(target)
                    elif speaker.currentText() == f"You and {old}":
                        speaker.setCurrentText(f"You and {target}")
                if speaker_box.findText(target) < 0:
                    speaker_box.addItem(target)
                    merge_box.addItem(target)

        def do_save() -> None:
            updated = []
            for segment, speaker, text in editors:
                row = dict(segment)
                row["speaker"] = speaker.currentText().strip()
                row["text"] = text.toPlainText().strip()
                updated.append(row)
            try:
                save_capture_segments(folder, updated)
            except Exception as exc:
                QMessageBox.warning(dialog, APP_NAME, str(exc))
                return
            dialog.accept()
            self._library_folder = None
            self._render_library_view(folder)
            self.refresh_library()
            self.set_status("Transcript saved.")

        rename_btn.clicked.connect(lambda: change_name(new_name.text()))
        merge_btn.clicked.connect(lambda: change_name(merge_box.currentText()))
        save.clicked.connect(do_save)
        cancel.clicked.connect(dialog.reject)
        dialog.exec()

    def _play_library_audio(self) -> None:
        folder = self._selected_library_folder()
        if not folder:
            return
        path = kept_audio_path(folder)
        if path is None:
            self.set_status("This capture has no audio kept.")
            return
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        except Exception:
            open_folder(path)
            return
        if self._audio_player is None:
            self._audio_player = QMediaPlayer(self)
            self._audio_output = QAudioOutput(self)
            self._audio_player.setAudioOutput(self._audio_output)
            self._audio_player.positionChanged.connect(self._position)
            self._audio_player.durationChanged.connect(self.seek_bar.setMaximum)
            self._audio_player.playbackStateChanged.connect(self._play_state)
        if self._audio_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._audio_player.pause()
            self.play_btn.setText("Play audio")
            return
        self.follow_playback.show()
        self.seek_bar.show()
        if self._audio_player.source() != QUrl.fromLocalFile(str(path)):
            self._audio_player.setSource(QUrl.fromLocalFile(str(path)))
        self._audio_player.play()
        self.play_btn.setText("Pause")
        self.set_status(f"Playing {path.name}")

    def _retranscribe_library_item(self) -> None:
        folder = self._selected_library_folder()
        if not folder:
            return
        if kept_audio_path(folder) is None:
            self.set_status("Keep audio on the next capture if you want to transcribe again.")
            return
        if self.session or self._busy or self._check_busy:
            self.set_status("Stop the current capture first.")
            return
        self._busy = True
        self._library_retranscribe = True
        self.set_status("Preparing a separate transcript…")
        self._run_job(lambda: self.bridge.candidate.emit(str(folder), retranscribe_capture(
            folder, on_status=self.bridge.status.emit, preview=True)))

    def _export_library_item(self) -> None:
        if self._exporting:
            self.statusBar().showMessage("An export is already in progress.",3500)
            return
        folder = self._selected_library_folder()
        if not folder:
            return
        self._save_export(folder)

    def _copy_text(self, text: str) -> None:
        if not text.strip():
            return
        QApplication.clipboard().setText(text)
        self.set_status("Copied.")

    def _select_library_folder(self, folder: Path) -> None:
        for index in range(self.library_list.count()):
            item = self.library_list.item(index)
            if item and Path(item.data(Qt.UserRole)) == folder:
                self.library_list.setCurrentItem(item)
                return

    def _refresh_reminders(self) -> None:
        if not hasattr(self, "reminders_label"):
            return
        from meetings.moments import load_reminders

        rows = [row for row in load_reminders() if not row.get("done")][:3]
        if not rows:
            self.reminders_label.hide()
            self.reminders_label.clear()
            return
        text = "Reminders: " + " · ".join(str(item.get("text") or "Untitled").splitlines()[0][:80] for item in rows)
        self.reminders_label.setText(text)
        self.reminders_label.show()

    def _copy_library_briefing(self) -> None:
        folder = self._selected_library_folder()
        if not folder:
            return
        view = build_timeline(folder, persist=False)
        sections = view.get("sections") or {}
        text = (sections.get("briefing") or sections.get("facts") or sections.get("summary") or "").strip()
        if not text:
            notes_path = folder / "notes.md"
            from meetings.store import read_text

            text = read_text(notes_path) if notes_path.exists() else ""
        if not text.strip():
            self.set_status("No briefing to copy.")
            return
        QApplication.clipboard().setText(text)
        self.set_status("Briefing copied.")

    def _copy_library_transcript(self) -> None:
        folder = self._selected_library_folder()
        if not folder:
            return
        path = folder / "transcript.txt"
        from meetings.store import read_text

        text = read_text(path) if path.exists() else ""
        if not text.strip():
            self.set_status("No transcript to copy.")
            return
        QApplication.clipboard().setText(text)
        self.set_status("Transcript copied.")

    def _rename_library_item(self) -> None:
        folder = self._selected_library_folder()
        if not folder:
            return
        current = folder.name
        item = self.library_list.currentItem()
        if item:
            current = item.text().splitlines()[0].removeprefix("★ ")
        title, ok = QInputDialog.getText(self, APP_NAME, "Title", text=current)
        if not ok:
            return
        try:
            rename_meeting(folder, title)
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return
        self._library_folder = None
        self.refresh_library()
        self.set_status("Renamed.")

    def _open_library_notes(self) -> None:
        folder = self._selected_library_folder()
        if not folder:
            return
        notes_path = folder / "notes.md"
        from meetings.store import read_text
        from meetings.notes import render_notes_html
        from meetings.vault import read_bytes

        markdown = read_text(notes_path) if notes_path.exists() else ""
        view = folder / "_view"
        view.mkdir(exist_ok=True)
        shots_dir = view / "screenshots"
        shots_dir.mkdir(exist_ok=True)
        source_shots = folder / "screenshots"
        if source_shots.exists():
            for shot in source_shots.iterdir():
                if shot.is_file() and shot.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                    (shots_dir / shot.name).write_bytes(read_bytes(shot))
        html = view / "notes.html"
        html.write_text(render_notes_html(folder, markdown), encoding="utf-8")
        open_folder(html if html.exists() else folder)

    def _open_library_folder(self) -> None:
        folder = self._selected_library_folder()
        if folder:
            open_folder(folder)

    def _delete_library_item(self) -> None:
        folder = self._selected_library_folder()
        if not folder:
            return
        title = folder.name
        item = self.library_list.currentItem()
        if item:
            title = item.text().splitlines()[0]
        answer = QMessageBox.question(
            self,
            APP_NAME,
            f"Move {title} and its audio, images and revisions to Trash? Separate exports and reminders remain.",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            from meetings.catalog import forget
            if self._audio_player:
                self._audio_player.stop()
                self._audio_player.setSource(QUrl())
            forget(folder.name)
            delete_meeting(folder)
            self._schedule_expiry()
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, f"Could not delete the capture:\n{exc}")
            return
        self.refresh_library()
        self.set_status("Moved to Trash.")

    def _toggle_more_options(self, opened: bool) -> None:
        self.more_panel.setVisible(opened)
        self.more_btn.setArrowType(Qt.DownArrow if opened else Qt.RightArrow)
        self.more_btn.setText("Hide capture options" if opened else "Capture options")

    def _remember_sources(self):
        presets = dict(self.settings["source_presets"])
        presets[self.mode] = [w.isChecked() for w in (self.source_mic, self.source_app, self.source_screen, self.source_shots)]
        self.settings["source_presets"] = presets

    def _save_capture_options(self) -> None:
        self.settings["keep_audio"] = self.capture_keep_audio.isChecked()
        self.settings["auto_screenshots"] = self.source_shots.isChecked()
        self.settings["capture_mic"] = self.source_mic.isChecked()
        self.settings["capture_app"] = self.source_app.isChecked()
        self.settings["capture_screen"] = self.source_screen.isChecked()
        self.settings["language"] = self.capture_language.currentData()
        self.settings["show_hud"] = self.capture_hud.isChecked()
        self.settings["live_ai"] = self.capture_ai.isChecked()
        if not self.settings["capture_screen"]:
            self.settings["auto_screenshots"] = False
            self.source_shots.blockSignals(True)
            self.source_shots.setChecked(False)
            self.source_shots.blockSignals(False)
        self._remember_sources()
        save_settings(self.settings)
        if hasattr(self, "keep_audio"):
            self.keep_audio.setChecked(self.settings["keep_audio"])
            self.auto_shots.setChecked(self.settings["auto_screenshots"])
            self.show_hud.setChecked(self.settings["show_hud"])
            self.language.setCurrentIndex(max(0, self.language.findData(self.settings["language"])))
            if hasattr(self, "live_ai"):
                self.live_ai.setChecked(self.settings["live_ai"])
        self._sync_source_ui()
        self._refresh_capture_summary()

    def _sync_capture_options(self) -> None:
        if not hasattr(self, "source_mic"):
            return
        self.source_mic.setChecked(self.settings.get("capture_mic", True))
        self.source_app.setChecked(self.settings.get("capture_app", True))
        self.source_screen.setChecked(self.settings.get("capture_screen", True))
        self.source_shots.setChecked(self.settings["auto_screenshots"])
        controls = [self.capture_keep_audio, self.capture_hud, self.capture_ai, self.capture_language]
        for control in controls:
            control.blockSignals(True)
        self.capture_keep_audio.setChecked(self.settings["keep_audio"])
        self.capture_hud.setChecked(self.settings["show_hud"])
        self.capture_ai.setChecked(self.settings.get("live_ai", True))
        self.capture_language.setCurrentIndex(max(0, self.capture_language.findData(self.settings["language"])))
        for control in controls:
            control.blockSignals(False)
        self._sync_source_ui()

    def _needs_window(self) -> bool:
        return bool(self.settings.get("capture_app", True) or self.settings.get("capture_screen", True))

    def _sync_source_ui(self) -> None:
        need_window = self._needs_window()
        self.window_list.setEnabled(need_window and not self.session)
        self.window_filter.setEnabled(need_window)
        self.window_list.setVisible(need_window)
        self.window_filter.setVisible(need_window)
        self.refresh_btn.setVisible(need_window)
        self.source_shots.setEnabled(self.source_screen.isChecked())
        self.screen_context.setEnabled(self.source_screen.isChecked())
        if hasattr(self,"speaker_limit"):
            self.speaker_limit.setEnabled(self.source_app.isChecked() and self.settings.get("speaker_labels",True))
        if not self.source_screen.isChecked():
            self.screen_context.setChecked(False)
        self.preflight_display.hide()
        if hasattr(self, "setup_splitter"):
            self.setup_preview_card.setVisible(self.source_screen.isChecked())
            self.setup_splitter.setVisible(need_window)
            self.setup_splitter.setMaximumHeight(16777215 if need_window else 0)

    def _usage_details(self):
        from .guidance import details, show_activity
        if self.session:
            show_activity(self)
            return
        options=dict(self.settings)
        options.update(screen_context=self.screen_context.isChecked(),
            rewind=self.rewind.currentData(), temporary_audio=options["temporary_audio"] and not options["keep_audio"],
            expected_speakers=self.speaker_limit.currentData(),
            match_voices=self.source_app.isChecked() and options["speaker_labels"] and
            self.match_voices.isChecked() and self.speaker_limit.currentData()!=1)
        QMessageBox.information(self,"Before you record",details(options))

    def _refresh_capture_summary(self) -> None:
        if not hasattr(self, "capture_summary") or not hasattr(self, "window_list"):
            return
        window = self._selected_window()
        bits = []
        if self.settings.get("capture_mic", True):
            bits.append("Microphone")
        if self.settings.get("capture_app", True):
            bits.append("App audio")
        privacy = "Keep replay audio" if self.settings["keep_audio"] else "24-hour recovery" if self.settings["temporary_audio"] else "Delete audio after processing"
        live = "Captions off" if not self.settings.get("live_captions", True) else "Live captions on"
        mode = self._active_mode()
        if self.mode == "Auto":
            self.mode_hint.setText(f"Auto selected {mode}. Sources stay as shown. Choose a preset to override.")
        from .guidance import sources
        self.capture_summary.setText(sources([b.isChecked() for b in (self.source_mic,self.source_app,self.source_screen,self.source_shots)]))
        self.banner.setText("Select audio" if not bits else "Select a window" if self._needs_window() and not window else "Ready to review")
        if hasattr(self, "start_btn") and not self.session and not self._busy:
            available = bool(bits) and (not self._needs_window() or window is not None)
            self.start_btn.setEnabled(available)
            self.start_btn.setText("Start capture" if available else "Choose a window" if bits else "Select an audio source")
        if hasattr(self, "plan_detail"):
            ai=[]
            if self.settings["live_captions"] and self.capture_ai.isChecked():
                ai.append("live summaries")
            if self.screen_context.isChecked() and self.source_screen.isChecked():
                ai.append("screen context")
            if self.settings["write_notes"]:
                ai.append("notes")
            if self.settings["describe_images"] and self.source_screen.isChecked():
                ai.append("image descriptions")
            self.plan_detail.setText("  ·  ".join([privacy,live,"AI requested for "+", ".join(ai) if ai else "Automatic AI off"]))

    def _selected_window(self) -> WindowInfo | None:
        selected = self.window_list.selectedItems()
        item = selected[0] if selected else self.window_list.currentItem()
        if not item:
            return None
        hwnd = item.data(Qt.UserRole)
        return next((row for row in self.windows if row.hwnd == hwnd), None)

    def _set_preview_label(self, label: QLabel, image, empty: str, store: str) -> None:
        if image is None:
            setattr(self, store, QPixmap())
            label.setPixmap(QPixmap())
            label.setText(empty)
            return
        pix = pixmap_from_image(image)
        setattr(self, store, pix)
        label.setText("")
        target = label.size()
        if target.width() < 40 or target.height() < 40:
            target = QSize(640, 360)
        label.setPixmap(pix.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _adapt_layout(self) -> None:
        if not hasattr(self, "setup_splitter"):
            return
        narrow = self.width() < 820
        orientation = Qt.Horizontal
        if hasattr(self, "record_splitter") and self.record_splitter.orientation() != orientation:
            self.record_splitter.setOrientation(orientation)
        if hasattr(self, "shots"):
            edge = 140 if narrow else 180
            self.shots.setIconSize(QSize(edge, int(edge * 0.56)))
        compact = self.height() < 640
        self._rail_visibility()
        if self.live_trace:
            self.live_trace.setVisible(self.width()>=900)
        self.side_status.setVisible(self.width()>=960)
        if hasattr(self,"assistant_docked"):
            self._layout_live()

    def _rescale_previews(self) -> None:
        if hasattr(self, "preview_image") and not self._setup_preview_pix.isNull():
            self.preview_image.setPixmap(
                self._setup_preview_pix.scaled(self.preview_image.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        if hasattr(self, "live_preview") and not self._live_preview_pix.isNull():
            self.live_preview.setPixmap(
                self._live_preview_pix.scaled(self.live_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )

    def _refresh_setup_preview(self) -> None:
        if self.session or not self.isVisible() or self.isMinimized() or self.pages.currentIndex() != 0 or not hasattr(self, "preview_image"):
            return
        if not self.settings.get("capture_screen", True):
            self.preview_target.setText("Screen capture is off.")
            self._set_preview_label(self.preview_image, None, "No window preview", "_setup_preview_pix")
            self.preview_note.setText("Turn on Window to preview and save frames.")
            return
        window = self._selected_window()
        if window is None:
            self.preview_target.setText("Select a window to see it here.")
            self._set_preview_label(self.preview_image, None, "No window selected", "_setup_preview_pix")
            self.preview_note.setText("")
            return
        self.preview_target.setText(window.label)
        self._preview_wanted = window.hwnd
        if self._preview_busy:
            return
        self._preview_busy = True
        hwnd = window.hwnd

        def work() -> None:
            try:
                image, note = preview_window(hwnd)
            except Exception as exc:
                image, note = None, str(exc)
            self.bridge.preview.emit(hwnd, image, note)

        threading.Thread(target=work, daemon=True).start()

    def _apply_setup_preview(self, hwnd: int, image, note: str) -> None:
        self._preview_busy = False
        window = self._selected_window()
        if self.session or window is None or not self.settings['capture_screen'] or self.pages.currentIndex() != 0:
            return
        if window.hwnd != hwnd or self._preview_wanted != hwnd:
            self._refresh_setup_preview()
            return
        self._set_preview_label(self.preview_image, image, note or "No preview", "_setup_preview_pix")
        self.preview_note.setText(note)
        self._refresh_capture_summary()

    def _refresh_live_preview(self) -> None:
        if not self.session or self.session.paused or self.live_tabs.currentIndex() != 1 or self.pages.currentIndex() != 0 or not self.isVisible() or not hasattr(self, "live_preview"):
            return
        if not self.session.grabber:
            self._set_preview_label(self.live_preview, None, "Screen capture is off.", "_live_preview_pix")
            return
        image, generation = self.session.latest_preview(max(self.live_preview.width(), 640))
        if image is not None and generation == self._live_preview_generation and not self._live_preview_pix.isNull():
            return
        self._live_preview_generation = generation
        if image is None:
            self._set_preview_label(self.live_preview, None, "Waiting for the first frame.", "_live_preview_pix")
            return
        pix = pixmap_from_image(image)
        self._live_preview_pix = pix
        self.live_preview.setText("")
        target = self.live_preview.size()
        if target.width() < 40 or target.height() < 40:
            target = QSize(640, 360)
        self.live_preview.setPixmap(pix.scaled(target, Qt.KeepAspectRatio, Qt.FastTransformation))

    def _open_shot(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.UserRole)
        if path:
            self._open_shot_path(Path(path), item.text())

    def _open_shot_path(self, path: Path, title: str) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(960, 580)
        layout = QVBoxLayout(dialog)
        image = QLabel()
        image.setAlignment(Qt.AlignCenter)
        pix = pixmap_from_path(path)
        image.setPixmap(pix.scaled(920, 520, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        layout.addWidget(image)
        dialog.exec()

    def _apply_check_result(self, key: str, message: str) -> None:
        if key == "levels":
            self.preflight_display.setText(message)
            return
        if key == "benchmark" and hasattr(self, "benchmark_result"):
            self.benchmark_result.setText(message)
            return
        if key == "all":
            self.all_check_result.setText(message)
            return
        label = self.check_results.get(key)
        if label:
            label.setText(message)

    def _check_finished(self) -> None:
        self._check_busy = False
        for button in self.check_buttons:
            button.setEnabled(True)
        self.set_status("Step test finished.")

    def _begin_check(self, key: str, message: str) -> bool:
        if self.session or self._busy:
            self.set_status("Stop the current capture before testing a step.")
            return False
        if self._check_busy:
            self.set_status("A step test is already running.")
            return False
        if key != "levels":
            self._save_settings()
        self._check_busy = True
        for button in self.check_buttons:
            button.setEnabled(False)
        if key == "all":
            self.all_check_result.setText(message)
        elif key in self.check_results:
            self.check_results[key].setText(message)
        self.set_status(message)
        return True

    def _run_check(self, key: str, work) -> None:
        if not self._begin_check(key, "Testing…"):
            return

        def run() -> None:
            try:
                result = work()
            except Exception as exc:
                result = f"Test failed: {exc}"
            self.bridge.check.emit(key, result)
            self.bridge.check_done.emit()

        threading.Thread(target=run, daemon=True).start()

    def _selected_test_window(self):
        return self._selected_window()

    def _preflight(self):
        window = self._selected_window()
        mic = self.source_mic.isChecked()
        app = self.source_app.isChecked()
        if not (mic or app) or (app and not window):
            self.set_status("Choose audio sources and a target first.")
            return
        if self.session or self._busy or self._check_busy:
            return
        from meetings.checks import capture_clip, _level_text
        def check():
            left, right, _ = capture_clip(2.5, window.pid if window else None, mic, app)
            return "   ·   ".join(filter(None, [_level_text("Mic", left) if mic else "",
                                                _level_text("App", right) if app else ""]))
        self.preflight_display.setText("Listening for 2.5 seconds. Speak or play audio.")
        self.preflight_display.show()
        self._run_check("levels", check)

    def _test_microphone(self) -> None:
        from meetings.checks import test_microphone

        self._run_check("mic", lambda: test_microphone())

    def _test_app_audio(self) -> None:
        from meetings.checks import test_app_audio

        window = self._selected_test_window()
        pid = window.pid if window else None
        self._run_check("app", lambda: test_app_audio(pid))

    def _test_screenshot(self) -> None:
        from meetings.checks import test_screenshot

        window = self._selected_test_window()
        hwnd = window.hwnd if window else None
        self._run_check("shots", lambda: test_screenshot(hwnd))

    def _test_ocr(self) -> None:
        from meetings.checks import test_ocr

        window = self._selected_test_window()
        hwnd = window.hwnd if window else None
        self._run_check("shots", lambda: test_ocr(hwnd))

    def _test_live_captions(self) -> None:
        from meetings.checks import test_live_captions

        language = self.settings["language"]
        device = self.settings["live_device"]
        self._run_check("live", lambda: test_live_captions(language, device))

    def _test_speakers(self) -> None:
        from meetings.checks import test_speakers

        window = self._selected_test_window()
        pid = window.pid if window else None
        enabled = self.settings["speaker_labels"]
        self._run_check("speakers", lambda: test_speakers(pid, enabled))

    def _test_final_transcript(self) -> None:
        from meetings.checks import test_final_transcript

        language = self.settings["language"]
        device = self.settings["final_device"]
        self._run_check("final", lambda: test_final_transcript(language, device))

    def _test_notes(self) -> None:
        from meetings.checks import test_notes

        self._run_check("notes", test_notes)

    def _test_all_steps(self) -> None:
        if not self._begin_check("all", "Testing each step. Speak when the caption tests start."):
            return
        window = self._selected_test_window()
        pid = window.pid if window else None
        hwnd = window.hwnd if window else None
        settings = dict(self.settings)

        def run() -> None:
            from meetings.checks import (
                test_app_audio,
                test_final_transcript,
                test_live_captions,
                test_microphone,
                test_notes,
                test_ocr,
                test_screenshot,
                test_speakers,
            )

            steps = [
                ("mic", test_microphone),
                ("app", lambda: test_app_audio(pid)),
                ("shots", lambda: test_screenshot(hwnd) + " " + test_ocr(hwnd)),
                ("live", lambda: test_live_captions(settings["language"], settings["live_device"])),
                ("speakers", lambda: test_speakers(pid, settings["speaker_labels"])),
                ("final", lambda: test_final_transcript(settings["language"], settings["final_device"])),
                ("notes", test_notes),
            ]
            lines = []
            for key, work in steps:
                self.bridge.check.emit(key, "Testing…")
                try:
                    result = work()
                except Exception as exc:
                    result = f"Test failed: {exc}"
                self.bridge.check.emit(key, result)
                lines.append(result)
            self.bridge.check.emit("all", "Finished testing each step.")
            self.bridge.check_done.emit()

        threading.Thread(target=run, daemon=True).start()

    def _set_offline(self):
        os.environ["HF_HUB_OFFLINE"] = "1" if self.settings["offline"] else self._env_offline

    def _warmup_speech(self) -> None:
        if not self.settings.get("live_captions") or self.session:
            return
        self.set_status("Preparing live transcription…")

        def work() -> None:
            try:
                from meetings.transcribe import configure_devices, warmup_all

                configure_devices(self.settings.get("live_device", "auto"), self.settings.get("final_device", "auto"))
                device, final = warmup_all()
                label = {"NPU": "NPU", "GPU.0": "GPU", "GPU.1": "GPU 1", "CPU": "CPU"}.get(device, device)
                final_label = {"NPU": "NPU", "GPU.0": "GPU", "GPU.1": "GPU 1", "CPU": "CPU"}.get(final, final)
                self.speech_device = label
                self.bridge.status.emit(f"Live transcription ready on {label}. Final transcript ready on {final_label}.")
            except Exception as exc:
                self.bridge.status.emit(f"Live transcription will use fallback: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _run_benchmark(self) -> None:
        if self._check_busy or self._busy or self.session:
            return
        self._check_busy = True
        self.benchmark_btn.setEnabled(False)
        self.benchmark_result.setText("Benchmarking this computer…")
        self.set_status("Benchmarking speech devices…")

        def work() -> None:
            from meetings.benchmark import format_benchmark, run_benchmark

            try:
                result = run_benchmark(progress=self.bridge.status.emit)
                self.bridge.check.emit("benchmark", format_benchmark(result))
            except Exception as exc:
                self.bridge.check.emit("benchmark", f"Benchmark failed: {exc}")
            self.bridge.check_done.emit()

        threading.Thread(target=work, daemon=True).start()

    def _apply_benchmark(self) -> None:
        from meetings.benchmark import load_benchmark

        result = load_benchmark()
        live = result.get("recommend_live")
        final = result.get("recommend_final")
        if not live or not final:
            self.set_status("Run the benchmark first.")
            return
        self.settings["live_device"] = live
        self.settings["final_device"] = final
        save_settings(self.settings)
        if hasattr(self, "live_device_box"):
            self.live_device_box.setCurrentIndex(max(0, self.live_device_box.findData(live)))
            self.final_device_box.setCurrentIndex(max(0, self.final_device_box.findData(final)))
        from meetings.transcribe import configure_devices

        configure_devices(live, final)
        self._warmup_speech()
        self.set_status("Using the benchmark recommendation.")

    def _start_hotkeys(self) -> None:
        try:
            keys = self.settings["shortcuts"]
            self.shortcut_hint.setText("Ctrl + Shift   ·   " + "    ".join(
                f"{key.upper()} {name}" for key, name in zip(keys, ("screenshot", "save recap", "pause", "stop"))))
            self._listener = keyboard.GlobalHotKeys({
                "<ctrl>+<shift>+" + key: signal.emit
                for key, signal in zip(keys, (self.bridge.hotkey_shot, self.bridge.hotkey_remember,
                                           self.bridge.hotkey_pause, self.bridge.hotkey_stop))
            })
            self._listener.start()
        except Exception as exc:
            self.set_status(f"Shortcuts unavailable: {exc}")


def main() -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    app = QApplication(sys.argv)
    app.setApplicationName(f"{APP_NAME} {APP_LINE}")
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)
    from PySide6.QtCore import QLockFile
    from meetings.store import DATA_ROOT
    from meetings.history import startup_recovery
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(DATA_ROOT / ".momento.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None, APP_NAME, "Momento is already open. Check the tray.")
        return
    # Do not expose recordings until interrupted sessions and retention have been checked.
    from PySide6.QtCore import QEventLoop,QThread
    from PySide6.QtWidgets import QProgressDialog
    class Recovery(QThread):
        def run(self):
            self.expiry={}
            try:
                self.notices=startup_recovery(self.expiry)
            except Exception as exc:
                self.failure=exc
    recovery=Recovery()
    loop=QEventLoop()
    recovery.finished.connect(loop.quit,Qt.QueuedConnection)
    progress=QProgressDialog("Checking saved recordings and recovering interrupted sessions…", "",0,0)
    progress.setWindowTitle(APP_NAME)
    progress.setCancelButton(None)
    progress.setWindowFlag(Qt.WindowCloseButtonHint,False)
    progress.setMinimumDuration(350)
    progress.setValue(0)
    recovery.start()
    loop.exec()
    progress.reset()
    if hasattr(recovery,"failure"):
        raise recovery.failure
    notices=recovery.notices
    window = MainWindow(recovery.expiry)
    window.show()
    if notices:
        QMessageBox.warning(window, APP_NAME, "\n".join(notices))
    sys.exit(app.exec())
