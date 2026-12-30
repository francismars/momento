from __future__ import annotations

import threading
from uuid import uuid4
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import win32gui
import win32ui
from ctypes import windll
from PIL import Image
from windows_capture import Frame, InternalCaptureControl, WindowsCapture

from meetings.modes import profile_for
from meetings.windows import window_exists

PW_RENDERFULLCONTENT = 2
BLACK_MEAN = 3.0
SHOT_EXTS = {".jpg", ".jpeg", ".webp", ".png"}
MAX_SHOT_EDGE = 2560
SHOT_QUALITY = 84


@dataclass
class Shot:
    time: float
    path: Path | None
    image: Image.Image | None
    reason: str
    blank: bool
    width: int = 0
    height: int = 0
    source_width: int = 0
    source_height: int = 0
    bytes: int = 0
    format: str = "jpg"
    window: str = ""
    fingerprint: str = ""
    kind: str = "ui"
    speech: str = ""
    ocr: str = ""


def frame_to_image(buffer: np.ndarray) -> Image.Image:
    rgb = buffer[:, :, :3][:, :, ::-1]
    return Image.fromarray(np.ascontiguousarray(rgb))


def is_blank(image: Image.Image) -> bool:
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    return float(gray.mean()) < BLACK_MEAN and float(gray.max()) < 12


def image_signature(image: Image.Image) -> np.ndarray:
    thumb = image.convert("L").resize((16, 16), Image.Resampling.BILINEAR)
    pixels = np.asarray(thumb, dtype=np.float32)
    return (pixels > pixels.mean()).astype(np.uint8).reshape(-1)


def frame_delta(last_image: Image.Image, image: Image.Image) -> tuple[float, float]:
    before = np.asarray(last_image.convert("L").resize((64, 64)), dtype=np.float32)
    after = np.asarray(image.convert("L").resize((64, 64)), dtype=np.float32)
    diff = np.abs(before - after)
    mean_delta = float(np.mean(diff))
    changed_ratio = float(np.mean(diff > 18.0))
    return mean_delta, changed_ratio


def fingerprint_image(image: Image.Image) -> str:
    signature = image_signature(image)
    return "".join("1" if bit else "0" for bit in signature.tolist())


def signatures_differ(
    previous: np.ndarray | None,
    current: np.ndarray,
    image: Image.Image,
    last_image: Image.Image | None,
    hash_distance: int = 12,
    mean_delta: float = 8.0,
) -> bool:
    if previous is None or last_image is None:
        return True
    distance = int(np.count_nonzero(previous != current))
    delta, _ratio = frame_delta(last_image, image)
    return distance > hash_distance or delta > mean_delta


def list_shot_files(folder: Path) -> list[Path]:
    shots = folder / "screenshots" if folder.name != "screenshots" else folder
    if folder.name != "screenshots":
        shots = folder / "screenshots"
    if not shots.exists():
        return []
    return sorted(path for path in shots.iterdir() if path.is_file() and path.suffix.lower() in SHOT_EXTS)


def prepare_shot_image(image: Image.Image) -> Image.Image:
    prepared = image.convert("RGB")
    if max(prepared.size) > MAX_SHOT_EDGE:
        prepared = prepared.copy()
        prepared.thumbnail((MAX_SHOT_EDGE, MAX_SHOT_EDGE), Image.Resampling.LANCZOS)
    return prepared


def save_shot_image(image: Image.Image, stem: Path) -> tuple[Path, Image.Image]:
    prepared = prepare_shot_image(image)
    path = stem.with_suffix(".jpg")
    prepared.save(path, "JPEG", quality=SHOT_QUALITY, optimize=True)
    from meetings.vault import write_bytes

    write_bytes(path, path.read_bytes())
    return path, prepared


