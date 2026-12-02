"""JARVIS voice assistant (v0.2).

Pipeline:
    microphone -> speech detection (loudness) -> Faster-Whisper (local)
    -> GeminiAssistant.reply() -> spoken answer

Two modes:
    SLEEPING  only reacts to phrases containing "Jarvis" ("Hey JARVIS ...").
    AWAKE     every phrase is a command - no wake word needed - until you say
              "go to sleep" (or "sleep", "goodbye", "good night").

Why Whisper for the wake word: the openWakeWord "hey_jarvis" model caught only
about 1 in 10 real attempts on this laptop's Intel Smart Sound mic, while
Whisper transcribed the same voice correctly. Everything stays local; only the
recognised command text is sent to Gemini.
"""

import collections
import difflib
import queue
import re
import time

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

from ai.gemini_client import GeminiAssistant, friendly_error
from memory.database import initialize_database, save_chat
from voice.speaker import Speaker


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

    def _speech_threshold(self):
        return max(MIN_SPEECH_RMS, self.noise_floor * NOISE_MULTIPLIER)

    def next_phrase(self, timeout=None):
        """Block until a phrase is spoken and followed by a pause.

        Returns float32 audio in [-1, 1] for Whisper, or None if `timeout`
        seconds pass without any speech starting.
        """
        pre_roll = collections.deque(maxlen=int(PRE_ROLL_SECONDS / CHUNK_SECONDS))
        frames = []
        silence = 0.0
        waited = 0.0

        while True:
            try:
                chunk = self.chunks.get(timeout=MIC_SILENT_FAILURE_SECONDS)
            except queue.Empty:
                # Audio arrives every 80 ms while the mic works; none at all means it's gone.
                raise MicrophoneError("no audio is coming from the microphone")

            rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            loud = rms >= self._speech_threshold()

            if not frames:
                if loud:
                    frames = list(pre_roll) + [chunk]
                    silence = 0.0
                else:
                    # Slowly track background noise while nobody is speaking.
                    self.noise_floor = 0.95 * self.noise_floor + 0.05 * rms
                    pre_roll.append(chunk)
                    waited += CHUNK_SECONDS
                    if timeout is not None and waited >= timeout:
                        return None
                continue

            frames.append(chunk)
            silence = 0.0 if loud else silence + CHUNK_SECONDS
            duration = len(frames) * CHUNK_SECONDS

            if silence >= END_SILENCE_SECONDS or duration >= MAX_PHRASE_SECONDS:
                if duration - silence < MIN_PHRASE_SECONDS:
                    frames, silence = [], 0.0          # too short: a click, not speech
                    continue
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
    def __init__(self):
        print("Loading JARVIS components...")
        self.speech_model = WhisperModel("base", device="cpu", compute_type="int8")
        initialize_database()
        self.assistant = GeminiAssistant(voice=True)
        self.speaker = Speaker()
        self.awake = False
        print(f"Voice: {self.speaker.voice_name}")

    def say(self, text):
        print(f"JARVIS: {text}")
        self.speaker.say(text)

    def run(self):
        print("\nJARVIS is ready!  [SLEEPING]")
        print("Say 'Hey JARVIS' to wake it. Once awake, just talk - no wake word needed.")
        print("Say 'go to sleep' when you're done. Press CTRL+C to quit.\n")

        mic_lost = False
        while True:
            try:
                if mic_lost:
                    refresh_audio_devices()
                with Microphone() as mic:
                    if mic_lost:
                        mic_lost = False
                        print("\n[MIC] Microphone reconnected.")
                        self.say("My microphone is working again.")
                        mic.flush()
                    self._listen(mic)
            except (MicrophoneError, sd.PortAudioError) as error:
                if not mic_lost:
                    mic_lost = True
                    print(f"\n[MIC] Microphone problem: {error}")
                    self.say("I can't hear anything from the microphone. "
                             "I'll keep trying to reconnect.")
                    print(f"[MIC] Retrying every {MIC_RETRY_SECONDS} s - check that the "
                          "microphone is connected and not muted.")
                time.sleep(MIC_RETRY_SECONDS)

    def _listen(self, mic):
        while True:
            audio = mic.next_phrase()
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
                self.awake = True
                print("\n[AWAKE] Just talk - say 'go to sleep' when you're done.")
            elif command is None:
                command = heard                # awake: the whole phrase is the command

            try:
                self._respond(heard, command)
            finally:
                # Drop anything captured while busy, including JARVIS's own voice,
                # so it never hears itself.
                mic.flush()
                if self.awake:
                    print("\n[AWAKE] Listening...")
                else:
                    print("\n[SLEEPING] Say 'Hey JARVIS' to wake me.")

    def _respond(self, heard, command):
        if is_sleep_command(heard):
            self.awake = False
            self.assistant.reset()             # next wake starts a fresh conversation
            print(f"\nYou: {heard}")
            self.say("Going to sleep. Say Hey JARVIS when you need me.")
            return
        if not command:
            print()
            self.say("Yes?")
            return
        reply = quick_reply(command)
        if reply:
            print(f"\nYou: {command}")
            self.say(reply)
            return

        print(f"\nYou: {command}")
        print("JARVIS: Thinking...")
        try:
            response, actions = self.assistant.reply(command)
        except Exception as error:
            print(f"  (Gemini error: {type(error).__name__}: {error})")
            self.say(friendly_error(error))
            return

        save_chat(command, response, actions)
        if actions:
            print("Actions performed:")
            for action in actions:
                print(f"- {action['tool']}: {action['result']}")
        self.say(response)


def main():
    try:
        VoiceAssistant().run()
    except KeyboardInterrupt:
        print("\nJARVIS voice assistant stopped.")


if __name__ == "__main__":
    main()
