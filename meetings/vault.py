from __future__ import annotations

import json
from pathlib import Path

MAGIC = b"MOMENTO1"
TEXT_NAMES = {
    "meeting.json",
    "vocabulary.txt",
    ".momento-vectors",
    "transcript.txt",
    "transcript.json",
    "notes.md",
    "notes.html",
    "live_captions.txt",
    "details.json",
    "evidence.json",
    "momento-reminders.json",
}


def enabled() -> bool:
    try:
        from meetings.settings import load_settings

        return bool(load_settings().get("protect_library", True))
    except Exception:
        return True


def _protect(payload: bytes, label: str) -> bytes:
    import win32crypt

    return MAGIC + win32crypt.CryptProtectData(payload, label, None, None, None, 1)


def _unprotect(payload: bytes) -> bytes:
    import win32crypt

    if payload.startswith(MAGIC):
        return win32crypt.CryptUnprotectData(payload[len(MAGIC) :], None, None, None, 1)[1]
    return payload


def is_protected_name(path: Path) -> bool:
    name = path.name.lower()
    if name in TEXT_NAMES:
        return True
    if path.parent.name == "screenshots" and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
        return True
    if path.parent.name == ".thumbs" and path.suffix.lower() in {".jpg", ".jpeg"}:
        return True
    return False


def read_bytes(path: Path) -> bytes:
    return _unprotect(path.read_bytes())


def write_bytes(path: Path, payload: bytes, *, protect: bool | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = payload
    if (protect if protect is not None else enabled()) and is_protected_name(path):
        data = _protect(payload, f"Momento {path.name}")
    from uuid import uuid4
    tmp = path.with_name("." + uuid4().hex + ".tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def read_text(path: Path) -> str:
    return read_bytes(path).decode("utf-8")


def write_text(path: Path, text: str) -> None:
    write_bytes(path, text.encode("utf-8"))


def read_json(path: Path):
    return json.loads(read_text(path))


def open_image(path: Path):
    from io import BytesIO

    from PIL import Image

    image = Image.open(BytesIO(read_bytes(path)))
    image.load()
    return image
