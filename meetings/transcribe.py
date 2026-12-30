from __future__ import annotations

from pathlib import Path

import numpy as np
import threading
import os
import wave
from collections import defaultdict
from functools import wraps

from meetings.audio import TARGET_RATE, read_wav, rms
from meetings.captions import (
    LanguageLock,
    clean_caption,
    filter_segments,
    normalize_language,
)
from meetings.vad import has_speech, lift_quiet
from meetings.inference import decoding
from meetings.store import ROOT

_CREATE_LOCK = threading.Lock()
_STATE_LOCK = threading.Lock()
_DEVICE_LOCKS: dict[str, threading.RLock] = defaultdict(threading.RLock)
_LIVE_DEVICE = ""


def serialized(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        device = "CPU"
        for value in list(args) + list(kwargs.values()):
            if value in ("NPU", "GPU.0", "GPU.1", "CPU"):
                device = value
                break
        with _DEVICE_LOCKS[device], decoding():
            return fn(*args, **kwargs)
    return run


LIVE_MODEL_DIR = ROOT / "models" / "whisper-small-int8-ov"
LIVE_MODEL_ID = "OpenVINO/whisper-small-int8-ov"
FINAL_MODEL_DIR = ROOT / "models" / "whisper-medium-int8-ov"
FINAL_MODEL_ID = "OpenVINO/whisper-medium-int8-ov"
MODEL_DIR = LIVE_MODEL_DIR
MODEL_ID = LIVE_MODEL_ID

_PIPELINES: dict[str, object] = {}
_WHISPER_MODELS: dict[str, object] = {}
_LIVE_DEVICES = ("NPU", "GPU.0", "CPU")
_FINAL_DEVICES = ("GPU.0", "NPU", "CPU")
_ACTIVE_DEVICE = "CPU"
_ACTIVE_MODEL = "small"
_LIVE_CHOICE = "auto"
_FINAL_CHOICE = "auto"


def active_device() -> str:
    return _ACTIVE_DEVICE


def active_model() -> str:
    return _ACTIVE_MODEL


def configure_devices(live_device: str | None = None, final_device: str | None = None) -> None:
    global _LIVE_CHOICE, _FINAL_CHOICE
    if live_device is not None:
        _LIVE_CHOICE = live_device or "auto"
    if final_device is not None:
        _FINAL_CHOICE = final_device or "auto"


def device_order(live: bool = True, choice: str | None = None) -> tuple[str, ...]:
    auto = _LIVE_DEVICES if live else _FINAL_DEVICES
    selected = choice if choice is not None else (_LIVE_CHOICE if live else _FINAL_CHOICE)
    if not selected or selected == "auto":
        return auto
    rest = tuple(device for device in auto if device != selected)
    if selected in ("NPU", "GPU.0", "CPU"):
        return (selected,) + rest
    return auto


def _language_token(language: str | None) -> str | None:
    lang = normalize_language(language)
    if lang == "auto":
        return None
    return f"<|{lang}|>"


def _model_ready(folder: Path) -> bool:
    files = [f"openvino_{part}.{ext}" for part in ("encoder_model", "decoder_model", "tokenizer", "detokenizer")
             for ext in ("bin", "xml")] + ["config.json", "generation_config.json"]
    return all((folder / f).is_file() and (folder / f).stat().st_size for f in files)


def ensure_model(live: bool = True) -> Path:
    folder = LIVE_MODEL_DIR if live else FINAL_MODEL_DIR
    model_id = LIVE_MODEL_ID if live else FINAL_MODEL_ID
    if _model_ready(folder):
        return folder
    if os.getenv("HF_HUB_OFFLINE") == "1":
        raise RuntimeError(f"Missing local model: {folder.name}")
    from huggingface_hub import snapshot_download

    folder.mkdir(parents=True, exist_ok=True)
    snapshot_download(model_id, local_dir=str(folder))
    return folder


def final_model_name() -> str:
    return "medium" if _model_ready(FINAL_MODEL_DIR) else "small"


def _pipeline_key(device: str, live: bool) -> str:
    folder = LIVE_MODEL_DIR if live or not _model_ready(FINAL_MODEL_DIR) else FINAL_MODEL_DIR
    return f"{folder}|{device}"


def _openvino_pipeline(device: str, live: bool = True):
    key = _pipeline_key(device, live)
    if key not in _PIPELINES:
        with _CREATE_LOCK:
            if key not in _PIPELINES:
                import openvino_genai as ov_genai

                if live:
                    folder = ensure_model(live=True)
                else:
                    try:
                        folder = ensure_model(live=False)
                    except Exception:
                        folder = ensure_model(live=True)
                    if not _model_ready(folder):
                        folder = ensure_model(live=True)
                _PIPELINES[f"{folder}|{device}"] = ov_genai.WhisperPipeline(str(folder), device)
                key = f"{folder}|{device}"
    return _PIPELINES[key]


def warmup_all() -> tuple[str, str]:
    live = warmup(live=True)
    try:
        final = warmup(live=False)
    except Exception:
        final = live
    return live, final


def warmup(live: bool = True) -> str:
    devices = device_order(live=live)
    last_error = None
    for device in devices:
        try:
            with _DEVICE_LOCKS[device], decoding():
                pipe = _openvino_pipeline(device, live=live)
                silence = np.zeros(16000, dtype=np.float32)
                pipe.generate(silence, task="transcribe")
            _set_active(device, "small" if live else final_model_name())
            return device
        except Exception as exc:
            last_error = exc
            _PIPELINES.pop(_pipeline_key(device, live), None)
    raise RuntimeError(f"OpenVINO Whisper unavailable: {last_error}")


def _set_active(device: str, model: str) -> None:
    global _ACTIVE_DEVICE, _ACTIVE_MODEL
    with _STATE_LOCK:
        _ACTIVE_DEVICE = device
        _ACTIVE_MODEL = model


def _result_text(result) -> str:
    texts = getattr(result, "texts", None)
    if texts:
        return " ".join(part.strip() for part in texts if str(part).strip()).strip()
    return str(result).strip()


def _result_language(result, fallback: str | None = None) -> str:
    detected = normalize_language(getattr(result, "language", None) or fallback)
    return detected


def _transcribe_openvino(samples: np.ndarray, devices: tuple[str, ...], language: str | None, live: bool) -> tuple[str, str]:
    global _LIVE_DEVICE
    kwargs = {"task": "transcribe"}
    token = _language_token(language)
    if token:
        kwargs["language"] = token
    last_error = None
    for device in devices:
        try:
            with _DEVICE_LOCKS[device], decoding():
                pipe = _openvino_pipeline(device, live=live)
                result = pipe.generate(samples.astype(np.float32, copy=False), **kwargs)
            text = _result_text(result)
            _set_active(device, "small" if live else final_model_name())
            if live:
                _LIVE_DEVICE = device
            return text, _result_language(result, language)
        except Exception as exc:
            last_error = exc
            _PIPELINES.pop(_pipeline_key(device, live), None)
    raise RuntimeError(f"OpenVINO transcription failed: {last_error}")


def _transcribe_faster_whisper(samples: np.ndarray, language: str | None, live: bool = True) -> tuple[str, str]:
    from faster_whisper import WhisperModel

    name = "small" if live else ("medium" if final_model_name() == "medium" else "small")
    if name not in _WHISPER_MODELS:
        with _CREATE_LOCK:
            if name not in _WHISPER_MODELS:
                _WHISPER_MODELS[name] = WhisperModel(name, device="cpu", compute_type="int8", local_files_only=os.getenv("HF_HUB_OFFLINE") == "1")
    lang = None if normalize_language(language) == "auto" else normalize_language(language)
    with _DEVICE_LOCKS["CPU"]:
        segments, info = _WHISPER_MODELS[name].transcribe(
            samples,
            language=lang,
            vad_filter=True,
            beam_size=1 if live else 5,
        )
        text = " ".join(segment.text.strip() for segment in segments if segment.text.strip()).strip()
    detected = normalize_language(getattr(info, "language", None) or language)
    return text, detected


def speech_ratio(samples: np.ndarray, frame: int = 480, threshold: float = 0.012) -> float:
    if samples.size < frame:
        return 1.0 if rms(samples) >= threshold else 0.0
    voiced = 0
    total = 0
    for start in range(0, samples.size - frame + 1, frame):
        total += 1
        if rms(samples[start : start + frame]) >= threshold:
            voiced += 1
    return voiced / total if total else 0.0


def trim_silence(samples: np.ndarray, frame: int = 480, threshold: float = 0.01) -> np.ndarray:
    if samples.size < frame:
        return samples
    start = 0
    end = samples.size
    while start + frame < end and rms(samples[start : start + frame]) < threshold:
        start += frame
    while end - frame > start and rms(samples[end - frame : end]) < threshold:
        end -= frame
    pad = TARGET_RATE // 10
    start = max(0, start - pad)
    end = min(samples.size, end + pad)
    return samples[start:end]


def caption_samples(mic: np.ndarray, meeting: np.ndarray, mixed: np.ndarray) -> np.ndarray:
    mic_level = rms(mic)
    meet_level = rms(meeting)
    if meet_level >= 0.01 and meet_level > mic_level * 1.8:
        return meeting
    if mic_level >= 0.01 and mic_level > meet_level * 1.8:
        return mic
    return mixed


def drop_repeated_prefix(previous: str, current: str) -> str:
    from .captions import trim_overlap
    return trim_overlap(previous,current)


def transcribe_detailed(
    samples: np.ndarray,
    language: str | None = None,
    live: bool = False,
    previous: list[str] | None = None,
) -> tuple[str, str]:
    samples = trim_silence(lift_quiet(samples))
    if samples.size < TARGET_RATE // 2 or rms(samples) < 0.004 or speech_ratio(samples) < 0.12:
        return "", normalize_language(language)
    if not has_speech(samples):
        return "", normalize_language(language)
    devices = device_order(live=live)
    try:
        text, detected = _transcribe_openvino(samples, devices, language, live=live)
    except Exception:
        text, detected = _transcribe_faster_whisper(samples, language, live=live)
    cleaned = clean_caption(text, language if normalize_language(language) != "auto" else detected, previous)
    return cleaned, detected


def transcribe_audio(
    samples: np.ndarray,
    model_name: str = "small",
    language: str | None = None,
    live: bool = False,
) -> str:
    text, _detected = transcribe_detailed(samples, language=language, live=live)
    return text


def transcribe_wav(path: Path, model_name: str = "small", language: str | None = None) -> str:
    audio, rate = read_wav(path)
    if rate != TARGET_RATE:
        from meetings.audio import resample_to_16k

        audio = resample_to_16k(audio, rate)
    return transcribe_audio(audio, model_name=model_name, language=language, live=False)


def timed_decode(samples, language):
    samples = lift_quiet(samples)
    kwargs = {"task": "transcribe", "return_timestamps": True}
    if token := _language_token(language):
        kwargs["language"] = token
    for device in device_order(live=False):
        try:
            with _DEVICE_LOCKS[device], decoding():
                pipe = _openvino_pipeline(device, False)
                result = pipe.generate(samples, **kwargs)
            rows = [(part.start_ts, part.end_ts, part.text.strip()) for part in result.chunks or []]
            _set_active(device, final_model_name())
            detected = _result_language(result, language)
            if rows:
                return rows, detected
            if _result_text(result):
                return [(0, len(samples)/TARGET_RATE, _result_text(result))], detected
            return [], detected
        except Exception:
            continue
    from faster_whisper import WhisperModel
    name = final_model_name()
    if name not in _WHISPER_MODELS:
        with _CREATE_LOCK:
            if name not in _WHISPER_MODELS:
                _WHISPER_MODELS[name] = WhisperModel(name, device="cpu", compute_type="int8",
                                                      local_files_only=os.getenv("HF_HUB_OFFLINE") == "1")
    with _DEVICE_LOCKS["CPU"]:
        rows, info = _WHISPER_MODELS[name].transcribe(samples, language=None if normalize_language(language) == "auto" else normalize_language(language),
                                                   vad_filter=True)
        decoded = [(part.start, part.end, part.text.strip()) for part in rows]
    _set_active("CPU", name)
    return decoded, normalize_language(getattr(info, "language", None) or language)


def probe_language(path: Path, language: str | None = None) -> str:
    requested = normalize_language(language)
    if requested != "auto":
        return requested
    lock = LanguageLock("auto")
    with wave.open(str(path), "rb") as source:
        if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (TARGET_RATE, 1, 2):
            raise ValueError("Expected 16 kHz mono PCM16")
        total = source.getnframes()
        window = 8 * TARGET_RATE
        starts = [0]
        if total > window * 2:
            starts.append(max(0, total // 3))
            starts.append(max(0, (total * 2) // 3))
        for start in starts:
            source.setpos(min(start, max(0, total - 1)))
            samples = np.frombuffer(source.readframes(window), dtype="<i2").astype(np.float32) / 32768
            if not has_speech(samples):
                continue
            text, detected = transcribe_detailed(samples, language="auto", live=False)
            lock.observe(detected, text)
            if lock.pinned:
                return lock.pinned
    return lock.current()


def transcribe_segments(path: Path, language: str | None = None, chunk_seconds: float = 24.0) -> list[dict]:
    from .audio import ffmpeg_path
    import tempfile
    import subprocess
    with tempfile.TemporaryDirectory() as work:
        wav = path
        if path.suffix.lower() != ".wav":
            encoder = ffmpeg_path()
            if not encoder:
                raise RuntimeError("FFmpeg required for replay audio.")
            wav = Path(work) / "decode.wav"
            subprocess.run([str(encoder), "-i", str(path), "-ac", "1", "-ar", "16000", str(wav)],
                           check=True, capture_output=True, timeout=600, creationflags=0x08000000)
        chosen = probe_language(wav, language)
        with wave.open(str(wav), "rb") as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (TARGET_RATE, 1, 2):
                raise ValueError("Expected 16 kHz mono PCM16")
            total = source.getnframes()
            chunk = int(max(8, chunk_seconds) * TARGET_RATE)
            step = chunk - int(1.2 * TARGET_RATE)
            segments = []
            previous: list[str] = []
            for start in range(0, total, step):
                source.setpos(start)
                samples = np.frombuffer(source.readframes(chunk), dtype="<i2").astype(np.float32) / 32768
                if rms(samples) >= 0.001 and has_speech(samples):
                    rows, detected = timed_decode(samples, chosen)
                    use_lang = chosen if chosen != "auto" else detected
                    for left, right, text in rows:
                        text = clean_caption(text, use_lang, previous)
                        begin = start / TARGET_RATE + max(left, 0)
                        end = min(total / TARGET_RATE, (start + chunk) / TARGET_RATE,
                                  start / TARGET_RATE + right if right > left else total / TARGET_RATE)
                        if segments and begin < segments[-1]["end"]:
                            if text.casefold() == segments[-1]["text"].casefold():
                                continue
                            text = drop_repeated_prefix(segments[-1]["text"], text)
                            begin = max(begin, segments[-1]["end"])
                        if text and end > begin:
                            segments.append(dict(start=round(begin, 3), end=round(end, 3), text=text, speaker=""))
                            previous.append(text)
                if start + chunk >= total:
                    break
            segments = _repair_segments(wav, segments, chosen)
            return filter_segments(segments, chosen)


def _repair_segments(path: Path, segments: list[dict], language: str) -> list[dict]:
    if not segments:
        return segments
    cleaned: list[dict] = []
    for row in segments:
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        if (
            cleaned
            and text.casefold() == str(cleaned[-1].get("text") or "").casefold()
            and float(row.get("start") or 0) - float(cleaned[-1].get("end") or 0) < 1.6
        ):
            cleaned[-1]["end"] = max(float(cleaned[-1]["end"]), float(row.get("end") or 0))
            continue
        cleaned.append(dict(row))
    repaired = list(cleaned)
    with wave.open(str(path), "rb") as source:
        total = source.getnframes()
        duration = total / TARGET_RATE
        gaps = []
        cursor = 0.0
        for row in cleaned:
            start = float(row.get("start") or 0)
            if start - cursor >= 6:
                gaps.append((cursor, start))
            cursor = max(cursor, float(row.get("end") or start))
        if duration - cursor >= 6:
            gaps.append((cursor, duration))
        extra: list[dict] = []
        for left, right in gaps:
            source.setpos(int(left * TARGET_RATE))
            samples = np.frombuffer(source.readframes(int((right - left) * TARGET_RATE)), dtype="<i2").astype(np.float32) / 32768
            if not has_speech(samples):
                continue
            rows, detected = timed_decode(samples, language)
            use_lang = language if language != "auto" else detected
            previous = [str(item.get("text") or "") for item in repaired[-4:]]
            for begin, end, text in rows:
                text = clean_caption(text, use_lang, previous)
                if not text:
                    continue
                extra.append(
                    dict(
                        start=round(left + max(begin, 0), 3),
                        end=round(min(right, left + (end if end > begin else right - left)), 3),
                        text=text,
                        speaker="",
                    )
                )
                previous.append(text)
    if extra:
        repaired.extend(extra)
        repaired.sort(key=lambda row: (float(row.get("start") or 0), float(row.get("end") or 0)))
    return repaired


def label_speaker(mic: np.ndarray, meeting: np.ndarray) -> str:
    from meetings.speakers import label_speaker as label

    return label(mic, meeting)
