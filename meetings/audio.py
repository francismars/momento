from __future__ import annotations

import shutil
import os
from collections import deque
import subprocess
import threading
import time
import wave
from pathlib import Path

import numpy as np

import capture_system_or_process_audio as cspa

from meetings.store import ROOT

TARGET_RATE = 16000
AUDIO_NAMES = ("audio.m4a", "audio.wav", "audio.ogg", "mixed.wav", "meeting.wav", "microphone.wav")


def to_mono(samples: np.ndarray) -> np.ndarray:
    if samples.ndim == 1:
        return samples.astype(np.float32, copy=False)
    return samples.mean(axis=1).astype(np.float32, copy=False)


def resample_to_16k(samples: np.ndarray, rate: int) -> np.ndarray:
    mono = to_mono(samples)
    if rate == TARGET_RATE or mono.size == 0:
        return mono
    duration = mono.size / float(rate)
    target_len = max(1, int(round(duration * TARGET_RATE)))
    old_x = np.linspace(0.0, 1.0, mono.size, endpoint=False)
    new_x = np.linspace(0.0, 1.0, target_len, endpoint=False)
    return np.interp(new_x, old_x, mono).astype(np.float32)


def mix_tracks(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    n = max(len(a), len(b))
    out = np.zeros(n, dtype=np.float32)
    out[: len(a)] += a
    out[: len(b)] += b
    peak = float(np.max(np.abs(out))) if n else 0.0
    if peak > 1.0:
        out /= peak
    return out


def rms(samples: np.ndarray) -> float:
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))


def write_wav(path: Path, samples: np.ndarray, rate: int = TARGET_RATE) -> None:
    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm.tobytes())


def ffmpeg_path() -> Path | None:
    local = ROOT / "tools" / "ffmpeg" / "ffmpeg.exe"
    if local.exists():
        return local
    found = shutil.which("ffmpeg")
    if found:
        return Path(found)
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return Path(get_ffmpeg_exe())
    except (ImportError, RuntimeError):
        return None


def kept_audio_path(folder: Path) -> Path | None:
    for name in AUDIO_NAMES:
        path = folder / name
        if path.exists() and path.stat().st_size > 0:
            return path
    return None