def compact_screenshots(folder: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    shots_dir = folder / "screenshots"
    if not shots_dir.exists():
        return mapping
    for path in list(shots_dir.glob("*.png")):
        try:
            from meetings.vault import open_image

            with open_image(path) as image:
                dest, _prepared = save_shot_image(image, path.with_suffix(""))
            mapping[path.name] = dest.name
            path.unlink()
            from meetings.thumbs import ensure_thumb

            ensure_thumb(dest)
        except Exception:
            continue
    if mapping:
        meta_path = folder / "meeting.json"
        if meta_path.exists():
            try:
                from meetings.store import read_json, write_json

                meta = read_json(meta_path)
                shots = []
                for shot in meta.get("screenshots") or []:
                    name = shot.get("file") or ""
                    if name in mapping:
                        shot = dict(shot)
                        shot["file"] = mapping[name]
                        shot["format"] = "jpg"
                    shots.append(shot)
                meta["screenshots"] = shots
                write_json(meta_path, meta)
            except Exception:
                pass
    return mapping


def preview_frame(image: Image.Image, max_edge: int = 960) -> Image.Image:
    frame = image.copy()
    edge = max(160, int(max_edge))
    frame.thumbnail((edge, edge), Image.Resampling.BILINEAR)
    return frame


def preview_window(hwnd: int) -> tuple[Image.Image | None, str]:
    if not window_exists(hwnd):
        return None, "That window is no longer available."
    if win32gui.IsIconic(hwnd):
        return None, "This window is minimized. Restore it to see the preview."
    image = capture_printwindow(hwnd)
    if image is None:
        return None, "Could not capture a preview of this window."
    if image.width < 80 or image.height < 80:
        return None, "This window is minimized. Restore it to see the preview."
    if is_blank(image):
        return image, "Preview is blank. Signal Screen security can block screenshots."
    return image, ""


def capture_printwindow(hwnd: int) -> Image.Image | None:
    if not window_exists(hwnd):
        return None
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    width, height = max(1, right - left), max(1, bottom - top)
    hwnd_dc = win32gui.GetWindowDC(hwnd)
    mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
    save_dc = mfc_dc.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
    save_dc.SelectObject(bitmap)
    try:
        windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), PW_RENDERFULLCONTENT)
        bits = bitmap.GetBitmapBits(True)
        return Image.frombuffer("RGB", (width, height), bits, "raw", "BGRX", 0, 1)
    except Exception:
        return None
    finally:
        win32gui.DeleteObject(bitmap.GetHandle())
        save_dc.DeleteDC()
        mfc_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)


class WindowGrabber:
    def __init__(self, hwnd: int) -> None:
        self.hwnd = hwnd
        self._latest: Image.Image | None = None
        self._latest_buffer: np.ndarray | None = None
        self._lock = threading.Lock()
        self._control = None
        self._capture = None
        self.wgc_ok = False
        self._preview_fallback_at = 0.0
        self._generation = 0
        self.closed = False
        self.paused = False

    def start(self) -> None:
        capture = WindowsCapture(cursor_capture=False, draw_border=False, window_hwnd=int(self.hwnd))
        grabber = self

        @capture.event
        def on_frame_arrived(frame: Frame, _ctl: InternalCaptureControl) -> None:
            if grabber.paused:
                return
            buffer = np.array(frame.frame_buffer, copy=True)
            with grabber._lock:
                grabber._latest_buffer = buffer
                grabber._latest = None
                grabber._generation += 1
                grabber.wgc_ok = True

        @capture.event
        def on_closed() -> None:
            grabber.wgc_ok = False
            with grabber._lock:
                grabber._latest_buffer = grabber._latest = None
                grabber.closed = True

        self._capture = capture
        try:
            self._control = capture.start_free_threaded()
        except Exception:
            self._control = None

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def discard_frame(self):
        with self._lock:
            self._latest_buffer = self._latest = None
            self._generation += 1

    def _current_image(self) -> tuple[Image.Image | None, int]:
        with self._lock:
            image = self._latest
            buffer = self._latest_buffer
            generation = self._generation
        if image is None and buffer is not None:
            image = frame_to_image(buffer)
            with self._lock:
                if self._generation == generation:
                    self._latest = image
        return image, generation

    def latest_preview(self, max_edge: int = 960) -> tuple[Image.Image | None, int]:
        if self.closed or self.paused:
            return None, -1
        latest, generation = self._current_image()
        if latest is not None:
            return preview_frame(latest, max_edge), generation
        now = time.time()
        if now - self._preview_fallback_at < 1.0:
            return None, generation
        self._preview_fallback_at = now
        fallback = capture_printwindow(self.hwnd)
        if fallback is None:
            return None, generation
        with self._lock:
            self._generation += 1
            generation = self._generation
        return preview_frame(fallback, max_edge), generation

    def grab(self) -> Image.Image | None:
        if self.closed or self.paused:
            return None
        latest, _generation = self._current_image()
        latest = latest.copy() if latest is not None else None
        if latest is not None and not is_blank(latest):
            return latest
        fallback = capture_printwindow(self.hwnd)
        if fallback is not None:
            return fallback
        return latest

    def stop(self) -> None:
        if self._control is not None:
            try:
                self._control.stop()
            except Exception:
                pass
            self._control = None


