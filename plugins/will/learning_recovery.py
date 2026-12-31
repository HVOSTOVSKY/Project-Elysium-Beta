'Elysium'
from __future__ import annotations

import json
import time
from collections.abc import Callable
from threading import RLock
from typing import TYPE_CHECKING

from ely.kernel import hook


def _study_context(raw) -> dict:
    """Ignore damaged completion criteria without interrupting other projects."""
    try:
        context = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        return {}
    if not isinstance(context, dict) or context.get('type') != 'lesson-reviewed':
        return {}
    for field in ('scope', 'session'):
        if field == 'session' and field not in context:
            continue
        value = context.get(field)
        if not isinstance(value, str) or not value.strip():
            return {}
    if 'lesson_id' in context:
        key = context['lesson_id']
        # SQLite also accepts booleans, numeric strings and floats as row IDs.
        if type(key) is not int or not 0 < key < 2**63:
            return {}
    if not isinstance(context.get('completes_intention', False), bool):
        return {}
    evidence = context.get('evidence')
    if not isinstance(evidence, list) or not all(isinstance(k, str) and k.strip() for k in evidence):
        return {}
    return context


def _project_lesson(learning, context: dict) -> dict:
    if 'lesson_id' not in context:
        return {}
    lesson = learning.get(context['lesson_id'])
    if lesson.get('scope') != context['scope']:
        return {}
    if 'session' in context and lesson.get('source_session') != context['session']:
        return {}
    return lesson


def _consistent_sources(learning, context: dict, *, allow_missing: bool = False) -> bool:
    """Check references without reading the contents of another conversation."""
    if len(context['evidence']) > 8:
        return False
    try:
        # Escaped surrogates can survive json.loads but cannot be saved in SQLite.
        json.dumps(context, ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, RecursionError):
        return False
    for key in context['evidence']:
        source = learning.db.execute(
            'SELECT scope,session FROM learning_observations WHERE id=?', (key,)).fetchone()
        if source is None:
            # A step already selected can still report a lost source as inconclusive.
            if not allow_missing:
                return False
            continue
        if source['scope'] != context['scope'] or ('session' in context and source['session'] != context['session']):
            return False
    return True


def _study_phase(learning, goal_id: int) -> int:
    """Return the first pending step, 4 for a finished review, or 0 for a broken chain."""
    rows = learning.db.execute(
        'SELECT n,status FROM goal_steps WHERE goal_id=? ORDER BY n LIMIT 4', (goal_id,)).fetchall()
    if [r[0] for r in rows] != [1, 2, 3]:
        return 0
    states = [r[1] for r in rows]
    done = states.count('done')
    if states != ['done'] * done + ['todo'] * (3 - done):
        return 0
    return done + 1


class _SkippedReviewWrite(Exception):
    """An ignored SQLite update must roll back the other changes for this project."""


def _finish_review(projects, learning, goal: dict, context: dict, token: str, note: str, now: float) -> dict:
    """Check the three results of a live review before committing the attempt."""
    key = goal['id']
    db = learning.db
    try:
        with db.transaction('завершение учебной проверки'):
            current = projects.get(key)
            if current.get('lease_token') != token:
                return current
            if (current['done_when'] != goal['done_when'] or current['intention_id'] != goal['intention_id']
                    or _study_phase(learning, key) != 3 or not _consistent_sources(learning, context)
                    or _project_lesson(learning, context).get('status') != 'validated'):
                return projects.defer(key, token, now)
            complete = context.get('completes_intention', False)
            result = projects.finish_attempt(key, lease=token, status='validated', note=note,
                                             now=now, step=3, complete_intention=complete)
            if result['status'] != 'done' or _study_phase(learning, key) != 4:
                raise _SkippedReviewWrite
            if complete and current['intention_id'] is not None and not db.execute(
                    "SELECT 1 FROM fact_candidates WHERE id=? AND status='self_note_done'",
                    (current['intention_id'],)).fetchone():
                raise _SkippedReviewWrite
            return result
    except _SkippedReviewWrite:
        return projects.defer(key, token, now)


def _restore_review(db, row, context: dict, *, accepted: bool, now: float) -> None:
    complete = context.get('completes_intention') and row['intention_id'] is not None
    note = 'урок подтверждён' if complete else 'учебная проверка завершена; остаток намерения остаётся открытым'
    if not accepted:
        note = 'урок отклонён или заменён'
    with db.transaction('результат проверки одного урока'):
        if accepted:
            step = db.execute("UPDATE goal_steps SET status='done',note='урок подтверждён' "
                              "WHERE goal_id=? AND n=3", (row['id'],))
            if step.rowcount != 1:
                raise _SkippedReviewWrite
        changed = db.execute("UPDATE goals SET status=?,lease_token='',lease_until=0,retry_at=0,updated=?,note=? "
                             "WHERE id=? AND status=?", ('done' if accepted else 'abandoned', now, note,
                                                         row['id'], row['status']))
        if changed.rowcount != 1:
            raise _SkippedReviewWrite
        if accepted and complete:
            marked = db.execute("UPDATE fact_candidates SET status='self_note_done' WHERE id=? AND status='self_note'",
                                (row['intention_id'],))
            if marked.rowcount != 1:
                raise _SkippedReviewWrite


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
            rows = learning.db.execute(
                "SELECT * FROM goals WHERE scope='will' AND status IN ('active','blocked') "
                "AND coalesce(lease_until,0)<=?", (now,)).fetchall()
            for row in rows:
                context = _study_context(row['done_when'])
                lesson = _project_lesson(learning, context)
                if lesson.get('status') not in ('validated', 'retired', 'superseded'):
                    continue
                if _study_phase(learning, row['id']) not in (3, 4) or not _consistent_sources(learning, context):
                    continue
                try:
                    _restore_review(learning.db, row, context, accepted=lesson['status'] == 'validated', now=now)
                except _SkippedReviewWrite:
                    # Retry on the next pass without preventing a neighbour from completing.
                    continue

    @hook('learning.reviewed', priority=60)
    def learning_reviewed(self, ev) -> None:
        goals, learning = self._learning_services()
        if goals and learning:
            self.reconcile_learning(goals, learning, time.time())
