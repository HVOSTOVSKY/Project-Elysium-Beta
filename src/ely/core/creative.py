"""Queue studio work within one daemon. heavy_job coordinates separate processes."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar, copy_context
from dataclasses import dataclass

local_art = ContextVar("elysium_local_art", default=False)

@dataclass
class _Task:
    ident: str
    kind: str
    scope: str
    run: Callable
    cancel: Callable | None
    at: float

class CreativeQueue:
    def __init__(self):
        self.lock = threading.RLock()
        self.pending: list[_Task] = []
        self.active: _Task | None = None
        self.running = False

    def submit(self, ident, kind, scope, run, cancel=None):
        ctx = copy_context()
        task = _Task(ident, kind, scope, lambda: ctx.run(run), cancel, time.time())
        with self.lock:
            if sum(t.scope == scope for t in self.pending) >= 8:
                raise ValueError("В очереди уже 8 твоих заданий. Дождись результата.")
            self.pending.append(task)
            if self.running:
                return
            self.running = True
            try:
                threading.Thread(target=self._drain, name="creative-studio", daemon=True).start()
            except RuntimeError:
                self.running = False
                self.pending.remove(task)
                raise

    def _drain(self):
        while True:
            with self.lock:
                self.active = None
                if not self.pending:
                    self.running = False
                    return
                self.active = task = self.pending.pop(0)
            try:
                task.run()
            except Exception:
                logging.getLogger(__name__).error("Сбой задания %s", task.ident, exc_info=True)

    def rows(self, scopes):
        with self.lock:
            return [{"id": t.ident, "kind": t.kind, "position": i, "at": t.at,
                     "cancel": bool(i and t.cancel)}
                    for i, t in enumerate([self.active, *self.pending]) if t and t.scope in scopes]

    def position(self, ident):
        with self.lock:
            return next((i for i, t in enumerate(self.pending, 1) if t.ident == ident), 0)

    def cancel(self, ident, scopes):
        with self.lock:
            task = next((t for t in self.pending if t.ident == ident and t.scope in scopes), None)
            if not task or not task.cancel:
                return False
            self.pending.remove(task)
        task.cancel()
        return True

creative = CreativeQueue()
