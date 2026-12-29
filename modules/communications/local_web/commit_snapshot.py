"""Commit the exact snapshot without including the user's index or later edits."""
import os
import subprocess
import tempfile
from pathlib import Path

from ely.core.source_version import revision


def commit(root, files, message, expected):
    with tempfile.TemporaryDirectory(prefix='ely-index-') as raw:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(raw) / 'index'))
        def git(*args, input=None):
            return subprocess.run(['git', '--literal-pathspecs', *args], cwd=root,
                                  env=env, input=input, capture_output=True, text=True)
        resolved = git('rev-parse', '--verify', 'HEAD')
        head = resolved.stdout.strip() if resolved.returncode == 0 else ''
        base = ('read-tree', head) if head else ('read-tree', '--empty')
        for args in [base, ('add', '--', *files)]:
            got = git(*args)
            if got.returncode:
                return {'ok': False, 'output': got.stdout + got.stderr}
        if revision(root) != expected:
            return {'ok': False, 'status': 'stale', 'output': 'Исходники изменились при подготовке снимка'}
        tree = git('write-tree')
        if tree.returncode:
            return {'ok': False, 'output': tree.stderr}
        if head and tree.stdout.strip() == git('rev-parse', 'HEAD^{tree}').stdout.strip():
            return {'ok': False, 'output': 'В выбранных файлах нет изменений'}
        parents = ('-p', head) if head else ()
        saved = git('commit-tree', tree.stdout.strip(), *parents, input=message + '\n')
        if saved.returncode:
            return {'ok': False, 'output': saved.stderr}
        sha = saved.stdout.strip()
        moved = git('update-ref', 'HEAD', sha, head or '0' * len(sha))
        if moved.returncode:
            return {'ok': False, 'status': 'stale', 'output': moved.stderr}

        reset = subprocess.run(['git', '--literal-pathspecs', 'reset', '-q', sha, '--', *files],
                               cwd=root, capture_output=True, text=True)
        return {'ok': True, 'output': sha + ('\nIndex не обновлён: ' + reset.stderr if reset.returncode else '')}
