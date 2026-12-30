from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from meetings.notes import MODEL, OLLAMA_URL
from meetings.store import ROOT, write_json, read_json

from meetings.store import DATA_ROOT
REMINDERS_PATH = DATA_ROOT / "momento-reminders.json"

ACTION_LABELS = {
    "remember": "Remember this",
    "topic": "Last topic",
    "copy": "Copy organized",
    "prompt": "Make prompt",
    "remind": "Remind me",
}


def recent_caption_lines(lines: list[str], limit: int = 12) -> list[str]:
    cleaned = [line.strip() for line in lines if str(line).strip()]
    return cleaned[-max(1, limit) :]


def clean_caption_text(lines: list[str]) -> str:
    rows = []
    for line in recent_caption_lines(lines, 20):
        text = line
        if text.startswith("[") and "]" in text:
            text = text.split("]", 1)[1].strip()
        rows.append(text)
    return "\n".join(rows).strip()


def local_action_text(kind: str, lines: list[str], screenshot: str = "") -> str:
    spoken = clean_caption_text(lines) or "No captions yet."
    shot = f"\n\nScreenshot: {screenshot}" if screenshot else ""
    if kind == "remember":
        return f"Saved for later.\n\n{spoken}{shot}"
    if kind == "remind":
        return f"Reminder saved.\n\n{spoken}{shot}"
    if kind in {"copy", "captions"}:
        return spoken + shot
    if kind == "prompt":
        return (
            "Use the following conversation excerpt as source material. "
            "Keep names, numbers, dates, and decisions exact. "
            "Ignore greetings and side talk unless they change the facts.\n\n"
            f"{spoken}{shot}"
        )
    return f"Last topic\n\n{spoken}{shot}"


def enhance_action_text(kind: str, source: str, timeout: int = 40) -> str:
    if kind == "captions":
        return source
    instructions = {
        "remember": (
            "Extract only what is worth keeping from this conversation excerpt. "
            "Keep names, numbers, dates, decisions, and project facts exact. "
            "Drop greetings, jokes, and personal chat unless they change a fact. "
            "If nothing important was said, say that in one sentence. Return a short note."
        ),
        "remind": (
            "Write a short reminder from this conversation excerpt. "
            "Keep the useful facts and any promised follow-up. Drop small talk. Return only the reminder."
        ),
        "copy": (
            "Rewrite this conversation excerpt as a clean organized note the user can paste. "
            "Separate personal chat from project information. Keep facts exact. Return only the note."
        ),
        "prompt": (
            "Turn this conversation excerpt into a reusable prompt the user can paste into another AI, "
            "a message, or a document. Keep facts exact. Separate personal chat from project information. "
            "Return only the prompt."
        ),
        "topic": (
            "Summarize the last topic in this conversation. Keep names, numbers, dates, and decisions. "
            "If the talk is personal or joking, say so briefly and still keep any useful facts. "
            "Return a short organized note."
        ),
    }
    instruction = instructions.get(kind) or instructions["topic"]
    prompt = f"{instruction}\n\n{source}"
    try:
        body = json.dumps(
            {
                "model": MODEL,
                "prompt": prompt,
                "stream": False,
                "think": False,
                "options": {"temperature": 0.2, "num_predict": 350},
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            OLLAMA_URL,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        text = (payload.get("response") or "").strip()
        return text or source
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return source


def save_reminder(text: str, capture: str = "", when: str = "", capture_id="", time=0, due: str = "") -> None:
    rows = []
    if REMINDERS_PATH.exists():
        try:
            stored = read_json(REMINDERS_PATH)
            if isinstance(stored, list):
                rows = stored
            else:
                raise ValueError('Invalid reminder file')
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            raise ValueError('Cannot read reminders. Existing file preserved.') from exc
    row = {
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "when": when,
        "capture_id": capture_id,
        "time": time,
        "capture": capture,
        "text": text.strip(),
    }
    if due:
        row["due"] = due
    rows.insert(0, row)
    write_json(REMINDERS_PATH, rows)


def load_reminders() -> list[dict]:
    if not REMINDERS_PATH.exists():
        return []
    try:
        stored = read_json(REMINDERS_PATH)
    except (OSError, json.JSONDecodeError, ValueError):
        return []
    return stored if isinstance(stored, list) else []
