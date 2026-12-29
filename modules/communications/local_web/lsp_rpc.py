"""Serialize LSP requests over stdio with a deadline that includes reading the frame."""
import json
import os
import selectors
import signal
import subprocess
import tempfile
import threading
import time


class Server:
    def __init__(self, command, root):
        self.lock, self.buffer, self.sequence, self.documents = threading.RLock(), b'', 0, {}
        self.errors = tempfile.TemporaryFile()  # noqa: SIM115 - The Server owner closes this handle in close()
        try:
            self.process = subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=self.errors, bufsize=0, start_new_session=True)
        except OSError:
            self.errors.close()
            raise
        os.set_blocking(self.process.stdin.fileno(), False)
        self.reader = selectors.DefaultSelector()
        self.reader.register(self.process.stdout, selectors.EVENT_READ)
        try:
            self.capabilities = self.request('initialize', {'processId': os.getpid(), 'rootUri': root.as_uri(),
                'initializationOptions': {'cargo': {'buildScripts': {'enable': False}}, 'procMacro': {'enable': False}, 'checkOnSave': False} if 'rust-analyzer' in command[0] else {},
                'workspaceFolders': [{'uri': root.as_uri(), 'name': root.name}],
                'capabilities': {'general': {'positionEncodings': ['utf-16']},
                    'workspace': {'configuration': True}, 'textDocument': {
                    'completion': {'completionItem': {'snippetSupport': False, 'documentationFormat': ['plaintext']}},
                    'hover': {'contentFormat': ['plaintext']},
                    'signatureHelp': {'signatureInformation': {'documentationFormat': ['plaintext']}}}}}).get('capabilities', {})
            self.send({'method': 'initialized', 'params': {}})
            self.send({'method': 'workspace/didChangeConfiguration', 'params': {'settings': {
                'python': {'analysis': {'autoSearchPaths': True, 'diagnosticMode': 'openFilesOnly'}},
                'rust-analyzer': {'checkOnSave': False, 'cargo': {'buildScripts': {'enable': False}},
                                  'procMacro': {'enable': False}}}}})
        except Exception:
            self.close()
            raise

    def send(self, message, deadline=None):
        deadline = deadline or time.monotonic() + 4
        body = json.dumps({'jsonrpc': '2.0', **message}, ensure_ascii=False).encode()
        payload = memoryview(f'Content-Length: {len(body)}\r\n\r\n'.encode() + body)
        with selectors.DefaultSelector() as writer:
            writer.register(self.process.stdin, selectors.EVENT_WRITE)
            while payload:
                left = deadline - time.monotonic()
                if left <= 0 or not writer.select(left):
                    raise TimeoutError('языковой сервер не читает запрос')
                try:
                    written = os.write(self.process.stdin.fileno(), payload)
                except BlockingIOError:
                    continue
                if not written:
                    raise OSError('канал языкового сервера закрыт')
                payload = payload[written:]
        self.process.stdin.flush()

    def receive(self, deadline):
        while True:
            if b'\r\n\r\n' in self.buffer:
                header, body = self.buffer.split(b'\r\n\r\n', 1)
                fields = dict(line.lower().split(b':', 1) for line in header.split(b'\r\n'))
                length = int(fields.get(b'content-length', b'0'))
                if not 0 < length <= 8_000_000:
                    raise ValueError('некорректный размер LSP-ответа')
                if len(body) >= length:
                    self.buffer = body[length:]
                    return json.loads(body[:length])
            left = deadline - time.monotonic()
            if left <= 0 or not self.reader.select(left):
                raise TimeoutError('языковой сервер не ответил вовремя')
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise OSError('языковой сервер завершился')
            self.buffer += chunk
            if len(self.buffer) > 8_100_000:
                raise ValueError('слишком большой LSP-ответ')

    def request(self, method, params, timeout=12):
        with self.lock:
            self.sequence += 1
            key = self.sequence
            deadline = time.monotonic() + timeout
            self.send({'id': key, 'method': method, 'params': params}, deadline)
            while True:
                message = self.receive(deadline)
                if 'method' in message and 'id' in message:

                    result = [None for _ in message.get('params', {}).get('items', [])] if message['method'] == 'workspace/configuration' else None
                    if message['method'] == 'workspace/applyEdit':
                        result = {'applied': False, 'failureReason': 'editor is read-only for server requests'}
                    self.send({'id': message['id'], 'result': result}, deadline)
                elif message.get('id') == key:
                    if message.get('error'):
                        raise ValueError(str(message['error'].get('message', 'ошибка LSP')))
                    return message.get('result')

    def update(self, path, language, text):
        uri = path.as_uri()
        version = self.documents.get(uri, 0) + 1
        self.documents[uri] = version
        if version == 1:
            self.send({'method': 'textDocument/didOpen', 'params': {'textDocument': {
                'uri': uri, 'languageId': language, 'version': version, 'text': text}}})
        else:
            self.send({'method': 'textDocument/didChange', 'params': {
                'textDocument': {'uri': uri, 'version': version}, 'contentChanges': [{'text': text}]}})

        if len(self.documents) > 24:
            old = next(iter(self.documents))
            self.send({'method': 'textDocument/didClose', 'params': {'textDocument': {'uri': old}}})
            self.documents.pop(old)

    def close(self):
        with self.lock:
            self._close()

    def _close(self):
        if self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()
            except ProcessLookupError:
                self.process.wait()
        self.reader.close()
        self.process.stdin.close()
        self.process.stdout.close()
        self.errors.close()
