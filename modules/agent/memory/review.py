"""Scoped review of claims, saved facts, notes and older suggestions."""

from __future__ import annotations

import hashlib
import json
import time

from .core import SHARED_SCOPE


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class Review:
    queues = ("claims", "candidates", "conflicts", "facts", "known", "notes")
    batch_size = 10

    def __init__(self, memory, scope: str):
        if not scope or scope == SHARED_SCOPE:
            raise ValueError("A private conversation is required")
        self.memory, self.scope = memory, scope
        self.store = memory.store
        self.db = self.store.db

    def _query(self, kind):
        if kind in ("facts", "candidates", "notes"):
            if kind == "facts":
                return (
                    "SELECT id,text AS value,tags AS quote,updated FROM facts WHERE scope=? "
                    "AND (expires IS NULL OR expires=0 OR expires>?)",
                    (self.scope, time.time()),
                    "pinned DESC,updated DESC,id DESC",
                )
            status = "pending" if kind == "candidates" else "self_note"
            return (
                "SELECT id,text AS value,source_session AS quote,created FROM fact_candidates "
                "WHERE scope=? AND status=?",
                (self.scope, status),
                "confidence DESC,created DESC,id DESC",
            )
        status = {"claims": "pending", "conflicts": "disputed", "known": "active"}[kind]
        return (
            "SELECT c.id,e.id AS entity_id,e.name AS entity,c.slot,c.value,c.quote,c.created,c.valid_from "
            "FROM claims c JOIN entities e ON c.entity=e.id WHERE e.scope=? AND c.status=?",
            (self.scope, status),
            "c.entity,c.slot,c.id" if kind == "conflicts" else "c.id",
        )

    def counts(self):
        counts = {}
        for kind in self.queues:
            sql, args, _ = self._query(kind)
            counts[kind] = self.db.execute(
                "SELECT count(*) FROM (" + sql + ")", args
            ).fetchone()[0]
        return counts

    def overview(self):
        embedder = self.memory.embedder
        indexed = None
        if self.memory.vectors is not None and embedder is not None:
            indexed = self.db.execute(
                "SELECT count(*) FROM vectors WHERE scope=? AND model=?",
                (self.scope, embedder.model),
            ).fetchone()[0]
        known = [f"{r['entity']} · {r['slot']} — {r['value']}"
                 for r in self.items("known", limit=6)]
        facts = [r["value"] for r in self.items("facts", limit=6)]
        return (known[:3] + facts + known[3:])[:6], indexed

    def items(self, kind, offset=0, limit=1):
        sql, args, order = self._query(kind)
        rows = self.db.execute(
            sql + " ORDER BY " + order + " LIMIT ? OFFSET ?",
            (*args, min(200, max(1, limit)), max(0, offset)),
        )
        return [dict(r) for r in rows]

    def conflict(self, row):
        sql, args, _ = self._query("conflicts")
        return [
            dict(r)
            for r in self.db.execute(
                sql + " AND c.entity=? AND c.slot=? ORDER BY c.id",
                (*args, row["entity_id"], row["slot"]),
            )
        ]

    def conflict_offset(self, row):
        sql, args, _ = self._query("conflicts")
        return self.db.execute(
            "SELECT count(*) FROM (" + sql + " AND (c.entity,c.slot)<(?,?))",
            (*args, row["entity_id"], row["slot"]),
        ).fetchone()[0]

    def revision(self, kind, rows):
        return fingerprint([self.scope, kind, rows])

    def decide(self, kind, first, revision, *, keep, batch=False):
        if kind not in {"claims", "candidates", "conflicts", "facts", "notes"}:
            return False
        if batch and kind not in {"claims", "candidates"}:
            return False
        changed = {}
        with self.db.transaction("memory.decision"), self.db.savepoint():
            if batch:
                rows = self.items(kind, limit=self.batch_size)
            else:
                sql, args, _ = self._query(kind)
                row = self.db.execute(
                    "SELECT * FROM (" + sql + ") WHERE id=?", (*args, first)
                ).fetchone()
                if not row:
                    return False
                rows = self.conflict(dict(row)) if kind == "conflicts" else [dict(row)]
            if not rows or revision != self.revision(kind, rows):
                return False
            for row in rows:
                key = row["id"]
                if kind == "claims":
                    self.memory.core.confirm(key, keep)
                    changed[row["entity_id"]] = key
                elif kind == "conflicts":
                    if key == first:
                        self.memory.core.resolve(key, keep)
                        changed[row["entity_id"]] = key
                elif kind == "candidates":
                    self.store.resolve_candidate(key, keep)
                elif kind == "facts":
                    self.store.delete_fact(key)
                elif kind == "notes":
                    self.db.execute(
                        "UPDATE fact_candidates SET status='self_note_done' WHERE id=? AND scope=? "
                        "AND status='self_note'",
                        (key, self.scope),
                    )
        for claim_id in changed.values():
            self.memory.after_confirm(claim_id)
        return True
