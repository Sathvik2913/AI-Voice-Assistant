"""Local SQLite storage: chat log, notes, tasks and reminders.
All data stays on this computer (DATABASE_PATH in .env)."""

import json
import sqlite3
from datetime import datetime, timezone

from config import settings


def _connect():
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(settings.database_path, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def _now():
    return datetime.now(timezone.utc).isoformat()


def initialize_database():
    with _connect() as db:
        db.executescript('''
            CREATE TABLE IF NOT EXISTS chat_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                user_message TEXT NOT NULL,
                assistant_reply TEXT NOT NULL,
                actions_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                text TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                title TEXT NOT NULL,
                due_date TEXT,
                completed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                category TEXT NOT NULL,
                text TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                message TEXT NOT NULL,
                due_at TEXT NOT NULL,          -- UTC ISO timestamp
                fired_at TEXT,
                cancelled_at TEXT
            );
        ''')


def _rows(cursor):
    return [dict(row) for row in cursor.fetchall()]


# --- Chat log ---------------------------------------------------------------------

def save_chat(user_message: str, assistant_reply: str, actions: list):
    with _connect() as db:
        db.execute(
            "INSERT INTO chat_log (created_at, user_message, assistant_reply, actions_json) VALUES (?, ?, ?, ?)",
            (_now(), user_message, assistant_reply, json.dumps(actions, ensure_ascii=False, default=str)),
        )


def get_recent_chats(limit: int = 20):
    safe_limit = max(1, min(int(limit), 100))
    with _connect() as db:
        return _rows(db.execute(
            "SELECT id, created_at, user_message, assistant_reply, actions_json "
            "FROM chat_log ORDER BY id DESC LIMIT ?", (safe_limit,)))


def search_chats(query: str, limit: int = 10):
    pattern = f"%{query}%"
    with _connect() as db:
        return _rows(db.execute(
            "SELECT id, created_at, user_message, assistant_reply FROM chat_log "
            "WHERE user_message LIKE ? OR assistant_reply LIKE ? ORDER BY id DESC LIMIT ?",
            (pattern, pattern, limit)))


def get_chats_since(since_utc: datetime, limit: int = 5):
    """Most recent exchanges after `since_utc`, oldest first (for restoring context)."""
    with _connect() as db:
        rows = _rows(db.execute(
            "SELECT created_at, user_message, assistant_reply FROM chat_log "
            "WHERE created_at >= ? ORDER BY id DESC LIMIT ?",
            (since_utc.astimezone(timezone.utc).isoformat(), limit)))
    return list(reversed(rows))


# --- Long-term memories -------------------------------------------------------------

def add_memory(text, category="other"):
    with _connect() as db:
        return db.execute("INSERT INTO memories (created_at, category, text) VALUES (?, ?, ?)",
                          (_now(), category, text)).lastrowid


def list_memories(limit=100, query=None):
    with _connect() as db:
        if query:
            return _rows(db.execute("SELECT * FROM memories WHERE text LIKE ? ORDER BY id DESC LIMIT ?",
                                    (f"%{query}%", limit)))
        return _rows(db.execute("SELECT * FROM memories ORDER BY id DESC LIMIT ?", (limit,)))


def get_memory(memory_id):
    with _connect() as db:
        row = db.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        return dict(row) if row else None


def delete_memory(memory_id):
    with _connect() as db:
        return db.execute("DELETE FROM memories WHERE id = ?", (memory_id,)).rowcount > 0


# --- Notes ------------------------------------------------------------------------

def add_note(text):
    with _connect() as db:
        return db.execute("INSERT INTO notes (created_at, text) VALUES (?, ?)", (_now(), text)).lastrowid


def list_notes(limit=20, query=None):
    with _connect() as db:
        if query:
            return _rows(db.execute("SELECT * FROM notes WHERE text LIKE ? ORDER BY id DESC LIMIT ?",
                                    (f"%{query}%", limit)))
        return _rows(db.execute("SELECT * FROM notes ORDER BY id DESC LIMIT ?", (limit,)))


def get_note(note_id):
    with _connect() as db:
        row = db.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(row) if row else None


def delete_note(note_id):
    with _connect() as db:
        return db.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount > 0


# --- Tasks ------------------------------------------------------------------------

def add_task(title, due_date=None):
    with _connect() as db:
        return db.execute("INSERT INTO tasks (created_at, title, due_date) VALUES (?, ?, ?)",
                          (_now(), title, due_date)).lastrowid


def list_tasks(include_completed=False, limit=50):
    where = "" if include_completed else "WHERE completed_at IS NULL"
    with _connect() as db:
        return _rows(db.execute(
            f"SELECT * FROM tasks {where} ORDER BY completed_at IS NOT NULL, "
            "due_date IS NULL, due_date, id LIMIT ?", (limit,)))


def complete_task(task_id):
    with _connect() as db:
        return db.execute("UPDATE tasks SET completed_at = ? WHERE id = ? AND completed_at IS NULL",
                          (_now(), task_id)).rowcount > 0


# --- Reminders -------------------------------------------------------------------

def add_reminder(message, due_at_utc: datetime):
    with _connect() as db:
        return db.execute("INSERT INTO reminders (created_at, message, due_at) VALUES (?, ?, ?)",
                          (_now(), message, due_at_utc.astimezone(timezone.utc).isoformat())).lastrowid


def list_reminders(include_done=False, limit=50):
    where = "" if include_done else "WHERE fired_at IS NULL AND cancelled_at IS NULL"
    with _connect() as db:
        return _rows(db.execute(f"SELECT * FROM reminders {where} ORDER BY due_at LIMIT ?", (limit,)))


def cancel_reminder(reminder_id):
    with _connect() as db:
        return db.execute("UPDATE reminders SET cancelled_at = ? WHERE id = ? "
                          "AND fired_at IS NULL AND cancelled_at IS NULL",
                          (_now(), reminder_id)).rowcount > 0


def take_due_reminders(now_utc: datetime):
    """Mark every reminder that is due as fired and return them (each fires once)."""
    now = now_utc.astimezone(timezone.utc).isoformat()
    with _connect() as db:
        due = _rows(db.execute("SELECT * FROM reminders WHERE fired_at IS NULL AND cancelled_at IS NULL "
                               "AND due_at <= ? ORDER BY due_at", (now,)))
        for r in due:
            db.execute("UPDATE reminders SET fired_at = ? WHERE id = ?", (now, r["id"]))
    return due
