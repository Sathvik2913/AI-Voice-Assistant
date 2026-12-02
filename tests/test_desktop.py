"""v1.0: automatic sleep, tray actions, icon, shortcuts and favicon (no mic, tray or Windows shell needed)."""
import queue
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from desktop import tray
from desktop.icon import make_icon, save_ico
from scripts.install_shortcuts import shortcut_spec
from tests.test_api import FakeVoice, client  # noqa: F401  (client fixture)
from voice_assistant import VoiceAssistant


# --- Automatic sleep -----------------------------------------------------------------

def make_voice(auto_sleep_seconds, awake=True, idle_for=0):
    va = object.__new__(VoiceAssistant)              # skip loading Whisper / SAPI
    va.auto_sleep_seconds = auto_sleep_seconds
    va.awake, va.state = awake, None
    va.events, va.spoken = [], []
    va.emit = lambda type, **data: va.events.append((type, data))
    va.stop_event, va.controls = threading.Event(), queue.Queue()
    va.assistant = SimpleNamespace(reset=lambda: None)
    va.speaker = SimpleNamespace(say=va.spoken.append)
    va.last_activity = time.monotonic() - idle_for
    return va


class SilentMic:
    """Nobody speaks: every wait times out. Stops the loop after `rounds` waits."""

    def __init__(self, va, rounds=2):
        self.va, self.rounds, self.timeouts = va, rounds, []

    def next_phrase(self, timeout=None, interrupt=None):
        self.timeouts.append(timeout)
        if len(self.timeouts) >= self.rounds:
            self.va.stop_event.set()
        return None

    def flush(self):
        pass


def test_listen_timeout_only_while_awake():
    assert make_voice(300, awake=False)._listen_timeout() is None
    assert make_voice(0)._listen_timeout() is None                 # auto-sleep turned off
    assert 299 <= make_voice(300)._listen_timeout() <= 300
    assert make_voice(300, idle_for=400)._listen_timeout() == 0.1


def test_falls_asleep_after_silence():
    va = make_voice(300, idle_for=301)
    mic = SilentMic(va)
    va._listen(mic)
    assert va.awake is False
    assert any("sleep" in s for s in va.spoken)
    assert ("auto_sleep", {"minutes": 5.0}) in va.events
    assert mic.timeouts[-1] is None                                 # asleep: waits forever


def test_stays_awake_while_recently_active():
    va = make_voice(300, idle_for=10)
    va._listen(SilentMic(va, rounds=1))
    assert va.awake is True and va.spoken == []


def test_auto_sleep_disabled():
    va = make_voice(0, idle_for=10_000)
    va._listen(SilentMic(va, rounds=1))
    assert va.awake is True


# --- Tray -------------------------------------------------------------------------------

def test_tray_actions():
    opened = []
    voice = FakeVoice()
    actions = tray.TrayActions(SimpleNamespace(voice=voice), open_url=opened.append)
    actions.open_dashboard()
    assert opened == ["http://127.0.0.1:%d" % tray.settings.port]
    assert actions.title() == "JARVIS - voice off"
    actions.wake()                                    # ignored: voice not running
    actions.toggle_voice()
    assert actions.voice_running() and actions.title() == "JARVIS - sleeping"
    actions.wake(); actions.sleep(); actions.toggle_voice()
    assert voice.log == ["start", "wake", "sleep", "stop"]


def test_tray_without_api_key():
    actions = tray.TrayActions(SimpleNamespace(voice=None), open_url=lambda u: None)
    assert not actions.voice_available() and actions.state() == "off"
    assert "API key" in actions.title()
    actions.toggle_voice(); actions.wake()            # no crash


def test_already_running_false_when_nothing_listens():
    assert tray.already_running(port=1) is False


def test_log_redirect_only_without_console():
    assert tray.log_to_file_if_windowless() is None


# --- Icon and shortcuts -------------------------------------------------------------------

def test_icon_colour_follows_state(tmp_path):
    listening, thinking = make_icon("listening"), make_icon("thinking")
    assert listening.size == (64, 64)
    assert listening.getpixel((32, 32)) != thinking.getpixel((32, 32))
    assert save_ico(tmp_path / "j.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"


def test_shortcut_runs_tray_without_console():
    root = Path(r"C:\JARVIS\AI-Voice-Assistant")
    spec = shortcut_spec(root=root)
    assert spec["target"].endswith("pythonw.exe")
    assert spec["arguments"] == f'"{root / "main.py"}" --tray'
    assert shortcut_spec(voice=True, root=root)["arguments"].endswith("--tray --voice")


def test_favicon(client):  # noqa: F811
    r = client.get("/favicon.ico")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
