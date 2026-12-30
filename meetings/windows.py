from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass

import win32api
import win32con
import win32gui
import win32process

MEETING_HINTS = (
    "signal",
    "jitsi",
    "meet",
    "zoom",
    "teams",
    "discord",
    "skype",
    "webex",
    "chrome",
    "edge",
    "firefox",
    "brave",
    "opera",
    "whatsapp",
    "youtube",
)

SKIP_EXES = {
    "textinputhost.exe",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "shellexperiencehost.exe",
    "lockapp.exe",
}

DWMWA_CLOAKED = 14


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    exe: str
    minimized: bool = False

    @property
    def label(self) -> str:
        app = self.exe or "app"
        extra = "  ·  minimized" if self.minimized else ""
        return f"{self.title}  ·  {app}{extra}"


def _exe_name(pid: int) -> str:
    handle = None
    try:
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        path = win32process.GetModuleFileNameEx(handle, 0)
        return path.rsplit("\\", 1)[-1]
    except Exception:
        return ""
    finally:
        if handle:
            win32api.CloseHandle(handle)


def _cloaked(hwnd: int) -> bool:
    value = wintypes.DWORD()
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        return False
    return bool(value.value)


def list_windows() -> list[WindowInfo]:
    found: list[WindowInfo] = []
    own_pid = os.getpid()

    def callback(hwnd: int, _: object) -> None:
        if not win32gui.IsWindowVisible(hwnd) or _cloaked(hwnd):
            return
        title = win32gui.GetWindowText(hwnd).strip()
        if not title or title == "Program Manager":
            return
        minimized = bool(win32gui.IsIconic(hwnd))
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        if not minimized and (right - left < 80 or bottom - top < 80):
            return
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid == own_pid:
            return
        exe = _exe_name(pid)
        if exe.lower() in SKIP_EXES:
            return
        found.append(WindowInfo(hwnd=hwnd, title=title, pid=pid, exe=exe, minimized=minimized))

    win32gui.EnumWindows(callback, None)
    found.sort(key=lambda w: (0 if _looks_like_meeting(w) else 1, w.title.lower()))
    return found


def _looks_like_meeting(window: WindowInfo) -> bool:
    blob = f"{window.title} {window.exe}".lower()
    return any(hint in blob for hint in MEETING_HINTS)


def restore_window(hwnd: int) -> None:
    if win32gui.IsWindow(hwnd) and win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)


def window_exists(hwnd: int) -> bool:
    return bool(win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd))
