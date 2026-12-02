"""Allowlisted desktop applications: open, switch to, and close.

Only the applications in APPS can be touched. Windows are matched by their
process (and, for Store apps hosted by ApplicationFrameHost, by title), so an
unrelated window - e.g. a browser tab titled "Paint tips" - is never affected.
"""

import ctypes
import os
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass, field

import psutil


@dataclass(frozen=True)
class App:
    display: str
    launch: tuple = ()               # executable command (no shell)
    uri: str = ""                    # or a Windows URI / registered app name
    processes: frozenset = field(default_factory=frozenset)   # lower-case process names
    frame_title: str = ""            # Store apps: title shown by ApplicationFrameHost
    window_class: str = ""           # optional: only windows of this class


APPS = {
    "notepad": App("Notepad", ("notepad.exe",), processes=frozenset({"notepad.exe"})),
    "calculator": App("Calculator", ("calc.exe",),
                      processes=frozenset({"calculatorapp.exe", "calculator.exe"}), frame_title="calculator"),
    "paint": App("Paint", ("mspaint.exe",), processes=frozenset({"mspaint.exe"})),
    "snipping_tool": App("Snipping Tool", ("SnippingTool.exe",), processes=frozenset({"snippingtool.exe"})),
    "file_explorer": App("File Explorer", ("explorer.exe",), processes=frozenset({"explorer.exe"}),
                         window_class="CabinetWClass"),          # never the taskbar/desktop
    "settings": App("Settings", uri="ms-settings:", processes=frozenset({"systemsettings.exe"}),
                    frame_title="settings"),
    "camera": App("Camera", uri="microsoft.windows.camera:", processes=frozenset({"windowscamera.exe"}),
                  frame_title="camera"),
    "clock": App("Clock", uri="ms-clock:", processes=frozenset({"time.exe"}), frame_title="clock"),
    "word": App("Word", uri="winword", processes=frozenset({"winword.exe"})),
    "excel": App("Excel", uri="excel", processes=frozenset({"excel.exe"})),
    "powerpoint": App("PowerPoint", uri="powerpnt", processes=frozenset({"powerpnt.exe"})),
}
APP_NAMES = sorted(APPS)

# Kept for older imports/tests.
ALLOWED_APPLICATIONS = {name: list(app.launch) for name, app in APPS.items()}

WM_CLOSE = 0x0010
SW_RESTORE = 9

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _window_class(hwnd):
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buffer, 256)
    return buffer.value


def _process_name(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name().lower()
    except (psutil.Error, ValueError):
        return ""


def _visible_windows():
    """(hwnd, title) for every visible top-level window that has a title."""
    found = []

    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            title = _window_title(hwnd)
            if title:
                found.append((hwnd, title))
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return found


def find_app_windows(name):
    """Visible windows that belong to the allowlisted application `name`."""
    app = APPS[name]
    matches = []
    for hwnd, title in _visible_windows():
        process = _process_name(hwnd)
        if process in app.processes:
            if app.window_class and _window_class(hwnd) != app.window_class:
                continue
            matches.append(hwnd)
        elif app.frame_title and process == "applicationframehost.exe" \
                and app.frame_title in title.lower():
            matches.append(hwnd)
    return matches


def activate_window(hwnd):
    """Restore and bring a window to the foreground (works around Windows'
    focus-stealing protection by briefly attaching input queues)."""
    foreground_hwnd = user32.GetForegroundWindow()
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)
    foreground_thread = user32.GetWindowThreadProcessId(foreground_hwnd, None) if foreground_hwnd else 0
    current_thread = kernel32.GetCurrentThreadId()
    attached = []
    try:
        for first, second in {(current_thread, target_thread), (current_thread, foreground_thread)}:
            if first and second and first != second and user32.AttachThreadInput(first, second, True):
                attached.append((first, second))
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.2)
        return user32.GetForegroundWindow() == hwnd
    finally:
        for first, second in attached:
            user32.AttachThreadInput(first, second, False)


def _unknown(application):
    return {"ok": False, "message": f"'{application}' is not an allowed application. "
                                     f"Allowed: {', '.join(APPS[n].display for n in APP_NAMES)}."}


def open_application(application):
    name = application.strip().lower().replace(" ", "_")
    if name not in APPS:
        return _unknown(application)
    app = APPS[name]
    before = set(find_app_windows(name))
    try:
        if app.launch:
            subprocess.Popen(list(app.launch), shell=False)
        else:
            os.startfile(app.uri)
    except (FileNotFoundError, OSError):
        return {"ok": False, "message": f"Windows could not find {app.display}. It may not be installed."}
    except Exception as exc:
        return {"ok": False, "message": f"Could not open {app.display} ({type(exc).__name__})."}

    # Wait for the new window (prefer a window that wasn't there before).
    for _ in range(32):
        windows = find_app_windows(name)
        new = [w for w in windows if w not in before]
        target = (new or windows or [None])[0]
        if target and (new or _ >= 8):
            if activate_window(target):
                return {"ok": True, "message": f"{app.display} opened and activated in the foreground."}
            return {"ok": True, "message": f"{app.display} was launched, but Windows did not permit "
                                            "foreground activation. Use Alt+Tab to switch to it."}
        time.sleep(0.25)
    return {"ok": True, "message": f"{app.display} was launched (its window could not be confirmed)."}


def switch_to_application(application):
    name = application.strip().lower().replace(" ", "_")
    if name not in APPS:
        return _unknown(application)
    windows = find_app_windows(name)
    if not windows:
        return {"ok": False, "message": f"{APPS[name].display} is not open."}
    if activate_window(windows[0]):
        return {"ok": True, "message": f"Switched to {APPS[name].display}."}
    return {"ok": False, "message": f"Windows did not allow switching to {APPS[name].display}."}


def close_application(application):
    """Politely ask every window of the app to close (like clicking X), so apps
    can still prompt to save unsaved work. Never force-kills."""
    name = application.strip().lower().replace(" ", "_")
    if name not in APPS:
        return _unknown(application)
    windows = find_app_windows(name)
    if not windows:
        return {"ok": False, "message": f"{APPS[name].display} is not open."}
    for hwnd in windows:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    count = len(windows)
    return {"ok": True, "windows_closed": count,
            "message": f"Asked {count} {APPS[name].display} window{'s' if count > 1 else ''} to close. "
                       "If there was unsaved work, the app will ask whether to save."}
