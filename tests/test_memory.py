"""Conversation memory in GeminiAssistant, tested with a fake Gemini client."""
from types import SimpleNamespace

from google.genai import types

import ai.gemini_client as gc


def text_response(text):
    content = types.Content(role="model", parts=[types.Part.from_text(text=text)])
    return SimpleNamespace(candidates=[SimpleNamespace(content=content)],
                           function_calls=None, text=text)


def tool_call_response(name, args):
    call = types.FunctionCall(name=name, args=args)
    content = types.Content(role="model", parts=[types.Part(function_call=call)])
    return SimpleNamespace(candidates=[SimpleNamespace(content=content)],
                           function_calls=[call], text=None)


class FakeModels:
    def __init__(self, responses):
        self.responses = list(responses)
        self.sent = []          # the `contents` of every request

    def generate_content(self, model, contents, config):
        self.sent.append(list(contents))
        return self.responses.pop(0)


def make_assistant(responses, monkeypatch):
    monkeypatch.setattr(gc.settings, "gemini_api_key", "test-key", raising=False)
    assistant = gc.GeminiAssistant()
    assistant.client = SimpleNamespace(models=FakeModels(responses))
    return assistant


def texts(contents):
    return [p.text for c in contents for p in c.parts if p.text]


def test_previous_exchange_is_sent_with_next_message(monkeypatch):
    a = make_assistant([text_response("Noted."), text_response("You said 42.")], monkeypatch)
    a.reply("Remember 42")
    a.reply("What number?")
    assert texts(a.client.models.sent[1]) == ["Remember 42", "Noted.", "What number?"]


def test_tool_calls_are_remembered(monkeypatch):
    monkeypatch.setattr(gc, "execute_tool", lambda name, args: {"ok": True})
    a = make_assistant([
        tool_call_response("open_application", {"app_name": "notepad"}),
        text_response("Notepad is open."),
        text_response("Opening it again."),
    ], monkeypatch)
    a.reply("Open Notepad")
    a.reply("Open it again")
    history = a.client.models.sent[2]
    calls = [p.function_call.name for c in history for p in c.parts if p.function_call]
    assert calls == ["open_application"]
    assert texts(history)[-1] == "Open it again"


def test_reset_forgets_conversation(monkeypatch):
    a = make_assistant([text_response("Hi."), text_response("Hello again.")], monkeypatch)
    a.reply("Hello")
    a.reset()
    a.reply("Hello")
    assert texts(a.client.models.sent[1]) == ["Hello"]


def test_history_is_capped(monkeypatch):
    n = gc.MAX_HISTORY_TURNS + 3
    a = make_assistant([text_response(f"a{i}") for i in range(n + 1)], monkeypatch)
    for i in range(n):
        a.reply(f"q{i}")
    a.reply("last")
    sent = texts(a.client.models.sent[-1])
    assert len(sent) == 2 * gc.MAX_HISTORY_TURNS + 1
    assert sent[0] == f"q{n - gc.MAX_HISTORY_TURNS}"


def test_failed_turn_is_not_remembered(monkeypatch):
    class Boom(FakeModels):
        def generate_content(self, model, contents, config):
            self.sent.append(list(contents))
            if len(self.sent) == 1:
                raise RuntimeError("network down")
            return text_response("ok")

    a = make_assistant([], monkeypatch)
    a.client = SimpleNamespace(models=Boom([]))
    try:
        a.reply("first")
    except RuntimeError:
        pass
    a.reply("second")
    assert texts(a.client.models.sent[1]) == ["second"]
