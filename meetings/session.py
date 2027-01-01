from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path

from meetings.audio import MeetingRecorder, compress_review_audio, kept_audio_path, purge_audio
from meetings.modes import notes_kind, profile_for
from meetings.notes import duration_label, now_label, write_notes
from meetings.ocr import ocr_shot_files
from meetings.screen import (
    ScreenshotKeeper,
    WindowGrabber,
    attach_shot_context,
    shot_record,
)
from meetings.store import new_meeting_dir, write_json, write_text, read_json
from meetings.speakers import SpeakerTracker, simple_speaker
from meetings.timeline import format_transcript, parse_live_lines
from meetings.captions import LanguageLock, clean_caption, line_time, replace_span
from meetings.context import ScreenContext
from meetings.vad import has_speech
from meetings.transcribe import (
    active_model,
    caption_samples,
    configure_devices,
    drop_repeated_prefix,
    timed_decode,
    transcribe_detailed,
    transcribe_segments,
    warmup,
)
from meetings.live_mind import LiveMind
from meetings.intelligence import compose
from meetings.windows import WindowInfo


def _audio_source_label(options: dict, window: WindowInfo | None) -> str:
    mic = bool(options.get("capture_mic", True))
    app = bool(options.get("capture_app", True)) and window is not None
    if mic and app:
        return "App audio and microphone"
    if app:
        return "App audio only"
    if mic:
        return "Microphone only"
    return "No audio"


