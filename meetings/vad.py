from __future__ import annotations

import numpy as np

from meetings.audio import TARGET_RATE, rms
from meetings.captions import speech_like


def lift_quiet(samples):
    level = rms(samples)
    if .00065 <= level < .015:
        return samples * min(.025 / level, .95 / max(float(np.max(abs(samples))),.001))
    return samples


def has_speech(samples: np.ndarray, rate: int = TARGET_RATE) -> bool:
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    audio = lift_quiet(audio)
    if audio.size < max(rate // 2, 1) or rms(audio) < 0.00065:
        return False
    if rate != TARGET_RATE:
        from meetings.audio import resample_to_16k

        audio = resample_to_16k(audio, rate)
        rate = TARGET_RATE
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        stamps = get_speech_timestamps(
            audio,
            VadOptions(threshold=0.5, min_speech_duration_ms=180, speech_pad_ms=120),
            sampling_rate=rate,
        )
        return bool(stamps)
    except Exception:
        return speech_like(audio, rate)


def speech_spans(samples: np.ndarray, rate: int = TARGET_RATE) -> list[tuple[int, int]]:
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not has_speech(audio, rate):
        return []
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        stamps = get_speech_timestamps(
            audio,
            VadOptions(threshold=0.5, min_speech_duration_ms=180, speech_pad_ms=120),
            sampling_rate=rate if rate == TARGET_RATE else TARGET_RATE,
        )
        return [(int(row["start"]), int(row["end"])) for row in stamps]
    except Exception:
        return [(0, audio.size)]
