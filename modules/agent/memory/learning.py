'Elysium'
from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable

from ely.core.morph import STOPWORDS, stem, stems

# A command verb or a polite opener alone is not evidence that a lesson
# belongs to this task. Keep these exclusions local to lesson retrieval.
_REQUEST_WORDS = """
проверь проверьте проверить покажи покажите показать найди найдите найти
сделай сделайте сделать исправь исправить настрой настроить отправь отправить
нарисуй нарисовать перечисли перечислить добавь добавить загрузи загрузить
реализуй реализовать создай создать скажи расскажи давай пожалуйста можешь мой мои
check show make list fix create find send implement verify configure review
the an this that these those it me my your our you please can could would should
for of from to with in on at and or by is are how do all every
查看 检查 查找 列出 创建 確認 作って 調べて 検索
"""
_STOP_STEMS = frozenset(stem(w) for w in (*STOPWORDS, *_REQUEST_WORDS.split()))
_CJK_COMMAND = re.compile(
    r"^(?:请(?:帮我)?|帮我)?(?:查看|检查|查找|列出|创建)|"
    r"(?:を|の)?(?:確認|検索)(?:して(?:ください)?)?[。！!？?]*$|"
    r"(?:を)?(?:作って|調べて)(?:ください)?[。！!？?]*$"
)


def _subject(text: str) -> set[str]:
    # These requests often have no space between the verb and its object.
    return set(stems(_CJK_COMMAND.sub(" ", str(text or "").strip()))) - _STOP_STEMS


def situation_score(query: str, trigger: str) -> float:
    wanted = _subject(query)
    found = _subject(trigger)
    return len(wanted & found) / len(wanted) if wanted else 0.


def _evidence_list(raw: str) -> list | None:
    """Preserve the distinction between an empty list and unreadable evidence."""
    try:
        value = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return None
    return value if isinstance(value, list) else None


class _IncompleteDecision(Exception):
    """A skipped write must roll back the entire lesson decision."""


