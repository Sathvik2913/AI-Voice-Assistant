"""JARVIS voice assistant (v0.3).

Pipeline:
    microphone -> speech detection (loudness) -> Faster-Whisper (local)
    -> GeminiAssistant.reply() -> spoken answer

Two modes:
    SLEEPING  only reacts to phrases containing "Jarvis" ("Hey JARVIS ...").
    AWAKE     every phrase is a command - no wake word needed - until you say
              "go to sleep" (or "sleep", "goodbye", "good night"), or nobody
              speaks for AUTO_SLEEP_MINUTES (default 5).

While JARVIS speaks an answer it keeps listening: "stop" silences it, and
"Jarvis, <new request>" stops it and handles the new request.

Why Whisper for the wake word: the openWakeWord "hey_jarvis" model caught only
about 1 in 10 real attempts on this laptop's Intel Smart Sound mic, while
Whisper transcribed the same voice correctly. Everything stays local; only the
recognised command text is sent to Gemini.
"""

import collections
import difflib
import queue
import re
import threading
import time

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

from ai.gemini_client import GeminiAssistant, friendly_error
from config import settings
from memory.database import initialize_database, save_chat
from voice.tts import create_speaker


SAMPLE_RATE = 16000
CHUNK_SIZE = 1280                      # 80 ms of audio per chunk
CHUNK_SECONDS = CHUNK_SIZE / SAMPLE_RATE

# Speech detection (int16 RMS loudness). Quiet room ~1-150, speech ~1000-6000.
MIN_SPEECH_RMS = 300                   # never treat anything quieter as speech
NOISE_MULTIPLIER = 3.0                 # speech must be this much louder than background
PRE_ROLL_SECONDS = 0.3                 # keep audio from just before speech started
END_SILENCE_SECONDS = 0.8              # this much quiet ends a phrase
MIN_PHRASE_SECONDS = 0.3               # ignore clicks and bumps shorter than this
MAX_PHRASE_SECONDS = 10                # cut off very long phrases
MIC_SILENT_FAILURE_SECONDS = 3         # no audio at all for this long = microphone lost
MIC_RETRY_SECONDS = 3                  # how often to try reconnecting a lost microphone

# Interrupting JARVIS while it speaks. The mic also hears JARVIS's own voice, so
# audio is checked in short slices, and only "stop"-type words or "Jarvis" that
# JARVIS itself is not currently saying count as an interruption.
BARGE_IN_END_SILENCE_SECONDS = 0.5
BARGE_IN_MAX_PHRASE_SECONDS = 2.5
BARGE_IN_CONTINUE_SECONDS = 1.0        # after "Jarvis" cuts in, wait this long for the rest
STOP_WORDS = {"stop", "quiet", "enough", "cancel", "silence", "shut", "pause"}

# Phrases that put JARVIS back to sleep (wake word needed again).
SLEEP_PHRASES = {
    "sleep", "go to sleep", "go sleep", "sleep now", "go to sleep now",
    "you can sleep", "you can go to sleep", "sleep mode", "goodbye", "bye",
    "good night", "goodnight",
}

# Short phrases answered locally, without calling Gemini (JARVIS stays awake).
THANKS = {
    "thank you", "thanks", "thank you very much", "thank you so much",
    "thanks a lot", "thanks so much", "great thanks", "ok thanks", "okay thanks",
    "ok thank you", "okay thank you",
}
ACKNOWLEDGEMENTS = {
    "that's all", "that is all", "never mind", "nevermind", "no thanks",
    "nothing", "stop", "cancel", "ok", "okay", "great", "perfect", "cool",
}

# Wake word matching. Whisper may write "Jarvis", "Javis", "Jervis", "Charvis"...
WAKE_WORD = "jarvis"
WAKE_SIMILARITY = 0.75
NO_SPEECH_LIMIT = 0.6                  # drop Whisper segments it thinks are not speech

SHOW_IGNORED = True                    # print phrases heard while asleep (for tuning)


class MicrophoneError(Exception):
    """The microphone stopped delivering audio (unplugged, disabled, in use...)."""


