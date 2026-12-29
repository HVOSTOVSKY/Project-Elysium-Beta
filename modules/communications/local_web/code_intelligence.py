'Elysium'
import atexit
import re
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .lsp_rpc import Server

LANGUAGES = {'.py': 'python', '.rs': 'rust', '.js': 'javascript', '.jsx': 'javascriptreact',
             '.mjs': 'javascript', '.cjs': 'javascript', '.ts': 'typescript', '.tsx': 'typescriptreact',
             '.html': 'html', '.htm': 'html', '.css': 'css', '.scss': 'scss', '.json': 'json'}

def server_command(language):
    binary = {'python': 'pyright-langserver', 'rust': 'rust-analyzer', 'html': 'vscode-html-language-server',
              'css': 'vscode-css-language-server', 'scss': 'vscode-css-language-server',
              'json': 'vscode-json-language-server'}.get(language, 'typescript-language-server')
    candidates = [Path.home() / '.local/share/elysium/code-intelligence/node_modules/.bin' / binary]
    if binary == 'rust-analyzer':
        candidates.insert(0, Path.home() / '.cargo/bin/rust-analyzer')
    found = next((str(p) for p in candidates if p.is_file()), shutil.which(binary))
    return ([found] if language == 'rust' else [found, '--stdio']) if found else None

