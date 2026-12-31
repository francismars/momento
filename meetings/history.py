"""Versioned transcript replacements and restart cleanup."""
import shutil
import time
from datetime import datetime
from .store import write_json, read_json, write_text, read_text, list_meetings
from .audio import purge_audio, finalize_audio

FILES = ("transcript.txt", "transcript.json", "notes.md", "notes.html", "meeting.json", "evidence.json")


def checkpoint(folder):
    revision = folder / "_history" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    revision.mkdir(parents=True)
    for name in FILES:
        if (folder / name).is_file():
            shutil.copyfile(folder / name, revision / name)
    (revision / "complete").touch()
    return revision


def restore(folder, revision):
    if revision.parent != folder / "_history" or not (revision / "complete").exists():
        raise ValueError("Incomplete revision")
    checkpoint(folder)
    for name in FILES:
        source = revision / name
        if source.exists():
            write_text(folder / name, read_text(source))
        else:
            (folder / name).unlink(missing_ok=True)


def expire_audio(folder, now=None, *, meta=None):
    """Enforce an opt-in expiry while running and on the next launch."""
    path = folder / "meeting.json"
    if not path.exists():
        return False
    if meta is None:
        meta = read_json(path)
    deadline = meta.get("audio_expires")
    if not deadline or (now if now is not None else time.time()) < deadline:
        return False
    purge_audio(folder)
    meta.update(audio_kept=False, keep_audio=False, audio_file="", audio_expires=None)
    write_json(path, meta)
    return True


def startup_recovery(expiry=None):
    messages = []
    for folder in list_meetings():
        try:
            path = folder / "meeting.json"
            if not path.exists():
                continue
            meta = read_json(path)
            expire_audio(folder,meta=meta)
            if expiry is not None and meta.get("audio_expires"):
                expiry[folder]=float(meta["audio_expires"])
            if meta.get("schema") != 2 or meta.get("state") not in {"recording", "processing", "cleanup_pending"}:
                continue
            recovered = _recover_transcript(folder, meta)
            if not meta.get("keep_audio"):
                purge_audio(folder)
                meta.update(audio_kept=False, state="interrupted")
                messages.append(
                    "Interrupted capture. Temporary audio removed."
                    + (" A partial transcript was kept." if recovered else "")
                )
            else:
                if (folder / "mix.complete").exists() and (folder / "mixed.wav").exists():
                    for name in ("mic.pcm", "app.pcm", "mix.complete"):
                        (folder / name).unlink(missing_ok=True)
                elif any((folder / name).exists() for name in ("mic.pcm", "app.pcm")):
                    finalize_audio(folder)
                from .audio import kept_audio_path
                meta.update(state="interrupted", audio_kept=bool(kept_audio_path(folder)))
                messages.append(
                    "Interrupted capture. Check Library for recoverable audio."
                    + (" A partial transcript was kept." if recovered else "")
                )
            if recovered:
                meta["partial"] = True
                meta["transcript_status"] = "saved"
            write_json(path, meta)
        except Exception as exc:
            messages.append(f"Recovery needs attention in {folder.name}: {exc}")
    return messages


def _recover_transcript(folder, meta) -> bool:
    transcript = folder / "transcript.txt"
    if transcript.exists() and read_text(transcript).strip():
        return False
    live = folder / "live_captions.txt"
    lines = []
    if live.exists():
        lines = [line for line in read_text(live).splitlines() if line.strip()]
    if not lines:
        lines = [str(line) for line in (meta.get("live_captions") or []) if str(line).strip()]
    if not lines:
        mind = meta.get("live_mind") or {}
        lines = [str(line) for line in (mind.get("lines") or []) if str(line).strip()]
    if not lines:
        return False
    write_text(transcript, "\n".join(lines))
    meta["transcript_words"] = len(" ".join(lines).split())
    meta["live_caption_lines"] = len(lines)
    return True
