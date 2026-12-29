"""Save studio documents with interprocess version checks and atomic replacement."""

from __future__ import annotations

import errno
import math
import os
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def write_guard(folder: Path, *, wait: bool = True) -> Iterator[None]:
    """Allow one writer per directory. The OS releases the lock even after a crash."""
    if folder.is_symlink():
        raise ValueError("Ссылка вместо каталога проекта")
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder / ".studio.lock"
    if lock.is_symlink():
        raise ValueError("Недопустимый путь блокировки")
    with lock.open("a+b") as handle:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
            except OSError as error:
                if not wait and error.errno in (errno.EACCES, errno.EDEADLK, errno.EAGAIN):
                    raise BlockingIOError("Студия занята") from error
                raise
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield

def atomic_write(path: Path, contents: str | bytes) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Запись по ссылке запрещена")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".saving-") as tmp:
        source = Path(tmp) / "data"
        with source.open("wb") as stream:
            stream.write(contents.encode("utf-8") if isinstance(contents, str) else contents)
            stream.flush()
            os.fsync(stream.fileno())
        source.replace(path)

def revision(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("Неверная версия проекта")
    stamp = float(value)
    if not math.isfinite(stamp) or stamp < 0 or stamp > 253402300799:
        raise ValueError("Неверная версия проекта")
    return stamp

def next_revision(previous: float) -> float:
    return max(time.time(), previous + 0.001)
