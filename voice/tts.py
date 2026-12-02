"""Choosing and running JARVIS's voice.

Engines (TTS_ENGINE in .env):
    elevenlabs  natural voice from ElevenLabs (online; needs ELEVENLABS_API_KEY and
                ELEVENLABS_VOICE_ID). The reply text is sent to ElevenLabs.
    kokoro      natural offline voice (free, private, unlimited). Model in data/voices.
    piper       simpler offline voice, faster on slow computers.
    windows     built-in Windows voices (robotic, but always available).
    auto        (default) the first of these that is set up.

If ElevenLabs fails (no internet, credits used up, bad key) JARVIS keeps talking
with the offline voice (Kokoro, else Piper, else Windows), so it never goes silent.

Every engine has the same interface as WindowsSpeaker: say(text) (blocking),
start(text) (background), is_speaking(), stop(), voice_name.
"""
import collections
import re
import threading

import httpx
import numpy as np
import sounddevice as sd

from config import settings
from voice.speaker import WindowsSpeaker, clean_for_speech

ELEVENLABS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
ELEVENLABS_RATE = 22050           # pcm_22050: raw 16-bit mono, works on every plan
ELEVENLABS_TIMEOUT = 15
# Errors that won't fix themselves by retrying: stop using ElevenLabs until restart.
PERMANENT_ERRORS = {401, 402, 403, 404, 422}


class PlaybackSpeaker:
    """Plays synthesized audio through the speakers, in the background if asked."""

    voice_name = "?"

    def __init__(self):
        self._stream = None
        self._lock = threading.Lock()

    def synthesize(self, text):
        """Return (int16 numpy array, sample rate)."""
        raise NotImplementedError

    def _play(self, text, wait):
        text = clean_for_speech(text)
        if not text:
            return False
        try:
            audio, rate = self.synthesize(text)
        except Exception as error:
            print(f"  (text-to-speech failed: {error})")
            return False
        self.stop()
        with self._lock:
            sd.play(audio, rate)
            self._stream = sd.get_stream()
        if wait:
            sd.wait()
        return True

    def say(self, text):
        self._play(text, wait=True)

    def start(self, text):
        return self._play(text, wait=False)

    def is_speaking(self):
        stream = self._stream
        try:
            return stream is not None and stream.active
        except Exception:
            return False

    def stop(self):
        with self._lock:
            if self._stream is not None:
                try:
                    sd.stop()
                except Exception:
                    pass
                self._stream = None


def split_sentences(text, min_chars=12):
    """Split into sentences so the first can play while the rest are generated.
    Very short pieces ("Yes.") are joined to the next so speech doesn't sound choppy."""
    parts, current = [], ""
    for piece in re.split(r"(?<=[.!?;:])\s+", text.strip()):
        current = f"{current} {piece}".strip()
        if len(current) >= min_chars:
            parts.append(current)
            current = ""
    if current:
        parts.append(current)
    return parts


class _Playback:
    """Audio queued sentence by sentence and fed to the speakers as it arrives."""

    def __init__(self):
        self.chunks = collections.deque()
        self.offset = 0
        self.generating = True
        self.cancelled = False
        self.finished = threading.Event()

    def push(self, audio):
        self.chunks.append(np.asarray(audio, dtype=np.float32).reshape(-1))

    def callback(self, outdata, frames, time_info, status):
        out = outdata[:, 0]
        filled = 0
        while filled < frames and self.chunks and not self.cancelled:
            chunk = self.chunks[0]
            take = min(frames - filled, len(chunk) - self.offset)
            out[filled:filled + take] = chunk[self.offset:self.offset + take]
            filled += take
            self.offset += take
            if self.offset >= len(chunk):
                self.chunks.popleft()
                self.offset = 0
        out[filled:] = 0                             # waiting for the next sentence: silence
        if self.cancelled or (not self.generating and not self.chunks):
            raise sd.CallbackStop


