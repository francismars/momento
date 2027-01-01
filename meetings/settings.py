from __future__ import annotations

import json
from pathlib import Path

from meetings.store import ROOT

from meetings.store import DATA_ROOT
def vocabulary_path():
    return SETTINGS_PATH.parent/"vocabulary.txt"


def saved_vocabulary():
    from .vault import read_text
    path=vocabulary_path()
    return read_text(path) if path.exists() else ""


SETTINGS_PATH = DATA_ROOT / "momento-settings.json"

DEVICE_LABELS = {
    "auto": "Automatic",
    "NPU": "NPU",
    "GPU.0": "GPU",
    "CPU": "CPU",
}

DEFAULTS = {
    "source_presets": {},
    "guide_seen": False,
    "offline": False,
    "dark": False,
    "temporary_audio": False,
    "note_focus": "",
    "shortcuts": ["s", "r", "p", "x"],
    "keep_audio": False,
    "auto_screenshots": False,
    "language": "auto",
    "show_hud": True,
    "live_captions": True,
    "speaker_labels": True,
    "write_notes": True,
    "read_screenshots": True,
    "describe_images": False,
    "smart_frames": True,
    "summary_style": "Automatic",
    "live_device": "auto",
    "final_device": "auto",
    "capture_mic": False,
    "capture_app": True,
    "capture_screen": False,
    "live_ai": True,
    "protect_library": True,
    "persist_vectors": False,
    "check_updates": False,
}


def device_label(choice: str) -> str:
    return DEVICE_LABELS.get(choice, choice or "Automatic")


def load_settings() -> dict:
    data = dict(DEFAULTS)
    if SETTINGS_PATH.exists():
        try:
            stored = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                data.update({k: stored[k] for k in DEFAULTS if k in stored})
        except (OSError, json.JSONDecodeError):
            pass
    return _normalize(data)


def save_settings(data: dict) -> None:
    payload = _normalize({**DEFAULTS, **{k: data[k] for k in DEFAULTS if k in data}})
    from meetings.store import write_json
    write_json(SETTINGS_PATH, payload)


def _normalize(data: dict) -> dict:
    payload = dict(DEFAULTS)
    payload.update({k: data[k] for k in DEFAULTS if k in data})
    if not isinstance(payload["source_presets"], dict):
        payload["source_presets"] = {}
    payload["source_presets"] = {name: values for name, values in payload["source_presets"].items()
                                 if isinstance(values, list) and len(values)==4 and all(type(v) is bool for v in values)}
    from .insights import STYLES
    if str(payload["summary_style"]) not in STYLES:
        payload["summary_style"] = "Automatic"
    payload["note_focus"] = str(payload["note_focus"])[:300]
    shortcuts = payload["shortcuts"]
    if not isinstance(shortcuts, list) or len(shortcuts) != 4 or not all(isinstance(k, str) and len(k)==1 and k.isascii() and k.isalpha() for k in shortcuts) or len(set(shortcuts)) != 4:
        payload["shortcuts"] = DEFAULTS["shortcuts"]
    for key in (
        "dark",
        "guide_seen",
        "offline",
        "temporary_audio",
        "keep_audio",
        "auto_screenshots",
        "show_hud",
        "live_captions",
        "speaker_labels",
        "write_notes",
        "read_screenshots",
        "describe_images",
        "smart_frames",
        "capture_mic",
        "capture_app",
        "capture_screen",
        "live_ai",
        "protect_library",
        "persist_vectors",
        "check_updates",
    ):
        payload[key] = bool(payload[key])
    if payload["language"] not in ("auto", "en", "pt", "es"):
        payload["language"] = "auto"
    if payload["live_device"] not in DEVICE_LABELS:
        payload["live_device"] = "auto"
    if payload["final_device"] not in DEVICE_LABELS:
        payload["final_device"] = "auto"
    return payload
