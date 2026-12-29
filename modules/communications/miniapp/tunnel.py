"""Manage one explicitly requested temporary HTTPS route to the Mini App listener."""

import logging
import os
import re
import shutil
import subprocess
import threading
import time
from http.client import HTTPException, HTTPSConnection

from . import server

log = logging.getLogger(__name__)
_ADDRESS = re.compile(
    r"(?:^|[\s|])(?P<base>https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.trycloudflare\.com)/?(?=$|[\s|])"
)


def url_in(line):
    match = _ADDRESS.search(line or "")
    return match["base"] if match else ""


def ready(base):
    """Verify the bootstrap page without sending credentials or following redirects."""
    if not base or url_in(base) != base:
        return False
    conn = HTTPSConnection(base.removeprefix("https://"), timeout=5)
    try:
        page = server.opening_page()
        conn.request("GET", "/telegram")
        response = conn.getresponse()
        return response.status == 200 and response.read(len(page) + 1) == page
    except (OSError, HTTPException):
        return False
    finally:
        conn.close()


class Tunnel:
    retry = 2

    def __init__(self, listener, on_url):
        host, port = listener.server_address
        if host != "127.0.0.1" or not 0 < port <= 65535:
            raise ValueError("The Mini App needs its own loopback listener")
        self.target = f"http://127.0.0.1:{port}"
        self.executable = shutil.which("cloudflared")
        if not self.executable:
            raise RuntimeError("cloudflared unavailable")
        self.on_url = on_url
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._process = None
        self._thread = threading.Thread(
            target=self._loop, name="miniapp-tunnel", daemon=True
        )

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        with self._lock:
            proc = self._process
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        self._thread.join(10)

    def _loop(self):
        delay = 5
        while not self._stop.is_set():
            began = time.monotonic()
            try:
                self._once()
            except OSError as error:
                log.warning("Mini App tunnel unavailable (%s)", type(error).__name__)
            finally:
                self.on_url("")
            if time.monotonic() - began > 300:
                delay = 5
            self._stop.wait(delay)
            delay = min(300, delay * 2)

    def _confirm(self, proc, base, retired):
        delay = self.retry
        while not self._stop.is_set() and not retired.is_set():
            if ready(base):
                with self._lock:
                    if not retired.is_set() and not self._stop.is_set() and proc.poll() is None:
                        self.on_url(base)
                return
            if retired.wait(delay):
                return
            delay = min(30, delay * 2)

    def _once(self):
        env = {
            key: os.environ[key]
            for key in (
                "PATH",
                "SYSTEMROOT",
                "SystemRoot",
                "TEMP",
                "TMP",
                "TMPDIR",
                "LANG",
                "SSL_CERT_FILE",
                "SSL_CERT_DIR",
            )
            if key in os.environ
        }
        with self._lock:
            if self._stop.is_set():
                return
            proc = self._process = subprocess.Popen(
                [self.executable, "tunnel", "--no-autoupdate", "--url", self.target],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                env=env,
            )
        current = ""
        retired = threading.Event()
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if self._stop.is_set():
                    break
                url = url_in(line)
                if not url or url == current:
                    continue
                with self._lock:
                    retired.set()
                if current:
                    self.on_url("")
                current = url
                retired = threading.Event()
                # DNS can lag behind the printed address. Keep draining the pipe while waiting.
                threading.Thread(target=self._confirm, args=(proc, url, retired),
                                 name="miniapp-readiness", daemon=True).start()
        finally:
            with self._lock:
                retired.set()
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            with self._lock:
                self._process = None
