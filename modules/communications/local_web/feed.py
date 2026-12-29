"""Report current agent activity in the event feed."""
from __future__ import annotations

import threading
import time

LIMIT = 1000

class Feed:
    """Store events in a thread-safe ring with increasing sequence numbers."""

    def __init__(self, limit: int = LIMIT) -> None:
        self._items: list[dict] = []
        self._next = 1
        self._limit = limit
        self._lock = threading.Lock()

    def add(self, kind: str, **fields) -> dict:
        """Append an event and return it with its sequence number."""
        item = {"id": 0, "kind": kind, "at": time.time(), **fields}
        with self._lock:
            item["id"] = self._next
            self._next += 1
            self._items.append(item)
            if len(self._items) > self._limit:

                self._items = self._items[-self._limit:]
        return item

    def since(self, after: int = 0, limit: int = 200) -> tuple[list[dict], int]:

        with self._lock:
            fresh = [x for x in self._items if x["id"] > after][-limit:]
            last = self._items[-1]["id"] if self._items else 0
        return fresh, last

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

def describe(tool: str, args: dict | None) -> str:

    args = args or {}
    for key in ("path", "file", "query", "pattern", "command", "cmd",
                "url", "name", "prompt", "title", "text"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            short = " ".join(value.split())
            return short[:90] + ("…" if len(short) > 90 else "")
    return ""
