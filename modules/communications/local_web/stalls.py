'Elysium'
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

SLOW_ANSWER = 5.0
FROZEN = 5.0

def timed(handler: Callable[[], object], log: logging.Logger, method: str, path: str) -> None:
    """Run the response handler and log durations above SLOW_ANSWER."""
    start = time.monotonic()
    try:
        handler()
    finally:
        spent = time.monotonic() - start
        if spent >= SLOW_ANSWER:
            log.warning("webui: медленный ответ %.1f с: %s %s", spent, method, path.split("?")[0][:120])

def pressure() -> str:
    """Summarize memory and disk pressure over the last ten seconds."""
    parts = []
    for name, word in (("memory", "память"), ("io", "диск"), ("cpu", "процессор")):
        try:
            line = Path(f"/proc/pressure/{name}").read_text().splitlines()[0]
            avg = float(line.split("avg10=")[1].split()[0])
        except (OSError, IndexError, ValueError):
            continue
        parts.append(f"{word} {avg:.0f}%")
    return ", ".join(parts) or "PSI недоступен"

_WATCHING = threading.Event()

def watch(log: logging.Logger, stop: threading.Event | None = None, tick: float = 1.0) -> None:

    if stop is None and _WATCHING.is_set():
        return
    _WATCHING.set()
    pause = stop or threading.Event()

    def run() -> None:
        last = time.monotonic()
        while not pause.wait(tick):
            now = time.monotonic()
            if now - last - tick >= FROZEN:
                log.warning("демон замирал на %.1f с (давление: %s)", now - last - tick, pressure())
            last = now
    threading.Thread(target=run, name="stall-watch", daemon=True).start()
