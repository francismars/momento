from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QIcon

BRAND_DIR = Path(__file__).resolve().parent.parent / "brand"
APP_NAME = "Momento"
APP_LINE = "Meetings"
APP_ID = "Momento.Meetings"


def app_icon(recording: bool = False) -> QIcon:
    if recording:
        path = BRAND_DIR / "tray-recording.png"
    else:
        path = BRAND_DIR / "momento.ico"
        if not path.exists():
            path = BRAND_DIR / "momento-icon.png"
    icon = QIcon(str(path))
    if icon.isNull():
        icon = QIcon(str(BRAND_DIR / "momento-icon.png"))
    return icon


def lockup_path() -> Path:
    return BRAND_DIR / "momento-lockup.jpg"
