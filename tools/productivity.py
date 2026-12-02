"""Notes, tasks and reminders (stored locally in SQLite)."""

from datetime import datetime, timedelta

from core.events import bus
from memory import database as db

MAX_REMINDER_DAYS = 365


def _changed(kind):
    bus.publish("planner_changed", kind=kind)


def _local(iso_utc):
    return datetime.fromisoformat(iso_utc).astimezone().strftime("%a %d %b %H:%M")


# --- Notes ------------------------------------------------------------------------

def add_note(text):
    note_id = db.add_note(text.strip())
    _changed("notes")
    return {"ok": True, "id": note_id, "message": "Note saved."}


def list_notes(limit=10):
    notes = db.list_notes(limit=limit)
    return {"ok": True, "notes": [{"id": n["id"], "text": n["text"], "saved": _local(n["created_at"])}
                                  for n in notes]}


def search_notes(query):
    notes = db.list_notes(limit=20, query=query)
    return {"ok": True, "notes": [{"id": n["id"], "text": n["text"], "saved": _local(n["created_at"])}
                                  for n in notes]}


def delete_note(note_id):
    note = db.get_note(note_id)
    if not note:
        return {"ok": False, "message": f"There is no note number {note_id}."}
    db.delete_note(note_id)
    _changed("notes")
    return {"ok": True, "message": f"Deleted note {note_id}: \"{note['text'][:60]}\"."}


# --- Tasks ------------------------------------------------------------------------

def add_task(title, due_date=None):
    if due_date:
        try:
            datetime.strptime(due_date, "%Y-%m-%d")
        except ValueError:
            return {"ok": False, "message": "due_date must look like 2026-12-31."}
    task_id = db.add_task(title.strip(), due_date)
    _changed("tasks")
    return {"ok": True, "id": task_id, "message": "Task added."}


def list_tasks(include_completed=False):
    tasks = db.list_tasks(include_completed=include_completed)
    return {"ok": True, "tasks": [{"id": t["id"], "title": t["title"], "due_date": t["due_date"],
                                   "done": t["completed_at"] is not None} for t in tasks]}


def complete_task(task_id):
    if not db.complete_task(task_id):
        return {"ok": False, "message": f"Task {task_id} doesn't exist or is already done."}
    _changed("tasks")
    return {"ok": True, "message": f"Marked task {task_id} as done."}


# --- Reminders -------------------------------------------------------------------

def parse_when(minutes_from_now=None, at_time=None, now=None):
    """Return a local, timezone-aware datetime, or raise ValueError.
    at_time: "HH:MM" (today, or tomorrow if already passed) or "YYYY-MM-DD HH:MM"."""
    now = now or datetime.now().astimezone()
    if (minutes_from_now is None) == (at_time is None):
        raise ValueError("Give either minutes_from_now or at_time.")
    if minutes_from_now is not None:
        return now + timedelta(minutes=minutes_from_now)
    text = at_time.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%H:%M"):
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    else:
        raise ValueError("at_time must look like 18:30 or 2026-12-31 18:30.")
    if fmt == "%H:%M":
        when = now.replace(hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0)
        if when <= now:
            when += timedelta(days=1)
        return when
    when = parsed.replace(tzinfo=now.tzinfo)
    if when <= now:
        raise ValueError("That time has already passed.")
    if when - now > timedelta(days=MAX_REMINDER_DAYS):
        raise ValueError("Reminders can be at most a year ahead.")
    return when


def set_reminder(message, minutes_from_now=None, at_time=None):
    try:
        when = parse_when(minutes_from_now, at_time)
    except ValueError as error:
        return {"ok": False, "message": str(error)}
    reminder_id = db.add_reminder(message.strip(), when)
    _changed("reminders")
    return {"ok": True, "id": reminder_id, "due": when.strftime("%a %d %b %H:%M"),
            "message": f"Reminder set for {when.strftime('%A at %H:%M')}."}


def list_reminders():
    return {"ok": True, "reminders": [{"id": r["id"], "message": r["message"], "due": _local(r["due_at"])}
                                      for r in db.list_reminders()]}


def cancel_reminder(reminder_id):
    if not db.cancel_reminder(reminder_id):
        return {"ok": False, "message": f"Reminder {reminder_id} doesn't exist or has already gone off."}
    _changed("reminders")
    return {"ok": True, "message": f"Cancelled reminder {reminder_id}."}


def planner_snapshot():
    """Everything the dashboard's Planner tab shows."""
    return {
        "reminders": list_reminders()["reminders"],
        "tasks": list_tasks()["tasks"],
        "notes": list_notes(limit=30)["notes"],
    }
