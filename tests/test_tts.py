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
    monkeypatch.setattr(tts.settings, "elevenlabs_api_key", "", raising=False)
    monkeypatch.setattr(tts.settings, "elevenlabs_voice_id", "", raising=False)
    assert isinstance(tts.create_speaker("auto"), FakeSpeaker)          # nothing set up
    assert isinstance(tts.create_speaker("elevenlabs"), FakeSpeaker)    # no key: offline
    monkeypatch.setattr(tts.settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(tts.settings, "elevenlabs_voice_id", "v")
    speaker = tts.create_speaker("auto")
    assert isinstance(speaker, tts.ElevenLabsSpeaker) and isinstance(speaker.fallback, FakeSpeaker)
    assert isinstance(tts.create_speaker("windows"), FakeSpeaker)
