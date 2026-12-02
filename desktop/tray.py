"""Run JARVIS as a Windows tray app: the server runs in the background, a tray
icon shows the voice state, and its menu opens the dashboard, starts/stops
voice, wakes JARVIS or puts it to sleep, and quits.

Start with:  pythonw main.py --tray   (no console window - the desktop shortcut does this)
"""
import sys
import threading
import webbrowser

import httpx
import uvicorn

from config import settings

POLL_SECONDS = 1.0


def dashboard_url(port=None):
    return f"http://127.0.0.1:{port or settings.port}"


def already_running(port=None):
    """True if a JARVIS server is already answering on this computer."""
    try:
        r = httpx.get(dashboard_url(port) + "/api/health", timeout=1.5)
        return r.status_code == 200 and r.json().get("status") == "online"
    except (httpx.HTTPError, ValueError):
        return False


def log_to_file_if_windowless():
    """pythonw has no console: send output to data/jarvis.log instead of losing it."""
    if sys.stdout is not None and sys.stderr is not None:
        return None
    path = settings.database_path.parent / "jarvis.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    log = open(path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or log
    sys.stderr = sys.stderr or log
    return path


class TrayActions:
    """What the tray menu does. Kept separate from pystray so it can be tested."""

    def __init__(self, services, open_url=webbrowser.open):
        self.services = services
        self.open_url = open_url

    @property
    def voice(self):
        return self.services.voice

    def voice_available(self):
        return self.voice is not None

    def voice_running(self):
        return self.voice is not None and self.voice.running

    def state(self):
        return self.voice.status()["state"] if self.voice is not None else "off"

    def title(self):
        if self.voice is None:
            return "JARVIS - add your Gemini API key to .env"
        state = self.state()
        return "JARVIS - voice off" if state == "off" else f"JARVIS - {state}"

    def open_dashboard(self):
        self.open_url(dashboard_url())

    def toggle_voice(self):
        if self.voice is None:
            return
        if self.voice.running:
            self.voice.stop()
        else:
            self.voice.start()

    def wake(self):
        if self.voice_running():
            self.voice.wake()

    def sleep(self):
        if self.voice_running():
            self.voice.sleep()


def run_tray(host, open_browser=True):
    import pystray
    from api.routes import app, services
    from desktop.icon import make_icon

    log_path = log_to_file_if_windowless()
    if already_running():
        print("JARVIS is already running - opening the dashboard.")
        webbrowser.open(dashboard_url())
        return

    server = uvicorn.Server(uvicorn.Config(app, host=host, port=settings.port, reload=False))
    server_thread = threading.Thread(target=server.run, name="jarvis-server", daemon=True)
    server_thread.start()

    actions = TrayActions(services)
    stopped = threading.Event()

    def quit_jarvis(icon, _item):
        stopped.set()
        server.should_exit = True              # runs shutdown: stops voice and reminders
        server_thread.join(timeout=10)
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Open dashboard", lambda: actions.open_dashboard(), default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda _: "Stop voice" if actions.voice_running() else "Start voice",
                         lambda: actions.toggle_voice(), enabled=lambda _: actions.voice_available()),
        pystray.MenuItem("Wake", lambda: actions.wake(), enabled=lambda _: actions.voice_running()),
        pystray.MenuItem("Sleep", lambda: actions.sleep(), enabled=lambda _: actions.voice_running()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit JARVIS", quit_jarvis),
    )
    icon = pystray.Icon("JARVIS", make_icon("off"), "JARVIS - starting", menu)

    def watch(icon):
        """Wait for the server, then keep the icon's colour and tooltip up to date."""
        icon.visible = True
        while not server.started and server_thread.is_alive() and not stopped.is_set():
            stopped.wait(0.2)
        if not server.started:
            icon.notify("JARVIS could not start. Is port %d already in use?" % settings.port, "JARVIS")
            if log_path:
                print(f"Server failed to start; see {log_path}")
            return
        icon.notify("JARVIS is running. Right-click the tray icon for options.", "JARVIS")
        if open_browser:
            actions.open_dashboard()
        shown = None
        while not stopped.wait(POLL_SECONDS):
            state, title = actions.state(), actions.title()
            if (state, title) != shown:
                icon.icon, icon.title, shown = make_icon(state), title, (state, title)
                icon.update_menu()

    icon.run(setup=watch)
