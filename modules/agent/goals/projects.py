'Elysium'
from __future__ import annotations

import time
import uuid


class Projects:
    def __init__(self, store):
        self.store = store
        self.db = store.db
        with self.db.transaction("миграция личных проектов"):
            columns = {r[1] for r in self.db.execute("PRAGMA table_info(goals)")}
            for name, kind in (("intention_id", "INTEGER"), ("retry_at", "REAL DEFAULT 0"),
                               ("lease_until", "REAL DEFAULT 0"), ("lease_token", "TEXT DEFAULT ''")):
                if name not in columns:
                    self.db.execute(f"ALTER TABLE goals ADD COLUMN {name} {kind}")

    def get(self, goal_id: int) -> dict:
        row = self.db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
        return dict(row) if row else {}

    def start(self, title: str, steps: list[str], *, scope: str, intention_id: int | None,
              budget_steps: int, done_when: str, note_scopes: tuple[str, ...] = ()) -> dict:
        if not scope or not title.strip() or not done_when.strip() or not 1 <= len(steps) <= 12:
            raise ValueError("нужны область, цель, 1–12 шагов и критерий завершения")
        if any(not str(s).strip() for s in steps):
            raise ValueError("пустой шаг")
        now = time.time()
        with self.db.transaction("создание личного проекта"):
            if intention_id is not None:
                note = self.db.execute("SELECT status,scope FROM fact_candidates WHERE id=?",
                                       (intention_id,)).fetchone()
                if not note or note[0] != "self_note" or note[1] not in (scope, *note_scopes):
                    raise ValueError("намерение закрыто, отсутствует или принадлежит другой области")
                existing = self.db.execute("SELECT id FROM goals WHERE intention_id=? AND scope=? "
                                           "AND status IN ('active','blocked')",
                                           (intention_id, scope)).fetchone()
                if existing:
                    return self.get(existing[0])
            active = self.db.execute("SELECT id FROM goals WHERE scope=? AND status='active'",
                                     (scope,)).fetchone()
            if active:
                return self.get(active[0])
            goal_id = self.db.execute(
                "INSERT INTO goals(title,scope,status,budget_steps,done_when,created,updated,intention_id) "
                "VALUES (?,?,'active',?,?,?,?,?)",
                (title.strip()[:300], scope, max(1, min(40, budget_steps)), done_when[:600],
                 now, now, intention_id)).lastrowid
            for n, text in enumerate(steps, 1):
                self.db.execute("INSERT INTO goal_steps(goal_id,n,text,status,ts) VALUES (?,?,?,'todo',?)",
                                (goal_id, n, str(text).strip()[:600], now))
            return self.get(goal_id)

    def claim(self, goal_id: int, *, now: float, ttl: float = 300) -> str:
        with self.db.transaction("аренда шага проекта"):
            self.abandon_closed()
            row = self.get(goal_id)
            if not row or row["status"] != "active" or row["spent_steps"] >= row["budget_steps"]:
                return ""
            if row["intention_id"] is not None:
                note = self.db.execute("SELECT status FROM fact_candidates WHERE id=?",
                                       (row["intention_id"],)).fetchone()
                if not note or note[0] != "self_note":
                    return ""
            token = uuid.uuid4().hex
            changed = self.db.execute(
                "UPDATE goals SET lease_until=?,lease_token=?,spent_steps=spent_steps+1,updated=? "
                "WHERE id=? AND status='active' "
                "AND coalesce(lease_until,0)<=? AND coalesce(retry_at,0)<=?",
                (now + max(1, ttl), token, now, goal_id, now, now))
            return token if changed.rowcount == 1 else ""

    def abandon_closed(self) -> None:
        """Remove the deleted note from the personal initiative queue."""
        with self.db.transaction('закрытые намерения'):
            self.db.execute("UPDATE goals SET status='abandoned',lease_token='',lease_until=0 "
                            "WHERE status IN ('active','blocked') AND intention_id IS NOT NULL "
                            "AND NOT EXISTS (SELECT 1 FROM fact_candidates f WHERE f.id=goals.intention_id "
                            "AND f.status='self_note')")

    def finish_attempt(self, goal_id: int, *, lease: str, status: str, note: str, now: float,
                       step: int | None = None, complete_intention: bool = True) -> dict:
        if status not in ("validated", "failed", "inconclusive", "observed"):
            raise ValueError("неизвестный исход попытки")
        with self.db.transaction("итог шага проекта"):
            row = self.get(goal_id)
            if not row or not lease or row.get("lease_token") != lease:
                return row
            failures = row["failures"] + 1 if status in ("failed", "inconclusive") else 0
            spent = row["spent_steps"]
            blocked = failures >= 2 or spent >= row["budget_steps"]
            if status == "validated" and step is not None:
                self.db.execute("UPDATE goal_steps SET status='done',note=?,ts=? "
                                "WHERE goal_id=? AND n=? AND status='todo'", (note[:600], now, goal_id, step))
            remaining = self.db.execute("SELECT count(*) FROM goal_steps WHERE goal_id=? AND status!='done'",
                                        (goal_id,)).fetchone()[0]
            state = "done" if remaining == 0 else "blocked" if blocked else "active"
            self.db.execute("UPDATE goals SET status=?,spent_steps=?,failures=?,note=?,updated=?,"
                            "lease_until=0,lease_token='',retry_at=? WHERE id=?",
                            (state, spent, failures, note[:600], now,
                             now + (min(86400, 600 * 2 ** failures) if status != "validated" else 0), goal_id))
            if state == "done" and complete_intention and row["intention_id"] is not None:
                self.db.execute("UPDATE fact_candidates SET status='self_note_done' "
                                "WHERE id=? AND status='self_note'", (row["intention_id"],))
            return self.get(goal_id)

    def defer(self, goal_id: int, lease: str, now: float) -> dict:
        """Yield to the user without recording a failure or spending the learning budget."""
        with self.db.transaction('уступка учебного шага'):
            self.db.execute("UPDATE goals SET status='active',spent_steps=max(0,spent_steps-1),"
                            "lease_token='',lease_until=0,retry_at=?,note='отложено: живой разговор' "
                            "WHERE id=? AND lease_token=?", (now + 60, goal_id, lease))
        return self.get(goal_id)

    def ready(self, scope: str, now: float) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM goals WHERE scope=? AND status='active' AND coalesce(retry_at,0)<=? "
            "AND coalesce(lease_until,0)<=? AND spent_steps<budget_steps ORDER BY created,id",
            (scope, now, now))]
