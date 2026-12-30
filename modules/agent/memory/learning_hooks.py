'Elysium'
from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ely.app import App
    from ely.core.store import Store

    from .learning import Learning

from ely.core.learning import Outcome
from ely.core.scope import current_role, current_scope, current_session
from ely.core.store import is_game_session
from ely.i18n import pack, profile_locale
from ely.kernel import Risk, hook, tool

from . import lesson_chat
from .learning_validation import LearningValidation


class LearningHooks(LearningValidation):
    if TYPE_CHECKING:
        app: App | None
        store: Store
        learning: Learning
        _learning_turns: dict[str, tuple[str, str]]
        learning_scopes: Callable[[str], tuple[str, ...]]
        learning_feedback: Callable[..., None]

    @tool("Propose a reusable lesson with trigger, rule, limits and supporting evidence IDs. Do "
          "not generalize from speculation.", risk=Risk.WRITE)
    def lesson_propose(self, trigger: str, rule: str, limits: str, evidence_ids: list[str]) -> str:
        if current_role() != 'admin' or is_game_session(current_session()):
            return 'Уроки предлагает только владелец и его внутренний исследователь.'
        try:
            lid = self.learning.propose(current_scope(), trigger, rule, limits, evidence_ids)
        except ValueError as error:
            return str(error)
        return f'Урок #{lid} сохранён как candidate. Решение хозяина: /lesson accept {lid} или /lesson reject {lid}.'

    @tool("Show learning progress and pending lesson decisions.", risk=Risk.SAFE)
    def learning_status(self) -> dict:
        if current_role() != 'admin' or is_game_session(current_session()):
            return {'error': 'только владелец'}
        scope = current_scope()
        return {'observations': self.learning.pending(scope), 'lessons': [dict(r) for r in self.store.db.execute(
            'SELECT id,trigger,rule,limits,status,version FROM learning_lessons WHERE scope=? '
            'ORDER BY updated DESC LIMIT 12', (scope,))]}

    @hook('turn.start', priority=3)
    def learning_start(self, ev) -> None:
        scope, session = str(ev.get('scope') or ''), str(ev.get('session') or '')
        if is_game_session(session) or not scope:
            return
        local_admin = ev.get("role") == "admin"
        if not local_admin and scope != lesson_chat.linked(getattr(self, "app", None)):
            return
        text, turn_id = str(ev.get('text') or ''), str(ev.get('turn_id') or '')
        command = re.fullmatch(r'/lesson (accept|reject) ([1-9][0-9]{0,17})', text.strip())
        correction = re.fullmatch(r'/lesson feedback (\S+) (helped|failed)', text.strip())
        if local_admin and (command or correction):
            cfg = getattr(getattr(self, 'ctx', None), 'cfg', None)
            labels = pack(profile_locale(cfg) if cfg else 'ru')['ui']
            source = f'{session}:{turn_id}'
            if command:
                ok = lesson_chat.review(self, scope, int(command[2]), command[1] == 'accept', source)
            else:
                assert correction is not None
                ok = lesson_chat.feedback(self, scope, correction[1], correction[2], source)
            ev.data['reply'] = labels['lesson_saved' if ok else 'lesson_missing']
            ev.cancel(ev.data['reply'])
            return
        if local_admin:
            self.learning_feedback(ev)
        self._learning_turns[session] = (scope, turn_id)

        if len(self._learning_turns) > 128:
            self._learning_turns.pop(next(iter(self._learning_turns)))

    @hook('model.used', priority=50)
    def learning_used(self, ev) -> None:
        scope, session = str(ev.get('scope') or ''), str(ev.get('session') or '')
        tracked = self._learning_turns.get(session)
        if not tracked or tracked != (scope, str(ev.get('turn_id') or '')):
            return
        for lesson_id in getattr(self, '_learning_selected', {}).pop((scope, session), []):
            self.learning.application(lesson_id, scope, tracked[1],
                                      allowed_scopes=self.learning_scopes(scope), session=session)

    @hook('tool.post', priority=95)
    def learning_tool(self, ev) -> None:
        session, scope = str(ev.get('session') or ''), str(ev.get('scope') or '')
        tracked = self._learning_turns.get(session)
        if not tracked or tracked[0] != scope or (ev.get('turn_id') and ev.get('turn_id') != tracked[1]):
            return
        name, result = str(ev.get('tool') or ''), str(ev.get('result') or '')
        if name in ('lesson_propose', 'learning_status', 'recall'):
            return

        digest = hashlib.sha256(f'{tracked[1]}:{name}:{result}'.encode()).hexdigest()[:24]
        evidence = [{'type': 'journal', 'ref': f'{session}:{tracked[1]}', 'tool': name, 'digest': digest}]
        if name in ('skill_load', 'skill_feedback'):
            entry = getattr(getattr(self, 'app', None), 'registry', None)
            plug = getattr(entry.plugins.get('skills'), 'instance', None) if entry else None
            args = ev.get('args') or {}
            skill = plug.find(str(args.get('name') or '')) if plug else None
            if skill:
                evidence.append({'type': 'skill-version', 'name': skill.name, 'stage': skill.stage,
                                 'version': hashlib.sha256(skill.path.read_bytes()).hexdigest()[:24],
                                 'assessment': 'model' if name == 'skill_feedback' else 'loaded'})
        failed = not ev.get('ok')
        if name in ('sandbox_run', 'sandbox_test'):

            header = re.split(r'--- (?:stdout|stderr) ---', result, maxsplit=1)[0]
            failed = failed or result.startswith(('ТАЙМАУТ:', 'ОШИБКА', 'ПЕСОЧНИЦА НЕДОСТУПНА:')) or bool(
                re.search(r'^\[(?:код возврата [1-9]\d*|убит:)[^\]]*\]', header, re.M))

        self.learning.observe(Outcome(digest, scope, session, tracked[1], None, 'tool',
            'failed' if failed else 'observed',
            evidence,
            f'{name}: вызов завершён' if not failed else f'{name}: ошибка вызова',
            'проверить результат независимо от самоотчёта', time.time()))

    @hook('turn.end', priority=96)
    def learning_end(self, ev) -> None:
        session = str(ev.get('session') or '')
        tracked = self._learning_turns.get(session)
        if tracked and (not ev.get('turn_id') or ev.get('turn_id') == tracked[1]):
            self._learning_turns.pop(session, None)
            getattr(self, '_learning_selected', {}).pop((tracked[0], session), None)

    @hook('turn.closed', priority=96)
    def learning_closed(self, ev) -> None:
        self.learning_end(ev)
