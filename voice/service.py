"""Runs the voice assistant inside the web server, in a background thread, so
the dashboard can start/stop it, wake it, put it to sleep, silence it and send
it announcements (e.g. reminders) - and see everything it does live.
"""

import threading
import traceback


class VoiceService:
    def __init__(self, bus, assistant):
        self.bus = bus
        self.assistant = assistant        # shared with the text chat: one memory
        self._thread = None
        self._stop = threading.Event()
        self._voice = None                # VoiceAssistant, created in the thread
        self._lock = threading.Lock()
        self.state = "off"
        self.awake = False

    # --- Status ---

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def status(self):
        return {"state": self.state, "awake": self.awake, "running": self.running}

    def _emit(self, type, **data):
        if type == "voice_state":
            self.state = data.get("state", self.state)
            self.awake = data.get("awake", self.awake)
        self.bus.publish(type, **data)

    def _set_state(self, state):
        self._emit("voice_state", state=state, awake=self.awake if state != "off" else False)

    # --- Start / stop ---

    def start(self):
        with self._lock:
            if self.running:
                return False
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._run, name="jarvis-voice", daemon=True)
            self._set_state("starting")
            self._thread.start()
            return True

    def stop(self, wait=5):
        with self._lock:
            thread = self._thread
            self._stop.set()
        if thread is not None:
            thread.join(timeout=wait)

    def _run(self):
        import pythoncom                  # SAPI (text-to-speech) is COM: init per thread
        pythoncom.CoInitialize()
        try:
            from voice_assistant import VoiceAssistant   # loads Whisper: a few seconds
            self._voice = VoiceAssistant(
                assistant=self.assistant, emit=self._emit, stop_event=self._stop)
            self._voice.run()
        except Exception as error:
            traceback.print_exc()
            self.bus.publish("error", source="voice",
                             message=f"Voice assistant stopped: {type(error).__name__}: {error}")
        finally:
            self._voice = None
            self.awake = False
            self._set_state("off")
            pythoncom.CoUninitialize()

    # --- Controls (safe to call from any thread) ---

    def _control(self, item):
        voice = self._voice
        if voice is None:
            return False
        voice.controls.put(item)
        return True

    def wake(self):
        return self._control("wake")

    def sleep(self):
        return self._control("sleep")

    def stop_speaking(self):
        return self._control("stop_speaking")

    def announce(self, text):
        """Speak `text` when JARVIS is next free. Returns False if voice is off."""
        return self._control(("announce", text))
