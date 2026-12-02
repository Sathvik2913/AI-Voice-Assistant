import json
import sqlite3
from datetime import datetime, timezone
from config import settings

def _connect():
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(settings.database_path)
    connection.row_factory = sqlite3.Row
    return connection

def initialize_database():
    with _connect() as db:
        db.execute('''
            CREATE TABLE IF NOT EXISTS chat_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                user_message TEXT NOT NULL,
                assistant_reply TEXT NOT NULL,
                actions_json TEXT NOT NULL
            )
        ''')

def save_chat(user_message: str, assistant_reply: str, actions: list):
    with _connect() as db:
        db.execute(
            "INSERT INTO chat_log (created_at, user_message, assistant_reply, actions_json) VALUES (?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), user_message, assistant_reply,
             json.dumps(actions, ensure_ascii=False)),
        )

def get_recent_chats(limit: int = 20):
    safe_limit = max(1, min(int(limit), 100))
    with _connect() as db:
        rows = db.execute(
            "SELECT id, created_at, user_message, assistant_reply, actions_json "
            "FROM chat_log ORDER BY id DESC LIMIT ?", (safe_limit,)
        ).fetchall()
    return [dict(row) for row in rows]
