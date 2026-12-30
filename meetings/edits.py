from __future__ import annotations

import json
from pathlib import Path

from meetings.notes import write_notes
from meetings.store import read_json, write_json, read_text
from meetings.timeline import format_transcript, load_segments


def load_capture_segments(folder: Path) -> list[dict]:
    transcript = ""
    path = folder / "transcript.txt"
    if path.exists():
        transcript = read_text(path)
    meta = {}
    meta_path = folder / "meeting.json"
    if meta_path.exists():
        try:
            meta = read_json(meta_path)
        except (OSError, json.JSONDecodeError):
            meta = {}
    return load_segments(folder, transcript, float(meta.get("duration_seconds") or 0.0))


def save_capture_segments(folder: Path, segments: list[dict]) -> str:
    from meetings.history import checkpoint
    revision = checkpoint(folder)
    try:
        return _save(folder, segments)
    except Exception:
        from meetings.history import restore
        restore(folder, revision)
        raise


def _save(folder, segments):
    from meetings.store import write_text
    cleaned = []
    for segment in segments:
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        row = dict(segment)
        row["text"] = text
        row["speaker"] = str(segment.get("speaker") or "").strip()
        cleaned.append(row)
    text = format_transcript(cleaned)
    write_text(folder / "transcript.txt", text)
    write_json(folder / "transcript.json", cleaned)
    meta_path = folder / "meeting.json"
    if meta_path.exists():
        meta = read_json(meta_path)
        meta["transcript_words"] = len(text.split())
        meta["transcript_status"] = "saved" if text.strip() else "empty"
        meta["transcript_edited"] = True
        meta["notes_stale"] = True
        meta["evidence"] = []
        meta["highlights"] = []
        write_json(meta_path, meta)
    notes_path = folder / "notes.md"
    markdown = read_text(notes_path) if notes_path.exists() else ""
    shots = []
    if meta_path.exists():
        shots = read_json(meta_path).get("screenshots") or []
    write_notes(folder, markdown, shots)
    return text


def rename_speaker(folder: Path, old: str, new: str) -> str:
    old = (old or "").strip()
    new = (new or "").strip()
    if not old or not new:
        raise ValueError("Choose the current speaker name and the new name.")
    segments = load_capture_segments(folder)
    for segment in segments:
        speaker = str(segment.get("speaker") or "")
        if speaker == old:
            segment["speaker"] = new
        elif speaker == f"You and {old}":
            segment["speaker"] = f"You and {new}"
    return save_capture_segments(folder, segments)


def merge_speakers(folder: Path, source: str, target: str) -> str:
    return rename_speaker(folder, source, target)


def speaker_names(segments: list[dict]) -> list[str]:
    names = []
    for segment in segments:
        speaker = str(segment.get("speaker") or "").strip()
        if speaker and speaker not in names:
            names.append(speaker)
    return names