class Microphone:
    """Continuously captures audio and hands back one spoken phrase at a time."""

    def __init__(self):
        self.chunks = queue.Queue()
        self.noise_floor = 100.0
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=CHUNK_SIZE,
            callback=self._on_audio,
        )

    def _on_audio(self, indata, frames, time_info, status):
        self.chunks.put(indata[:, 0].copy())

    def __enter__(self):
        self.stream.start()
        return self

    def __exit__(self, *exc):
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass        # the device may already be gone

    def flush(self):
        """Discard audio captured while JARVIS was busy."""
        while True:
            try:
                self.chunks.get_nowait()
            except queue.Empty:
                return

    def speech_threshold(self):
        return max(MIN_SPEECH_RMS, self.noise_floor * NOISE_MULTIPLIER)

    def track_noise(self, rms):
        """Slowly follow the background level while nobody is speaking."""
        self.noise_floor = 0.95 * self.noise_floor + 0.05 * rms

    def read_chunk(self, wait=MIC_SILENT_FAILURE_SECONDS):
        """Next 80 ms of audio. Returns None if `wait` passes with no audio
        (only allowed for short waits); raises MicrophoneError if the mic is gone."""
        try:
            return self.chunks.get(timeout=wait)
        except queue.Empty:
            if wait < MIC_SILENT_FAILURE_SECONDS:
                return None
            # Audio arrives every 80 ms while the mic works; none at all means it's gone.
            raise MicrophoneError("no audio is coming from the microphone")

    def next_phrase(self, timeout=None, interrupt=None):
        """Block until a phrase is spoken and followed by a pause.
        Returns float32 audio in [-1, 1] for Whisper, or None if `timeout`
        seconds pass without speech starting, or `interrupt()` becomes true
        while nobody is speaking."""
        detector = PhraseDetector(self)
        waited = 0.0
        while True:
            chunk = self.read_chunk()
            if chunk is None:
                return None
            phrase = detector.feed(chunk)
            if phrase is not None:
                return phrase
            if not detector.frames:
                if interrupt is not None and interrupt():
                    return None
                waited += CHUNK_SECONDS
                if timeout is not None and waited >= timeout:
                    return None


class PhraseDetector:
    """Turns 80 ms chunks into phrases: speech that ends with a pause (or hits
    the maximum length)."""

    def __init__(self, mic, end_silence=END_SILENCE_SECONDS, max_phrase=MAX_PHRASE_SECONDS):
        self.mic = mic
        self.end_silence = end_silence
        self.max_phrase = max_phrase
        self.pre_roll = collections.deque(maxlen=int(PRE_ROLL_SECONDS / CHUNK_SECONDS))
        self.frames = []
        self.pre_roll_count = 0
        self.silence = 0.0

    def feed(self, chunk):
        """Add one chunk. Returns float32 audio when a phrase is complete, else None."""
        rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
        loud = rms >= self.mic.speech_threshold()

        if not self.frames:
            if loud:
                self.frames = list(self.pre_roll) + [chunk]
                self.pre_roll_count = len(self.pre_roll)
                self.silence = 0.0
            else:
                self.mic.track_noise(rms)
                self.pre_roll.append(chunk)
            return None

        self.frames.append(chunk)
        self.silence = 0.0 if loud else self.silence + CHUNK_SECONDS
        duration = len(self.frames) * CHUNK_SECONDS

        if self.silence < self.end_silence and duration < self.max_phrase:
            return None

        frames, silence = self.frames, self.silence
        self.frames, self.silence = [], 0.0
        speech = duration - silence - self.pre_roll_count * CHUNK_SECONDS
        if speech < MIN_PHRASE_SECONDS:
            return None                          # too short: a click, not speech
        return np.concatenate(frames).astype(np.float32) / 32768.0


def transcribe(speech_model, audio):
    segments, _ = speech_model.transcribe(
        audio,
        language="en",
        beam_size=5,
        condition_on_previous_text=False,
    )
    return " ".join(
        segment.text.strip()
        for segment in segments
        if segment.no_speech_prob < NO_SPEECH_LIMIT
    ).strip()


def is_wake_word(word):
    word = word.lower()
    if word.endswith("'s"):
        word = word[:-2]
    return (
        len(word) >= 5
        and difflib.SequenceMatcher(None, word, WAKE_WORD).ratio() >= WAKE_SIMILARITY
    )


