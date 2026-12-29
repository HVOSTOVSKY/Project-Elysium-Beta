"""Report the desktop workshop revision, selected files and background checks."""
import ast
import subprocess
import sys

from ely.core.source_version import revision

from .code_checks import check, run
from .code_jobs import JOBS


class WorkshopActions:
    def ide_intelligence(self, data):
        path = self._inside(str(data.get('path') or ''))
        text, cursor, kind = data.get('text'), data.get('cursor', 0), data.get('kind', 'complete')
        if not isinstance(text, str) or len(text.encode()) > 512_000:
            raise ValueError('черновик должен быть текстом до 512 КБ')
        if kind not in ('auto', 'complete', 'signature', 'hover', 'definition'):
            raise ValueError('неизвестная операция редактора')
        from .code_intelligence import query
        return query(self._root_of(path), path, text, cursor, kind, self.ide_roots())

    def ide_syntax(self, data):
        path = self._inside(str(data.get('path') or ''))
        text = data.get('text')
        if not isinstance(text, str) or len(text.encode()) > 512_000:
            raise ValueError('черновик должен быть текстом до 512 КБ')
        from .draft_syntax import check
        return check(path, text)

    def ide_symbols(self, data):
        root = self._inside(str(data.get('root') or ''))
        needle = str(data.get('query') or '').strip()
        if not needle.isidentifier() or len(needle) < 2:
            raise ValueError('нужно имя символа Python')
        from ely.core.source_version import SKIP
        items, errors, scanned = [], [], 0
        for path in sorted(root.rglob('*.py')):
            if path.is_symlink() or any(p in SKIP or p.startswith('.') for p in path.relative_to(root).parts):
                continue
            if scanned >= 800:
                errors.append('показаны первые 800 файлов')
                break
            scanned += 1
            try:
                if path.stat().st_size > 400000:
                    errors.append(str(path) + ': слишком большой файл')
                    continue
                tree = ast.parse(path.read_text())
            except (OSError, SyntaxError, UnicodeError) as error:
                errors.append(str(error))
                continue
            for node in ast.walk(tree):
                definition = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == needle
                usage = (isinstance(node, ast.Name) and node.id == needle) or (isinstance(node, ast.Attribute) and node.attr == needle)
                if definition or usage:
                    items.append({'path': str(path), 'line': node.lineno, 'kind': 'definition' if definition else 'usage',
                                  'message': needle})
        return {'items': sorted(items, key=lambda r: (r['path'], r['line'])), 'complete': not errors, 'errors': errors}

    def ide_context(self, data):
        file = self.ide_file(str(data.get('path') or ''))
        lines = file['text'].splitlines()
        start, end = int(data.get('start_line') or 1), int(data.get('end_line') or min(len(lines), 200))
        if start < 1 or end < start or end > len(lines) or end - start > 400:
            raise ValueError('выдели от одной до 400 существующих строк')
        return {**file, 'start_line': start, 'end_line': end, 'prompt':
                f"Разбери код в рабочей копии {file['root']}, версия {file['revision']}, "
                f"файл {file['path']}, строки {start}–{end}. Перед правкой перечитай актуальную версию.\n"
                + '\n'.join(lines[start - 1:end])}

    def ide_run(self, data):
        path = self._inside(str(data.get('path') or ''))
        root, operation = self._root_of(path), data.get('operation', 'check')
        if operation not in ('check', 'test'):
            raise ValueError('неизвестная проверка')
        if operation == 'test' and (path.suffix != '.py' or not path.name.startswith('test_')):
            raise ValueError('нужен файл test_*.py')
        return JOBS.start(lambda stop: check(path, root, cancel=stop) if operation == 'check'
                          else self._source_test(path, root, stop))

    def ide_job(self, key):
        return JOBS.get(key)

    def ide_cancel(self, data):
        return JOBS.cancel(str(data.get('id') or ''))

    def _source_test(self, path, root, stop=None):
        before = revision(root)
        tree = ast.parse(path.read_text())

        script = any(isinstance(n, ast.If) and '__name__' in ast.unparse(n.test) for n in tree.body)
        command = [sys.executable, str(path)] if script else [sys.executable, '-m', 'pytest', '-q', str(path)]
        got = run(command, root, timeout=600, cancel=stop)
        stale = before != revision(root)
        return {**got, 'ok': got['ok'] and not stale, 'status': 'stale' if stale else got['status'],
                'root': str(root), 'revision': before, 'command': command, 'stale': stale}

    def ide_commit(self, data):
        base = self._inside(str(data.get('root') or ''))
        files, message = data.get('files'), str(data.get('message') or '').strip()
        if not isinstance(files, list) or not files or not message:
            return {'ok': False, 'output': 'Выбери файлы и сообщение коммита'}
        selected = []
        for name in files:
            path = self._inside(str(base / str(name)), must_exist=False)
            if base not in path.parents or path.is_dir() or '.git' in path.relative_to(base).parts:
                raise ValueError('выбран путь вне репозитория или не файл')
            selected.append(str(path.relative_to(base)))
        top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=base, capture_output=True, text=True)
        if top.returncode or top.stdout.strip() != str(base):
            raise ValueError('открой корень репозитория')
        if data.get('revision') != revision(base):
            return {'ok': False, 'status': 'stale', 'output': 'Исходники изменились — обнови выбор файлов'}
        from .commit_snapshot import commit
        return commit(base, selected, message, data['revision'])
