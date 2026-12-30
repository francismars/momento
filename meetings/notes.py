from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
MODEL = "qwen3.5:9b"


def fallback_notes(meta: dict, transcript: str, shots: list[dict]) -> str:
    kind = meta.get("notes_kind") or "meeting"
    heading = {
        "meeting": "Meeting notes",
        "interview": "Interview notes",
        "lecture": "Lecture notes",
        "voice": "Voice note",
        "screen": "Screen review",
    }.get(kind, "Notes")
    lines = [
        f"# {meta.get('title') or 'Meeting'}",
        "",
        f"{meta.get('started')} · {meta.get('duration_label', '')} · {meta.get('window', '')}",
        "",
        f"## {heading}",
        "",
        "## Summary",
        "",
        _summary_from_transcript(transcript) or "_No speech was transcribed._",
        "",
        "## Important facts",
        "",
        _facts_from_capture(meta, transcript),
        "",
        "## Reusable briefing",
        "",
        _briefing_from_capture(meta, transcript),
        "",
        "## Personal or side talk",
        "",
        "Casual talk stays in the transcript. Mark the useful parts during the call if they should be kept separately.",
        "",
        "## Conversation topics",
        "",
        _topics_markdown(meta),
        "",
        "## Marked moments",
        "",
        _moments_markdown(meta),
        "",
        "## Transcript",
        "",
        _organized_transcript(transcript),
        "",
        "## Screenshots",
        "",
    ]
    if not shots:
        lines.append("_No screenshots were kept._")
    for shot in shots:
        stamp = _clock(shot.get("time", 0))
        extra = shot.get("description") or shot.get("speech") or ""
        suffix = f" — {extra[:140]}" if extra else ""
        lines.append(f"- {stamp} — {shot.get('reason', 'capture')} — `{shot.get('file', '')}`{suffix}")
    lines.append("")
    return "\n".join(lines)


def _topics_markdown(meta: dict) -> str:
    topics = ((meta.get("live_mind") or {}).get("topics") or [])
    if not topics:
        return "_No live topics were captured._"
    lines = []
    for topic in topics:
        title = topic.get("title") or "Topic"
        summary = topic.get("ai_summary") or topic.get("summary") or topic.get("brief") or ""
        lines.append(f"### {title}")
        lines.append("")
        lines.append(str(summary).strip() or "_No summary._")
        lines.append("")
        for thought in topic.get("thoughts") or []:
            speaker = thought.get("speaker") or ""
            text = (thought.get("text") or "").strip()
            if text:
                lines.append(f"- {speaker + ': ' if speaker else ''}{text}")
        lines.append("")
    return "\n".join(lines).strip()


def _moments_markdown(meta: dict) -> str:
    moments = meta.get("moments") or []
    if not moments:
        return "_No moments were marked during the call._"
    lines = []
    for item in moments:
        stamp = _clock(item.get("time") or 0)
        lines.append(f"- {stamp} · {item.get('kind')}: {str(item.get('text') or '').strip()}")
    return "\n".join(lines)


def _facts_from_capture(meta: dict, transcript: str) -> str:
    moments = meta.get("moments") or []
    if moments:
        return _moments_markdown(meta)
    summary = _summary_from_transcript(transcript)
    return summary or "_No marked facts yet._"


def _briefing_from_capture(meta: dict, transcript: str) -> str:
    facts = _facts_from_capture(meta, transcript)
    title = meta.get("title") or "this capture"
    return (
        f"Briefing from {title}. Use the facts below in a message, document, or another AI. "
        "Keep names, numbers, and dates exact.\n\n"
        f"{facts}"
    )


def _summary_from_transcript(transcript: str) -> str:
    cleaned = []
    for line in (transcript or "").splitlines():
        text = line.strip()
        if text.startswith("[") and "]" in text:
            text = text.split("]", 1)[1].strip()
            if ": " in text[:40]:
                text = text.split(": ", 1)[1]
        if text:
            cleaned.append(text)
    blob = " ".join(cleaned)
    return blob[:400].strip()


def _organized_transcript(transcript: str) -> str:
    from meetings.timeline import organize_transcript

    return organize_transcript(transcript) or "_No speech was transcribed._"


def ollama_status() -> tuple[bool, str]:
    try:
        request = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = json.loads(response.read().decode("utf-8"))
        names = [item.get("name") or item.get("model") or "" for item in payload.get("models", [])]
        if any(name == MODEL or name.startswith(f"{MODEL}:") or name.startswith(MODEL) for name in names):
            return True, f"Ollama is ready with {MODEL}."
        if names:
            return False, f"Ollama is running, but {MODEL} is not installed."
        return False, "Ollama is running, but no models are installed."
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return False, f"Ollama is not reachable ({exc})."


def write_notes(folder: Path, markdown: str, shots: list[dict]) -> None:
    from meetings.store import write_text
    write_text(folder / "notes.md", markdown)
    write_text(folder / "notes.html", render_notes_html(folder, markdown, shots))


