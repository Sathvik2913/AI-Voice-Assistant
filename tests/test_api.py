"""Dashboard API and event bus (Gemini, voice and microphone are faked)."""
import asyncio

import pytest
from fastapi.testclient import TestClient

import api.routes as routes
from core.events import EventBus

HEADERS = {"X-JARVIS": "1"}


class FakeAssistant:
    def __init__(self):
        self.calls = []

    def reply(self, message, spoken=None):
        self.calls.append((message, spoken))
        if message == "fail":
            raise ConnectionError("offline")
        return f"echo: {message}", [{"tool": "get_system_status", "arguments": {}, "result": {"ok": True}}]

    def reset(self):
        pass


class FakeVoice:
    def __init__(self):
        self.running = False
        self.log = []

    def status(self):
        return {"state": "sleeping" if self.running else "off", "awake": False, "running": self.running}

    def start(self):
        self.running = True; self.log.append("start")

    def stop(self):
        self.running = False; self.log.append("stop")

    def wake(self): self.log.append("wake")
    def sleep(self): self.log.append("sleep")
    def stop_speaking(self): self.log.append("stop_speaking")


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(routes.settings, "gemini_api_key", "", raising=False)  # lifespan creates nothing
    monkeypatch.setattr(routes, "save_chat", lambda *a: None)
    monkeypatch.setattr(routes, "initialize_database", lambda: None)
    bus = EventBus()
    monkeypatch.setattr(routes, "bus", bus)
    with TestClient(routes.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)) as c:
        routes.services.assistant = FakeAssistant()
        routes.services.voice = FakeVoice()
        c.bus = bus
        yield c
    routes.services.assistant = routes.services.voice = None


def test_dashboard_page_loads(client):
    r = client.get("/")
    assert r.status_code == 200 and "J.A.R.V.I.S." in r.text


def test_foreign_host_is_rejected(client):
    assert client.get("/api/health", headers={"Host": "evil.example.com"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200
    assert client.get("/api/health", headers={"Host": "[::1]:8000"}).status_code == 200


def test_post_without_jarvis_header_is_rejected(client):
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 403
    assert client.post("/api/voice/wake").status_code == 403


def test_chat_publishes_user_and_reply_events(client):
    r = client.post("/api/chat", json={"message": "hello"}, headers=HEADERS)
    assert r.json()["reply"] == "echo: hello"
    assert routes.services.assistant.calls == [("hello", False)]       # typed -> full answer
    events = [(e["type"], e.get("role"), e.get("source")) for e in client.bus.recent()]
    assert events == [("message", "user", "text"), ("message", "jarvis", "text")]
    assert client.bus.recent()[-1]["actions"][0]["tool"] == "get_system_status"


def test_chat_error_is_friendly_and_published(client):
    r = client.post("/api/chat", json={"message": "fail"}, headers=HEADERS)
    assert r.status_code == 502
    assert "Sorry" in r.json()["detail"] or "internet" in r.json()["detail"]
    assert client.bus.recent()[-1]["type"] == "error"


def test_voice_controls(client):
    voice = routes.services.voice
    assert client.post("/api/voice/wake", headers=HEADERS).status_code == 409     # not running
    assert client.post("/api/voice/start", headers=HEADERS).json()["running"] is True
    for action in ("wake", "sleep", "stop-speaking"):
        assert client.post(f"/api/voice/{action}", headers=HEADERS).status_code == 200
    assert client.post("/api/voice/explode", headers=HEADERS).status_code == 404
    client.post("/api/voice/stop", headers=HEADERS)
    assert voice.log == ["start", "wake", "sleep", "stop_speaking", "stop"]


def test_state_and_system_stats(client):
    assert client.get("/api/state").json()["voice"]["state"] == "off"
    stats = client.get("/api/system").json()
    assert 0 <= stats["cpu_percent"] <= 100 and 0 <= stats["ram_percent"] <= 100


def test_planner_endpoint(client, monkeypatch, tmp_path):
    from memory import database as db
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "p.db"))
    db.initialize_database()
    db.add_note("hello")
    p = client.get("/api/planner").json()
    assert p["notes"][0]["text"] == "hello" and p["tasks"] == [] and p["reminders"] == []


def test_memory_endpoints(client):
    assert client.post("/api/memories", json={"text": "I prefer tea"}).status_code == 403   # no header
    added = client.post("/api/memories", json={"text": "I prefer tea", "category": "preference"},
                        headers=HEADERS).json()
    assert client.get("/api/memories").json()["memories"][0]["text"] == "I prefer tea"
    secret = client.post("/api/memories", json={"text": "my password is x1"}, headers=HEADERS)
    assert secret.status_code == 400
    assert client.delete(f"/api/memories/{added['id']}").status_code == 403                  # no header
    assert client.delete(f"/api/memories/{added['id']}", headers=HEADERS).status_code == 200
    assert client.get("/api/memories").json()["memories"] == []


def test_tools_list_comes_from_registry(client):
    names = {t["name"] for t in client.get("/api/tools").json()["tools"]}
    assert {"open_application", "get_system_status"} <= names


def test_event_bus_delivers_across_threads():
    bus = EventBus(keep=3)

    async def scenario():
        handle = bus.subscribe()
        import threading
        threading.Thread(target=lambda: bus.publish("ping", n=1)).start()
        event = await asyncio.wait_for(handle[1].get(), timeout=2)
        bus.unsubscribe(handle)
        return event

    event = asyncio.run(scenario())
    assert event["type"] == "ping" and event["n"] == 1
    for i in range(5):
        bus.publish("x", n=i)
    assert [e["n"] for e in bus.recent()] == [2, 3, 4]                       # keeps only the latest
    assert [e["n"] for e in bus.recent(after_id=bus.recent()[1]["id"])] == [4]
