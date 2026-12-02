"""v0.6 personal memory: remember/recall/forget, secret filtering, memories in
Gemini's instructions, restoring recent context, past-conversation search."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import ai.gemini_client as gc
from memory import database as db
from tools import memory_tools
from tools.registry import execute_tool
from tests.test_memory import make_assistant, text_response


def test_remember_recall_and_forget_with_confirmation():
    saved = execute_tool("remember", {"text": "The user prefers Celsius.", "category": "preference"})
    assert saved["ok"]
    assert execute_tool("remember", {"text": "the user prefers celsius."})["message"] == "I already remember that."
    found = execute_tool("recall_memories", {"query": "Celsius"})["memories"]
    assert [m["text"] for m in found] == ["The user prefers Celsius."]

    first = execute_tool("forget_memory", {"memory_id": saved["id"]})
    assert first["needs_confirmation"] and db.get_memory(saved["id"])
    assert execute_tool("forget_memory", {"memory_id": saved["id"], "confirmed": True})["ok"]
    assert db.list_memories() == []


@pytest.mark.parametrize("secret", [
    "My email password is hunter2", "my PIN is 4821", "The Wi-Fi passcode is abc",
    "my card is 4111 1111 1111 1111", "my OpenAI API key is sk-123", "bank OTP 552211",
])
def test_secrets_are_never_stored(secret):
    assert execute_tool("remember", {"text": secret})["ok"] is False
    assert db.list_memories() == []


@pytest.mark.parametrize("fine", ["I like pineapple on pizza", "My sister is called Priya",
                                  "I work from 9 to 5 on weekdays"])
def test_normal_facts_are_stored(fine):
    assert execute_tool("remember", {"text": fine})["ok"] is True


class CapturingModels:
    def __init__(self):
        self.instructions = []

    def generate_content(self, model, contents, config):
        self.instructions.append(config.system_instruction)
        return text_response("ok")


def test_memories_are_sent_to_gemini(monkeypatch):
    memory_tools.remember("The user's name is Sam.", "personal")
    a = make_assistant([], monkeypatch)
    a.client = SimpleNamespace(models=CapturingModels())
    a.reply("hi")
    instruction = a.client.models.instructions[0]
    assert "The user's name is Sam." in instruction and "Current local time" in instruction


def test_no_memory_block_when_nothing_saved():
    assert memory_tools.memory_prompt() == ""


def test_restore_recent_only_loads_recent_exchanges(monkeypatch):
    db.save_chat("old question", "old answer", [])
    with db._connect() as conn:                                   # make that one 5 hours old
        conn.execute("UPDATE chat_log SET created_at = ?",
                     ((datetime.now(timezone.utc) - timedelta(hours=5)).isoformat(),))
    db.save_chat("what's my RAM?", "About 80 percent.", [])
    a = make_assistant([], monkeypatch)
    assert a.restore_recent() == 1
    restored = [p.text for turn in a._history for c in turn for p in c.parts]
    assert restored == ["what's my RAM?", "About 80 percent."]


def test_search_past_conversations():
    db.save_chat("How do I reset the router?", "Hold the reset button for 10 seconds.", [])
    db.save_chat("What's the weather?", "Sunny.", [])
    hits = execute_tool("search_past_conversations", {"query": "router"})["conversations"]
    assert len(hits) == 1 and "reset button" in hits[0]["jarvis"]
    assert execute_tool("search_past_conversations", {"query": "zebra"})["conversations"] == []
