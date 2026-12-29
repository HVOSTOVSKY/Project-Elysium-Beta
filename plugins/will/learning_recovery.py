'Elysium'
from __future__ import annotations

import json
import time
from collections.abc import Callable
from threading import RLock
from typing import TYPE_CHECKING

from ely.kernel import hook


class LearningRecovery:
    if TYPE_CHECKING:
        _learning_lock: RLock
        _foreground_turns: set[tuple[str, str]]
        _foreground_epoch: int
        _learning_services: Callable

    @hook('turn.opening', priority=1)
    def learning_foreground(self, ev) -> None:
        session = str(ev.get('session') or '')
        if session.startswith(('will-', 'digest-', 'warm-')) or ev.get('scope') == 'will':
            return
        with self._learning_lock:
            key = (session, str(ev.get('turn_id') or ''))
            if key not in self._foreground_turns:
                self._foreground_epoch += 1
                self._foreground_turns.add(key)
            agent = getattr(self, '_learning_agent', None)
            if agent is not None:
                agent.abort.set()

    @hook('turn.closed', priority=97)
    def learning_foreground_closed(self, ev) -> None:
        with self._learning_lock:
            self._foreground_turns.discard((str(ev.get('session') or ''), str(ev.get('turn_id') or '')))

    def reconcile_learning(self, goals, learning, now: float) -> None:
        with learning.db.transaction('восстановление проверенного проекта'):
            for row in list(learning.db.execute("SELECT * FROM goals WHERE scope='will' AND status IN ('active','blocked') AND coalesce(lease_until,0)<=?", (now,))):
                try:
                    context = json.loads(row['done_when'])
                except (TypeError, ValueError):
                    continue
                if context.get('type') != 'lesson-reviewed' or not context.get('lesson_id'):
                    continue
                lesson = learning.get(context['lesson_id'])
                if lesson.get('status') not in ('validated', 'retired', 'superseded'):
                    continue
                accepted = lesson['status'] == 'validated'

                if accepted:
                    learning.db.execute("UPDATE goal_steps SET status='done',note='урок подтверждён' WHERE goal_id=? AND n=3", (row['id'],))
                remaining = learning.db.execute("SELECT count(*) FROM goal_steps WHERE goal_id=? AND status!='done'", (row['id'],)).fetchone()[0]
                if accepted and remaining:
                    continue
                learning.db.execute("UPDATE goals SET status=?,lease_token='',lease_until=0,retry_at=0,updated=?,note=? WHERE id=?",
                    ('done' if accepted else 'abandoned', now, 'учебная проверка завершена; остаток намерения остаётся открытым' if not context.get('completes_intention') else 'урок подтверждён', row['id']))
                if accepted and context.get('completes_intention') and row['intention_id'] is not None:
                    learning.db.execute("UPDATE fact_candidates SET status='self_note_done' WHERE id=? AND status='self_note'", (row['intention_id'],))

    @hook('learning.reviewed', priority=60)
    def learning_reviewed(self, ev) -> None:
        goals, learning = self._learning_services()
        if goals and learning:
            self.reconcile_learning(goals, learning, time.time())
