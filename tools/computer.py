
import subprocess
import ctypes
import time
from ctypes import wintypes

ALLOWED_APPLICATIONS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
}

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

SW_RESTORE = 9

# Windows API declarations
user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD)
]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int

user32.GetWindowTextW.argtypes = [
    wintypes.HWND,
    wintypes.LPWSTR,
    ctypes.c_int
]
user32.GetWindowTextW.restype = ctypes.c_int

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL

user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL

user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL

user32.AttachThreadInput.argtypes = [
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.BOOL
]
user32.AttachThreadInput.restype = wintypes.BOOL

kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def find_application_window(application):
    """Find a visible window belonging to the requested application."""

    target = application.lower()
    found = []

    EnumWindowsProc = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HWND,
        wintypes.LPARAM
    )

    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True

        length = user32.GetWindowTextLengthW(hwnd)

        if length <= 0:
            return True

        title_buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buffer, length + 1)

        if target in title_buffer.value.lower():
            found.append(hwnd)
            return False

        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)

    return found[0] if found else None


def bring_to_front(application):
    """Attempt to restore and activate an application window."""

    for _ in range(40):
        hwnd = find_application_window(application)

        if hwnd:
            foreground_hwnd = user32.GetForegroundWindow()

            target_thread = user32.GetWindowThreadProcessId(
                hwnd, None
            )

            foreground_thread = (
                user32.GetWindowThreadProcessId(
                    foreground_hwnd, None
                ) if foreground_hwnd else 0
            )

            current_thread = kernel32.GetCurrentThreadId()

            attached = []

            try:
                # Connect the input queues temporarily.
                thread_pairs = {
                    (current_thread, target_thread),
                    (current_thread, foreground_thread),
                }

                for first, second in thread_pairs:
                    if first and second and first != second:
                        if user32.AttachThreadInput(
                            first, second, True
                        ):
                            attached.append((first, second))

                user32.ShowWindow(hwnd, SW_RESTORE)
                user32.BringWindowToTop(hwnd)

                user32.SetForegroundWindow(hwnd)

                time.sleep(0.2)

                return (
                    user32.GetForegroundWindow() == hwnd
                )

            finally:
                # Always detach input queues.
                for first, second in attached:
                    user32.AttachThreadInput(
                        first, second, False
                    )

        time.sleep(0.25)

    return False


def open_application(application):
    normalized = application.strip().lower()

    if normalized not in ALLOWED_APPLICATIONS:
        return {
            "ok": False,
            "message": (
                "Application is not allowlisted. "
                "Supported: Notepad and Calculator."
            )
        }

    try:
        subprocess.Popen(
            ALLOWED_APPLICATIONS[normalized],
            shell=False
        )

        activated = bring_to_front(normalized)

        if activated:
            return {
                "ok": True,
                "message": (
                    f"{normalized.title()} opened and "
                    "activated in the foreground."
                )
            }

        return {
            "ok": True,
            "message": (
                f"{normalized.title()} was launched, but Windows "
                "did not permit foreground activation. "
                "Use Alt+Tab to switch to it."
            )
        }

    except FileNotFoundError:
        return {
            "ok": False,
            "message": f"Windows could not find {normalized}."
        }

    except Exception as exc:
        return {
            "ok": False,
            "message": (
                f"Could not open app ({type(exc).__name__})."
            )
        }