class StreamingSpeaker:
    """Speaks long answers sentence by sentence: starts after the first sentence
    is ready instead of after the whole answer."""

    voice_name = "?"
    sample_rate = 24000

    def __init__(self):
        self._job = None
        self._stream = None
        self._lock = threading.Lock()

    def synthesize(self, text):
        """Return float32 audio at self.sample_rate."""
        raise NotImplementedError

    def _play(self, text, wait):
        text = clean_for_speech(text)
        if not text:
            return False
        self.stop()
        parts = split_sentences(text)
        try:
            first = self.synthesize(parts[0])
        except Exception as error:
            print(f"  (text-to-speech failed: {error})")
            return False
        job = _Playback()
        job.push(first)

        def generate_rest():
            try:
                for part in parts[1:]:
                    if job.cancelled:
                        return
                    job.push(self.synthesize(part))
            except Exception as error:
                print(f"  (text-to-speech failed: {error})")
            finally:
                job.generating = False

        stream = sd.OutputStream(samplerate=self.sample_rate, channels=1, dtype="float32",
                                 callback=job.callback, finished_callback=job.finished.set)
        with self._lock:
            self._job, self._stream = job, stream
        threading.Thread(target=generate_rest, name="jarvis-tts", daemon=True).start()
        stream.start()
        if wait:
            job.finished.wait()
        return True

    def say(self, text):
        self._play(text, wait=True)

    def start(self, text):
        return self._play(text, wait=False)

    def is_speaking(self):
        job = self._job
        return job is not None and not job.finished.is_set()

    def stop(self):
        with self._lock:
            job, stream = self._job, self._stream
            self._job = self._stream = None
        if job is not None:
            job.cancelled = True
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except Exception:
                pass
            if job is not None:
                job.finished.set()


class KokoroSpeaker(StreamingSpeaker):
    """Offline neural voice (https://github.com/thewh1teagle/kokoro-onnx).
    Voice names: b = British, a = American; m = male, f = female (bm_fable, am_adam...)."""

    def __init__(self, model_path, voices_path, voice, rate=0):
        super().__init__()
        from kokoro_onnx import Kokoro
        self.kokoro = Kokoro(str(model_path), str(voices_path))
        if voice not in self.kokoro.get_voices():
            raise ValueError(f"unknown Kokoro voice {voice!r}")
        self.voice = voice
        self.lang = "en-gb" if voice.startswith("b") else "en-us"
        self.speed = max(0.5, min(2.0, 1 + rate * 0.05))
        self.voice_name = f"Kokoro {voice}"
        self.synthesize("Ready.")                       # warm up: the first sentence is slow

    def synthesize(self, text):
        audio, rate = self.kokoro.create(text, voice=self.voice, speed=self.speed, lang=self.lang)
        self.sample_rate = rate
        return audio


class PiperSpeaker(PlaybackSpeaker):
    """Offline neural voice (https://github.com/OHF-Voice/piper1-gpl)."""

    def __init__(self, model_path, rate=0):
        super().__init__()
        from piper import PiperVoice, SynthesisConfig
        self.voice = PiperVoice.load(str(model_path))
        # VOICE_RATE -10..10 -> slower/faster speech (length_scale < 1 is faster).
        self.config = SynthesisConfig(length_scale=max(0.5, min(1.5, 1 - rate * 0.05)))
        self.voice_name = f"Piper {model_path.stem}"
        self.synthesize("Ready.")                       # warm up: the first sentence is slow

    def synthesize(self, text):
        chunks = [c.audio_int16_array for c in self.voice.synthesize(text, syn_config=self.config)]
        return np.concatenate(chunks), self.voice.config.sample_rate


