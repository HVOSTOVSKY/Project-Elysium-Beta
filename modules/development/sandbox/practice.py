"""Expose exercise inputs while keeping checks and expected answers private."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from . import jail


class PracticeRunner:
    def practice_execute(self, code, inputs):
        if jail.unavailable():
            return None

        with tempfile.TemporaryDirectory(prefix='practice-', dir=self.root) as raw:
            root = Path(raw)
            (root / 'candidate.py').write_text(code, encoding='utf-8')
            (root / 'inputs.json').write_text(json.dumps(inputs, ensure_ascii=False), encoding='utf-8')
            (root / 'driver.py').write_text(
                'import json, runpy\n'
                'solve = runpy.run_path("/work/candidate.py")["solve"]\n'
                'with open("/work/inputs.json") as stream: inputs = json.load(stream)\n'
                'print(json.dumps([solve(x) for x in inputs], ensure_ascii=False))\n', encoding='utf-8')
            return jail.run([sys.executable, '-I', '/work/driver.py'], root, timeout=10)
