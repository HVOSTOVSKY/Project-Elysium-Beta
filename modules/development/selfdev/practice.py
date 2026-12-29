'Elysium'
from __future__ import annotations

import difflib
import hashlib
import json
import subprocess
import time
from typing import TYPE_CHECKING, Any

from ely.core.personal import owner_scopes
from ely.core.scope import current_role, current_scope, current_session
from ely.core.store import is_game_session
from ely.kernel import Risk, tool

CASES = {
    'dedupe': ('solve(xs): удалить дубли строк/целых, сохраняя порядок первого появления.',
               'def solve(xs):\n    return sorted(set(xs))\n'),
    'api': ('solve(x): вернуть {"ok": bool}; True только для объекта с непустым после strip строковым name.',
            'def solve(x):\n    return {"ok": bool(x["name"])}\n'),
    'sqlite': ('solve(db, items): записать имена в предоставленную SQLite-таблицу names(name TEXT UNIQUE). '
               'db.execute/db.executemany; записи только с параметрами. Проверяется содержимое БД, return игнорируется.',
               'def solve(db, items):\n    pass\n'),
}
INPUTS = {
    'dedupe': ([[2, 1, 2], [], ['а', 'б', 'а']], [[-1, 3, -1, 0], ['猫', '', '猫', 'э'], [4, 4, 4]]),
    'api': ([None, {}, {'name': 'Элиза'}, {'name': ' '}],
            [[], True, {'name': 42}, {'name': '\t'}, {'name': '猫'}, {'name': ''}]),
    'sqlite': ([['б', 'а', 'б'], [], ["O'Reilly"]],
               [["'); DROP TABLE names;--", 'я', 'я'], ['猫', '', 'ё'], ['one', 'two', 'one']]),
}

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

def exercise(case):
    contract, starter = CASES[case]
    return {'case': case, 'contract': contract, 'starter': starter,
            'instruction': 'Верни код solve; training, затем transfer того же кода. Только фиксированное упражнение.'}

def evaluate(case, code, phase, runner):
    if case not in CASES or phase not in ('training', 'transfer') or not code or len(code) > 16000:
        return {'status': 'inconclusive', 'reason': 'неверное упражнение, фаза или размер кода'}
    inputs = INPUTS[case][phase == 'transfer']
    expected = ([list(dict.fromkeys(x)) for x in inputs] if case == 'dedupe' else
                [{'ok': isinstance(x, dict) and isinstance(x.get('name'), str) and bool(x['name'].strip())}
                 for x in inputs] if case == 'api' else [sorted(set(x)) for x in inputs])
    evidence = {'type': 'checker', 'checker': f'coding-{case}-{phase}-v1', 'phase': phase,
                'code_hash': digest(code), 'input_hash': digest(inputs),
                'diff_lines': sum(line[:1] in ('+', '-') for line in difflib.ndiff(CASES[case][1].splitlines(), code.splitlines()))}
    start = time.monotonic()
    status, regressions = 'inconclusive', 0
    try:
        if case == 'sqlite':
            from .sqlite_practice import controlled
            code = controlled(code)
        result = runner(code, inputs)
        if result is not None:
            evidence['rc'] = result.returncode
            actual = json.loads(result.stdout)
            valid = isinstance(actual, list) and len(actual) == len(expected)
            regressions = (sum(digest(a) != digest(b) for a, b in zip(actual, expected, strict=True)) if valid else len(expected))
            status = 'validated' if valid and not regressions and result.returncode == 0 else 'failed'
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        status, regressions = 'failed', len(expected)
        evidence['reason'] = type(error).__name__
    evidence.update(seconds=round(time.monotonic() - start, 3), regressions=regressions)
    return {'status': status, 'evidence': evidence}

class PracticeMixin:
    if TYPE_CHECKING:
        from ely.kernel import Context
        app: Any
        ctx: Context | None

    @tool("Run a coding exercise (dedupe, api or sqlite). Distinguish training from transfer and "
          "report measured results.", risk=Risk.SAFE)
    def coding_practice(self, case: str, code: str = '', phase: str = 'training') -> str:
        scope, session = current_scope(), current_session()
        internal = scope == 'will' and session.startswith(('will-', 'selfdev-'))
        if current_role() != 'admin' or is_game_session(session) or not (scope in owner_scopes(self.app) or internal):
            return json.dumps({'status': 'inconclusive', 'reason': 'только личная практика владельца'}, ensure_ascii=False)
        if case not in CASES:
            return json.dumps({'cases': list(CASES)}, ensure_ascii=False)
        if not code:
            return json.dumps(exercise(case), ensure_ascii=False)
        entry = self.app.registry.plugins.get('memory')
        memory = getattr(entry, 'instance', None)
        if phase == 'transfer':
            trained = memory is not None and memory.learning.coding_trained(
                scope, f'coding-{case}-training-v1', digest(code))
            if not trained:
                return json.dumps({'status': 'inconclusive', 'reason': 'сначала training того же кода'})
        entry = self.app.registry.plugins.get('sandbox')
        runner = getattr(getattr(entry, 'instance', None), 'practice_execute', lambda *args: None)
        outcome = evaluate(case, code, phase, runner)
        if 'evidence' in outcome:
            ctx = self.ctx
            if ctx is not None:
                ctx.bus.emit('learning.checked', scope=scope, session=session,
                                  status=outcome['status'], evidence=outcome['evidence'])
        return json.dumps(outcome, ensure_ascii=False)