class ScreenshotKeeper:
    def __init__(
        self,
        folder: Path,
        started_at: float,
        policy: dict | None = None,
        window_title: str = "",
    ) -> None:
        self.folder = folder
        self.started_at = started_at
        self.policy = policy or {
            "shot_interval": 0.0,
            "video_interval": 0.0,
            "hash_distance": 12,
            "mean_delta": 8.0,
            "video_mean_delta": 16.0,
            "video_like": False,
        }
        self.window_title = window_title
        self.buffer: deque[tuple[float, Image.Image]] = deque(maxlen=1)
        self.clock = lambda: time.time() - self.started_at
        self.saved: list[Shot] = []
        self._last_hash = None
        self._last_image: Image.Image | None = None
        self._last_saved_at = -1e9
        self._recent_motion = 0
        self._recent_frames = deque(maxlen=16)
        self.blank_warning = False

    def consider(self, image: Image.Image, reason: str, force: bool = False) -> Shot | None:
        now = self.clock()
        self.buffer.append((now, image.copy()))
        blank = is_blank(image)
        if blank:
            self.blank_warning = True
            if not force:
                return None
        current = image_signature(image)
        kind = "ui"
        if self._last_image is not None:
            delta, changed_ratio = frame_delta(self._last_image, image)
            if changed_ratio >= 0.42 or self.policy.get("video_like"):
                kind = "video"
                self._recent_motion += 1
            else:
                self._recent_motion = max(0, self._recent_motion - 1)
                kind = "slide" if delta >= float(self.policy.get("mean_delta") or 8.0) else "ui"
        sample = np.asarray(image.convert("RGB").resize((96,54)), dtype=np.int16)
        # On browser videos, ignore changes confined to the tabs or recommendations.
        if not force and self.policy.get("smart_frames",True) and self.policy.get("video_like") and self._recent_frames:
            focus = np.abs(sample[8:51,:73]-self._recent_frames[-1][1][8:51,:73]).max(axis=2)
            if focus.mean()<4 and np.mean(focus>25)<.02:
                return None
        local_change = False
        if self._recent_frames and self.policy.get("smart_frames",True) and kind != "video":
            # Catch a new slide label or diagram even if most of the window stays white.
            diff = np.abs(sample-self._recent_frames[-1][1]).max(axis=2)
            cells = (diff>35).reshape(6,9,12,8).mean(axis=(1,3))
            local_change = np.count_nonzero(cells>.16)>=3
        if not force and not local_change and not signatures_differ(
            self._last_hash,
            current,
            image,
            self._last_image,
            hash_distance=int(self.policy.get("hash_distance") or 12),
            mean_delta=float(self.policy.get("mean_delta") or 8.0),
        ):
            return None
        interval = float(self.policy.get("shot_interval") or 0.0)
        if kind == "video" or self._recent_motion >= 2:
            interval = max(interval, float(self.policy.get("video_interval") or interval))
            if not force and self.saved and now - self._last_saved_at < interval:
                return None
        if not force and self.saved and now - self._last_saved_at < interval:
            return None
        # Compare whole scenes and local changes, including returns to a recent slide.
        if not force and self.policy.get("smart_frames", True):
            for stamp, previous in self._recent_frames:
                if now - stamp > 120:
                    continue
                diff = np.abs(sample - previous).max(axis=2)
                if diff.mean() < 4 and np.mean(diff > 25) < .02:
                    if local_change and np.count_nonzero((diff>35).reshape(6,9,12,8).mean(axis=(1,3))>.16)>=3:
                        continue
                    return None
            if kind == "video" and self._recent_frames and now - self._last_saved_at < 45:
                diff = np.abs(sample - self._recent_frames[-1][1]).max(axis=2)
                # Suppress small movements against an otherwise stable scene.
                if np.mean(diff > 30) < .12 and diff.mean() < 11:
                    return None
        shot = self._save(image, now, reason, blank, kind)
        self._recent_frames.append((now, sample))
        self._last_hash = current
        self._last_image = image.copy()
        self._last_saved_at = now
        return shot

    def bookmark(self, image: Image.Image | None) -> Shot | None:
        if image is None:
            return None
        now = self.clock()
        shot = self._save(image, now, "bookmark", is_blank(image), "bookmark")
        self._last_saved_at = now
        return shot

    def _save(self, image: Image.Image, stamp: float, reason: str, blank: bool, kind: str = "ui") -> Shot:
        folder = self.folder / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        path, prepared = save_shot_image(image, folder / f"{int(stamp):04d}_{reason}_{uuid4().hex[:12]}")
        try:
            from meetings.thumbs import ensure_thumb

            ensure_thumb(path)
        except Exception:
            pass
        shot = Shot(
            time=stamp,
            path=path,
            image=None,
            reason=reason,
            blank=blank,
            width=prepared.width,
            height=prepared.height,
            source_width=image.width,
            source_height=image.height,
            bytes=path.stat().st_size,
            format="jpg",
            window=self.window_title,
            fingerprint=fingerprint_image(prepared),
            kind=kind,
        )
        self.saved.append(shot)
        return shot


