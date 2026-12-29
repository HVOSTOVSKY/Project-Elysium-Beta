'Elysium'
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

from ely.core.scope import current_role, current_scope, current_session
from ely.core.store import is_game_session
from ely.kernel import Risk, tool

from . import jail

CONTROL = 'json-roundtrip-v1'
INPUTS = [None, False, 0, 'Элиза 🪻', {'items': [1, 'два'], 'empty': []}]

def run_control(name: str, runner) -> tuple[str, dict]:
    proof = {'type': 'checker', 'checker': name,
             'criterion': 'JSON roundtrip сохраняет фиксированные типы, Unicode и вложенность'}
    if name != CONTROL:
        return 'inconclusive', {**proof, 'reason': 'нет доверенного контрольного набора'}
    code = ('import json\nvalues = ' + repr(INPUTS) + '\n'
            'print(json.dumps([json.loads(json.dumps(v, ensure_ascii=False)) for v in values], ensure_ascii=False))\n')
    try:
        result = runner(code)
        actual = json.loads(result.stdout)

        ok = result.returncode == 0 and json.dumps(actual, ensure_ascii=False, sort_keys=True) == json.dumps(INPUTS, ensure_ascii=False, sort_keys=True)
        return ('validated' if ok else 'failed'), {**proof, 'expected': INPUTS, 'actual': actual, 'rc': result.returncode}
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        return 'failed', {**proof, 'reason': type(error).__name__}

class ControlProbe:
    if TYPE_CHECKING:
        from pathlib import Path

        from ely.kernel import Context
        ctx: Context | None
        root: Path
        _run_dir: Callable[[], Path]

    @tool("Run the fixed json-roundtrip-v1 sandbox probe for types, Unicode and nested structures. "
          "It does not validate arbitrary code.", risk=Risk.SAFE)
    def sandbox_probe(self, check: str = CONTROL) -> str:
        if current_role() != 'admin' or is_game_session(current_session()):
            return 'Контрольные занятия доступны владельцу вне игры.'
        trouble = jail.unavailable()
        if trouble:
            return f'ПЕСОЧНИЦА НЕДОСТУПНА: {trouble}'

        def runner(code):
            run_dir = self._run_dir()
            script = run_dir / 'control.py'
            script.write_text(code, encoding='utf-8')
            inside = f'{jail.INSIDE}/{run_dir.relative_to(self.root)}/control.py'
            return jail.run([sys.executable, '-I', inside], self.root, timeout=10)

        status, evidence = run_control(check, runner)
        ctx = self.ctx
        if ctx is not None:
            ctx.bus.emit('learning.checked', scope=current_scope(), session=current_session(),
                              status=status, evidence=evidence)
        return json.dumps({'status': status, 'evidence': evidence}, ensure_ascii=False)