def position(text, cursor):
    raw = text.encode()
    if not isinstance(cursor, int) or not 0 <= cursor <= len(raw):
        raise ValueError('курсор вне текста')
    try:
        prefix = raw[:cursor].decode()
    except UnicodeError as error:
        raise ValueError('курсор внутри символа UTF-8') from error
    return {'line': prefix.count('\n'), 'character': len(prefix.rsplit('\n', 1)[-1].encode('utf-16-le')) // 2}

def byte_offset(text, pos):
    lines = text.split('\n')
    line, units = int(pos['line']), int(pos['character'])
    if line < 0 or line >= len(lines) or units < 0:
        raise ValueError('диапазон сервера вне текста')
    part = lines[line].encode('utf-16-le')
    if units * 2 > len(part):
        raise ValueError('столбец сервера вне строки')
    prefix = part[:units * 2].decode('utf-16-le')
    return len(('\n'.join(lines[:line]) + ('\n' if line else '') + prefix).encode())

def plain(value):
    if isinstance(value, list):
        return '\n'.join(plain(v) for v in value)
    return str(value.get('value', '')) if isinstance(value, dict) else str(value or '')

def completion(item, text, cursor, defaults):
    prefix = text.encode()[:cursor].decode()
    word = re.search(r'[\w$]*$', prefix)[0]
    edit = item.get('textEdit') or {}
    region = edit.get('range') or edit.get('replace') or defaults.get('editRange')
    if region and 'replace' in region:
        region = region['replace']
    start, end = (byte_offset(text, region['start']), byte_offset(text, region['end'])) if region else (cursor - len(word.encode()), cursor)
    inserted = edit.get('newText', item.get('textEditText', item.get('insertText', item['label'])))
    if item.get('insertTextFormat', defaults.get('insertTextFormat', 1)) == 2:

        inserted = re.sub(r'\$\{\d+:([^}]*)\}', r'\1', inserted)
        inserted = re.sub(r'\$\d+|\$\{\d+\}', '', inserted)
    edits = [(start, end, inserted)]
    edits += [(byte_offset(text, e['range']['start']), byte_offset(text, e['range']['end']), e['newText'])
              for e in item.get('additionalTextEdits', [])]
    edits.sort(key=lambda e: (e[0], e[1]))
    if any(a[1] > b[0] for a, b in zip(edits, edits[1:], strict=False)):
        raise ValueError('пересекающиеся дополнения сервера')
    raw = text.encode()
    lo, hi = edits[0][0], max(e[1] for e in edits)
    changed = raw[lo:hi]
    for a, b, value in reversed(edits):
        changed = changed[:a-lo] + value.encode() + changed[b-lo:]
    return {'label': item['label'], 'detail': str(item.get('detail') or item.get('labelDetails', {}).get('description') or ''),
            'documentation': plain(item.get('documentation'))[:2000], 'start': lo, 'end': hi, 'text': changed.decode()}

class Servers:
    def __init__(self):
        self.lock, self.values = threading.RLock(), {}

    def get(self, root, language):
        with self.lock:
            key, now = (root, language), time.monotonic()
            for old, (server, touched) in list(self.values.items()):
                if now - touched > 300 or server.process.poll() is not None:
                    server.close()
                    self.values.pop(old)
            if key not in self.values:
                if len(self.values) >= 3:
                    old = min(self.values, key=lambda k: self.values[k][1])
                    self.values.pop(old)[0].close()
                command = server_command(language)
                if not command:
                    raise FileNotFoundError('Языковой сервер не установлен: tools/setup_code_intelligence.py')
                self.values[key] = (Server(command, root), now)
            server = self.values[key][0]
            self.values[key] = (server, now)
            return server

    def discard(self, root, language, expected):
        with self.lock:
            key = (root, language)
            row = self.values.get(key)
            if row and row[0] is expected:
                self.values.pop(key)
                row[0].close()

    def close(self):
        with self.lock:
            for server, _ in self.values.values():
                server.close()
            self.values.clear()

SERVERS = Servers()
atexit.register(SERVERS.close)

def query(root, path, text, cursor, kind, allowed):
    pos = position(text, cursor)
    language = LANGUAGES.get(path.suffix.lower())
    if not language:
        return {'status': 'unsupported', 'detail': 'Для этого языка сервер не настроен'}
    result = {'status': 'ready', 'items': [], 'hint': '', 'targets': []}
    server = None
    try:
        deadline = time.monotonic() + 20
        server = SERVERS.get(root, language)
        def rpc(method, data):
            return server.request(method, data, timeout=max(.01, deadline - time.monotonic()))
        with server.lock:
            server.update(path, language, text)
            params = {'textDocument': {'uri': path.as_uri()}, 'position': pos}
            if kind in ('auto', 'complete'):
                prefix = text.encode()[:cursor].decode()
                if kind == 'complete' or re.search(r'(\w{2,}|\.)$', prefix):
                    got = rpc('textDocument/completion', {**params, 'context': {'triggerKind': 1}}) or []
                    defaults = got.get('itemDefaults', {}) if isinstance(got, dict) else {}
                    rows = got.get('items', []) if isinstance(got, dict) else got
                    word = re.search(r'[\w$]*$', prefix)[0].casefold()
                    rows = [r for r in rows if not word or str(r.get('filterText', r.get('label', ''))).casefold().startswith(word)]
                    rows.sort(key=lambda r: str(r.get('sortText', r.get('label', ''))))
                    result['items'] = [completion(row, text, cursor, defaults) for row in rows[:50]]
            if kind in ('auto', 'signature') and server.capabilities.get('signatureHelpProvider'):
                got = rpc('textDocument/signatureHelp', params) or {}
                result['hint'] = '\n'.join(s['label'] + '\n' + plain(s.get('documentation')) for s in got.get('signatures', [])[:3])[:3000]
            if kind == 'hover':
                result['hint'] = plain((rpc('textDocument/hover', params) or {}).get('contents'))[:3000]
            if kind == 'definition':
                got = rpc('textDocument/definition', params) or []
                for row in got if isinstance(got, list) else [got]:
                    uri = urlsplit(row.get('targetUri', row.get('uri', '')))
                    target = Path(unquote(uri.path)).resolve()
                    if uri.scheme != 'file' or not any(target == r or r in target.parents for r in allowed):
                        continue
                    start = row.get('targetSelectionRange', row.get('range', {})).get('start', {})
                    result['targets'].append({'path': str(target), 'line': start.get('line', 0) + 1,
                                              'column': start.get('character', 0) + 1,
                                              'offset': byte_offset(text if target == path else target.read_text(), start)})
    except (OSError, ValueError, TimeoutError, KeyError, UnicodeError) as error:
        SERVERS.discard(root, language, server)
        return {'status': 'unavailable', 'detail': str(error)[:500]}
    return result