def command_after_wake_word(text):
    """Return the text spoken after the wake word ("" if nothing),
    or None if the wake word was not said."""
    for match in re.finditer(r"[A-Za-z']+", text):
        if is_wake_word(match.group()):
            return text[match.end():].strip(" ,.!?;:-")
    return None


def core_phrase(text):
    """Lower-case words without the wake word and filler: 'Okay Jarvis, go to
    sleep please.' -> 'okay go to sleep'."""
    words = [w for w in re.findall(r"[a-z']+", text.lower()) if not is_wake_word(w)]
    return " ".join(w for w in words if w not in {"hey", "sir", "please", "now"})


def is_sleep_command(text):
    phrase = core_phrase(text)
    for prefix in ("ok ", "okay "):
        if phrase.startswith(prefix):
            phrase = phrase[len(prefix):]
    return phrase in SLEEP_PHRASES


def _words(text):
    """Lower-case words, with any wake-word spelling normalised to 'jarvis'."""
    return ["jarvis" if is_wake_word(w) else w for w in re.findall(r"[a-z']+", text.lower())]


def interruption(heard, spoken):
    """Decide whether `heard` (captured while JARVIS was saying `spoken`) is the
    user interrupting. Returns "stop", the user's new request starting at the
    wake word (e.g. "Jarvis, what's my CPU?"), or None for JARVIS's own echo."""
    spoken_words = set(_words(spoken))
    new_words = [w for w in _words(heard) if w not in spoken_words]   # not echo
    said_stop = any(w in STOP_WORDS for w in new_words)
    if "jarvis" in new_words:
        for match in re.finditer(r"[A-Za-z']+", heard):
            if is_wake_word(match.group()):
                request = heard[match.start():]
                after = _words(request)[1:]
                if said_stop and len(after) <= 2:      # "Jarvis, stop" / "Jarvis, be quiet"
                    return "stop"
                return request
    if said_stop:
        return "stop"
    return None


def quick_reply(text):
    """Local answer for 'thank you', 'okay', 'never mind'...; otherwise None."""
    phrase = core_phrase(text)
    if phrase in THANKS:
        return "You're welcome."
    if phrase in ACKNOWLEDGEMENTS:
        return "Okay."
    return None


