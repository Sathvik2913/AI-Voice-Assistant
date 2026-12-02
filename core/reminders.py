"""Background reminder checker. When a reminder is due it is published on the
event bus (dashboard, phone) and handed to `announce` (the voice, if running).
Reminders that fell due while JARVIS was off are delivered on start-up,
marked as missed."""

import threading
from datetime import datetime, timedelta, timezone

from memory import database as db

CHECK_EVERY_SECONDS = 5
LATE_AFTER = timedelta(minutes=2)       # older than this when delivered = "missed"


class ReminderScheduler:
    def __init__(self, bus, announce=None):
        self.bus = bus
        self.announce = announce or (lambda text: False)
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="jarvis-reminders", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.check()
            except Exception as error:           # never let the checker die
                print(f"  (reminder check failed: {error})")
            self._stop.wait(CHECK_EVERY_SECONDS)

    def check(self, now=None):
        now = now or datetime.now(timezone.utc)
        fired = []
        for reminder in db.take_due_reminders(now):
            due = datetime.fromisoformat(reminder["due_at"])
            missed = now - due > LATE_AFTER
            local = due.astimezone().strftime("%H:%M")
            text = (f"Missed reminder from {local}: {reminder['message']}" if missed
                    else f"Reminder: {reminder['message']}")
            spoken = self.announce(text)
            self.bus.publish("reminder", id=reminder["id"], message=reminder["message"],
                             due=local, missed=missed, text=text, spoken=bool(spoken))
            fired.append(reminder)
        if fired:
            self.bus.publish("planner_changed", kind="reminders")
        return fired