def compress_review_audio(folder: Path) -> Path | None:
    mixed = folder / "mixed.wav"
    source = mixed if mixed.exists() else kept_audio_path(folder)
    if source is None:
        return None
    dest = folder / 'encoding.m4a'
    encoder = ffmpeg_path()
    if encoder is None:
        return source
    command = [
        str(encoder),
        "-y",
        "-i",
        str(source),
        "-ac",
        "1",
        "-c:a",
        "aac",
        "-b:a",
        "48k",
        str(dest),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, timeout=600, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        dest.unlink(missing_ok=True)
        return source if source.exists() else None
    if dest.exists() and dest.stat().st_size:
        return dest.replace(folder / "audio.m4a")
    return source


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wav:
        rate = wav.getframerate()
        frames = wav.readframes(wav.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if wav.getnchannels() > 1:
            audio = audio.reshape(-1, wav.getnchannels()).mean(axis=1)
        return audio, rate


class CaptureStream:
    def __init__(self, target) -> None:
        self._target = target
        self._stream = None
        self.rate = 48000
        self.channels = 1

    def start(self) -> None:
        self._stream = cspa.capture(self._target, silence_on_idle=True)
        self._stream.__enter__()
        fmt = self._stream.output_format
        self.rate = int(fmt.rate)
        self.channels = int(fmt.channels)

    def read(self, timeout_ms: int = 200) -> np.ndarray:
        if self._stream is None:
            return np.zeros((0, self.channels), dtype=np.float32)
        outcome = self._stream.read(frames=960, timeout_ms=timeout_ms)
        if not outcome.blocks:
            return np.zeros((0, self.channels), dtype=np.float32)
        parts = [np.array(block.to_numpy(), dtype=np.float32, copy=True) for block in outcome.blocks]
        return np.concatenate(parts, axis=0)

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.__exit__(None, None, None)
            finally:
                self._stream = None


def meeting_target(pid: int):
    if not pid:
        raise ValueError("Select an app before recording.")
    return cspa.process(int(pid), scope="tree")


def purge_audio(folder):
    errors = []
    for name in (*AUDIO_NAMES, "encoding.m4a", "mic.pcm", "app.pcm"):
        try:
            (folder / name).unlink(missing_ok=True)
        except OSError:
            errors.append(name)
    if errors:
        raise OSError("Audio cleanup incomplete: " + ", ".join(errors))


def finalize_audio(folder):
    """Stream journalled 16-bit samples to standard WAVs, without loading the call."""
    from contextlib import ExitStack
    with ExitStack() as stack:
        sources = []
        for name in ("mic", "app"):
            path = folder / (name + ".pcm")
            sources.append(stack.enter_context(path.open("rb")) if path.exists() else None)
        outputs = []
        for name in ("microphone", "meeting", "mixed"):
            f = stack.enter_context(wave.open(str(folder / (name + ".wav")), "wb"))
            f.setparams((1, 2, TARGET_RATE, 0, "NONE", "not compressed"))
            outputs.append(f)
        while True:
            parts = [f.read(2 * TARGET_RATE) if f else b"" for f in sources]
            if not any(parts):
                break
            tracks = []
            for part, output in zip(parts, outputs):
                part = part[:len(part) // 2 * 2]
                output.writeframesraw(part)
                tracks.append(np.frombuffer(part, dtype="<i2").astype(np.float32) / 32768)
            outputs[2].writeframesraw((mix_tracks(*tracks) * 32767).astype("<i2").tobytes())
    # A restart during journal removal must never rebuild the mix from just one track.
    (folder / "mix.complete").touch()
    for name in ("mic.pcm", "app.pcm"):
        (folder / name).unlink(missing_ok=True)
    (folder / "mix.complete").unlink()


class MeetingRecorder:
    def __init__(
        self,
        pid: int,
        folder: Path,
        mic_only: bool = False,
        capture_mic: bool = True,
        capture_app: bool | None = None,
    ) -> None:
        self.pid = pid
        self.folder = folder
        self.capture_mic = bool(capture_mic)
        self.capture_app = (not mic_only) if capture_app is None else bool(capture_app)
        self.mic_only = not self.capture_app
        self.mic = CaptureStream(cspa.microphone()) if self.capture_mic else None
        self.app = CaptureStream(meeting_target(pid)) if self.capture_app else None
        self.mic_level = 0.0
        self.app_level = 0.0
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self.buffer_seconds = 45
        self._tracks = {"mic": deque(), "app": deque()}
        self._counts = {"mic": 0, "app": 0}
        self.errors = []
        self.last_input = {}
        self.started_at = 0.0

    def start(self):
        try:
            for stream in (self.mic, self.app):
                if stream:
                    stream.start()
            for stream, kind in ((self.mic, "mic"), (self.app, "app")):
                if stream:
                    thread = threading.Thread(target=self._pump, args=(stream, kind), daemon=True)
                    thread.start()
                    self._threads.append(thread)
            if not self._threads:
                raise RuntimeError("Choose a microphone or app audio.")
            self.started_at = time.monotonic()
        except Exception:
            self.request_stop()
            self.close()
            raise

    def request_stop(self):
        self._stop.set()

    def close(self):
        self.request_stop()
        for thread in self._threads:
            thread.join(timeout=1.5)
        for stream in (self.mic, self.app):
            if stream:
                try:
                    stream.stop()
                except Exception as exc:
                    self.errors.append(str(exc))

        for thread in self._threads:
            if thread.is_alive():
                thread.join(timeout=2)
                if thread.is_alive():
                    self.errors.append("Device did not return after Stop.")

    def pause(self) -> None:
        self._pause.set()
        self.mic_level = self.app_level = 0.0

    def resume(self) -> None:
        self.last_input.clear()
        self.started_at = time.monotonic()
        self._pause.clear()

    def elapsed(self) -> float:
        return self.sample_count() / TARGET_RATE

    def sample_count(self):
        with self._lock:
            return max(self._counts.values())

    def snapshot(self, start=0):
        with self._lock:
            end = max(self._counts.values())
            rows = [list(track) for track in self._tracks.values()]
        tracks = []
        for row in rows:
            samples = np.zeros(max(0, end - start), dtype=np.float32)
            for pos, part in row:
                if pos + len(part) > start:
                    samples[max(0, pos-start):pos+len(part)-start] = part[max(0, start-pos):]
            tracks.append(samples)
        return *tracks, mix_tracks(*tracks)

    def stop(self):
        self.close()
        finalize_audio(self.folder)

    def health(self):
        if self._pause.is_set() or self._stop.is_set():
            return ""
        now = time.monotonic()
        for key, enabled in (("mic", self.capture_mic), ("app", self.capture_app)):
            if enabled and now - self.last_input.get(key, self.started_at) > 4:
                return f"No {key} samples for four seconds. Check the device."
        if self.capture_mic and self.capture_app and abs(self._counts["mic"]-self._counts["app"]) > TARGET_RATE // 2:
            return "Input streams differ by over half a second."
        return ""

    def levels(self) -> tuple[float, float]:
        return self.mic_level, self.app_level

    def _pump(self, stream, kind):
        try:
            with (self.folder / (kind + ".pcm")).open("xb") as file:
                checkpoint = time.monotonic()
                while not self._stop.is_set():
                    block = stream.read()
                    if self._stop.is_set() or self._pause.is_set() or not block.size:
                        self._stop.wait(.01)
                        continue
                    self.last_input[kind] = time.monotonic()
                    part = resample_to_16k(block, stream.rate)
                    if self._stop.is_set() or self._pause.is_set():
                        continue
                    file.write((np.clip(part, -1, 1) * 32767).astype("<i2").tobytes())
                    if time.monotonic() - checkpoint >= 5:
                        file.flush()
                        os.fsync(file.fileno())
                        checkpoint = time.monotonic()
                    setattr(self, kind + "_level", min(1.0, rms(part) * 8))
                    with self._lock:
                        track = self._tracks[kind]
                        track.append((self._counts[kind], part))
                        self._counts[kind] += len(part)
                        while track and self._counts[kind] - track[0][0] >= TARGET_RATE * self.buffer_seconds + len(track[0][1]):
                            track.popleft()
        except Exception as exc:
            self.errors.append(f"{kind}: {exc}")
            self.request_stop()