def shot_record(shot: Shot) -> dict:
    return {
        "time": shot.time,
        "reason": shot.reason,
        "file": shot.path.name if shot.path else "",
        "blank": shot.blank,
        "width": shot.width,
        "height": shot.height,
        "source_width": shot.source_width,
        "source_height": shot.source_height,
        "bytes": shot.bytes,
        "format": shot.format,
        "window": shot.window,
        "fingerprint": shot.fingerprint,
        "kind": shot.kind,
        "speech": shot.speech,
        "ocr": shot.ocr,
    }


def attach_shot_context(shots: list[dict], segments: list[dict], window_title: str = "") -> list[dict]:
    attached = []
    for shot in shots:
        row = dict(shot)
        when = float(row.get("time") or 0.0)
        nearby = ""
        best_distance = 2.01
        for segment in segments:
            start = float(segment.get("start") or 0.0)
            end = float(segment.get("end") or start)
            distance = max(start-when,when-end,0)
            if distance < best_distance or (distance==0 and start==when):
                best_distance = distance
                speaker = str(segment.get("speaker") or "").strip()
                text = str(segment.get("text") or "").strip()
                nearby = f"{speaker}: {text}".strip(": ")
                if start <= when < end:
                    break
        row["speech"] = nearby
        if window_title and not row.get("window"):
            row["window"] = window_title
        attached.append(row)
    return attached


def prune_dense_shots(folder: Path, mode: str = "Meeting", window_title: str = "") -> int:
    from meetings.store import read_json, write_json

    meta_path = folder / "meeting.json"
    if not meta_path.exists():
        return 0
    try:
        meta = read_json(meta_path)
    except Exception:
        return 0
    shots = list(meta.get("screenshots") or [])
    if len(shots) < 8:
        return 0
    duration = float(meta.get("duration_seconds") or 0.0)
    if duration <= 0:
        duration = max((float(shot.get("time") or 0.0) for shot in shots), default=0.0)
    if duration <= 0 or len(shots) / max(duration / 60.0, 0.25) < 10:
        return 0
    policy = profile_for(mode or meta.get("mode"), window_title or meta.get("window") or meta.get("title") or "")
    interval = float(policy.get("shot_interval") or 8.0)
    kept: list[dict] = []
    last_time = -1e9
    last_image = None
    removed = 0
    for shot in shots:
        path = folder / "screenshots" / (shot.get("file") or "")
        reason = shot.get("reason") or "change"
        if reason == "bookmark" or not path.exists():
            kept.append(shot)
            if path.exists():
                try:
                    from meetings.vault import open_image

                    last_image = open_image(path).convert("RGB")
                    last_time = float(shot.get("time") or 0.0)
                except Exception:
                    pass
            continue
        stamp = float(shot.get("time") or 0.0)
        try:
            from meetings.vault import open_image

            image = open_image(path).convert("RGB")
        except Exception:
            kept.append(shot)
            continue
        if last_image is not None and stamp - last_time < interval:
            delta, changed_ratio = frame_delta(last_image, image)
            video_like = bool(policy.get("video_like")) or changed_ratio >= 0.42
            if video_like or delta < float(policy.get("video_mean_delta") or 16.0):
                try:
                    path.unlink()
                    thumb = path.parent / ".thumbs" / f"{path.stem}.jpg"
                    if thumb.exists():
                        thumb.unlink()
                except OSError:
                    kept.append(shot)
                    continue
                removed += 1
                continue
        kept.append(shot)
        last_image = image
        last_time = stamp
    if removed:
        meta["screenshots"] = kept
        meta["screenshot_count"] = len(kept)
        meta["screenshots_pruned"] = int(meta.get("screenshots_pruned") or 0) + removed
        write_json(meta_path, meta)
    return removed