class MeetingSession:
    def __init__(
        self,
        window: WindowInfo | None,
        on_status,
        on_transcript,
        on_shot,
        options: dict | None = None,
        on_caption=None,
        on_mind=None,
        on_captions=None,
    ) -> None:
        self.window = window
        self.on_status = on_status
        self.on_transcript = on_transcript
        self.on_shot = on_shot
        self.on_caption = on_caption or (lambda _text: None)
        self.on_mind = on_mind or (lambda _state: None)
        self.on_captions = on_captions
        self.mind = LiveMind()
        self.options = options or {}
        self._language = LanguageLock(self.options.get("language") or "auto")
        self._caption_lock = threading.RLock()
        self._correct_lock = threading.Lock()
        self._publish_lock = threading.Lock()
        self._speaker_lock = threading.Lock()
        self._stable_lines: list[str] = []
        self._draft_lines: list[str] = []
        self._recent_texts: list[str] = []
        self._correct_cursor = 0
        self._corrected_until = 0.0
        self.folder: Path | None = None
        self.recorder: MeetingRecorder | None = None
        self.grabber: WindowGrabber | None = None
        self.keeper: ScreenshotKeeper | None = None
        self.screen = ScreenContext()
        self.paused = False
        self.running = False
        self.live_lines: list[str] = []
        self.name_overrides = {}
        self._uncertain = set()
        self.rewind_floor = 0
        self.moments: list[dict] = []
        self._meta_lock = threading.RLock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._live_cursor = 0
        self.started_at = 0.0
        self.meta: dict = {}
        title = self.window.title if self.window else ""
        mode = self.options.get("mode") or "Meeting"
        self.profile = profile_for(mode, title)
        self.speakers = SpeakerTracker()  # Load voice weights only when capture starts.

    def start(self) -> None:
        title = (self.options.get("title") or (self.window.title if self.window else "Voice note")).strip()
        mode = self.options.get("mode") or "Meeting"
        window_title = self.window.title if self.window else ""
        self.profile = profile_for(mode, window_title)
        self.speakers = SpeakerTracker.for_capture(mode, window_title)
        from .companion import configure
        configure(self.speakers, self.options)
        if self.options.get("match_voices") and self.options.get("speaker_labels", True) and self.options.get("capture_app", True):
            from .profiles import load
            self.speakers.templates = load()
        self.folder = new_meeting_dir(title)
        self.started_at = time.time()
        self.meta = {
            "schema": 2, "id": uuid.uuid4().hex, "state": "recording",
            "title": title,
            "summary_style": self.options.get("summary_style","Automatic"),
            "auto_title": self.options.get("auto_title", False),
            "expected_speakers": self.options.get("expected_speakers",0),
            "tags": [self.options["project"]] if self.options.get("project") else [],
            "single_voice": bool(self.options.get("single_voice")),
            "describe_images": self.options.get("describe_images", False),
            "mode": mode,
            "notes_kind": notes_kind(mode, window_title),
            "window": self.window.label if self.window else "Microphone only",
            "pid": self.window.pid if self.window else None,
            "hwnd": self.window.hwnd if self.window else None,
            "exe": self.window.exe if self.window else "",
            "started": now_label(),
            "private_mode": not bool(self.options.get("keep_audio")),
            "keep_audio": bool(self.options.get("keep_audio")),
            "audio_expires": time.time() + 86400 if self.options.get("temporary_audio") else None,
            "note_focus": self.options.get("note_focus", ""),
            "language": self.options.get("language") or "auto",
            "audio_source": _audio_source_label(self.options, self.window),
            "capture_mic": bool(self.options.get("capture_mic", True)),
            "capture_app": bool(self.options.get("capture_app", True)) and self.window is not None,
            "capture_screen": bool(self.options.get("capture_screen", True)) and self.window is not None,
            "auto_screenshots": bool(self.options.get("auto_screenshots", True))
            and bool(self.options.get("capture_screen", True))
            and self.window is not None,
            "live_captions": bool(self.options.get("live_captions", True)),
            "speaker_labels": bool(self.options.get("speaker_labels", True)),
            "write_notes": bool(self.options.get("write_notes", True)),
            "read_screenshots": bool(self.options.get("read_screenshots", True)),
            "live_device": self.options.get("live_device") or "auto",
            "final_device": self.options.get("final_device") or "auto",
            "shot_interval": self.profile.get("shot_interval"),
        }
        configure_devices(
            live_device=self.meta["live_device"],
            final_device=self.meta["final_device"],
        )
        write_json(self.folder / "meeting.json", self.meta)
        capture_mic = bool(self.options.get("capture_mic", True))
        capture_app = bool(self.options.get("capture_app", True)) and self.window is not None
        capture_screen = bool(self.options.get("capture_screen", True)) and self.window is not None
        if not capture_mic and not capture_app:
            raise RuntimeError("Choose a microphone or app audio before starting.")
        pid = self.window.pid if self.window else 0
        self.recorder = MeetingRecorder(
            pid,
            self.folder,
            capture_mic=capture_mic,
            capture_app=capture_app,
        )
        self.recorder.buffer_seconds = max(45, self.options.get("rewind",0)+2)
        self.recorder.start()
        if capture_screen:
            self.grabber = WindowGrabber(self.window.hwnd)
            self.grabber.start()
            self.profile["smart_frames"] = self.options.get("smart_frames", True)
            self.keeper = ScreenshotKeeper(self.folder, self.started_at, self.profile, window_title)
            self.keeper.clock = self.recorder.elapsed
        self.running = True
        if self.options.get("live_captions", True):
            self.on_caption("Waiting for speech. Fast captions appear first, then a 6-second pass corrects them.")
            self._threads = [
                threading.Thread(target=self._live_loop, daemon=True),
                threading.Thread(target=self._correct_loop, name="live-correct", daemon=True),
            ]
        else:
            self.on_caption("Live captions are off. The full transcript is written after Stop.")
            self._threads = []
        if self.grabber and self.meta.get("auto_screenshots"):
            self._threads.append(threading.Thread(target=self._shot_loop, daemon=True))
        if self.options.get("live_captions", True):
            self._threads.append(threading.Thread(target=self._mind_loop, name="live-ai", daemon=True))
        if self.grabber and self.options.get("screen_context"):
            self._threads.append(threading.Thread(target=self.screen.run, args=(self,), name="screen-context", daemon=True))
        for thread in self._threads:
            thread.start()
        if self.window and "chrome" in (self.window.exe or "").lower():
            self.on_status("Recording. Chrome app audio and screenshots can include other tabs.")
        else:
            self.on_status("Recording. Inform everyone involved.")

    def pause(self) -> None:
        if not self.recorder:
            return
        self.paused = True
        self.recorder.pause()
        if self.grabber:
            self.grabber.pause()
        self.screen.clear()
        self.on_status("Paused.")

    def resume(self) -> None:
        if not self.recorder:
            return
        self.paused = False
        self.rewind_floor = self.recorder.sample_count()
        self.recorder.resume()
        if self.grabber:
            self.grabber.resume()
        self.on_status("Recording.")

    def bookmark(self):
        if not self.grabber or not self.keeper or self.paused:
            return
        shot = self.keeper.bookmark(self.grabber.grab())
        if shot:
            self._update_meta(screenshots=[shot_record(s) for s in self.keeper.saved])
            self.on_shot(shot)
            if shot.blank:
                self.on_status("Protected or blank frame. Continue with audio only.")
        return shot

    def rewind_audio(self):
        seconds = self.options.get("rewind",0)
        if not self.running or self.paused or seconds not in (30,60,120):
            return None
        end = self.recorder.sample_count()
        start = max(self.rewind_floor, end-seconds*16000)
        if end-start < 16000:
            return None
        return start/16000, self.recorder.snapshot(start)[2][:end-start].copy()

    def correct_name(self, old, target):
        from .timeline import parse_live_lines
        with self._caption_lock:
            originals = {row["speaker"] for row in parse_live_lines("\n".join(self._stable_lines+self._draft_lines))}
            self.name_overrides.update({s:target for s in originals if self.name_overrides.get(s,s)==old})
        self._publish_captions()

    def recent_captions(self, limit: int = 12) -> list[str]:
        lines = self.corrected_lines() or self.live_lines
        return lines[-max(1, limit) :]

    def corrected_lines(self) -> list[str]:
        with self._caption_lock:
            from .companion import renamed
            return renamed(self._stable_lines,self.name_overrides)

    def ocr_language(self) -> str:
        requested = self.options.get("language") or "auto"
        if requested != "auto":
            return requested
        current = self._language.current()
        return current if current != "auto" else "en"

    def add_moment(self, kind: str, text: str, screenshot: str = "", *, when=None) -> dict:
        moment = {
            "time": round(self.elapsed() if when is None else when, 1),
            "kind": kind,
            "text": text.strip(),
            "screenshot": screenshot,
        }
        self.moments.append(moment)
        if self.folder:
            self._update_meta(moments=list(self.moments))
        return moment

    def update_last_moment(self, text: str) -> None:
        if not self.moments:
            return
        self.moments[-1]["text"] = text.strip()
        if self.folder:
            self._update_meta(moments=list(self.moments))

    def latest_image(self):
        if not self.grabber:
            return None
        return self.grabber.grab()

    def latest_preview(self, max_edge: int = 960):
        if not self.grabber:
            return None, 0
        return self.grabber.latest_preview(max_edge)

    def elapsed(self) -> float:
        return self.recorder.elapsed() if self.recorder else 0.0

    def levels(self) -> tuple[float, float]:
        return self.recorder.levels() if self.recorder else (0.0, 0.0)

    def _update_meta(self, **fields):
        with self._meta_lock:
            if self._stop.is_set():
                return
            self.meta.update(fields)
            write_json(self.folder / "meeting.json", self.meta)

    def request_stop(self):
        if self.recorder:
            self.recorder.request_stop()
        self.running = False
        self._stop.set()
        self.screen.clear()

    def abort(self):
        self.request_stop()
        try:
            if self.recorder:
                self.recorder.close()
        finally:
            try:
                if self.grabber:
                    self.grabber.stop()
            finally:
                if self.folder and not self.options.get("keep_audio"):
                    purge_audio(self.folder)

    def stop(self) -> Path:
        self.request_stop()
        try:
            self._finish()
        finally:
            if self.folder and not self.options.get("keep_audio"):
                try:
                    purge_audio(self.folder)
                    self.meta.update(audio_kept=False, audio_file="")
                except OSError:
                    self.meta["state"] = "cleanup_pending"
                    write_json(self.folder / "meeting.json", self.meta)
                    raise
        self.meta["state"] = "interrupted" if self.meta.get("interruption") else "ready"
        write_json(self.folder / "meeting.json", self.meta)
        return self.folder

    def _finish(self) -> Path:
        if not self.folder or not self.recorder:
            raise RuntimeError("Capture did not start cleanly.")
        with self._meta_lock:
            self.meta.update(ended=now_label(), state="processing")
        if self.grabber:
            self.grabber.stop()
        self.recorder.stop()
        if self.recorder.errors:
            self.meta.update(interruption="An audio input stopped early.")
            self.on_status("Audio interrupted. Processing the available portion.")
        self.meta["duration_seconds"] = round(self.elapsed(), 2)
        self.meta["duration_label"] = duration_label(self.elapsed())
        for thread in self._threads:
            if thread.name not in {"live-ai", "screen-context"}:
                thread.join(timeout=8)
        if self.options.get("live_captions", True):
            self._correct_ready(final=True)
        write_json(self.folder / "meeting.json", self.meta)
        self.on_status("Making the final transcript…")
        try:
            warmup(live=False)
        except Exception:
            pass
        language = self._language.pinned or self.options.get("language") or "auto"
        self.meta["detected_language"] = language
        transcript, segments = self._final_transcript(language)
        from .captions import apply_vocabulary
        from .settings import saved_vocabulary
        try:
            apply_vocabulary(segments,saved_vocabulary())
            if any(r.get("original_text") for r in segments):
                transcript=format_transcript(segments)
        except Exception as exc:
            self.meta["dictionary_error"]=type(exc).__name__
        self.meta["voice_review_count"]=sum(bool(r.get("review_voice")) for r in segments)
        write_text(self.folder / "transcript.txt", transcript)
        write_json(self.folder / "transcript.json", segments)
        self._keep_or_delete_audio(transcript)
        shots = [shot_record(shot) for shot in self.keeper.saved] if self.keeper else []
        shots = attach_shot_context(shots, segments, self.window.title if self.window else "")
        if shots and self.options.get("read_screenshots", True):
            self.on_status("Reading text from screenshots…")
            shots = ocr_shot_files(
                self.folder,
                shots,
                self.ocr_language() if language == "auto" else language,
                video_like=bool(self.profile.get("video_like")),
            )
        self.meta["screenshots"] = shots
        self.meta["screenshot_count"] = len(shots)
        self.meta["blank_screenshots"] = bool(self.keeper.blank_warning) if self.keeper else False
        self.meta["transcript_words"] = len(transcript.split())
        self.meta["transcript_status"] = "saved" if transcript.strip() else "empty"
        self.meta["live_caption_lines"] = len(self.live_lines)
        self.meta["moments"] = list(self.moments)
        corrected = self.corrected_lines() or self.live_lines
        if corrected:
            self.mind.ingest(corrected)
        self.meta["live_mind"] = self.mind.snapshot()
        from meetings.transcribe import active_device
        self.meta["final_device_used"] = active_device()
        self.meta["final_model"] = active_model()
        write_json(self.folder / "meeting.json", self.meta)
        from .enrich import describe_batch, outline
        if self.meta.get("describe_images") and shots:
            self.on_status("Describing up to six screenshots locally…")
            try:
                describe_batch(self.folder, shots)
            except Exception as exc:
                self.meta["image_error"] = type(exc).__name__
        self.on_status("Finding chapters…")
        outline(self.meta, segments)
        self.on_status("Writing notes…")
        notes = compose(self.meta, segments, shots, transcript)
        write_json(self.folder / "meeting.json", self.meta)
        write_notes(self.folder, notes, shots)
        self.on_status(f"Saved notes in {self.folder.name}")
        return self.folder

    def _shot_loop(self) -> None:
        time.sleep(0.8)
        wait = float(self.profile.get("shot_loop") or 2.0)
        while not self._stop.is_set():
            if not self.paused and self.grabber and self.keeper:
                image = self.grabber.grab()
                if image is not None and not self.paused and not self._stop.is_set():
                    shot = self.keeper.consider(image, "change")
                    if shot:
                        self._update_meta(screenshots=[shot_record(s) for s in self.keeper.saved])
                        self.on_shot(shot)
                        if shot.blank:
                            self.on_status("Window capture is blank. Signal Screen Security may be blocking screenshots.")
            self._stop.wait(wait)

    def _mind_loop(self) -> None:
        while not self._stop.wait(12.0):
            if self.paused or not self.options.get("live_ai", True):
                continue
            if self._pending_live_samples()>48000 or not self.mind.needs_ai():
                continue
            try:
                state = self.mind.update_with_ai()
            except Exception:
                continue
            if self._stop.is_set():
                return
            self.on_mind(state)
            if self.folder:
                self._update_meta(live_mind=state)

    def _live_loop(self) -> None:
        first = True
        while not self._stop.wait(0.7 if first else 0.45):
            first = False
            self._transcribe_live_chunk()
            while self._pending_live_samples() >= 32000 and not self._stop.is_set() and not self.paused:
                self._transcribe_live_chunk()
        self._transcribe_live_chunk(final=True)

    def _correct_loop(self) -> None:
        while not self._stop.wait(0.4):
            self._correct_ready(final=False)
        self._correct_ready(final=True)

    def _pending_live_samples(self) -> int:
        if not self.recorder:
            return 0
        return max(0, self.recorder.sample_count() - self._live_cursor)

    def _publish_captions(self, status: str | None = None) -> None:
        with self._publish_lock:
            self._publish_snapshot(status)

    def _publish_snapshot(self,status):
        with self._caption_lock:
            from .companion import renamed
            self.live_lines = renamed(self._stable_lines+self._draft_lines,self.name_overrides)
            lines = list(self.live_lines)
            draft_from = self._corrected_until
            uncertain = sorted(self._uncertain)
        payload = {"lines": lines, "draft_from": draft_from, "uncertain": uncertain}
        if self.on_captions:
            self.on_captions(payload)
        elif lines:
            self.on_transcript(lines[-1])
        if status:
            self.on_caption(status)
        corrected = self.corrected_lines()
        state = self.mind.ingest(corrected)
        if self._stop.is_set() and not lines:
            return
        self.on_mind(state)
        if self.folder and not self._stop.is_set():
            if lines:
                write_text(self.folder / "live_captions.txt", "\n".join(lines))
            self._update_meta(
                live_mind=state,
                detected_language=self._language.current(),
                live_captions=lines[-80:],
            )

    def _transcribe_live_chunk(self, final: bool = False) -> None:
        if self.paused or not self.recorder:
            return
        overlap = 11200
        self._live_cursor = max(self._live_cursor, self.recorder.sample_count() - 40 * 16000)
        start = max(0, self._live_cursor - overlap)
        mic, meeting, mixed = self.recorder.snapshot(start)
        chunk_mixed = mixed
        min_samples = 8000 if final else 19200
        pending = max(0, start + len(mixed) - self._live_cursor)
        if pending < (4000 if final else 32000) or chunk_mixed.size < min_samples:
            peak = float(abs(mixed).max()) if mixed.size else 0.0
            if not final and mixed.size >= 16000 and peak < 0.002:
                self.on_caption("No audio detected yet. Make sure the call or video is playing.")
            return
        caption_start = self._live_cursor
        self._live_cursor = start + len(mixed)
        mic_chunk, meeting_chunk = mic, meeting
        chunk = caption_samples(mic_chunk, meeting_chunk, chunk_mixed)
        if float(abs(chunk).max()) < 0.002:
            if not self.live_lines:
                self.on_caption("No audio detected yet. Make sure the call or video is playing.")
            return
        if not has_speech(chunk):
            if not self.live_lines:
                self.on_caption("Waiting for speech. Music or silence is held until someone speaks.")
            return
        if self.options.get("speaker_labels", True):
            with self._speaker_lock:
                speaker = self.speakers.label(mic_chunk[-pending:], meeting_chunk[-pending:])
        else:
            speaker = simple_speaker(mic_chunk, meeting_chunk)
        self.on_caption("Writing fast captions…")
        language = self._language.current()
        try:
            text, detected = transcribe_detailed(chunk, language=language, live=True, previous=self._recent_texts)
        except Exception as exc:
            self.on_status(f"Live transcription error: {exc}")
            self.on_caption(f"Live transcription error: {exc}")
            return
        self._language.observe(detected, text)
        text = clean_caption(text, self._language.current() if self._language.current() != "auto" else detected, self._recent_texts)
        if text and self.live_lines:
            previous = self.live_lines[-1].split(": ", 1)[-1]
            text = drop_repeated_prefix(previous, text)
            text = clean_caption(text, self._language.current(), self._recent_texts)
        if text:
            seconds = int(caption_start / 16000)
            stamp = f"{seconds//60:02}:{seconds%60:02}"
            line = f"[{stamp}] {speaker}: {text}"
            with self._caption_lock:
                if seconds + 0.01 >= self._corrected_until:
                    self._draft_lines.append(line)
                    self._recent_texts.append(text)
                    self._recent_texts = self._recent_texts[-8:]
            self._publish_captions("Fast captions are updating. Earlier lines are corrected after about 6 seconds.")
        elif not self.live_lines:
            self.on_caption("Listening. Speech is present, waiting for a clearer phrase.")

    def _correct_ready(self, final: bool = False) -> None:
        if not self.recorder or (self.paused and not final):
            return
        window = 6 * 16000
        tail = 0 if final else 2 * 16000
        with self._correct_lock:
            available = max(0, self.recorder.sample_count() - tail)
            # The recorder only holds 45 s. Never replace older drafts using zero-filled audio.
            self._correct_cursor = max(self._correct_cursor, available-40*16000)
            while self._correct_cursor + (16000 if final else window) <= available:
                end = available if final and available - self._correct_cursor < window + 16000 else self._correct_cursor + window
                if end <= self._correct_cursor:
                    break
                self._correct_span(self._correct_cursor, end)
                if final and end==available:
                    self._correct_cursor=end
                    break
                self._correct_cursor = max(self._correct_cursor + 1, end - 16000)
                if not final:
                    break

    def _correct_span(self, start: int, end: int) -> None:
        if not self.recorder or end <= start:
            return
        mic, meeting, mixed = self.recorder.snapshot(start)
        take = min(len(mixed), end - start)
        mic, meeting, mixed = mic[:take], meeting[:take], mixed[:take]
        chunk = caption_samples(mic, meeting, mixed)
        start_s = start / 16000
        end_s = end / 16000
        replacement: list[str] = []
        if has_speech(chunk):
            language = self._language.current()
            try:
                rows, detected = timed_decode(chunk, language)
            except Exception as exc:
                self.on_status(f"Caption correction error: {exc}")
                return
            previous: list[str] = []
            for left, right, text in rows:
                text = clean_caption(text, language if language != "auto" else detected, previous)
                if not text:
                    continue
                self._language.observe(detected, text)
                pinned = self._language.current()
                text = clean_caption(text, pinned if pinned != "auto" else detected, previous)
                if not text:
                    continue
                seconds = int(start_s + max(left, 0))
                left_i = int(max(left, 0) * 16000)
                right_i = int(max(right, left) * 16000)
                if self.options.get("speaker_labels", True):
                    with self._speaker_lock:
                        speaker = self.speakers.label_range(mic, meeting, left_i, right_i)
                else:
                    speaker = simple_speaker(mic[left_i:right_i], meeting[left_i:right_i])
                stamp = f"{seconds//60:02}:{seconds%60:02}"
                replacement.append(f"[{stamp}] {speaker}: {text}")
                previous.append(text)
        with self._caption_lock:
            current = list(self._stable_lines) + list(self._draft_lines)
            from .captions import safe_revision
            draft = [line for line in current if start_s <= line_time(line) < end_s]
            stamps = {line_time(line) for line in draft}
            self._uncertain.difference_update(stamps)
            if draft and (not replacement or safe_revision(draft,replacement) is draft):
                self._uncertain.update(stamps)
            if replacement:
                current = replace_span(current, start_s, end_s, replacement)
            # A quiet or failed second pass must never erase an existing caption.
            self._stable_lines = [line for line in current if line_time(line) < end_s]
            self._draft_lines = [line for line in current if line_time(line) >= end_s]
            self._corrected_until = max(self._corrected_until,end_s)
            self._recent_texts = [line.split(": ", 1)[-1] for line in self._stable_lines[-8:]]
        if replacement or current or self.live_lines:
            self._publish_captions("Corrected captions are catching up. New lines stay draft for a few seconds.")

    def _final_transcript(self, language: str) -> tuple[str, list[dict]]:
        assert self.folder
        source = kept_audio_path(self.folder) or (self.folder / "mixed.wav")
        try:
            segments = transcribe_segments(source, language=language)
            try:
                segments = self._label_segments(segments)
            except Exception as exc:
                self.meta["speaker_error"] = type(exc).__name__
            if self.name_overrides:
                from .companion import carry_names
                carry_names(segments,self._stable_lines+self._draft_lines,self.name_overrides)
            text = format_transcript(segments)
            if text:
                return text, segments
        except Exception as exc:
            self.meta["transcription_error"] = type(exc).__name__
            self.on_status(f"Transcription unavailable ({exc}). Using the live transcript.")
        self.meta["partial"] = True
        text = "\n".join(self.corrected_lines() or self.live_lines)
        parts = parse_live_lines(text)
        for i, row in enumerate(parts):
            row["end"] = parts[i+1]["start"] if i+1 < len(parts) else self.elapsed()
            row["estimated"] = True
        return text, parts

    def _label_segments(self, segments: list[dict]) -> list[dict]:
        if not self.folder or not segments:
            return segments
        mic_path = self.folder / "microphone.wav"
        meeting_path = self.folder / "meeting.wav"
        if not mic_path.exists() or not meeting_path.exists():
            return segments
        from meetings.speakers import label_wav_segments
        return label_wav_segments(self.folder, segments, self.meta, self.speakers.templates)

    def _keep_or_delete_audio(self, transcript: str) -> None:
        assert self.folder
        if self.options.get("keep_audio"):
            compressed = compress_review_audio(self.folder)
            self.meta.update(audio_kept=bool(compressed), audio_file=compressed.name if compressed else "")
            write_json(self.folder / "meeting.json", self.meta)
            if compressed and compressed.suffix.lower() != ".wav":
                for name in ("microphone.wav", "meeting.wav", "mixed.wav", "encoding.m4a"):
                    (self.folder / name).unlink(missing_ok=True)
            return
        purge_audio(self.folder)
        self.meta["audio_kept"] = False
        self.meta["audio_file"] = ""
        write_json(self.folder / "meeting.json", self.meta)


