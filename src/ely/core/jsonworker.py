"""Exchange newline-delimited JSON with a worker running its own Python interpreter."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from collections.abc import Callable


class WorkerError(RuntimeError):
    pass


class JsonWorker:
    def __init__(
        self,
        argv: Callable[[], list[str]],
        title: str,
        *,
        load_sec: float,
        idle_sec: float,
        log,
        error: type[Exception] = WorkerError,
    ) -> None:
        self.argv, self.title = argv, title
        self.load_sec, self.idle_sec = load_sec, idle_sec
        self.log, self.error = log, error
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._used = 0.0
        self._asked = 0
        self._reaper: threading.Timer | None = None

    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def ask(self, payload: dict, timeout: float) -> dict:

        with self._lock:
            try:
                if not self.alive():
                    self._start()
                proc = self._proc
                assert proc is not None and proc.stdin is not None
                self._asked += 1
                proc.stdin.write(
                    json.dumps({**payload, "id": self._asked}, ensure_ascii=False)
                    + "\n"
                )
                proc.stdin.flush()
                answer = self._answer(timeout)
                if type(answer.get("id")) is not int or answer["id"] != self._asked:
                    raise WorkerError(f"{self.title}: response ID mismatch")
            except (OSError, WorkerError) as failure:
                self.stop()
                raise self.error(str(failure)) from failure
            finally:
                self._used = time.monotonic()
                if self.alive():
                    self._arm_reaper()
        if "error" in answer:
            raise self.error(str(answer["error"]))
        return answer

    def stop(self) -> None:
        with self._lock:
            if self._reaper:
                self._reaper.cancel()
                self._reaper = None
            self._stop()

    def _stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait(timeout=5)

    def _start(self) -> None:
        self._lines = queue.Queue()
        self._proc = subprocess.Popen(
            self.argv(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            start_new_session=os.name == "posix",
        )
        out, lines = self._proc.stdout, self._lines

        def pump() -> None:

            for line in out or ():
                lines.put(line)
            lines.put(None)

        threading.Thread(
            target=pump, name=f"ely-{self.title}-read", daemon=True
        ).start()
        ready = self._answer(self.load_sec)
        if not ready.get("ready"):
            self.stop()
            raise WorkerError(f"{self.title}: модель не загрузилась")
        self.log.info("%s: модель в памяти за %s с", self.title, ready.get("load"))

    def _answer(self, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise WorkerError(f"{self.title}: не ответило вовремя")
            try:
                line = self._lines.get(timeout=left)
            except queue.Empty:
                continue
            if line is None:
                raise WorkerError(f"{self.title}: процесс упал")
            try:
                answer = json.loads(line)
                if isinstance(answer, dict):
                    return answer
            except ValueError:
                continue

    def _reap(self) -> None:

        with self._lock:
            if time.monotonic() - self._used >= self.idle_sec - 1:
                if self._proc is not None:
                    self.log.info("%s: выгружено после простоя", self.title)
                self.stop()

    def _arm_reaper(self) -> None:
        if self._reaper is not None:
            self._reaper.cancel()
        self._reaper = threading.Timer(self.idle_sec, self._reap)
        self._reaper.daemon = True
        self._reaper.start()
