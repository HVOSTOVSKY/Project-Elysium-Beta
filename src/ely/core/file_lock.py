"""Provide nonblocking interprocess locks for state files."""

import errno
import os


def _windows_lock(stream, *, unlock):
    import msvcrt

    position = stream.tell()
    try:
        stream.seek(1 << 30)
        mode = msvcrt.LK_UNLCK if unlock else msvcrt.LK_NBLCK
        try:
            msvcrt.locking(stream.fileno(), mode, 1)
        except OSError as exc:
            if not unlock and exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise BlockingIOError("Profile already locked") from exc
            raise
    finally:
        stream.seek(position)


def acquire(stream):
    if os.name == "nt":
        _windows_lock(stream, unlock=False)
    else:
        import fcntl

        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


def release(stream):
    if os.name == "nt":
        _windows_lock(stream, unlock=True)
    else:
        import fcntl

        fcntl.flock(stream, fcntl.LOCK_UN)
