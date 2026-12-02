"""Long-term personal memory: facts and preferences the user asked JARVIS to
remember, plus searching past conversations.

Memories are stored locally and sent to Gemini with each request so answers
can use them. Secrets (passwords, PINs, API keys, card numbers...) are refused.
"""

import re
from datetime import datetime

from core.events import bus
from memory import database as db

CATEGORIES = ["preference", "personal", "fact", "other"]
MAX_MEMORIES_IN_PROMPT = 40

_SECRET_WORDS = re.compile(
    r"\b(password|passcode|passwd|pin|otp|one[- ]time code|api[ _-]?key|secret key|private key|"
    r"cvv|cvc|security code|seed phrase|recovery phrase|token)\b", re.IGNORECASE)
_CARD_NUMBER = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def looks_secret(text):
    return bool(_SECRET_WORDS.search(text) or _CARD_NUMBER.search(text))


def _changed():
    bus.publish("memory_changed")


def _local(iso_utc):
    return datetime.fromisoformat(iso_utc).astimezone().strftime("%d %b %Y")


def remember(text, category="other"):
    text = text.strip()
    if looks_secret(text):
        return {"ok": False, "message": "For safety I don't store passwords, PINs, codes, keys or card "
                                        "numbers. Use a password manager for those."}
    for existing in db.list_memories(query=text):
        if existing["text"].lower() == text.lower():
            return {"ok": True, "id": existing["id"], "message": "I already remember that."}
    memory_id = db.add_memory(text, category)
    _changed()
    return {"ok": True, "id": memory_id, "message": "I'll remember that."}


def recall_memories(query=None):
    rows = db.list_memories(limit=50, query=query or None)
    return {"ok": True, "memories": [{"id": m["id"], "category": m["category"], "text": m["text"],
                                      "saved": _local(m["created_at"])} for m in rows]}


def forget_memory(memory_id):
    memory = db.get_memory(memory_id)
    if not memory:
        return {"ok": False, "message": f"There is no memory number {memory_id}."}
    db.delete_memory(memory_id)
    _changed()
    return {"ok": True, "message": f"Forgotten: \"{memory['text'][:80]}\"."}


def search_past_conversations(query):
    rows = db.search_chats(query, limit=8)
    return {"ok": True, "conversations": [
        {"when": datetime.fromisoformat(r["created_at"]).astimezone().strftime("%d %b %Y %H:%M"),
         "user": r["user_message"][:300], "jarvis": r["assistant_reply"][:400]} for r in rows],
        "message": None if rows else f"No past conversations mention '{query}'."}


def memory_prompt():
    """The block added to Gemini's instructions: what JARVIS knows about the user."""
    try:
        rows = db.list_memories(limit=MAX_MEMORIES_IN_PROMPT)
    except Exception:
        return ""
    if not rows:
        return ""
    lines = "\n".join(f"- [{m['id']}] ({m['category']}) {m['text']}" for m in reversed(rows))
    return ("\nThings the user asked you to remember (use them when relevant; the number is the "
            f"memory id for forget_memory):\n{lines}\n")
