'Elysium'
from __future__ import annotations

import json
import time
import uuid

from .routing import CODER_ROUTES, direct_route, full_project


def validate_plan(value: object) -> dict | None:
    if not isinstance(value, dict) or value.get('kind') != 'work':
        return None
    steps, requirements = value.get('steps'), value.get('requirements')
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        return None
    if not isinstance(requirements, list) or not 1 <= len(requirements) <= 20:
        return None
    if any(not isinstance(s, str) or not s.strip() or len(s) > 1000 for s in [*steps, *requirements]):
        return None
    if not all(isinstance(value.get(k), str) and value[k].strip() for k in ('title', 'done_when')):
        return None
    if value.get('workflow', 'simple') not in ('simple', 'engineering', 'presentation'):
        return None
    if value.get('code_route', 'local') not in ('local', *CODER_ROUTES):
        return None
    return value

class WorkStore:
    def __init__(self, store, *, telegram_session=None, locale="ru"):
        self.locale = locale
        self.db = store.db
        self._telegram_session = telegram_session
        with self.db.transaction('поля поручения'):
            columns = {r[1] for r in self.db.execute('PRAGMA table_info(goals)')}
            for name, kind in {
                'work_session': "TEXT DEFAULT ''", 'work_request': "TEXT DEFAULT ''",
                'work_requirements': "TEXT DEFAULT '[]'", 'work_checkpoint': "TEXT DEFAULT ''",
                'work_token': "TEXT DEFAULT ''", 'work_lease': 'REAL DEFAULT 0',
                'work_seq': 'INTEGER DEFAULT 0', 'work_progress': "TEXT DEFAULT ''",
                'work_pending': "TEXT DEFAULT ''",
                'work_origin': "TEXT DEFAULT ''",
                'work_unread': "TEXT DEFAULT ''",
                'work_quality': "TEXT DEFAULT '{}'",
            }.items():
                if name not in columns:
                    self.db.execute(f'ALTER TABLE goals ADD COLUMN {name} {kind}')

    def get(self, work_id: int) -> dict:
        row = self.db.execute('SELECT * FROM goals WHERE id=?', (work_id,)).fetchone()
        return dict(row) if row else {}

    def current(self, session: str, scope: str, *, statuses=('active',)) -> dict:
        marks = ','.join('?' for _ in statuses)
        row = self.db.execute(f'SELECT * FROM goals WHERE work_session=? AND scope=? '
                              f"AND status IN ({marks}) ORDER BY (status='active') DESC,updated DESC,id DESC LIMIT 1",
                              (session, scope, *statuses)).fetchone()
        return dict(row) if row else {}

    def _owner_filter(self, user_id: int | None) -> tuple[str, tuple]:
        where = "scope IN ('web:local','default') AND work_session='web-local'"
        if not user_id:
            return where, ()
        where = f"({where}) OR (scope=? AND work_session IN (?,?, 'web-local'))"
        params = (f'tg:{user_id}', f'tg-{user_id}', f'tg:{user_id}')
        session = self._telegram_session(user_id) if self._telegram_session else None
        if not session:
            return where, params
        # Keep bot queues separate even when the same private chat ID appears in both.
        return (f"{where} OR (work_origin='telegram' AND scope=? AND work_session=?)",
                (*params, f"telegram:{user_id}", session))

    def owner_cards(self, user_id: int | None) -> list[dict]:
        """Return personal assignments only, omitting logs, tokens and internal notes."""
        where, params = self._owner_filter(user_id)
        rows = self.db.execute(f"""
            SELECT g.id,g.title,g.status,count(s.id) AS total,
                   CASE WHEN g.status IN ('active','paused','blocked') THEN g.work_quality END AS quality,
                   g.work_pending<>'' AS pending,g.work_unread<>'' AS unread,
                   sum(CASE WHEN s.status='done' THEN 1 ELSE 0 END) AS done,
                   (SELECT text FROM goal_steps WHERE goal_id=g.id AND status!='done'
                    ORDER BY n LIMIT 1) AS upcoming
            FROM goals g LEFT JOIN goal_steps s ON s.goal_id=g.id
            WHERE g.status IN ('active','paused','blocked','done','abandoned') AND ({where})
            GROUP BY g.id ORDER BY g.status IN ('done','abandoned'),g.updated DESC,g.id DESC
        """, params).fetchall()
        return [{'id': r['id'], 'title': r['title'][:160], 'status': r['status'],
                 'total': r['total'], 'done': r['done'], 'next': self._next_action(r)}
                for r in rows]

    @staticmethod
    def _next_action(row) -> str:
        if row['upcoming'] or not row['quality']:
            return (row['upcoming'] or '')[:180]
        if row['unread']:
            return 'Разобрать новое уточнение'
        quality = json.loads(row['quality'])
        if quality.get('workflow') in ('engineering', 'presentation'):
            if not quality.get('checks', {}).get('ok'):
                return 'Проверить результат проекта'
            review = quality.get('review', {})
            if not review.get('ok'):
                if not review or review.get('incomplete_attempts'):
                    return 'Завершить независимое ревью'
                return 'Разобрать замечания и повторить независимое ревью'
        return 'Проверить результат последнего действия' if row['pending'] else ''

    def control(self, user_id: int | None, key: int, action: str, expected: str, *, completion_gap=None) -> dict:
        where, params = self._owner_filter(user_id)
        states = {
            'pause': (('active',), 'paused'),
            'resume': (('paused', 'blocked'), 'active'),
            'finish': (('active', 'paused', 'blocked'), 'done'),
            'cancel': (('active', 'paused', 'blocked'), 'abandoned'),
            'delete': (('done', 'abandoned'), 'trashed'),
        }
        if action not in states:
            raise ValueError('Неизвестное действие с поручением')
        allowed, target = states[action]
        with self.db.transaction('решение хозяина о поручении'):
            row = self.db.execute(f'SELECT * FROM goals WHERE id=? AND ({where})', (key, *params)).fetchone()
            if not row or row['status'] != expected or expected not in allowed:
                raise ValueError('Поручение недоступно или изменилось. Обнови список.')
            if action == 'finish':
                if completion_gap and completion_gap(dict(row)):
                    raise ValueError("Проверь шаги, уточнения и результаты ревью перед завершением.")
                counts = self.db.execute("SELECT count(*),sum(status='done') FROM goal_steps WHERE goal_id=?",
                                         (key,)).fetchone()
                if not counts[0] or counts[0] != counts[1]:
                    raise ValueError('Не все шаги выполнены. Можно закрыть без отметки о выполнении.')
            if action == 'resume' and self.current(row['work_session'], row['scope']):
                raise ValueError('В этом разговоре уже есть активное поручение.')
            self.db.execute("UPDATE goals SET status=?,work_token='',work_lease=0,updated=? WHERE id=?",
                            (target, time.time(), key))
            return dict(row)

    def create(self, session: str, scope: str, request: str, plan: dict, *, origin: str = '') -> dict:
        if not validate_plan(plan) or not session or not scope or not request.strip():
            raise ValueError('неполный план поручения')
        now = time.time()
        with self.db.transaction('поручение и шаги'):
            existing = self.current(session, scope)
            if existing:
                return existing
            key = self.db.execute(
                'INSERT INTO goals(title,scope,status,budget_steps,done_when,created,updated,'
                'work_session,work_request,work_requirements) VALUES (?,?,\'active\',0,?,?,?,?,?,?)',
                (plan['title'][:300], scope, plan['done_when'][:1000], now, now, session,
                 request, json.dumps(plan['requirements'], ensure_ascii=False))).lastrowid
            for n, step in enumerate(plan['steps'], 1):
                self.db.execute('INSERT INTO goal_steps(goal_id,n,text,status,ts) VALUES (?,?,?,\'todo\',?)',
                                (key, n, step, now))
            from .quality import initial
            self.db.execute('UPDATE goals SET work_origin=?,work_quality=? WHERE id=?',
                (origin, json.dumps(initial(plan.get('workflow'), plan.get('code_route', 'local'))), key))
        return self.get(key)

    def claim(self, work_id: int, session: str, scope: str, *, now=None, ttl=7200) -> str:
        now = time.time() if now is None else now
        token = uuid.uuid4().hex
        with self.db.transaction('один исполнитель поручения'):
            changed = self.db.execute(
                'UPDATE goals SET work_token=?,work_lease=? WHERE id=? AND work_session=? '
                'AND scope=? AND status=\'active\' AND coalesce(work_lease,0)<=?',
                (token, now + ttl, work_id, session, scope, now)).rowcount
        return token if changed else ''

    def checkpoint(self, work_id: int, token: str, note: str) -> bool:
        now = time.time()
        with self.db.transaction('контрольная точка поручения'):
            return bool(self.db.execute('UPDATE goals SET work_checkpoint=?,work_lease=?,updated=? '
                                        'WHERE id=? AND work_token=? AND status=\'active\'',
                                        (note[:2000], now + 7200, now, work_id, token)).rowcount)

    def pending(self, work_id: int, token: str, action: str) -> None:
        with self.db.transaction('действие до подтверждения результата'):
            self.db.execute('UPDATE goals SET work_pending=? WHERE id=? AND work_token=?',
                            (action, work_id, token))

    def amend(self, work_id: int, note: str, plan: dict) -> None:
        if not validate_plan(plan):
            raise ValueError('неполное уточнение поручения')
        with self.db.transaction('уточнение не теряет исходные требования'):
            row = self.get(work_id)
            requirements = list(dict.fromkeys([*json.loads(row['work_requirements']), *plan['requirements']]))
            self.db.execute('UPDATE goals SET work_request=work_request||?,work_requirements=?,updated=? WHERE id=?',
                            ('\nУточнение: ' + note, json.dumps(requirements, ensure_ascii=False), time.time(), work_id))
            from .quality import initial
            quality = json.loads(row.get('work_quality') or '{}')
            workflow = plan.get('workflow')
            route = plan.get('code_route', quality.get('code_route', 'local'))
            if requirements != json.loads(row['work_requirements']) or (workflow in ('engineering', 'presentation') and quality.get('workflow') != workflow):
                previous = quality
                quality = initial(workflow if workflow in ('engineering', 'presentation') else previous.get('workflow'))
                if (previous.get('coder_changed') and previous['workflow'] == quality['workflow']
                        and route == 'local' and not full_project(note) and direct_route(note) != 'explicit'):
                    quality['root'] = previous['root']
                    quality['coder_changed'] = previous['coder_changed']
            quality['code_route'] = route
            self.db.execute('UPDATE goals SET work_quality=? WHERE id=?', (json.dumps(quality), work_id))
            steps = self.db.execute('SELECT text FROM goal_steps WHERE goal_id=? ORDER BY n', (work_id,)).fetchall()
            known = {s[0] for s in steps}
            n = len(steps)
            for text in plan['steps']:
                if text not in known:
                    n += 1
                    self.db.execute("INSERT INTO goal_steps(goal_id,n,text,status,ts) VALUES (?,?,?,'todo',?)",
                                    (work_id, n, text, time.time()))

    def release(self, work_id: int, token: str, status: str, note: str = '') -> bool:
        if status not in ('active', 'paused', 'blocked', 'done', 'abandoned'):
            raise ValueError('неверное состояние поручения')
        with self.db.transaction('состояние поручения'):
            return bool(self.db.execute('UPDATE goals SET status=?,note=?,work_token=\'\','
                                        'work_lease=0,updated=? WHERE id=? AND work_token=?',
                                        (status, note[:1000], time.time(), work_id, token)).rowcount)

    def progress(self, work_id: int, token: str, text: str) -> dict:
        text = text.strip()[:1000]
        with self.db.transaction('сообщение прогресса'):
            row = self.get(work_id)
            if not text or row.get('work_token') != token or row.get('work_progress') == text:
                return {}
            seq = row['work_seq'] + 1
            self.db.execute('UPDATE goals SET work_progress=?,work_seq=? WHERE id=? AND work_token=?',
                            (text, seq, work_id, token))
            return {'work_id': work_id, 'text': text, 'sequence': seq}
