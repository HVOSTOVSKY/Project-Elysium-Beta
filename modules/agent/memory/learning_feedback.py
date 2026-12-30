'Elysium'
from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from logging import Logger

    from ely.core.store import Store

    from .learning import Learning
    from .vectors import Embedder, VectorIndex

from ely.core.learning import Outcome
from ely.core.personal import personal_text
from ely.core.store import MESSAGE_SCOPE_SQL
from ely.kernel import hook

from .indexing import index
from .learning_rag import collect_learning

# A negative inference can retire a validated lesson. Only match direct replies.
NEGATIVE = re.compile(
    r'(?:элиза,\s*)?(?:'
    r'(?:(?:нет|не),\s*)?(?:'
    r'это (?:неправильно|неверно)(?=$|[.,!…:])'
    r'|ты (?:опять|снова) (?:не (?!только\b)|[^.!?]*?\b(?:не (?:то|ту|тот|те|весь|вс[ёею])|только часть|вместо)\b)'
    r'|я имела? в виду\b)'
    r'|(?:нет|не),\s*(?:я )?(?:не )?(?:просила?|хотела?)\b(?! бы\b)'
    r')', re.I)
POSITIVE = re.compile(
    r'(?:элиза,\s*)?(?:спасибо[,.! ]+)?(?:'
    r'теперь вс[её] (?:правильно|работает(?: без ошибок)?|как надо)'
    r'|да,? получилось|вс[её] как (?:и )?должно(?: быть)?)'
    r'(?:[,.! ]+спасибо)?[.!…]*', re.I)


class LearningFeedback:
    if TYPE_CHECKING:
        learning: Learning
        store: Store
        log: Logger
        embedder: Embedder | None
        vectors: VectorIndex | None
        learning_scopes: Callable[[str], tuple[str, ...]]

    @staticmethod
    def learning_feedback_tone(text: str) -> str:
        if len(text) > 1000 or '?' in text or '？' in text:
            return ''
        reply = ' '.join(personal_text(text).split())
        if POSITIVE.fullmatch(reply):
            return 'helped'
        return 'failed' if NEGATIVE.match(reply) else ''

    def learning_feedback(self, ev) -> None:
        scope, session = str(ev.get('scope') or ''), str(ev.get('session') or '')
        if scope == 'will' or scope not in self.learning_scopes('default'):
            return
        text = str(ev.get('text') or '')
        tone = self.learning_feedback_tone(text)
        if not tone:
            return
        helped = tone == 'helped'
        turn_id, now = str(ev.get('turn_id') or ''), time.time()
        if not turn_id:
            return
        with self.learning.db.transaction('обратная связь хозяина'):
            obs = Outcome(f'owner:{turn_id}', scope, session, turn_id, None, 'owner_feedback',
                          'validated' if helped else 'failed',
                          [{'type': 'owner', 'ref': f'{session}:{turn_id}'}], personal_text(text)[:500],
                          'проверить правило и ограничения', now)
            replay = self.learning.db.execute(
                "SELECT 1 FROM learning_observations WHERE scope=? AND session=? AND turn_id=? AND kind='owner_feedback'",
                (scope, session, turn_id)).fetchone()
            if replay:
                return
            self.learning.observe(obs)
            # turn.start precedes logging this input. A newer user turn in the same
            # history breaks attribution, even if that turn used no lessons.
            last_input = self.learning.db.execute(
                "SELECT m.ts FROM messages m JOIN sessions s ON s.id=m.session_id "
                f"WHERE m.session_id=? AND m.role='user' AND {MESSAGE_SCOPE_SQL}=? "
                "ORDER BY m.id DESC LIMIT 1",
                (ev.get('history_id') or session, ev.get('history_scope') or scope)).fetchone()
            if last_input and not isinstance(last_input[0], (int, float)):
                return
            since = max(now - 1800, last_input[0] if last_input else 0)
            previous = self.learning.db.execute(
                'SELECT turn_id FROM learning_applications WHERE scope=? AND session=? AND turn_id<>? '
                'AND created>? AND created<=? ORDER BY created DESC LIMIT 1',
                (scope, session, turn_id, since, now)).fetchone()
            if previous:
                rows = list(self.learning.db.execute(
                    'SELECT lesson_id,result FROM learning_applications WHERE scope=? AND session=? AND turn_id=?',
                    (scope, session, previous[0])))
                # Never replace a previous verdict or guess which of several lessons mattered.
                if len(rows) == 1 and rows[0][1] == 'unknown':
                    self.learning.feedback(scope, previous[0], helped=helped,
                                           source=f'{session}:{turn_id}', lesson_id=rows[0][0])

    @hook('learning.reviewed', priority=70)
    def learning_reindex(self, ev) -> None:
        if not (getattr(self, 'embedder', None) and getattr(self, 'vectors', None)):
            return
        pending = getattr(self, '_learning_index_future', None)
        if pending is not None and not pending.done():
            return
        pool = getattr(self, '_recall_pool', None)
        if pool is not None:
            self._learning_index_future = pool.submit(self._index_learning, str(ev.get('scope') or 'will'))

    def _index_learning(self, scope: str) -> None:
        try:
            index(self.embedder, self.vectors, collect_learning(self.store, [scope]), log=self.log)
        except Exception as error:  # noqa: BLE001 - A failed index update must not invalidate confirmed knowledge
            self.log.warning('уроки не проиндексированы: %s', error)
