"""Every test gets its own empty database, so tests never read or change the
user's real JARVIS data (chat log, notes, reminders, memories)."""
import pytest


@pytest.fixture(autouse=True)
def isolated_database(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "jarvis-test.db"))
    from memory import database
    database.initialize_database()