def retranscribe_capture(folder: Path, language: str = "", on_status=None, *, preview=False):

    status = on_status or (lambda _text: None)
    source = kept_audio_path(folder)
    if source is None:
        raise RuntimeError("This capture has no audio left to transcribe again.")
    meta = read_json(folder / "meeting.json") if (folder / "meeting.json").exists() else {}
    language = language or meta.get("language") or "auto"
    if language == "auto" and meta.get("detected_language") not in (None, "", "auto"):
        language = meta.get("detected_language")
    status("Making the final transcript…")
    try:
        warmup(live=False)
    except Exception:
        pass
    segments = transcribe_segments(source, language=language or meta.get("language") or "auto")
    mic_path = folder / "microphone.wav"
    meeting_path = folder / "meeting.wav"
    if mic_path.exists() and meeting_path.exists():
        from meetings.speakers import label_wav_segments
        segments = label_wav_segments(folder, segments, meta)
    elif meta.get("mode") == "Import" and meta.get("speaker_labels", True) and source.name == "mixed.wav":
        from .speakers import label_import
        segments = label_import(source, segments)
    text = format_transcript(segments)
    if not text.strip():
        raise ValueError("No speech found. Previous transcript preserved.")
    if preview:
        return segments
    if meta.get("transcript_edited") or (folder / "transcript.txt").exists():
        raise ValueError("Review this replacement in Library first.")
    return apply_revision(folder, segments)


