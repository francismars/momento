from __future__ import annotations

import json
import re
from pathlib import Path

from meetings.notes import _clock
from meetings.store import read_json

SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
ABBREV_RE = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St)\.$", re.I)
LIVE_LINE_RE = re.compile(r"^\[([^\]]+)\]\s*(?:([^:]+):\s*)?(.*)$")


def split_sentences(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    parts = [part.strip() for part in SENTENCE_RE.split(cleaned) if part.strip()]
    merged: list[str] = []
    for part in parts:
        if merged and ABBREV_RE.search(merged[-1]):
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return merged


def collapse_repeats(sentences: list[str]) -> list[dict]:
    rows: list[dict] = []
    for sentence in sentences:
        if rows and rows[-1]["text"].lower() == sentence.lower():
            rows[-1]["count"] += 1
            continue
        rows.append({"text": sentence, "count": 1})
    return rows


def spoken_text(row: dict) -> str:
    if row.get("count", 1) > 1:
        return f"{row['text']}  ×{row['count']}"
    return row["text"]


def organize_transcript(text: str) -> str:
    rows = collapse_repeats(split_sentences(text))
    if not rows:
        return (text or "").strip()
    paragraphs: list[str] = []
    current: list[str] = []
    for row in rows:
        current.append(spoken_text(row))
        if len(current) >= 3 or row["text"].endswith("?"):
            paragraphs.append(" ".join(current))
            current = []
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


def parse_live_lines(text: str) -> list[dict]:
    segments = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        match = LIVE_LINE_RE.match(line)
        if not match:
            return []
        stamp, speaker, spoken = match.groups()
        segments.append(
            {
                "start": _stamp_seconds(stamp),
                "speaker": (speaker or "").strip(),
                "text": spoken.strip(),
            }
        )
    return segments


def segments_from_text(text: str, duration: float) -> list[dict]:
    live = parse_live_lines(text)
    if live:
        return live
    rows = collapse_repeats(split_sentences(text))
    if not rows:
        return []
    weights = [max(1, len(row["text"])) for row in rows]
    total = float(sum(weights)) or 1.0
    cursor = 0.0
    span = max(float(duration or 0.0), 1.0)
    segments = []
    for row, weight in zip(rows, weights):
        length = span * (weight / total)
        segments.append(
            {
                "start": round(cursor, 2),
                "end": round(cursor + length, 2),
                "speaker": "",
                "text": spoken_text(row),
                "estimated": True,
            }
        )
        cursor += length
    return segments


def load_segments(folder: Path, transcript: str, duration: float) -> list[dict]:
    path = folder / "transcript.json"
    if path.exists():
        try:
            from meetings.store import read_json as load_json

            data = load_json(path)
            if isinstance(data, list) and data:
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return segments_from_text(transcript, duration)


def build_timeline(folder: Path, persist: bool = True) -> dict:
    meta = {}
    meta_path = folder / "meeting.json"
    if meta_path.exists():
        try:
            meta = read_json(meta_path)
        except (OSError, json.JSONDecodeError):
            meta = {}
    transcript = ""
    transcript_path = folder / "transcript.txt"
    if transcript_path.exists():
        from meetings.store import read_text

        transcript = read_text(transcript_path)
    notes = ""
    notes_path = folder / "notes.md"
    if notes_path.exists():
        from meetings.store import read_text

        notes = read_text(notes_path)
    duration = float(meta.get("duration_seconds") or 0.0)
    segments = load_segments(folder, transcript, duration)
    shots = []
    for shot in meta.get("screenshots") or []:
        file_name = shot.get("file") or ""
        path = folder / "screenshots" / file_name
        if file_name and path.exists():
            shots.append(
                {
                    "time": float(shot.get("time") or 0.0),
                    "reason": shot.get("reason") or "change",
                    "file": file_name,
                    "path": path,
                    "description": shot.get("description", ""),
                    "ocr": shot.get("ocr") or "",
                    "speech": shot.get("speech") or "",
                    "kind": shot.get("kind") or "",
                    "window": shot.get("window") or "",
                }
            )
    if not shots and (folder / "screenshots").exists():
        from meetings.screen import list_shot_files

        for path in list_shot_files(folder):
            shots.append({"time": _file_seconds(path.name), "reason": "change", "file": path.name, "path": path})
    shots.sort(key=lambda item:item["time"])
    events = []
    for segment in segments:
        events.append({"kind": "speech", "time": float(segment.get("start") or 0.0), "segment": segment})
    for shot in shots:
        events.append({"kind": "shot", "time": float(shot.get("time") or 0.0), "shot": shot})
    events.sort(key=lambda item: (item["time"], 0 if item["kind"] == "shot" else 1))
    view = {
        "meta": meta,
        "notes": notes,
        "transcript": transcript,
        "organized": organize_transcript(transcript),
        "segments": segments,
        "shots": shots,
        "events": events,
        "summary": _notes_summary(notes),
        "sections": _note_sections(notes),
        "bookmarks": [shot for shot in shots if shot.get("reason") == "bookmark"],
        "moments": meta.get("moments") or [],
        "live_mind": meta.get("live_mind") or {},
        "details": capture_details(folder, meta, transcript, shots),
        "chapters": [],
    }
    view["chapters"] = build_chapters(view)
    if persist:
        save_details(folder, view["details"])
    return view


def capture_details(folder: Path, meta: dict, transcript: str, shots: list[dict]) -> dict:
    language = {"auto": "Automatic", "en": "English", "pt": "Portuguese"}.get(meta.get("language") or "auto", "Automatic")
    window = meta.get("window") or ""
    exe = meta.get("exe") or ""
    if not exe and "·" in window:
        exe = window.rsplit("·", 1)[-1].strip()
    words = meta.get("transcript_words")
    if words is None:
        words = len((transcript or "").split())
    return {
        "title": meta.get("title") or folder.name,
        "mode": meta.get("mode") or "Meeting",
        "started": meta.get("started") or "",
        "ended": meta.get("ended") or "",
        "duration": meta.get("duration_label") or "",
        "window": window,
        "app": exe or "Unknown app",
        "audio": meta.get("audio_source") or ("Microphone only" if meta.get("mode") == "Voice note" else "App audio and microphone"),
        "language": language,
        "privacy": "Compressed audio kept" if meta.get("keep_audio") or meta.get("audio_kept") else "Private mode",
        "screenshots": meta.get("screenshot_count", len(shots)),
        "transcript_words": words,
        "transcript_status": "Transcript saved" if (transcript or "").strip() else "No transcript",
        "folder": folder.name,
    }


def save_details(folder: Path, details: dict) -> None:
    meta_path = folder / "meeting.json"
    meta = {}
    if meta_path.exists():
        try:
            meta = read_json(meta_path)
        except (OSError, json.JSONDecodeError):
            meta = {}
    changed = False
    mapping = {
        "exe": details.get("app") if details.get("app") != "Unknown app" else "",
        "screenshot_count": details.get("screenshots"),
        "transcript_words": details.get("transcript_words"),
        "transcript_status": "saved" if details.get("transcript_status") == "Transcript saved" else "empty",
        "audio_source": details.get("audio"),
    }
    for key, value in mapping.items():
        if value in ("", None):
            continue
        if meta.get(key) != value:
            meta[key] = value
            changed = True
    if changed and meta:
        from meetings.store import write_json

        write_json(meta_path, meta)
    from meetings.store import write_text

    write_text(folder / "details.json", json.dumps(details, indent=2, ensure_ascii=False))


def build_chapters(view: dict) -> list[dict]:
    segments = view.get("segments") or []
    shots = list(view.get("shots") or [])
    chapters: list[dict] = []
    if not segments:
        chapters.append({"start": 0.0, "end": 0.0, "speech": [], "shots": shots})
        return chapters
    for segment in segments:
        start = float(segment.get("start") or 0.0)
        end = float(segment.get("end") or start)
        chapters.append({"start": start, "end": max(end, start), "speech": [segment], "shots": []})
    for shot in shots:
        index = _chapter_for_time(chapters, float(shot.get("time") or 0.0))
        chapters[index]["shots"].append(shot)
    return _merge_chapters(chapters)


def shot_reason(reason: str) -> str:
    return {"change": "Window changed", "bookmark": "Bookmarked moment"}.get(reason or "", reason or "Screenshot")


def _note_sections(notes: str) -> dict[str, str]:
    from meetings.notes import extract_note_sections

    return extract_note_sections(notes)


def _chapter_for_time(chapters: list[dict], when: float) -> int:
    for index, chapter in enumerate(chapters):
        if chapter["start"] <= when <= max(chapter["end"], chapter["start"] + 0.01):
            return index
        if when < chapter["start"]:
            return max(0, index - 1) if index else 0
    return len(chapters) - 1


def _merge_chapters(chapters: list[dict]) -> list[dict]:
    merged: list[dict] = []
    for chapter in chapters:
        if (
            merged
            and (chapter["end"] - merged[-1]["start"]) <= 24
            and len(merged[-1]["speech"]) < 4
        ):
            merged[-1]["speech"].extend(chapter["speech"])
            merged[-1]["shots"].extend(chapter["shots"])
            merged[-1]["end"] = chapter["end"]
            continue
        merged.append(chapter)
    return merged


def format_transcript(segments: list[dict]) -> str:
    lines = []
    for segment in segments:
        text = (segment.get("text") or "").strip()
        if not text:
            continue
        stamp = _clock(float(segment.get("start") or 0.0))
        speaker = (segment.get("speaker") or "").strip()
        prefix = f"[{stamp}] {speaker}: " if speaker else f"[{stamp}] "
        lines.append(prefix + text)
    return "\n".join(lines)


def _notes_summary(notes: str) -> str:
    if not notes:
        return ""
    head = notes.split("## Transcript", 1)[0].strip()
    sections = _note_sections(notes)
    useful = [sections.get("summary") or "", sections.get("decisions") or "", sections.get("actions") or "", sections.get("outline") or ""]
    packed = "\n\n".join(part for part in useful if part)
    if packed and not packed.lstrip().startswith("[") and " · " not in packed.splitlines()[0]:
        return packed
    if "Short Summary" in notes or "## Decisions" in notes or "**Decisions**" in notes or "### Summary" in notes:
        return notes.split("## Transcript", 1)[0].strip() or notes.strip()
    lines = [line.strip() for line in head.splitlines() if line.strip() and not line.startswith("#")]
    if len(lines) <= 1:
        return ""
    return "\n".join(lines[:6])


def _stamp_seconds(stamp: str) -> float:
    stamp = stamp.strip().lower().replace("s", "")
    if "min" in stamp:
        parts = stamp.replace("min", " ").split()
        minutes = float(parts[0]) if parts else 0.0
        seconds = float(parts[1]) if len(parts) > 1 else 0.0
        return minutes * 60 + seconds
    if ":" in stamp:
        bits = [float(bit) for bit in stamp.split(":")]
        total = 0.0
        for bit in bits:
            total = total * 60 + bit
        return total
    try:
        return float(stamp)
    except ValueError:
        return 0.0


def _file_seconds(name: str) -> float:
    digits = "".join(ch for ch in name.split("_", 1)[0] if ch.isdigit())
    return float(digits) if digits else 0.0
