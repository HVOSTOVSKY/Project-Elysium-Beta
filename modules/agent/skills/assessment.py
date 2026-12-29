"""Track a short self-assessment window and store ratings in skill_feedback."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from ely.core.scope import current_role, current_session
from ely.core.store import is_game_session
from ely.kernel.turnctx import get_turn_id


@dataclass
class Reading:
    turn: str
    expires: float
    revision: str
    rated: bool = False
    pending: bool = False


class Assessments:
    """Count several sections read from one skill in a turn as a single assessment opportunity."""

    def __init__(self, ttl: float):
        self.ttl = ttl
        self.lock = threading.RLock()
        self.readings: dict[tuple[str, str, str], Reading] = {}

    def loaded(self, scope: str, name: str, revision: str) -> bool:
        session = current_session()
        if current_role() != "admin" or is_game_session(session):
            return False
        key = scope, session, name
        now = time.time()
        turn = get_turn_id()
        with self.lock:
            self.readings = {k: r for k, r in self.readings.items() if r.expires > now}
            old = self.readings.get(key)
            if old and old.turn == turn and old.revision == revision:
                return not old.rated
            self.readings[key] = Reading(turn, now + self.ttl, revision)
            return True

    def finish(self, scope: str, session: str, turn: str, completed: bool, *, stopped: bool = False) -> None:
        if not turn:
            return
        with self.lock:
            for (area, sid, _), read in self.readings.items():
                if (area, sid, read.turn) == (scope, session, turn):
                    if stopped:
                        read.expires = 0
                    read.pending = completed and not stopped and not read.rated

    def take_prompt(self, scope: str, session: str) -> list[tuple[str, str]]:
        now = time.time()
        names = []
        with self.lock:
            for (area, sid, name), read in self.readings.items():
                if (area, sid) == (scope, session) and read.pending:
                    read.pending = False
                    if read.expires > now and not read.rated:
                        names.append((name, read.revision))
        return names

    def record(self, store, scope: str, name: str, helped: bool, note: str, revision: str) -> str:
        if not isinstance(helped, bool):
            return "Оценка не записана. Укажи helped как true или false."
        with self.lock:
            now = time.time()
            read = self.readings.get((scope, current_session(), name))
            if current_role() != "admin" or not read or read.revision != revision or read.expires <= now:
                return "Оценка не записана. В этой сессии нет недавней загрузки навыка."
            if read.rated:
                return "Эта работа уже оценена, повтор не записан."
            store.db.execute(
                "INSERT INTO skill_feedback(name, helped, note, scope, ts) VALUES (?,?,?,?,?)",
                (name, int(helped), " ".join(note.split())[:400], scope, now))
            store.db.commit()
            read.rated = True
            read.pending = False
        return "отметила" + ("" if helped else " — укажи, какой шаг стоит поправить")