class Learning:
    def __init__(self, store):
        self.store, self.db = store, store.db

        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS learning_observations (
            id TEXT PRIMARY KEY, scope TEXT NOT NULL, session TEXT NOT NULL,
            turn_id TEXT NOT NULL, intention_id INTEGER, kind TEXT NOT NULL,
            status TEXT NOT NULL, evidence TEXT NOT NULL, summary TEXT NOT NULL,
            next_step TEXT NOT NULL, created REAL NOT NULL, processed INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS learning_queue ON learning_observations(scope,processed,created);
        CREATE TABLE IF NOT EXISTS learning_lessons (
            id INTEGER PRIMARY KEY, scope TEXT NOT NULL, family TEXT NOT NULL,
            version INTEGER NOT NULL, trigger TEXT NOT NULL, rule TEXT NOT NULL,
            limits TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'candidate',
            evidence TEXT NOT NULL DEFAULT '[]', source_session TEXT NOT NULL,
            source_turn TEXT NOT NULL, supersedes INTEGER REFERENCES learning_lessons(id),
            created REAL NOT NULL, updated REAL NOT NULL, UNIQUE(scope,family,version));
        CREATE TABLE IF NOT EXISTS learning_applications (
            id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL REFERENCES learning_lessons(id),
            scope TEXT NOT NULL, turn_id TEXT NOT NULL, result TEXT NOT NULL DEFAULT 'unknown',
            evidence TEXT NOT NULL DEFAULT '[]', feedback_source TEXT NOT NULL DEFAULT '',
            created REAL NOT NULL, updated REAL NOT NULL, UNIQUE(lesson_id,scope,turn_id));
        """)
        with self.db.transaction('привязка применения к разговору'):
            if 'session' not in {r[1] for r in self.db.execute('PRAGMA table_info(learning_applications)')}:
                self.db.execute("ALTER TABLE learning_applications ADD COLUMN session TEXT NOT NULL DEFAULT ''")

    def observe(self, outcome) -> str:
        if not outcome.scope or not outcome.id or outcome.status not in (
                'observed', 'inconclusive', 'failed', 'validated', 'superseded'):
            raise ValueError('неверный исход')

        key = hashlib.sha256(f'{outcome.scope}:{outcome.id}'.encode()).hexdigest()[:32]
        with self.db.transaction('наблюдение опыта'):
            self.db.execute(
                'INSERT OR IGNORE INTO learning_observations '
                '(id,scope,session,turn_id,intention_id,kind,status,evidence,summary,next_step,created) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (key, outcome.scope, outcome.session, outcome.turn_id, outcome.intention_id,
                 outcome.kind, outcome.status, json.dumps(outcome.evidence[:8], ensure_ascii=False),
                 outcome.summary[:800], outcome.next_step[:400], outcome.created))
        return key

    def pending(self, scope: str, limit: int = 12, *, actionable: bool = False,
                session: str | None = None, offset: int = 0) -> list[dict]:
        query = 'SELECT * FROM learning_observations WHERE scope=? AND processed=0 '
        params: tuple[str, ...] = (scope,)
        if session is not None:
            query += 'AND session=? '
            params = (scope, session)
        if actionable:
            query += "AND status IN ('failed','validated') "
        return [dict(r) for r in self.db.execute(
            query + 'ORDER BY created,id LIMIT ? OFFSET ?',
            (*params, max(1, min(50, limit)), max(0, offset)))]

    def coding_trained(self, scope: str, checker: str, code_hash: str) -> bool:
        rows = self.db.execute("SELECT evidence FROM learning_observations WHERE scope=? "
                               "AND kind='coding' AND status='validated'", (scope,))
        for row in rows:
            for item in _evidence_list(row['evidence']) or ():
                if (isinstance(item, dict) and item.get('checker') == checker
                        and item.get('code_hash') == code_hash):
                    return True
        return False

    def get(self, lesson_id: int) -> dict:
        row = self.db.execute('SELECT * FROM learning_lessons WHERE id=?', (lesson_id,)).fetchone()
        return dict(row) if row else {}

    def propose(self, scope: str, trigger: str, rule: str, limits: str, evidence_ids: list[str],
                *, session: str | None = None) -> int:
        if not scope or not trigger.strip() or not rule.strip() or not 1 <= len(evidence_ids) <= 8:
            raise ValueError('нужны ситуация, правило и 1–8 оснований')
        family = hashlib.sha256(' '.join(trigger.lower().split()).encode()).hexdigest()[:24]
        now = time.time()
        with self.db.transaction('кандидат в урок'):
            keys = list(dict.fromkeys(evidence_ids))
            rows = self._sources(scope, keys)
            if not rows:
                raise ValueError('основание отсутствует или принадлежит другой области')
            if session is not None and any(row['session'] != session for row in rows):
                raise ValueError('основание принадлежит другому разговору')
            previous = self.db.execute('SELECT * FROM learning_lessons WHERE scope=? AND family=? '
                                       'ORDER BY version DESC LIMIT 1', (scope, family)).fetchone()
            if previous and (session is None or previous['source_session'] == session) \
                    and previous['rule'] == rule[:400] and previous['limits'] == limits[:250] \
                    and previous['status'] in ('candidate', 'validated'):
                return previous['id']
            version = previous['version'] + 1 if previous else 1
            inserted = self.db.execute(
                'INSERT INTO learning_lessons(scope,family,version,trigger,rule,limits,evidence,'
                'source_session,source_turn,supersedes,created,updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (scope, family, version, trigger[:180], rule[:400], limits[:250],
                 json.dumps(keys), rows[0]['session'], rows[0]['turn_id'],
                 previous['id'] if previous else None, now, now))
            if inserted.rowcount != 1 or inserted.lastrowid is None:
                raise ValueError('не удалось сохранить кандидата в урок')
            for row in rows:
                saved = self.db.execute(
                    'UPDATE learning_observations SET processed=1 WHERE id=? AND scope=?', (row['id'], scope))
                if saved.rowcount != 1:
                    raise ValueError('не удалось отметить основание урока')
            return int(inserted.lastrowid)

    def review(self, lesson_id: int, scope: str, *, accept: bool, source: str) -> bool:
        if not source:
            return False
        return self._decide(lesson_id, scope, accept=accept, source=source)

    def confirm_checked(self, lesson_id: int, scope: str, checked_rule: Callable[[dict, list[dict]], bool]) -> bool:
        return self._decide(lesson_id, scope, accept=True, checker=checked_rule)

    def _sources(self, scope: str, keys: list) -> list[dict]:
        if not 1 <= len(keys) <= 8 or not all(isinstance(k, str) and k for k in keys):
            return []
        if len(set(keys)) != len(keys):
            return []
        rows = []
        for key in keys:
            row = self.db.execute('SELECT * FROM learning_observations WHERE id=? AND scope=?',
                                  (key, scope)).fetchone()
            if row is None:
                return []
            rows.append(dict(row))
        return rows

    def _decide(self, lesson_id: int, scope: str, *, accept: bool, source: str = '',
                checker: Callable[[dict, list[dict]], bool] | None = None) -> bool:
        try:
            with self.db.transaction('решение об уроке'):
                lesson = self.get(lesson_id)
                allowed = ('candidate',) if accept else ('candidate', 'validated')
                if not lesson or lesson['scope'] != scope or lesson['status'] not in allowed:
                    return False
                evidence = _evidence_list(lesson['evidence'])
                if evidence is None:
                    return False
                now = time.time()
                if accept:
                    observations = self._sources(scope, evidence)
                    if not observations:
                        return False
                    if not source and (checker is None or not checker(lesson, observations)):
                        return False
                    family = (scope, lesson['family'])
                    count = self.db.execute(
                        "SELECT count(*) FROM learning_lessons WHERE scope=? AND family=? AND status='validated'",
                        family).fetchone()[0]
                    retired = self.db.execute(
                        "UPDATE learning_lessons SET status='superseded',updated=? "
                        "WHERE scope=? AND family=? AND status='validated'", (now, *family))
                    if retired.rowcount != count:
                        raise _IncompleteDecision
                if source:
                    evidence.append({'type': 'owner', 'ref': source})
                changed = self.db.execute(
                    'UPDATE learning_lessons SET status=?,evidence=?,updated=? WHERE id=? AND scope=? AND status=?',
                    ('validated' if accept else 'retired', json.dumps(evidence),
                     now, lesson_id, scope, lesson['status']))
                if changed.rowcount != 1:
                    raise _IncompleteDecision
                return True
        except _IncompleteDecision:
            return False

    def application(self, lesson_id: int, scope: str, turn_id: str, *,
                    allowed_scopes: tuple[str, ...] = (), session: str = "") -> bool:
        with self.db.transaction('применение урока'):
            row = self.get(lesson_id)
            if not row or row['status'] != 'validated' or row['scope'] not in (scope, *allowed_scopes) or not turn_id:
                return False
            now = time.time()
            return self.db.execute(
                'INSERT OR IGNORE INTO learning_applications(lesson_id,scope,turn_id,created,updated,session) '
                'VALUES (?,?,?,?,?,?)', (lesson_id, scope, turn_id, now, now, session)).rowcount == 1

    def feedback(self, scope: str, turn_id: str, *, helped: bool, source: str, lesson_id: int | None = None) -> None:
        if not source:
            raise ValueError('нужен источник отзыва')
        with self.db.transaction('отзыв о применении'):
            matches = 'scope=? AND turn_id=? AND (? IS NULL OR lesson_id=?)'
            params = (scope, turn_id, lesson_id, lesson_id)
            rows = list(self.db.execute(
                f'SELECT lesson_id FROM learning_applications WHERE {matches}', params))
            if not rows:
                return
            now = time.time()
            changed = self.db.execute(
                f'UPDATE learning_applications SET result=?,feedback_source=?,updated=? WHERE {matches}',
                ('helped' if helped else 'failed', source, now, *params))
            if changed.rowcount != len(rows):
                raise _IncompleteDecision
            if not helped:
                for row in rows:
                    retired = self.db.execute(
                        "UPDATE learning_lessons SET status='retired',updated=? WHERE id=?", (now, row[0]))
                    if retired.rowcount != 1:
                        raise _IncompleteDecision

    def relevant(self, query: str, scope: str, limit: int = 3) -> list[dict]:
        rows = [dict(r) for r in self.db.execute(
            "SELECT * FROM learning_lessons WHERE scope=? AND status='validated'", (scope,))]
        ranked = [(situation_score(query, r['trigger']), r) for r in rows]
        ranked.sort(key=lambda pair: (pair[0], pair[1]['updated']), reverse=True)
        return [r for score, r in ranked if score > 0][:max(0, min(3, limit))]
