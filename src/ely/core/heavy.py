"""Coordinate resource-intensive jobs."""

from __future__ import annotations

import contextlib
import errno
import json
import os
import stat
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TextIO

LOCK_NAME = "heavy.lock"

class Busy(RuntimeError):
    """Report the active job and its elapsed time when a resource is busy."""

def lock_path(home: Path | str) -> Path:
    return Path(home).expanduser() / LOCK_NAME

def open_lock(path: Path) -> TextIO:
    if path.is_symlink():
        raise ValueError("Ссылка вместо файла блокировки")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Некорректный файл блокировки")
        return os.fdopen(fd, "r+", encoding="utf-8", errors="replace")
    except BaseException:
        os.close(fd)
        raise

def try_lock(fh: TextIO, *, wait: bool = False) -> None:
    """Release the lock on close. Keep metadata readable on Windows."""
    if sys.platform == "win32":
        import msvcrt

        fh.seek(1 << 20)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise BlockingIOError from error
            raise
        finally:
            fh.seek(0)
    else:
        import fcntl

        fcntl.flock(fh, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))

def holder(home: Path | str) -> str:
    """Identify the lock holder. A read failure cannot establish that a resource is free."""
    path = lock_path(home)
    try:
        if not path.exists() and not path.is_symlink():
            return ""
        with open_lock(path) as fh:
            try:
                try_lock(fh)
            except BlockingIOError:
                return _describe(fh.read(65536))
            return ""
    except (OSError, ValueError) as error:
        return f"Не удалось проверить занятость ресурса. {error}"

def _describe(raw: str) -> str:
    try:
        data = json.loads(raw or "{}")
        if not isinstance(data, dict):
            return "тяжёлая задача"
        now = time.time()
        minutes = max(0, int((now - float(data.get("since", now))) // 60))
    except (ValueError, TypeError, OverflowError, RecursionError):
        return "тяжёлая задача"
    return f"{data.get('what') or 'тяжёлая задача'} (идёт {minutes} мин)"

@contextlib.contextmanager
def heavy_job(home: Path | str, what: str, *, keep_model: bool = False) -> Iterator[None]:
    """Hold the resource for the duration of a job or raise Busy with the reason."""
    path = lock_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open_lock(path) as fh:
        try:
            try_lock(fh)
        except BlockingIOError:
            raise Busy(_describe(fh.read(65536))) from None
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps({"what": what, "pid": os.getpid(), "since": time.time(),
                             "keep_model": keep_model}, ensure_ascii=False))
        fh.flush()
        try:
            yield
        finally:
            fh.seek(0)
            fh.truncate()
            fh.flush()
