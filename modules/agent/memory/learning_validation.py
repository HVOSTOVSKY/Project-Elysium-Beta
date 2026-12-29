'Elysium'
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import TYPE_CHECKING

from ely.core.learning import Outcome
from ely.core.scope import current_session
from ely.kernel import hook
from ely.kernel.turnctx import get_turn_id

from .learning_checks import artifact_check, delivery_check


class LearningValidation:
    if TYPE_CHECKING:
        from .learning import Learning
        learning: Learning
        _learning_turns: dict[str, tuple[str, str]]

    def _checked_observation(self, scope: str, session: str, kind: str, status: str, evidence: dict,
                             *, turn_id: str = "") -> None:
        tracked = self._learning_turns.get(session)
        if not tracked or tracked[0] != scope or status not in ('validated', 'failed', 'inconclusive'):
            return
        if turn_id and turn_id != tracked[1]:
            return
        digest = hashlib.sha256(json.dumps([tracked[1], kind, status, evidence], sort_keys=True).encode()).hexdigest()
        self.learning.observe(Outcome(digest, scope, session, tracked[1], None, kind, status,
            [evidence], f"{kind}: {status}, {evidence.get('checker', '')}",
            'проверка узкого результата; произвольный урок требует оценки', time.time()))

    @hook('media.ready', priority=95, blocking=True)
    def learning_media(self, ev) -> None:
        scope = str(ev.get('scope') or '')
        session = str(ev.get('session') or current_session())
        tracked = self._learning_turns.get(session)
        if not scope or not tracked or tracked[0] != scope:
            return
        if any(t and t != tracked[1] for t in (ev.get("turn_id"), get_turn_id())):
            return
        raw_paths = ev.get("paths")
        if not isinstance(raw_paths, (list, tuple)) or not raw_paths:
            return
        home = getattr(getattr(self, "ctx", None), "home", Path.cwd())
        if not all(isinstance(raw, (str, Path)) and raw for raw in raw_paths[:10]):
            return
        paths = [home / Path(raw).expanduser() for raw in raw_paths[:10]]
        for path in paths[:4]:
            status, evidence = artifact_check(path, path.suffix.lower().lstrip('.'))
            self._checked_observation(scope, session, 'artifact', status, evidence, turn_id=tracked[1])
        if len(raw_paths) > 10:
            status, evidence = 'failed', {'checker': 'delivery-scope-v1', 'reason': 'более 10 файлов'}
        else:
            status, evidence = delivery_check(scope, paths, ev.get('receipts') or [])
        self._checked_observation(scope, session, 'delivery', status, evidence, turn_id=tracked[1])

    @hook('learning.checked', priority=50, blocking=True)
    def learning_checked(self, ev) -> None:
        evidence = ev.get('evidence') or {}

        coding = {f'coding-{case}-{phase}-v1' for case in ('dedupe', 'api', 'sqlite')
                  for phase in ('training', 'transfer')}
        checker = evidence.get('checker')
        if checker != 'json-roundtrip-v1' and checker not in coding:
            return
        self._checked_observation(str(ev.get('scope') or ''), str(ev.get('session') or ''),
                                  'coding' if checker in coding else 'sandbox', str(ev.get('status') or ''), evidence)
