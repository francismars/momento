from __future__ import annotations

import json
import os
import re
import shutil
import threading
from uuid import uuid4

WRITE_LOCK = threading.RLock()
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEGACY_MEETINGS_DIR = ROOT / "meetings"
DATA_ROOT = Path(os.environ.get("MOMENTO_DATA", ROOT)).expanduser().resolve()
MEETINGS_DIR = DATA_ROOT / "captures"


def safe_title(title: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    cleaned = cleaned[:60].strip(" ._")
    return cleaned or "meeting"


def meetings_dir() -> Path:
    MEETINGS_DIR.mkdir(parents=True, exist_ok=True)
    return MEETINGS_DIR


def new_meeting_dir(title: str) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    base = f"{stamp}_{safe_title(title)}"
    path = meetings_dir() / base
    index = 2
    while path.exists():
        path = meetings_dir() / f"{base}_{index}"
        index += 1
    path.mkdir(parents=True, exist_ok=False)
    (path / "screenshots").mkdir()
    return path


def write_json(path: Path, data) -> None:
    with WRITE_LOCK:
        write_text(path, json.dumps(data, indent=2, ensure_ascii=False))


def write_text(path, text):
    from meetings.vault import write_text as vault_write

    vault_write(Path(path), text)


def read_text(path: Path) -> str:
    from meetings.vault import read_text as vault_read

    return vault_read(Path(path))


def read_json(path: Path):
    return json.loads(read_text(path))


def list_meetings() -> list[Path]:
    folder = meetings_dir()
    with os.scandir(folder) as entries:
        rows = [folder / entry.name for entry in entries if not entry.name.startswith("_")
                and entry.is_dir(follow_symlinks=False) and not entry.is_junction()]
    return sorted(rows, key=lambda p: p.name, reverse=True)


def meeting_summary(folder: Path, include_text: bool = False) -> dict:
    meta = {}
    meta_path = folder / "meeting.json"
    if meta_path.exists():
        try:
            meta = read_json(meta_path)
        except (OSError, json.JSONDecodeError):
            meta = {}
    notes = ""
    transcript = ""
    if include_text:
        notes_path = folder / "notes.md"
        if notes_path.exists():
            notes = read_text(notes_path)
        transcript_path = folder / "transcript.txt"
        if transcript_path.exists():
            transcript = read_text(transcript_path)
    shots_dir = folder / "screenshots"
    shot_count = meta.get("screenshot_count")
    if shot_count is None:
        from meetings.screen import list_shot_files

        shot_count = len(list_shot_files(folder))
    has_transcript = meta.get("transcript_status") == "saved"
    if meta.get("transcript_status") is None:
        transcript_path = folder / "transcript.txt"
        has_transcript = transcript_path.exists() and transcript_path.stat().st_size > 0
    return {
        "folder": folder,
        "title": meta.get("title") or folder.name,
        "mode": meta.get("mode") or "Meeting",
        "started": meta.get("started") or "",
        "duration": meta.get("duration_label") or "",
        "window": meta.get("window") or "",
        "notes": notes,
        "transcript": transcript,
        "shot_count": int(shot_count or 0),
        "has_transcript": bool(has_transcript or transcript.strip()),
        "moments": " ".join(str(item.get("text") or "") for item in (meta.get("moments") or [])),
    }


def search_meetings(query: str, mode: str = "") -> list[dict]:
    needle = query.strip().lower()
    rows = [meeting_summary(folder, include_text=bool(needle)) for folder in list_meetings()]
    if mode and mode != "All":
        rows = [row for row in rows if row["mode"] == mode]
    if not needle:
        return rows
    matched = []
    for row in rows:
        ocr = ""
        meta_path = row["folder"] / "meeting.json"
        if meta_path.exists():
            try:
                ocr = " ".join(str(shot.get("ocr") or "") for shot in (read_json(meta_path).get("screenshots") or []))
            except (OSError, json.JSONDecodeError):
                ocr = ""
        blob = " ".join(
            [row["title"], row["mode"], row["started"], row["window"], row["notes"], row["transcript"], ocr, row.get("moments") or ""]
        ).lower()
        if needle in blob:
            matched.append(row)
    return matched


def rename_meeting(folder: Path, title: str) -> str:
    root = meetings_dir().resolve()
    target = folder.resolve()
    if target.parent != root or not target.is_dir():
        raise ValueError("That capture is not in the library.")
    cleaned = " ".join((title or "").split()).strip()
    if not cleaned:
        raise ValueError("Give the capture a title.")
    meta_path = target / "meeting.json"
    meta = read_json(meta_path) if meta_path.exists() else {}
    meta["title"] = cleaned[:80]
    write_json(meta_path, meta)
    return meta["title"]


def open_folder(path: Path) -> None:
    os.startfile(path)  # noqa: S606  - local folder open on Windows


def delete_meeting(folder: Path) -> None:
    root = meetings_dir().resolve()
    target = folder.resolve()
    if target.parent != root or not target.is_dir():
        raise ValueError("That capture is not in the library.")
    trash = root / "_trash"
    trash.mkdir(exist_ok=True)
    if trash.is_symlink() or trash.is_junction():
        raise ValueError("Invalid Trash location.")
    target.rename(trash / (uuid4().hex + "_" + target.name))


def purge_trash_item(path):
    trash = meetings_dir().resolve() / "_trash"
    if (trash.is_symlink() or trash.is_junction() or path.is_symlink() or path.is_junction()
            or path.resolve().parent != trash or not re.fullmatch(r"[a-f0-9]{32}_.+", path.name)):
        raise ValueError("Invalid Trash item.")
    shutil.rmtree(path)


def restore_capture(path):
    root = meetings_dir().resolve()
    if path.resolve().parent != root / "_trash":
        raise ValueError("Invalid Trash item.")
    dest = root / path.name.split("_", 1)[1]
    if dest.exists():
        raise FileExistsError("A capture already has that name.")
    return path.rename(dest)


def capture_usage(root):
    """Count file bytes only. Do not follow links or directory junctions."""
    totals=dict(audio=0,images=0,other=0,trash=0)
    def failed(error):
        raise error
    for folder,dirs,files in root.walk(on_error=failed):
        dirs[:]=[d for d in dirs if not (folder/d).is_junction() and not (folder/d).is_symlink()]
        for name in files:
            path=folder/name
            if path.is_symlink() or path.is_junction():
                continue
            kind="other"
            if path.relative_to(root).parts[0]=="_trash":
                kind="trash"
            elif path.suffix.lower() in {".wav",".m4a",".ogg",".pcm",".mp3",".flac"}:
                kind="audio"
            elif path.suffix.lower() in {".jpg",".jpeg",".png",".webp"}:
                kind="images"
            try:
                totals[kind]+=path.stat().st_size
            except FileNotFoundError:
                continue
    return totals
