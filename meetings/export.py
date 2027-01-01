"""Explicit, portable exports. Originals and prior revisions stay in the library."""
import json
import re
import shutil
import subprocess
import tempfile
import uuid
import wave
import zipfile
from pathlib import Path
from .store import meetings_dir, new_meeting_dir, write_json, read_json, read_text
from .audio import ffmpeg_path, purge_audio, compress_review_audio, kept_audio_path
from .edits import load_capture_segments
from .notes import duration_label, now_label

DOCUMENTS = ("meeting.json", "transcript.txt", "transcript.json", "notes.md")
MEDIA = ("audio.m4a", "audio.ogg", "audio.wav", "mixed.wav")
SHOT = re.compile(r"screenshots/[A-Za-z0-9_-]+\.(?:png|jpe?g|webp)", re.I)


def export_capture(folder, dest=None):
    target = folder.resolve()
    if target.parent != meetings_dir().resolve() or not target.is_dir() or target.name.startswith("_"):
        raise ValueError("Select a saved capture.")
    meta = read_json(target / "meeting.json")
    if meta.get("state") in {"recording", "processing", "cleanup_pending"}:
        raise ValueError("Finish or recover this capture first.")
    dest = dest or (target.parent / f"{target.name}.zip")
    names = list(DOCUMENTS)
    replay = kept_audio_path(target)
    if replay and not meta.get("audio_expires") and replay.name in MEDIA and meta.get("audio_kept", meta.get("keep_audio", False)):
        names.append(replay.name)
    names.extend("screenshots/" + s["file"] for s in meta.get("screenshots", [])
                 if SHOT.fullmatch("screenshots/" + s["file"]))
    with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in dict.fromkeys(names):
            src = target / name
            if src.is_file() and src.resolve().is_relative_to(target):
                from meetings.vault import read_bytes

                if name in MEDIA:
                    # Replay audio is an ordinary file. Stream it instead of buffering a whole call.
                    method=zipfile.ZIP_DEFLATED if name.endswith(".wav") else zipfile.ZIP_STORED
                    archive.write(src,name,compress_type=method)
                else:
                    archive.writestr(name,read_bytes(src))
    return dest


def srt_stamp(seconds):
    ms = max(0, round(seconds * 1000))
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"


def export_selected(folder, dest):
    suffix = dest.suffix.lower()
    if dest.exists():
        raise FileExistsError("Choose a new filename to preserve the existing file.")
    if suffix == ".zip":
        return export_capture(folder, dest)
    if suffix == ".srt":
        blocks = []
        for i, row in enumerate(load_capture_segments(folder), 1):
            start = row["start"]
            end = row.get("end", start + 3)
            blocks.append(f"{i}\n{srt_stamp(start)} --> {srt_stamp(end)}\n{row['text']}\n")
        text = "\n".join(blocks)
    elif suffix in (".md", ".txt"):
        text = read_text(folder / ("notes.md" if suffix == ".md" else "transcript.txt"))
    else:
        raise ValueError("Select .md, .txt, .srt or .zip")
    with dest.open("x", encoding="utf-8") as file:
        file.write(text)
    return dest


def restore_archive(path):
    with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory(dir=meetings_dir(), prefix="_validate_") as tmp:
        entries = archive.infolist()
        names = [e.filename for e in entries]
        if len(set(n.lower() for n in names)) != len(names) or "meeting.json" not in names:
            raise ValueError("Invalid archive manifest.")
        if len(entries) > 20000 or sum(e.file_size for e in entries) > 4_000_000_000:
            raise ValueError("Archive exceeds the import limit.")
        stage = Path(tmp)
        (stage / "screenshots").mkdir()
        for item in entries:
            name = item.filename
            if name not in DOCUMENTS + MEDIA and not SHOT.fullmatch(name):
                raise ValueError("Unexpected archive member.")
            if name in DOCUMENTS and item.file_size > 64_000_000:
                raise ValueError("Oversized document.")
            with archive.open(item) as source, (stage / name).open("xb") as dest:
                shutil.copyfileobj(source, dest)
        meta = read_json(stage / "meeting.json")
        for shot in meta.get("screenshots", []):
            if "screenshots/" + shot["file"] not in names:
                raise ValueError("Missing or invalid frame.")
        if (stage / "transcript.json").exists():
            for row in read_json(stage / "transcript.json"):
                float(row["start"])
                if not isinstance(row["text"], str):
                    raise ValueError("Invalid transcript.")
        has_audio = any(n in MEDIA for n in names)
        meta.update(id=uuid.uuid4().hex, state="ready", audio_kept=has_audio, keep_audio=has_audio, audio_expires=None)
        write_json(stage / "meeting.json", meta)
        from .store import safe_title
        from datetime import datetime
        name = datetime.now().strftime("%Y-%m-%d_%H-%M-%S_") + safe_title(meta.get("title") or "Restored")
        target = meetings_dir() / (name + "_" + uuid.uuid4().hex[:8])
        return stage.rename(target)


def import_file(path, options):
    from .session import retranscribe_capture
    if path.suffix.lower() == ".zip":
        return restore_archive(path)
    encoder = ffmpeg_path()
    if not encoder:
        raise RuntimeError("Import needs FFmpeg.")
    folder = new_meeting_dir(path.stem)
    meta = dict({k: options[k] for k in ("language", "write_notes", "keep_audio", "note_focus", "speaker_labels", "summary_style") if k in options}, title=path.stem, started=now_label(), schema=2, state="processing",
                id=uuid.uuid4().hex, mode="Import", audio_source="Imported file", screenshots=[])
    write_json(folder / "meeting.json", meta)
    try:
        wav = folder / "mixed.wav"
        subprocess.run([str(encoder), "-nostdin", "-protocol_whitelist", "file,pipe", "-i", str(path),
                        "-vn", "-ac", "1", "-ar", "16000", str(wav)],
                       check=True, timeout=600, capture_output=True, creationflags=0x08000000)
        with wave.open(str(wav), "rb") as f:
            seconds = f.getnframes() / f.getframerate()
        meta.update(duration_seconds=seconds, duration_label=duration_label(seconds))
        write_json(folder / "meeting.json", meta)
        retranscribe_capture(folder, preview=False)
        if options["keep_audio"]:
            kept = compress_review_audio(folder)
            if kept and kept != wav:
                wav.unlink()
        return folder
    finally:
        if not options["keep_audio"]:
            purge_audio(folder)
        saved = read_json(folder / "meeting.json")
        saved.update(audio_kept=bool(kept_audio_path(folder)),
                     state="ready" if (folder / "transcript.txt").exists() else "interrupted")
        write_json(folder / "meeting.json", saved)


def check_backup(path):
    with zipfile.ZipFile(path) as archive:
        entries=archive.infolist()
        if (len(entries)>20000 or sum(e.file_size for e in entries)>4_000_000_000
                or any(e.filename in DOCUMENTS and e.file_size>64_000_000 for e in entries)):
            raise ValueError("This ZIP exceeds the import limit. Keep the original recording.")
        if archive.testzip() or "meeting.json" not in archive.namelist():
            raise ValueError("Backup integrity check failed. Keep the original recording.")
        names=set(archive.namelist())
        meta=json.loads(archive.read("meeting.json"))
        if any("screenshots/"+s["file"] not in names for s in meta.get("screenshots",[])):
            raise ValueError("Backup is missing an image. Keep the original recording.")