class ElevenLabsSpeaker(PlaybackSpeaker):
    """ElevenLabs voice with an offline backup for when it's unavailable."""

    def __init__(self, api_key, voice_id, model, fallback, client=None):
        super().__init__()
        self.api_key, self.voice_id, self.model = api_key, voice_id, model
        self.fallback = fallback                         # used when ElevenLabs fails
        self.client = client or httpx.Client(timeout=ELEVENLABS_TIMEOUT)
        self.disabled_reason = None
        self._using_fallback = False
        self.voice_name = f"ElevenLabs {voice_id} (backup: {fallback.voice_name})"

    def synthesize(self, text):
        r = self.client.post(
            ELEVENLABS_URL.format(voice_id=self.voice_id),
            params={"output_format": f"pcm_{ELEVENLABS_RATE}"},
            headers={"xi-api-key": self.api_key, "Content-Type": "application/json"},
            json={"text": text, "model_id": self.model})
        if r.status_code != 200:
            raise ElevenLabsError(r.status_code, _error_message(r))
        return np.frombuffer(r.content, dtype="<i2"), ELEVENLABS_RATE

    def _play(self, text, wait):
        self._using_fallback = False
        if self.disabled_reason is None and clean_for_speech(text):
            try:
                audio, rate = self.synthesize(clean_for_speech(text))
            except ElevenLabsError as error:
                if error.status in PERMANENT_ERRORS:
                    self.disabled_reason = error.message
                print(f"  (ElevenLabs: {error.message} - using the offline voice"
                      f"{' until JARVIS restarts' if self.disabled_reason else ''})")
            except httpx.HTTPError as error:
                print(f"  (ElevenLabs unreachable: {type(error).__name__} - using the offline voice)")
            else:
                self.stop()
                with self._lock:
                    sd.play(audio, rate)
                    self._stream = sd.get_stream()
                if wait:
                    sd.wait()
                return True
        self._using_fallback = True
        if wait:
            self.fallback.say(text)
            return True
        return self.fallback.start(text)

    def is_speaking(self):
        return self.fallback.is_speaking() if self._using_fallback else super().is_speaking()

    def stop(self):
        super().stop()
        self.fallback.stop()


class ElevenLabsError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _error_message(response):
    """Readable reason from an ElevenLabs error response."""
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, dict):
        status, message = detail.get("status", ""), detail.get("message", "")
        if status == "quota_exceeded":
            return "monthly credits are used up"
        if "free_users_not_allowed" in status or "library voice" in message.lower():
            return "this voice needs a paid ElevenLabs plan when used from apps"
        if status in ("invalid_api_key", "needs_authorization"):
            return "the API key is not valid"
        if status == "voice_not_found":
            return "voice ID not found"
        return message or status or f"HTTP {response.status_code}"
    return f"HTTP {response.status_code}"


def piper_model_path():
    path = settings.voices_dir / f"{settings.piper_voice}.onnx"
    return path if path.exists() and path.with_suffix(".onnx.json").exists() else None


def kokoro_paths():
    model = settings.voices_dir / settings.kokoro_model
    voices = settings.voices_dir / "voices-v1.0.bin"
    return (model, voices) if model.exists() and voices.exists() else None


def offline_speaker(prefer="kokoro"):
    """Kokoro, else Piper, else the Windows voice - whichever is downloaded and loads."""
    paths = kokoro_paths()
    if prefer == "kokoro" and paths is not None:
        try:
            return KokoroSpeaker(*paths, voice=settings.kokoro_voice, rate=settings.voice_rate)
        except Exception as error:
            print(f"  (Kokoro voice could not load: {error}; trying Piper)")
    path = piper_model_path()
    if path is not None:
        try:
            return PiperSpeaker(path, rate=settings.voice_rate)
        except Exception as error:
            print(f"  (Piper voice could not load: {error}; using the Windows voice)")
    return WindowsSpeaker()


def create_speaker(engine=None):
    engine = (engine or settings.tts_engine).strip().lower()
    elevenlabs_ready = bool(settings.elevenlabs_api_key and settings.elevenlabs_voice_id)
    if engine == "elevenlabs" or (engine == "auto" and elevenlabs_ready):
        if elevenlabs_ready:
            return ElevenLabsSpeaker(settings.elevenlabs_api_key, settings.elevenlabs_voice_id,
                                     settings.elevenlabs_model, offline_speaker())
        print("  (ElevenLabs needs ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID in .env; "
              "using the offline voice)")
    if engine == "windows":
        return WindowsSpeaker()
    return offline_speaker(prefer="piper" if engine == "piper" else "kokoro")
