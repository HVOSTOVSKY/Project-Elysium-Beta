"""Run commands with deadlines, cancellation and bounded output using the standard library."""
from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import Event

_cancel: ContextVar[Event | None] = ContextVar('process_cancel', default=None)


@contextmanager
def cancellation(event):
    token = _cancel.set(event)
    try:
        yield
    finally:
        _cancel.reset(token)


def run(argv: list[str], root: Path, timeout: int = 120, cancel=None) -> dict:
    cancel = cancel if cancel is not None else _cancel.get()
    started = time.monotonic()
    if cancel is not None and cancel.is_set():
        return {'ok': False, 'status': 'cancelled', 'exit_code': None, 'output': ''}
    try:
        with tempfile.TemporaryFile() as output:
            groups = hasattr(os, "killpg")
            proc = subprocess.Popen(argv, cwd=root, stdout=output, stderr=output, start_new_session=groups)
            status = ''
            while proc.poll() is None:
                if (cancel is not None and cancel.is_set()) or time.monotonic() - started >= timeout:
                    status = 'cancelled' if cancel is not None and cancel.is_set() else 'timeout'
                    try:
                        if groups:
                            os.killpg(proc.pid, signal.SIGTERM)
                        else:
                            proc.terminate()
                        try:
                            proc.wait(timeout=.8)
                        except subprocess.TimeoutExpired:
                            if groups:
                                os.killpg(proc.pid, signal.SIGKILL)
                            else:
                                proc.kill()
                    except ProcessLookupError:
                        pass
                    proc.wait()
                    break
                time.sleep(.05)
            output.seek(0, 2)
            output.seek(max(0, output.tell() - 20000))
            text = output.read().decode('utf-8', errors='replace')
            return {'ok': not status and proc.returncode == 0, 'status': status or ('passed' if proc.returncode == 0 else 'failed'),
                    'exit_code': proc.returncode, 'output': text, 'seconds': round(time.monotonic() - started, 3)}
    except OSError as error:
        return {'ok': False, 'status': 'unavailable', 'exit_code': None, 'output': str(error),
                'seconds': round(time.monotonic() - started, 3)}
