from __future__ import annotations

import json
import time
from datetime import datetime

import numpy as np

from meetings.notes import ollama_status
from meetings.settings import device_label
from meetings.store import ROOT, write_json
from meetings.transcribe import serialized, FINAL_MODEL_DIR, _model_ready, _openvino_pipeline, ensure_model

from meetings.store import DATA_ROOT
BENCHMARK_PATH = DATA_ROOT / "momento-benchmark.json"
LIVE_DEVICES = ("NPU", "GPU.0", "CPU")
FINAL_DEVICES = ("GPU.0", "NPU", "CPU")


def list_devices() -> list[dict]:
    rows = []
    try:
        from openvino import Core

        core = Core()
        available = set(core.available_devices)
        for device in ("NPU", "GPU.0", "GPU.1", "CPU"):
            if device not in available and not any(item.startswith(device) for item in available):
                continue
            name = device
            try:
                name = str(core.get_property(device, "FULL_DEVICE_NAME"))
            except Exception:
                name = device
            rows.append({"id": device, "name": name})
        for device in sorted(available):
            if device not in {row["id"] for row in rows}:
                rows.append({"id": device, "name": device})
    except Exception as exc:
        rows.append({"id": "CPU", "name": f"OpenVINO device list unavailable ({exc})"})
    return rows


def recommend_devices(live_times: dict[str, float | None], final_times: dict[str, float | None]) -> dict:
    live_ok = {device: seconds for device, seconds in live_times.items() if seconds is not None}
    final_ok = {device: seconds for device, seconds in final_times.items() if seconds is not None}
    live = "CPU"
    final = "CPU"
    if live_ok:
        fastest_live = min(live_ok, key=live_ok.get)
        if "NPU" in live_ok and live_ok["NPU"] <= live_ok[fastest_live] * 1.6:
            live = "NPU"
        else:
            live = fastest_live
    if final_ok:
        fastest_final = min(final_ok, key=final_ok.get)
        if "GPU.0" in final_ok and final_ok["GPU.0"] <= final_ok[fastest_final] * 1.4:
            final = "GPU.0"
        else:
            final = fastest_final
    reason = f"Speech test: {device_label(live)} live and {device_label(final)} for saved audio."
    if live == "CPU" and final == "CPU":
        reason = "Only the CPU finished the test. Captions will work, but they may lag on longer calls."
    return {"live": live, "final": final, "reason": reason}


@serialized
def _time_pipeline(device: str, live: bool) -> float | None:
    try:
        ensure_model(live=live)
        pipe = _openvino_pipeline(device, live=live)
        from meetings.audio import read_wav, resample_to_16k
        samples, rate = read_wav(ROOT / "models" / "bench-speech.wav")
        speech = resample_to_16k(samples, rate)
        if live:
            speech = speech[:48000]
        pipe.generate(speech, task="transcribe")
        runs = []
        for _ in range(3):
            started = time.perf_counter()
            pipe.generate(speech, task="transcribe", return_timestamps=not live)
            runs.append(time.perf_counter() - started)
        return round(float(np.median(runs)), 3)
    except Exception:
        return None


def run_benchmark(progress=None) -> dict:
    note = progress or (lambda _text: None)
    devices = list_devices()
    available = {row["id"] for row in devices}
    live_times: dict[str, float | None] = {}
    final_times: dict[str, float | None] = {}
    note("Checking speech devices…")
    for device in LIVE_DEVICES:
        if device not in available and device != "CPU":
            live_times[device] = None
            continue
        note(f"Timing live captions on {device_label(device)}…")
        live_times[device] = _time_pipeline(device, live=True)
    try:
        ensure_model(live=False)
    except Exception:
        pass
    medium_ready = _model_ready(FINAL_MODEL_DIR)
    for device in FINAL_DEVICES:
        if device not in available and device != "CPU":
            final_times[device] = None
            continue
        note(f"Timing the saved transcript on {device_label(device)}…")
        final_times[device] = _time_pipeline(device, live=not medium_ready)
    if not any(live_times.values()) or not any(final_times.values()):
        raise RuntimeError("No compatible device completed the speech test. Check models/bench-speech.wav.")
    ollama_ok, ollama_text = ollama_status()
    choice = recommend_devices(live_times, final_times)
    result = {
        "speech_test": True,
        "when": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "devices": devices,
        "live": live_times,
        "final": final_times,
        "ollama": ollama_ok,
        "ollama_text": ollama_text,
        "recommend_live": choice["live"],
        "recommend_final": choice["final"],
        "reason": choice["reason"],
        "notes_device": "Local AI notes" if ollama_ok else "Simple notes, local AI is offline",
    }
    write_json(BENCHMARK_PATH, result)
    return result


def load_benchmark() -> dict:
    if not BENCHMARK_PATH.exists():
        return {}
    try:
        stored = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return stored if isinstance(stored, dict) and stored.get("speech_test") else {}


def format_benchmark(result: dict) -> str:
    if not result:
        return "No benchmark yet. Run it once on this computer, and again if you share Momento with someone else."
    lines = [f"Last run {result.get('when') or ''}".strip()]
    for row in result.get("devices") or []:
        lines.append(f"{row.get('id')}: {row.get('name')}")
    live = result.get("live") or {}
    final = result.get("final") or {}
    live_bits = [f"{device_label(device)} {seconds:.2f}s" for device, seconds in live.items() if seconds is not None]
    final_bits = [f"{device_label(device)} {seconds:.2f}s" for device, seconds in final.items() if seconds is not None]
    if live_bits:
        lines.append("Live captions: " + " · ".join(live_bits))
    if final_bits:
        lines.append("Saved transcript: " + " · ".join(final_bits))
    lines.append(
        f"Recommended: live on {device_label(result.get('recommend_live') or 'auto')}, "
        f"saved transcript on {device_label(result.get('recommend_final') or 'auto')}."
    )
    if result.get("reason"):
        lines.append(str(result["reason"]))
    lines.append(str(result.get("notes_device") or result.get("ollama_text") or ""))
    return "\n".join(line for line in lines if line)