def refresh_audio_devices():
    """Make PortAudio re-scan devices, so a re-plugged microphone is found."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


class VoiceAssistant:
    """The voice loop. Runs on its own (python voice_assistant.py) or inside the
    web server (voice/service.py), which passes a shared assistant, an event
    callback and a stop event, and sends controls through `self.controls`:
    "wake", "sleep", "stop_speaking" or ("announce", text)."""

    def __init__(self, assistant=None, emit=None, stop_event=None, auto_sleep_seconds=None):
        print("Loading JARVIS components...")
        self.speech_model = WhisperModel("base", device="cpu", compute_type="int8")
        initialize_database()
        self.assistant = assistant or GeminiAssistant(voice=True)
        self.speaker = create_speaker()
        self.emit = emit or (lambda type, **data: None)
        self.stop_event = stop_event or threading.Event()
        self.controls = queue.Queue()
        self.awake = False
        self.state = None
        # Go back to sleep after this long with no speech while awake (0 = never).
        self.auto_sleep_seconds = (settings.auto_sleep_minutes * 60 if auto_sleep_seconds is None
                                   else auto_sleep_seconds)
        self.last_activity = time.monotonic()
        print(f"Voice: {self.speaker.voice_name}")

    # --- State and events -------------------------------------------------

    def set_state(self, state):
        """sleeping | listening | recognizing | thinking | speaking | mic_error"""
        if state != self.state:
            self.state = state
            self.emit("voice_state", state=state, awake=self.awake)

    def _idle_state(self):
        self.set_state("listening" if self.awake else "sleeping")

    def _set_awake(self, awake, reason=""):
        if awake == self.awake:
            return
        self.awake = awake
        self.last_activity = time.monotonic()
        if awake:
            print(f"\n[AWAKE] Just talk - say 'go to sleep' when you're done.{reason}")
        else:
            self.assistant.reset()             # next wake starts a fresh conversation
            print(f"\n[SLEEPING] Say 'Hey JARVIS' to wake me.{reason}")
        self.state = None                      # force a fresh state event
        self._idle_state()

    # --- Automatic sleep -------------------------------------------------------

    def _listen_timeout(self):
        """How long to wait for speech before checking auto-sleep (None = forever)."""
        if not self.awake or not self.auto_sleep_seconds:
            return None
        return max(0.1, self.last_activity + self.auto_sleep_seconds - time.monotonic())

    def _auto_sleep_due(self):
        return (self.awake and bool(self.auto_sleep_seconds)
                and time.monotonic() - self.last_activity >= self.auto_sleep_seconds)

    def _auto_sleep(self, mic):
        minutes = round(self.auto_sleep_seconds / 60, 1)
        self.emit("auto_sleep", minutes=minutes)
        self.say("I'll go to sleep now. Say Hey JARVIS when you need me.")
        mic.flush()
        self._set_awake(False, f"  (nobody spoke for {minutes:g} min)")

    def say(self, text):
        """Speak a short line (not interruptible)."""
        print(f"JARVIS: {text}")
        self.emit("message", role="jarvis", text=text, source="voice")
        self.set_state("speaking")
        self.speaker.say(text)

    # --- Controls from the dashboard ----------------------------------------

    def _controls_waiting(self):
        return self.stop_event.is_set() or not self.controls.empty()

    def _take_controls(self):
        items = []
        while True:
            try:
                items.append(self.controls.get_nowait())
            except queue.Empty:
                return items

    def _apply_controls(self, mic):
        for item in self._take_controls():
            kind, text = item if isinstance(item, tuple) else (item, None)
            if kind == "wake":
                self._set_awake(True, "  (from dashboard)")
            elif kind == "sleep":
                self._set_awake(False, "  (from dashboard)")
            elif kind == "announce" and text:
                self.say(text)
                mic.flush()                    # don't hear our own announcement
        self._idle_state()

    # --- Main loop ----------------------------------------------------------

    def run(self):
        print("\nJARVIS is ready!  [SLEEPING]")
        print("Say 'Hey JARVIS' to wake it. Once awake, just talk - no wake word needed.")
        print("Say 'go to sleep' when you're done. Press CTRL+C to quit.\n")

        mic_lost = False
        try:
            while not self.stop_event.is_set():
                try:
                    if mic_lost:
                        refresh_audio_devices()
                    with Microphone() as mic:
                        if mic_lost:
                            mic_lost = False
                            print("\n[MIC] Microphone reconnected.")
                            self.emit("mic", ok=True, message="Microphone reconnected.")
                            self.say("My microphone is working again.")
                            mic.flush()
                        self._listen(mic)
                except (MicrophoneError, sd.PortAudioError) as error:
                    if not mic_lost:
                        mic_lost = True
                        print(f"\n[MIC] Microphone problem: {error}")
                        self.emit("mic", ok=False, message=str(error))
                        self.say("I can't hear anything from the microphone. "
                                 "I'll keep trying to reconnect.")
                        print(f"[MIC] Retrying every {MIC_RETRY_SECONDS} s - check that the "
                              "microphone is connected and not muted.")
                        self.set_state("mic_error")
                    self.stop_event.wait(MIC_RETRY_SECONDS)
        finally:
            self.speaker.stop()

    def _listen(self, mic):
        pending = None          # something said while JARVIS was talking
        while not self.stop_event.is_set():
            if pending is not None:
                heard, pending = pending, None
            else:
                self._idle_state()
                audio = mic.next_phrase(timeout=self._listen_timeout(),
                                        interrupt=self._controls_waiting)
                if audio is None:
                    if self._controls_waiting():
                        self._apply_controls(mic)
                    elif self._auto_sleep_due():
                        self._auto_sleep(mic)
                    continue
                self.last_activity = time.monotonic()
                self.set_state("recognizing")
                try:
                    heard = transcribe(self.speech_model, audio)
                except Exception as error:
                    print(f"  (speech recognition failed: {error})")
                    continue
            if not heard:
                continue

            command = command_after_wake_word(heard)

            if not self.awake:
                if command is None:
                    if SHOW_IGNORED:
                        print(f"  (asleep, ignored: \"{heard}\")")
                    continue
                self._set_awake(True)
            elif command is None:
                command = heard                # awake: the whole phrase is the command

            try:
                interrupted_by = self._respond(heard, command, mic)
                if interrupted_by == "stop":
                    print("  (stopped)")
                elif interrupted_by:
                    pending = interrupted_by     # handle the new request next
            finally:
                # Drop anything captured while busy, including JARVIS's own voice,
                # so it never hears itself.
                mic.flush()
                self.last_activity = time.monotonic()   # count silence from the end of the answer
                if self.awake:
                    print("\n[AWAKE] Listening...")
                else:
                    print("\n[SLEEPING] Say 'Hey JARVIS' to wake me.")

    def _respond(self, heard, command, mic):
        """Act on one input. Returns what the user said to interrupt JARVIS's
        answer ("stop" or a new request), or None."""
        print(f"\nYou: {heard}")
        self.emit("message", role="user", text=heard, source="voice")

        if is_sleep_command(heard):
            self.say("Going to sleep. Say Hey JARVIS when you need me.")
            self._set_awake(False)
            return None
        if not command:
            self.say("Yes?")
            return None
        reply = quick_reply(command)
        if reply:
            self.say(reply)
            return None

        print("JARVIS: Thinking...")
        self.set_state("thinking")
        try:
            response, actions = self.assistant.reply(command, spoken=True)
        except Exception as error:
            print(f"  (Gemini error: {type(error).__name__}: {error})")
            self.say(friendly_error(error))
            return None

        save_chat(command, response, actions)
        if actions:
            print("Actions performed:")
            for action in actions:
                print(f"- {action['tool']}: {action['result']}")
        self.emit("message", role="jarvis", text=response, source="voice", actions=actions)
        return self.say_interruptible(response, mic)

    def say_interruptible(self, text, mic):
        """Speak in the background while listening. Returns "stop", a new
        request, or None if JARVIS finished speaking."""
        print(f"JARVIS: {text}")
        if not self.speaker.start(text):
            return None
        self.set_state("speaking")
        mic.flush()
        detector = PhraseDetector(mic, end_silence=BARGE_IN_END_SILENCE_SECONDS,
                                  max_phrase=BARGE_IN_MAX_PHRASE_SECONDS)
        try:
            while self.speaker.is_speaking():
                if self._stop_requested_from_dashboard():
                    print("  (stopped from dashboard)")
                    return "stop"
                chunk = mic.read_chunk(wait=0.1)
                if chunk is None:
                    continue
                phrase = detector.feed(chunk)
                if phrase is None:
                    continue
                try:
                    heard = transcribe(self.speech_model, phrase)
                except Exception as error:
                    print(f"  (speech recognition failed: {error})")
                    continue
                result = interruption(heard, text) if heard else None
                if not result:
                    continue
                self.speaker.stop()
                print(f"  (interrupted: \"{heard}\")")
                self.emit("interrupted", text=heard)
                if result != "stop":
                    result = self._rest_of_request(result, mic)
                return result
            return None
        finally:
            self.speaker.stop()      # also stops speech on errors or CTRL+C

    def _stop_requested_from_dashboard(self):
        """True for "stop_speaking" or "sleep" controls (or shutdown); other
        controls stay queued for later."""
        if self.stop_event.is_set():
            return True
        if self.controls.empty():
            return False
        items = self._take_controls()
        stop = any(i in ("stop_speaking", "sleep") for i in items)
        for item in items:
            if item != "stop_speaking":
                self.controls.put(item)
        return stop

    def _rest_of_request(self, start, mic):
        """After 'Jarvis...' cut in, JARVIS is now quiet: keep listening until the
        user pauses, so 'Jarvis, open calculator' isn't cut off after 'Jarvis'."""
        audio = mic.next_phrase(timeout=BARGE_IN_CONTINUE_SECONDS)
        if audio is None:
            return start
        try:
            rest = transcribe(self.speech_model, audio)
        except Exception:
            rest = ""
        return f"{start} {rest}".strip()


def main():
    from core.events import bus
    from core.reminders import ReminderScheduler

    try:
        voice = VoiceAssistant()
        reminders = ReminderScheduler(bus, announce=lambda text: voice.controls.put(("announce", text)) or True)
        reminders.start()
        voice.run()
    except KeyboardInterrupt:
        print("\nJARVIS voice assistant stopped.")


if __name__ == "__main__":
    main()