def apply_revision(folder, segments):
    from meetings.history import checkpoint, restore
    text = format_transcript(segments)
    if not text.strip():
        raise ValueError("No speech found.")
    old = checkpoint(folder)
    try:
        return _publish(folder, segments, text)
    except Exception:
        restore(folder, old)
        raise


def _publish(folder, segments, text):
    meta = read_json(folder / "meeting.json")
    language = meta.get("language", "auto")
    meta.update(transcript_edited=False, notes_stale=False, partial=False)
    if meta.get("mode") != "Import" or meta.get("state") != "processing":
        meta["state"] = "ready"
    write_text(folder / "transcript.txt", text)
    write_json(folder / "transcript.json", segments)
    shots = attach_shot_context(meta.get("screenshots") or [], segments, meta.get("window") or "")
    if shots and meta.get("read_screenshots", True):
        detected = meta.get("detected_language") or language
        ocr_lang = language if language != "auto" else (detected if detected not in (None, "", "auto") else "en")
        video_like = "youtube" in str(meta.get("window") or "").lower()
        shots = ocr_shot_files(folder, shots, ocr_lang, video_like=video_like)
    meta["screenshots"] = shots
    meta["transcript_words"] = len(text.split())
    meta["transcript_status"] = "saved" if text.strip() else "empty"
    meta["final_model"] = active_model()
    write_json(folder / "meeting.json", meta)
    from .enrich import outline
    meta["auto_title"] = False
    outline(meta, segments)
    notes = compose(meta, segments, shots, text)
    write_json(folder / "meeting.json", meta)
    write_notes(folder, notes, shots)
    return text
