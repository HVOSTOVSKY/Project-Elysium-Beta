"""Log unexpected exceptions without flooding the journal."""

from __future__ import annotations

import logging
import threading
from collections import Counter

_SEEN: Counter[str] = Counter()
_LOCK = threading.Lock()
_LOUD = {1, 10, 100, 1000}


def warn(log: logging.Logger, msg: str, *args, **kw) -> None:

    with _LOCK:
        _SEEN[msg] += 1
        times = _SEEN[msg]
    if times in _LOUD:
        suffix = "" if times == 1 else f" (повтор №{times})"
        log.warning(msg + suffix, *args, **kw)
    else:
        log.debug(msg, *args, **kw)


def seen() -> dict[str, int]:

    with _LOCK:
        return dict(_SEEN)
