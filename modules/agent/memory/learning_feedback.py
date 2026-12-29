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
from ely.kernel import hook

from .indexing import index
from .learning_rag import collect_learning

NEGATIVE = re.compile(r'это (?:неправильно|неверно)|ты (?:опять|снова).*(?:не |только|вместо)|(?:нет|не),.*(?:просил|нужно|хотел|ошиб|криво)|я имел[аи]? в виду', re.I)
POSITIVE = re.compile(r'теперь (?:всё|все) (?:правильно|работает|как надо)|да,? получилось|всё как (?:и )?должно', re.I)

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
        text = personal_text(text)
        if len(text) < 16 or len(text) > 1000:
            return ''
        return 'failed' if NEGATIVE.search(text) else 'helped' if POSITIVE.search(text) else ''

    def learning_feedback(self, ev) -> None:
        scope, session = str(ev.get('scope') or ''), str(ev.get('session') or '')
        if scope == 'will' or scope not in self.learning_scopes('default'):
            return
        text = personal_text(str(ev.get('text') or ''))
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
                          [{'type': 'owner', 'ref': f'{session}:{turn_id}'}], text[:500],
                          'проверить правило и ограничения', now)
            replay = self.learning.db.execute(
                "SELECT 1 FROM learning_observations WHERE scope=? AND session=? AND turn_id=? AND kind='owner_feedback'",
                (scope, session, turn_id)).fetchone()
            if replay:
                return
            self.learning.observe(obs)
            previous = self.learning.db.execute('SELECT turn_id FROM learning_applications '
                'WHERE scope=? AND session=? AND turn_id<>? AND created>? ORDER BY created DESC LIMIT 1',
                (scope, session, turn_id, now - 1800)).fetchone()
            if previous:
                rows = list(self.learning.db.execute('SELECT lesson_id FROM learning_applications WHERE scope=? AND session=? AND turn_id=?',
                                                     (scope, session, previous[0])))

                if len(rows) == 1:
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
