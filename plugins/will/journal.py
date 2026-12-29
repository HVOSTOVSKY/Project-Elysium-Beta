"""A scoped journal of choices, follow-ups and remembered facts."""

import json
import time

from ely.core.scope import current_scope
from ely.kernel import Plugin, Risk, hook, tool


class Will(Plugin):
    def setup(self, ctx):
        self.ctx = ctx
        self.db = ctx.store.db
        with self.db.transaction():
            self.db.execute(
                """CREATE TABLE IF NOT EXISTS intentions(id INTEGER PRIMARY KEY,scope TEXT,created INTEGER,body TEXT,due INTEGER,done INTEGER DEFAULT 0)"""
            )

    @tool(
        "Remember a lasting fact the user asked to keep, in this conversation only.",
        core=True,
        risk=Risk.WRITE,
    )
    def remember(self, text: str) -> str:
        if not self._require_context().cfg.memory.enabled or not 0 < len(text.strip()) <= 500:
            return "disabled or invalid"
        result = self._require_context().store.remember_fact(text, scope=current_scope())
        return json.dumps({"id": result["id"], "status": result["status"]})

    @tool("Find facts saved in this conversation.", core=True)
    def recall(self, query: str) -> str:
        if not self._require_context().cfg.memory.enabled:
            return "[]"
        facts = self._require_context().store.facts(scope=current_scope(), include_global=False)
        return json.dumps(
            [f.text for f in facts if query.casefold() in f.text.casefold()][:12],
            ensure_ascii=False,
        )

    @tool(
        "Keep a diary entry or plan a follow-up at the next conversation after a delay. Set complete to close an existing plan.",
        core=True,
        risk=Risk.WRITE,
    )
    def intention(self, text: str = "", minutes: int = 0, complete: int = 0) -> str:
        scope = current_scope()
        if not self._require_context().cfg.memory.enabled:
            return "disabled"
        with self.db.transaction():
            if complete:
                updated = self.db.execute(
                    "UPDATE intentions SET done=1 WHERE scope=? AND id=? AND done=0",
                    (scope, complete),
                )
                return "closed" if updated.rowcount else "missing"
            if not 0 < len(text.strip()) <= 600 or not 0 <= minutes <= 525600:
                return "invalid"
            now = int(time.time())
            row = self.db.execute(
                "INSERT INTO intentions(scope,created,body,due,done) VALUES(?,?,?,?,?)",
                (scope, now, text, now + 60 * minutes, int(minutes == 0)),
            )
            return str(row.lastrowid)

    def notes(self, scope, due=False):
        extra = " AND done=0 AND due<=?" if due else ""
        params = (scope, int(time.time())) if due else (scope,)
        return [
            dict(r)
            for r in self.db.execute(
                "SELECT id,body,due,done FROM intentions WHERE scope=?"
                + extra
                + " ORDER BY id DESC LIMIT 8",
                params,
            ).fetchall()
        ]

    @tool("Read your journal and pending plans in this conversation.", core=True)
    def journal(self) -> str:
        return (
            json.dumps(self.notes(current_scope()), ensure_ascii=False)
            if self._require_context().cfg.memory.enabled
            else "[]"
        )

    @hook("prompt.build")
    def due(self, ev):
        if self._require_context().cfg.memory.enabled and ev.get("role") == "admin":
            if due := self.notes(ev.get("scope"), True):
                ev.data["tail"].append(json.dumps({"pending": due}, ensure_ascii=False))
