"""Queue foreground requests, skip background refreshes when local inference is busy."""
import json
import threading
import time
import urllib.request
from contextlib import contextmanager
from .notes import OLLAMA_URL, MODEL

_queue = threading.Lock()
_speech = threading.Condition()
_active = 0
_fast = MODEL
_checked = -100.
_local = threading.local()


def fast_model():
    global _fast, _checked
    if time.monotonic()-_checked>60:
        try:
            with urllib.request.urlopen(OLLAMA_URL.rsplit("/",1)[0]+"/tags",timeout=1) as r:
                names={m["name"] for m in json.load(r)["models"]}
            _fast="qwen3.5:2b" if "qwen3.5:2b" in names else MODEL
            _checked=time.monotonic()
        except (OSError,ValueError,KeyError):
            _fast=MODEL
            _checked=time.monotonic()-55  # Retry after five seconds, not on every frame.
            return MODEL
    return _fast


@contextmanager
def decoding():
    global _active
    with _speech:
        _active+=1
    try:
        yield
    finally:
        with _speech:
            _active-=1
            _speech.notify_all()


@contextmanager
def interactive():
    _local.live=True
    try:
        yield
    finally:
        _local.live=False


def live_request():
    return getattr(_local,"live",False)


@contextmanager
def slot(background=False):
    if not _queue.acquire(timeout=0 if background else 90):
        raise TimeoutError("Local AI is busy")
    try:
        with _speech:
            if not _speech.wait_for(lambda: not _active,timeout=0 if background else 4):
                raise TimeoutError("Speech has priority")
        yield
    finally:
        _queue.release()
