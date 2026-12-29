"""Bind verification to the command result and source revision."""
from __future__ import annotations

import json
import re
import shutil
import sys
import tomllib
from pathlib import Path

from ely.core.process import run as run
from ely.core.source_version import revision


def diagnostics(output: str, root: Path | None = None) -> list[dict]:
    return [{'path': str((root / m[1].strip().removeprefix('--> ').strip()).resolve()) if root else m[1].strip().removeprefix('--> ').strip(),
             'line': int(m[2]), 'column': int(m[3] or 1), 'message': m[4]}
            for m in re.finditer(r'^(.+?):(\d+):(?:(\d+):)?\s*(.*)$', output, re.M)]

def check(path: Path, root: Path, cancel=None) -> dict:
    before = revision(root)
    suffix, commands = path.suffix.lower(), []
    if suffix == '.py':
        commands = [[sys.executable, '-m', 'ruff', 'check', '--output-format=concise', str(path)],
                    [sys.executable, '-m', 'py_compile', str(path)]]
    elif suffix in ('.js', '.mjs'):
        commands = [['node', '--check', str(path)]]
    elif suffix == '.rs':
        manifests = [p / 'Cargo.toml' for p in [path.parent, *path.parents] if p == root or root in p.parents]
        manifest = next((p for p in manifests if p.is_file()), None)
        if manifest:
            cargo = shutil.which('cargo') or str(Path.home() / '.cargo/bin/cargo')
            commands = [[cargo, 'check', '--manifest-path', str(manifest)]]
    if suffix in ('.json', '.toml'):
        commands = [[f'parse:{suffix}', str(path)]]
        try:
            (json.loads if suffix == '.json' else tomllib.loads)(path.read_text())
            got = {'ok': True, 'status': 'passed', 'exit_code': 0, 'output': 'Формат читается'}
        except (ValueError, OSError) as error:
            got = {'ok': False, 'status': 'failed', 'exit_code': 1, 'output': str(error)}
    elif commands:
        results = [run(argv, root, cancel=cancel) for argv in commands]
        got = dict(next((r for r in results if not r['ok']), results[-1]))
        got['output'] = '\n'.join(r['output'] for r in results)
    else:
        got = {'ok': False, 'status': 'unsupported', 'exit_code': None, 'output': 'Для этого типа проверки нет'}
    stale = before != revision(root)
    return {**got, 'ok': got['ok'] and not stale, 'status': 'stale' if stale else got['status'],
            'root': str(root), 'revision': before, 'command': commands, 'stale': stale,
            'diagnostics': diagnostics(str(got['output']), root)}
