"""v0.5 tools: validation, permissions/confirmation, web safety, notes/tasks/
reminders, document search. Uses a temporary database and temporary folders."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from memory import database as db
from security import permissions
from tools import files, productivity, registry, web
from tools.base import Tool, i, s, validate
from core.reminders import ReminderScheduler
from core.events import EventBus


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    db.initialize_database()
    return tmp_path


# --- Validation and the registry ------------------------------------------------------

def test_validator_rules():
    tool = Tool("t", "", lambda **k: {}, {"name": s("n", enum=["a", "b"]), "n": i("n", minimum=1, maximum=5)}, ("name",))
    assert validate(tool, {"name": "a"}) is None
    assert "Missing" in validate(tool, {})
    assert "Unknown" in validate(tool, {"name": "a", "x": 1})
    assert "one of" in validate(tool, {"name": "c"})
    assert "number" in validate(tool, {"name": "a", "n": "3"})
    assert "number" in validate(tool, {"name": "a", "n": True})
    assert "at most" in validate(tool, {"name": "a", "n": 9})
    assert validate(tool, {"name": "a", "n": 3.0}) is None          # Gemini sometimes sends 3.0


def test_registry_and_permissions_agree():
    registered = set(registry.TOOLS_BY_NAME)
    allowed = permissions.AUTOMATIC_TOOLS | permissions.CONFIRMATION_TOOLS
    assert registered == allowed, "every tool must be permitted, and every permission must be a real tool"
    assert len(registry.TOOL_DECLARATIONS) == len(registry.TOOLS)


def test_consequential_tools_need_confirmation(temp_db):
    note_id = db.add_note("secret plan")
    first = registry.execute_tool("delete_note", {"note_id": note_id})
    assert first["ok"] is False and first["needs_confirmation"] is True
    assert db.get_note(note_id) is not None                          # nothing deleted yet
    second = registry.execute_tool("delete_note", {"note_id": note_id, "confirmed": True})
    assert second["ok"] is True and db.get_note(note_id) is None
    assert registry.execute_tool("close_application", {"application": "notepad"})["needs_confirmation"]


def test_failing_tool_returns_error_instead_of_crashing(monkeypatch):
    def boom():
        raise RuntimeError("kaput")
    monkeypatch.setattr(registry.TOOLS_BY_NAME["get_disk_usage"], "handler", boom)
    result = registry.execute_tool("get_disk_usage", {})
    assert result["ok"] is False and "kaput" in result["message"]


def test_unknown_application_is_rejected_everywhere():
    for name in ("open_application", "switch_to_application"):
        assert registry.execute_tool(name, {"application": "cmd"})["ok"] is False


# --- Web safety ----------------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "http://localhost/admin", "http://127.0.0.1:8000/api/state", "http://192.168.1.1/",
    "http://10.0.0.5/", "http://[::1]/", "file:///C:/Windows/win.ini", "ftp://example.com/",
    "https://example.com:8443/",
])
def test_read_webpage_refuses_local_and_odd_addresses(url):
    assert web.read_webpage(url)["ok"] is False


def test_html_to_text_drops_scripts_and_keeps_text():
    title, text = web.html_to_text("<html><head><title>Hi</title><script>evil()</script></head>"
                                   "<body><nav>menu</nav><p>Hello <b>world</b></p><p>Bye</p></body></html>")
    assert title == "Hi" and "Hello world" in text and "Bye" in text
    assert "evil" not in text and "menu" not in text


def test_open_website_only_http(monkeypatch):
    opened = []
    monkeypatch.setattr(web.webbrowser, "open", opened.append)
    assert web.open_website("youtube.com")["ok"] and opened == ["https://youtube.com"]
    assert web.open_website("javascript:alert(1)")["ok"] is False


# --- Notes, tasks, reminders ----------------------------------------------------------------

def test_notes_and_tasks(temp_db):
    productivity.add_note("Wi-Fi password is on the router")
    assert productivity.search_notes("router")["notes"][0]["text"].startswith("Wi-Fi")
    task = productivity.add_task("Pay rent", "2026-12-31")
    assert productivity.add_task("Bad", "31/12/2026")["ok"] is False
    assert productivity.list_tasks()["tasks"][0]["title"] == "Pay rent"
    assert productivity.complete_task(task["id"])["ok"] is True
    assert productivity.complete_task(task["id"])["ok"] is False      # already done
    assert productivity.list_tasks()["tasks"] == []


def test_parse_when():
    now = datetime(2026, 12, 3, 18, 0).astimezone()
    assert productivity.parse_when(minutes_from_now=15, now=now) == now + timedelta(minutes=15)
    assert productivity.parse_when(at_time="18:30", now=now).hour == 18
    tomorrow = productivity.parse_when(at_time="09:00", now=now)       # already passed today
    assert tomorrow.day == 4 and tomorrow.hour == 9
    assert productivity.parse_when(at_time="2026-12-25 08:00", now=now).day == 25
    for bad in [dict(), dict(minutes_from_now=5, at_time="10:00"), dict(at_time="tomorrow"),
                dict(at_time="2020-01-01 10:00")]:
        with pytest.raises(ValueError):
            productivity.parse_when(now=now, **bad)


def test_reminders_fire_once_and_missed_ones_are_marked(temp_db):
    now = datetime.now(timezone.utc)
    db.add_reminder("stretch", now - timedelta(seconds=10))
    db.add_reminder("old meeting", now - timedelta(hours=3))
    db.add_reminder("later", now + timedelta(hours=1))
    spoken, bus = [], EventBus()
    scheduler = ReminderScheduler(bus, announce=lambda text: spoken.append(text) or True)
    fired = scheduler.check(now)
    assert sorted(r["message"] for r in fired) == ["old meeting", "stretch"]
    assert any(t.startswith("Missed reminder") and "old meeting" in t for t in spoken)
    assert "Reminder: stretch" in spoken
    assert scheduler.check(now) == []                                 # never fires twice
    assert [r["message"] for r in db.list_reminders()] == ["later"]
    events = [e for e in bus.recent() if e["type"] == "reminder"]
    assert len(events) == 2 and all(e["spoken"] for e in events)


def test_cancel_reminder(temp_db):
    r = productivity.set_reminder("call mum", minutes_from_now=30)
    assert r["ok"] and productivity.cancel_reminder(r["id"])["ok"]
    assert productivity.list_reminders()["reminders"] == []


# --- Documents ----------------------------------------------------------------------------

@pytest.fixture
def home(monkeypatch, tmp_path):
    docs = tmp_path / "Documents"
    (docs / "Budget").mkdir(parents=True)
    (docs / "Budget" / "budget 2026.txt").write_text("Rent 900\nFood 300", encoding="utf-8")
    (docs / "notes.md").write_text("# Ideas", encoding="utf-8")
    (docs / "setup.exe").write_bytes(b"MZ")
    (tmp_path / "outside.txt").write_text("private", encoding="utf-8")
    monkeypatch.setattr(files, "allowed_roots", lambda: [docs.resolve()])
    opened = []
    monkeypatch.setattr(files.os, "startfile", lambda p: opened.append(Path(p).name), raising=False)
    return docs, opened


def test_search_files(home):
    docs, _ = home
    found = files.search_files("budget 2026")["files"]
    assert [f["name"] for f in found] == ["budget 2026.txt"]
    assert files.search_files("nothing-like-this")["files"] == []


def test_open_file_is_fenced(home):
    docs, opened = home
    assert files.open_file(str(docs / "notes.md"))["ok"] is True
    assert files.open_file(str(docs / "setup.exe"))["ok"] is False             # programs never
    assert files.open_file(str(docs.parent / "outside.txt"))["ok"] is False    # outside folders
    assert files.open_file(str(docs / ".." / "outside.txt"))["ok"] is False    # no ../ tricks
    assert opened == ["notes.md"]


def test_read_document(home):
    docs, _ = home
    assert "Rent 900" in files.read_document(str(docs / "Budget" / "budget 2026.txt"))["text"]
    assert files.read_document(str(docs / "setup.exe"))["ok"] is False
    pytest.importorskip("docx")
    from docx import Document
    d = Document(); d.add_paragraph("Quarterly report"); d.save(docs / "report.docx")
    assert "Quarterly report" in files.read_document(str(docs / "report.docx"))["text"]


# --- System (read-only, real machine) --------------------------------------------------------

def test_system_tools_run():
    for name in ("get_disk_usage", "get_battery_status", "get_current_datetime", "get_top_processes"):
        assert registry.execute_tool(name, {})["ok"] is True, name
    assert registry.execute_tool("get_disk_usage", {})["drives"]
    assert len(registry.execute_tool("get_top_processes", {"limit": 3})["programs"]) == 3
