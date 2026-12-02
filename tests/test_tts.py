"""Voice engines: ElevenLabs with offline backup (no network, speakers or API key needed)."""
import json

import httpx
import numpy as np
import pytest

from voice import tts


class FakeSpeaker:
    voice_name = "Fake offline"

    def __init__(self):
        self.said, self.speaking = [], False

    def say(self, text):
        self.said.append(text)

    def start(self, text):
        self.said.append(text); self.speaking = True
        return True

    def is_speaking(self):
        return self.speaking

    def stop(self):
        self.speaking = False


@pytest.fixture
def played(monkeypatch):
    """Capture audio instead of playing it."""
    out = []
    stream = type("S", (), {"active": True})()
    monkeypatch.setattr(tts.sd, "play", lambda audio, rate: out.append((audio, rate)))
    monkeypatch.setattr(tts.sd, "get_stream", lambda: stream)
    monkeypatch.setattr(tts.sd, "wait", lambda: None)
    monkeypatch.setattr(tts.sd, "stop", lambda: None)
    return out


def eleven(handler):
    requests = []

    def record(request):
        requests.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(record))
    speaker = tts.ElevenLabsSpeaker("key-123", "voice-abc", "eleven_flash_v2_5", FakeSpeaker(), client=client)
    return speaker, requests


def test_elevenlabs_speaks(played):
    pcm = np.array([0, 1000, -1000], dtype="<i2").tobytes()
    speaker, requests = eleven(lambda r: httpx.Response(200, content=pcm))
    assert speaker.start("**Hello** there") is True
    req = requests[0]
    assert req.url.path == "/v1/text-to-speech/voice-abc"
    assert req.url.params["output_format"] == "pcm_22050"
    assert req.headers["xi-api-key"] == "key-123"
    assert json.loads(req.content) == {"text": "Hello there", "model_id": "eleven_flash_v2_5"}
    assert played[0][1] == 22050 and list(played[0][0]) == [0, 1000, -1000]
    assert speaker.is_speaking() and speaker.fallback.said == []


def test_used_up_credits_switch_to_offline_voice_for_good(played):
    body = {"detail": {"status": "quota_exceeded", "message": "This request exceeds your quota."}}
    speaker, requests = eleven(lambda r: httpx.Response(401, json=body))
    speaker.say("first")
    speaker.say("second")
    assert speaker.fallback.said == ["first", "second"]
    assert len(requests) == 1                        # stopped asking ElevenLabs
    assert speaker.disabled_reason == "monthly credits are used up"
    assert played == []


def test_network_problem_uses_offline_voice_but_retries_next_time(played):
    def offline(request):
        raise httpx.ConnectError("no internet")
    speaker, requests = eleven(offline)
    assert speaker.start("hi") is True
    assert speaker.is_speaking()                     # the backup is speaking
    speaker.stop()
    assert not speaker.fallback.speaking
    speaker.say("again")
    assert len(requests) == 2 and speaker.disabled_reason is None


@pytest.mark.parametrize("status, detail, expected", [
    (401, {"status": "invalid_api_key", "message": "x"}, "the API key is not valid"),
    (402, {"status": "payment_required", "message": "Free users cannot use library voices via the API."},
     "this voice needs a paid ElevenLabs plan when used from apps"),
    (404, {"status": "voice_not_found", "message": "x"}, "voice ID not found"),
])
def test_error_messages(status, detail, expected):
    assert tts._error_message(httpx.Response(status, json={"detail": detail})) == expected


def test_engine_choice(monkeypatch):
    monkeypatch.setattr(tts, "WindowsSpeaker", FakeSpeaker)
    monkeypatch.setattr(tts, "piper_model_path", lambda: None)
    monkeypatch.setattr(tts, "kokoro_paths", lambda: None)
    monkeypatch.setattr(tts.settings, "elevenlabs_api_key", "", raising=False)
    monkeypatch.setattr(tts.settings, "elevenlabs_voice_id", "", raising=False)
    assert isinstance(tts.create_speaker("auto"), FakeSpeaker)          # nothing set up
    assert isinstance(tts.create_speaker("elevenlabs"), FakeSpeaker)    # no key: offline
    monkeypatch.setattr(tts.settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(tts.settings, "elevenlabs_voice_id", "v")
    speaker = tts.create_speaker("auto")
    assert isinstance(speaker, tts.ElevenLabsSpeaker) and isinstance(speaker.fallback, FakeSpeaker)
    assert isinstance(tts.create_speaker("windows"), FakeSpeaker)


def test_kokoro_preferred_offline(monkeypatch):
    made = []
    monkeypatch.setattr(tts, "kokoro_paths", lambda: ("model", "voices"))
    monkeypatch.setattr(tts, "KokoroSpeaker", lambda *a, **k: made.append(k["voice"]) or FakeSpeaker())
    monkeypatch.setattr(tts.settings, "kokoro_voice", "bm_fable", raising=False)
    monkeypatch.setattr(tts.settings, "elevenlabs_api_key", "", raising=False)
    tts.create_speaker("auto")
    assert made == ["bm_fable"]
    monkeypatch.setattr(tts, "KokoroSpeaker", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bad model")))
    monkeypatch.setattr(tts, "piper_model_path", lambda: None)
    monkeypatch.setattr(tts, "WindowsSpeaker", FakeSpeaker)
    assert isinstance(tts.create_speaker("auto"), FakeSpeaker)      # broken Kokoro: falls back


def test_split_sentences_joins_short_pieces():
    text = "Yes. It is 7 PM. Your next reminder is at eight, to call the bank about the card. Anything else?"
    parts = tts.split_sentences(text)
    assert " ".join(parts) == text
    assert parts == ["Yes. It is 7 PM.", "Your next reminder is at eight, to call the bank about the card.",
                     "Anything else?"]
    assert tts.split_sentences("Hi.") == ["Hi."]


def test_playback_streams_chunks_then_stops():
    job = tts._Playback()
    job.push(np.ones(3, dtype=np.float32))
    out = np.full((5, 1), 9, dtype=np.float32)
    job.callback(out, 5, None, None)                 # still generating: pads with silence
    assert list(out[:, 0]) == [1, 1, 1, 0, 0]
    job.push(np.full(2, 0.5, dtype=np.float32))
    job.generating = False
    out = np.zeros((4, 1), dtype=np.float32)
    with pytest.raises(tts.sd.CallbackStop):         # last chunk played: stream ends
        job.callback(out, 4, None, None)
    assert list(out[:, 0]) == [0.5, 0.5, 0, 0]


def test_cancelled_playback_goes_silent():
    job = tts._Playback()
    job.push(np.ones(10, dtype=np.float32))
    job.cancelled = True
    out = np.ones((4, 1), dtype=np.float32)
    with pytest.raises(tts.sd.CallbackStop):
        job.callback(out, 4, None, None)
    assert not out.any()
