"""Live event bus: voice, chat, reminders and tools publish events here; the
dashboard (and phone page) receive them instantly over Server-Sent Events.

publish() may be called from any thread. Subscribers are asyncio queues that
belong to the web server's event loop.
"""

import asyncio
import itertools
import threading
import time
from collections import deque

RECENT_EVENTS_KEPT = 300


class EventBus:
    def __init__(self, keep=RECENT_EVENTS_KEPT):
        self._lock = threading.Lock()
        self._recent = deque(maxlen=keep)
        self._ids = itertools.count(1)
        self._subscribers = set()

    def publish(self, type, **data):
        with self._lock:
            event = {"id": next(self._ids), "type": type, "time": time.time(), **data}
            self._recent.append(event)
            subscribers = list(self._subscribers)
        for loop, q in subscribers:
            try:
                loop.call_soon_threadsafe(q.put_nowait, event)
            except RuntimeError:
                pass                      # that subscriber's event loop has closed
        return event

    def recent(self, after_id=0, types=None):
        with self._lock:
            return [e for e in self._recent
                    if e["id"] > after_id and (types is None or e["type"] in types)]

    def subscribe(self):
        """Call from inside the event loop. Returns a handle for unsubscribe()."""
        handle = (asyncio.get_running_loop(), asyncio.Queue())
        with self._lock:
            self._subscribers.add(handle)
        return handle

    def unsubscribe(self, handle):
        with self._lock:
            self._subscribers.discard(handle)


bus = EventBus()