def render_notes_html(folder: Path, markdown: str = "", shots: list[dict] | None = None) -> str:
    from meetings.timeline import build_timeline, shot_reason

    view = build_timeline(folder, persist=False)
    details = view["details"]
    title = details.get("title") or folder.name
    blocks = [
        f"<h1>{_escape(title)}</h1>",
        "<dl class='details'>",
    ]
    for label, key in (
        ("Mode", "mode"),
        ("Started", "started"),
        ("Ended", "ended"),
        ("Duration", "duration"),
        ("App", "app"),
        ("Window", "window"),
        ("Audio", "audio"),
        ("Language", "language"),
        ("Privacy", "privacy"),
        ("Screenshots", "screenshots"),
        ("Transcript", "transcript_status"),
    ):
        value = details.get(key)
        if value in ("", None):
            continue
        if key == "transcript_status":
            value = f"{value} · {details.get('transcript_words') or 0} words"
        blocks.append(f"<div><dt>{_escape(label)}</dt><dd>{_escape(str(value))}</dd></div>")
    blocks.append("</dl>")
    if view["summary"]:
        blocks.append("<h2>Notes</h2>")
        blocks.append(f"<pre>{_escape(view['summary'])}</pre>")
    blocks.append("<h2>Transcript</h2>")
    if not view["chapters"]:
        blocks.append("<p>No transcript or screenshots were saved.</p>")
    shot_number = {shot["file"]: index + 1 for index, shot in enumerate(view["shots"])}
    for chapter in view["chapters"]:
        start = _clock(chapter.get("start") or 0)
        end = _clock(chapter.get("end") or chapter.get("start") or 0)
        stamp = start if start == end else f"{start} – {end}"
        speech = " ".join(
            f"{segment.get('speaker')}: {segment.get('text')}".strip()
            if segment.get("speaker")
            else (segment.get("text") or "").strip()
            for segment in chapter.get("speech") or []
            if segment.get("text")
        )
        blocks.append(f"<section class='chapter'><p class='stamp'>{_escape(stamp)}</p><p>{_escape(speech or 'No speech in this stretch.')}</p>")
        for shot in chapter.get("shots") or []:
            number = shot_number.get(shot["file"], 0)
            blocks.append(
                f"<figure><img src='screenshots/{_escape(shot['file'])}' alt='Screenshot {number}'>"
                f"<figcaption>Screenshot {number} of {len(view['shots'])} · {_clock(shot['time'])} · {_escape(shot_reason(shot.get('reason') or ''))} {_escape(shot.get('description') or '')}</figcaption></figure>"
            )
        blocks.append("</section>")
    if markdown and not view["events"]:
        blocks.append(f"<pre>{_escape(markdown)}</pre>")
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><title>{_escape(title)}</title>
<style>
body{{font:16px/1.55 system-ui,Segoe UI,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;color:#242c27;background:#f8f6f0}}
h1{{font:32px Georgia,serif;color:#193f37}}
h2{{font:22px Georgia,serif;color:#193f37;margin-top:28px}}
.meta,.stamp,figcaption,dt{{color:#626d64}}
.stamp{{display:inline-block;min-width:64px;margin-right:10px;font-variant-numeric:tabular-nums}}
.speech{{margin:10px 0}}
.details{{display:grid;grid-template-columns:140px 1fr;gap:6px 16px;margin:18px 0 8px}}
.details div{{display:contents}}
dt{{margin:0}} dd{{margin:0}}
.chapter{{margin:22px 0;padding:14px 16px;background:#fffefa;border:1px solid #e4e6de;border-radius:12px}}
img{{max-width:100%;border:1px solid #dcded6;border-radius:12px}}
figure{{margin:18px 0 24px}}
pre{{white-space:pre-wrap;font:15px/1.5 system-ui}}
</style>
{''.join(blocks)}
</html>
"""


def extract_note_sections(notes: str) -> dict[str, str]:
    text = notes or ""
    sections = {"summary": "", "decisions": "", "actions": "", "outline": "", "facts": "", "briefing": "", "personal": ""}
    current = "skip"
    buckets: dict[str, list[str]] = {key: [] for key in sections}
    buckets["skip"] = []
    for raw in text.splitlines():
        line = raw.strip()
        lower = line.lower().lstrip("# ").strip()
        if lower.startswith("transcript") or lower.startswith("screenshots"):
            break
        if "summary" in lower and line.startswith("#"):
            current = "summary"
            continue
        if "decision" in lower and line.startswith("#"):
            current = "decisions"
            continue
        if ("action" in lower or "follow-up" in lower or "follow up" in lower) and line.startswith("#"):
            current = "actions"
            continue
        if ("outline" in lower or "key point" in lower or "main point" in lower) and line.startswith("#"):
            current = "outline"
            continue
        if ("fact" in lower or "important" in lower or "project" in lower) and line.startswith("#"):
            current = "facts"
            continue
        if ("briefing" in lower or "reusable" in lower or "prompt" in lower) and line.startswith("#"):
            current = "briefing"
            continue
        if ("personal" in lower or "side talk" in lower or "casual" in lower) and line.startswith("#"):
            current = "personal"
            continue
        if line.startswith("#"):
            current = "skip"
            continue
        if current == "skip":
            continue
        if line:
            buckets[current].append(line)
    for key in sections:
        sections[key] = "\n".join(buckets[key]).strip()
    if not sections["summary"]:
        head = text.split("## Transcript", 1)[0].strip()
        lines = [line.strip() for line in head.splitlines() if line.strip() and not line.startswith("#")]
        sections["summary"] = "\n".join(lines[:6])
    return sections


def _clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def duration_label(seconds: float) -> str:
    seconds = max(0, int(seconds))
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes} min"
    if minutes:
        return f"{minutes} min {secs} s"
    return f"{secs} s"


def now_label() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")
