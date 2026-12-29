"""Start and stop the embedding server on demand."""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

SIGTERM_GRACE = 3.0
STARTUP_WAIT = 90.0
IDLE_TIMEOUT = 600.0

class EmbedServer:
    """Manage a dedicated llama-server instance for the embedding model."""

    def __init__(self, url: str, gguf: str, binary: str = "llama-server",
                 threads: int = 4, ctx: int = 2048, log=None) -> None:
        self.url = url.rstrip("/")
        self.gguf = gguf
        self.binary = binary
        self.threads = threads
        self.ctx = ctx
        self.log = log
        self.proc: subprocess.Popen | None = None
        self.last_used = 0.0
        self.last_error = ""

        self._lock = threading.RLock()

    @property
    def port(self) -> int:
        return int(self.url.rsplit(":", 1)[-1])

    def alive(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.url}/health", timeout=3) as ans:
                return ans.status == 200
        except (urllib.error.URLError, OSError):
            return False

    def ensure(self) -> bool:

        with self._lock:
            self.last_used = time.time()
            if self.alive():
                return True
            if not self.gguf or not Path(self.gguf).exists():
                self.last_error = f"нет файла модели: {self.gguf}"
                return False
            return self._start()

    def _start(self) -> bool:
        cmd = [self.binary, "--model", self.gguf, "--embeddings",
               "--host", "127.0.0.1", "--port", str(self.port),

               "-ngl", "0",
               "--ctx-size", str(self.ctx), "--threads", str(self.threads),

               "-b", str(self.ctx), "-ub", str(self.ctx),
               "--alias", "ely-embed"]

        env = dict(os.environ)
        env["CUDA_VISIBLE_DEVICES"] = ""
        try:
            self.proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                start_new_session=True, env=env)
        except OSError as error:
            self.last_error = f"не запустился: {error}"
            if self.log:
                self.log.warning("эмбеддинг-сервер %s", self.last_error)
            return False

        deadline = time.time() + STARTUP_WAIT
        while time.time() < deadline:
            if self.proc.poll() is not None:
                tail = (self.proc.stderr.read() or b"")[-400:].decode(
                    "utf-8", "replace") if self.proc.stderr else ""
                self.last_error = f"упал при запуске: {tail.strip()[:200]}"
                if self.log:
                    self.log.warning("эмбеддинг-сервер %s", self.last_error)
                return False
            if self.alive():
                if self.log:
                    self.log.info("эмбеддинг-сервер поднят на %s", self.url)
                self.last_error = ""
                return True
            time.sleep(1.0)
        self.last_error = f"не ответил за {STARTUP_WAIT:g} с"
        self.stop()
        return False

    def stop(self) -> None:
        """Stop only the process this instance started."""
        with self._lock:
            proc, self.proc = self.proc, None
            if proc is None or proc.poll() is not None:
                return
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=SIGTERM_GRACE)
                    return
                except subprocess.TimeoutExpired:
                    pass

                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                proc.wait(timeout=5)
            except (OSError, subprocess.SubprocessError) as error:
                if self.log:
                    self.log.warning("эмбеддинг-сервер не погас: %s", error)

    def reap_if_idle(self, timeout: float = IDLE_TIMEOUT) -> bool:

        with self._lock:
            if self.proc is None or self.proc.poll() is not None:
                if self.alive() and self.log:
                    now = time.time()
                    if now - getattr(self, "_nagged", 0.0) > 3600:
                        self._nagged = now
                        self.log.warning(
                            "на %s висит эмбеддинг-сервер, поднятый не нами — "
                            "гасить его не буду, но он держит память",
                            self.url)
                return False
            if time.time() - self.last_used < timeout:
                return False
            if self.log:
                self.log.info("эмбеддинг-сервер простоял %.0f с, гашу",
                              time.time() - self.last_used)
            self.stop()
            return True

    def state(self) -> str:
        """Summarize server status for the menu and health checks."""
        if not self.alive():
            return (f"погашен, последняя ошибка: {self.last_error}"
                    if self.last_error else "погашен")
        mine = self.proc is not None and self.proc.poll() is None
        if not mine:

            return "поднят вручную, не нами"
        idle = time.time() - self.last_used if self.last_used else 0.0
        return f"поднят, простой {idle:.0f} с"
