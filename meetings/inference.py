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
_started=0.
_kind=""
_last=0.
_skipped=0
_cooldown=0.

def snapshot():
    with _speech:
        return dict(speech=_active,task=_kind,elapsed=time.monotonic()-_started if _kind else 0,
                    last=_last,skipped=_skipped,delay=max(0,_cooldown-time.monotonic()))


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
    global _started,_kind,_last,_skipped,_cooldown
    with _speech:
        if background and (_active or time.monotonic()<_cooldown):
            _skipped+=1
            raise TimeoutError("Background processing deferred")
    if not _queue.acquire(timeout=0 if background else (3 if live_request() else 90)):
        if background:
            with _speech:
                _skipped+=1
        raise TimeoutError("Local AI is busy")
    try:
        with _speech:
            if not _speech.wait_for(lambda: not _active,timeout=0 if background else 4):
                raise TimeoutError("Speech has priority")
            _started=time.monotonic()
            _kind="Passive analysis" if background else ("Live question" if live_request() else "Local AI")
        try:
            yield
        except Exception:
            if background:
                with _speech:
                    _cooldown=time.monotonic()+45
            raise
        finally:
            with _speech:
                _last=time.monotonic()-_started
                if background and _last>6:
                    _cooldown=max(_cooldown,time.monotonic()+min(120,2*_last))
                _kind=""
    finally:
        _queue.release()
