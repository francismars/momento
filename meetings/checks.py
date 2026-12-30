from __future__ import annotations

import time

import numpy as np

import capture_system_or_process_audio as cspa

from meetings.audio import CaptureStream, meeting_target, resample_to_16k, rms
from meetings.notes import MODEL, ollama_status
from meetings.screen import is_blank, preview_window
from meetings.settings import device_label
from meetings.speakers import SpeakerTracker, simple_speaker
from meetings.transcribe import active_device, configure_devices, transcribe_audio, warmup


def capture_clip(
    seconds: float = 3.0,
    pid: int | None = None,
    want_mic: bool = True,
    want_app: bool = False,
) -> tuple[np.ndarray, np.ndarray, bool]:
    mic_stream = CaptureStream(cspa.microphone()) if want_mic else None
    app_stream = None
    used_fallback = False
    if want_app:
        app_stream = CaptureStream(meeting_target(pid))
    mic_parts: list[np.ndarray] = []
    app_parts: list[np.ndarray] = []
    try:
        if mic_stream:
            mic_stream.start()
        if app_stream:
            app_stream.start()
        deadline = time.time() + max(0.6, seconds)
        while time.time() < deadline:
            if mic_stream:
                block = mic_stream.read()
                if block.size:
                    mic_parts.append(resample_to_16k(block, mic_stream.rate))
            if app_stream:
                block = app_stream.read()
                if block.size:
                    app_parts.append(resample_to_16k(block, app_stream.rate))
            if not mic_stream and not app_stream:
                break
            time.sleep(0.01)
    finally:
        if mic_stream:
            mic_stream.stop()
        if app_stream:
            app_stream.stop()
    mic = np.concatenate(mic_parts) if mic_parts else np.zeros(0, dtype=np.float32)
    app = np.concatenate(app_parts) if app_parts else np.zeros(0, dtype=np.float32)
    return mic, app, used_fallback


def _level_text(name: str, samples: np.ndarray) -> str:
    level = rms(samples)
    seconds = samples.size / 16000 if samples.size else 0.0
    if samples.size == 0:
        return f"{name}: no samples captured."
    if level < 0.004:
        return f"{name}: open, but quiet ({level:.3f} over {seconds:.1f}s). Speak or play audio."
    return f"{name}: hearing audio ({level:.3f} over {seconds:.1f}s)."


def test_microphone(seconds: float = 2.5) -> str:
    mic, _app, _fallback = capture_clip(seconds, want_mic=True, want_app=False)
    return _level_text("Microphone", mic)


def test_app_audio(pid: int | None, seconds: float = 2.5) -> str:
    if not pid:
        return "Choose a window on Capture first, then play audio in that app."
    _mic, app, fallback = capture_clip(seconds, pid=pid, want_mic=False, want_app=True)
    prefix = "App audio used the default speakers instead of only that process. " if fallback else ""
    return prefix + _level_text("App audio", app)


def test_screenshot(hwnd: int | None) -> str:
    if not hwnd:
        return "Choose a window on Capture first."
    image, note = preview_window(hwnd)
    if image is None:
        return note or "Could not capture that window."
    if is_blank(image):
        return f"Captured {image.width}×{image.height}, but the image looks blank. {note}".strip()
    extra = f" {note}" if note else ""
    return f"Captured {image.width}×{image.height}.{extra}".strip()


def test_live_captions(language: str, live_device: str, seconds: float = 4.0) -> str:
    configure_devices(live_device=live_device)
    device = warmup(live=True)
    mic, _app, _fallback = capture_clip(seconds, want_mic=True, want_app=False)
    if rms(mic) < 0.004:
        return f"Live model is ready on {device_label(device)}. Microphone was quiet, so speak and test again."
    text = transcribe_audio(mic, language=language, live=True)
    used = active_device()
    if not text:
        return f"Live captions ran on {used}, but no words were recognized. Speak more clearly and try again."
    return f"Live captions on {used}: {text}"


def test_final_transcript(language: str, final_device: str, seconds: float = 4.0) -> str:
    configure_devices(final_device=final_device)
    device = warmup(live=False)
    mic, _app, _fallback = capture_clip(seconds, want_mic=True, want_app=False)
    if rms(mic) < 0.004:
        return f"Final transcript model is ready on {device}. Microphone was quiet, so speak and test again."
    from meetings.transcribe import active_model

    text = transcribe_audio(mic, language=language, live=False)
    used = active_device()
    model = active_model()
    if not text:
        return f"Final transcript ran on {used} with Whisper {model}, but no words were recognized."
    return f"Final transcript on {used} with Whisper {model}: {text}"


def test_speakers(pid: int | None, enabled: bool, seconds: float = 4.0) -> str:
    mic, app, fallback = capture_clip(seconds, pid=pid, want_mic=True, want_app=bool(pid))
    tracker = SpeakerTracker()
    labels = []
    step = 16000
    length = max(mic.size, app.size)
    for start in range(0, max(length, 1), step):
        mic_piece = mic[start : start + step]
        app_piece = app[start : start + step]
        label = tracker.label(mic_piece, app_piece) if enabled else simple_speaker(mic_piece, app_piece)
        if label != "Silence":
            labels.append(label)
    heard = ", ".join(dict.fromkeys(labels)) if labels else "Silence"
    extra = " App audio fell back to default speakers." if fallback else ""
    mode = "Speaker labels" if enabled else "Simple You / Meeting labels"
    return (
        f"{mode}. Mic {rms(mic):.3f}, app {rms(app):.3f}. Heard: {heard}.{extra}"
    )


def test_ocr(hwnd: int | None) -> str:
    from meetings.ocr import ocr_status, read_image_text

    ready = ocr_status()
    if not hwnd:
        return ready + " Choose a window on Capture to read a real frame."
    image, note = preview_window(hwnd)
    if image is None:
        return note or "Could not capture that window."
    text = read_image_text(image, "en")
    if not text:
        return f"{ready} The screenshot was captured, but no text was read."
    snippet = text[:180]
    return f"{ready} Read: {snippet}"


def test_notes() -> str:
    ok, status = ollama_status()
    if not ok:
        return status + " Momento will still save simple notes."
    from meetings.intelligence import claims
    result = claims([dict(text="Sam will send the agenda tomorrow.", start=0)])
    if result:
        return f"{MODEL} returned a source-linked sample: {result[0]['text']}"
    return f"{status} Notes came back empty, so Momento would save the simple fallback."
