"""Retry and friendly error messages in the Gemini client (no network needed)."""
from types import SimpleNamespace

import pytest
from google.genai import errors as genai_errors

import ai.gemini_client as gc
from tests.test_memory import make_assistant, text_response


def server_error(code=503):
    return genai_errors.ServerError(code, {"error": {"code": code, "message": "overloaded"}})


def client_error(code, message="bad request"):
    return genai_errors.ClientError(code, {"error": {"code": code, "message": message}})


class ConnectError(Exception):      # stands in for httpx/httpx2 ConnectError
    pass


class ReadTimeout(Exception):       # stands in for httpx/httpx2 ReadTimeout
    pass


class Scripted:
    """Fake models: each call raises or returns the next scripted item."""
    def __init__(self, items):
        self.items, self.calls = list(items), 0

    def generate_content(self, model, contents, config):
        self.calls += 1
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(gc.time, "sleep", lambda s: None)


def with_models(items, monkeypatch):
    a = make_assistant([], monkeypatch)
    a.client = SimpleNamespace(models=Scripted(items))
    return a


def test_temporary_server_error_is_retried_once(monkeypatch):
    a = with_models([server_error(), text_response("ok")], monkeypatch)
    assert a.reply("hi")[0] == "ok"
    assert a.client.models.calls == 2


def test_timeout_is_retried_once(monkeypatch):
    a = with_models([ReadTimeout(), text_response("ok")], monkeypatch)
    assert a.reply("hi")[0] == "ok"


def test_second_failure_is_raised(monkeypatch):
    a = with_models([server_error(), server_error()], monkeypatch)
    with pytest.raises(genai_errors.ServerError):
        a.reply("hi")


def test_client_errors_are_not_retried(monkeypatch):
    a = with_models([client_error(429), text_response("never")], monkeypatch)
    with pytest.raises(genai_errors.ClientError):
        a.reply("hi")
    assert a.client.models.calls == 1


@pytest.mark.parametrize("error, phrase", [
    (ConnectError("no route"), "can't reach the internet"),
    (ReadTimeout("slow"), "taking too long"),
    (client_error(429), "usage limit"),
    (client_error(400, "API key not valid. Please pass a valid API key."), "API key"),
    (client_error(403), "API key"),
    (client_error(404), "model"),
    (server_error(503), "having problems"),
    (ValueError("weird"), "something went wrong"),
])
def test_friendly_error_messages(error, phrase):
    assert phrase in gc.friendly_error(error)


def test_voice_mode_adds_spoken_style(monkeypatch):
    monkeypatch.setattr(gc.settings, "gemini_api_key", "test-key", raising=False)
    assert "spoken aloud" in gc.GeminiAssistant(voice=True).system_instruction
    assert "spoken aloud" not in gc.GeminiAssistant().system_instruction
