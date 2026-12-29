"""Use LanguageTool for agreement and grammar beyond dictionary checks."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

SERVER_NAMES = ("languagetool",)
IDLE_TIMEOUT = 900.0
START_TIMEOUT = 60.0

DISABLED_RULES = ("MORFOLOGIK_RULE_RU_RU,Latin_letters,Punct_and_spaces,"
                  "Hyphen_and_spaces,RU_UNPAIRED_BRACKETS")

def find_server() -> str:
    for name in SERVER_NAMES:
        found = shutil.which(name)
        if found:
            return found
    return ""

def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])

class Grammar:
    """Manage the grammar server lifecycle and requests."""

    def __init__(self, language: str = "ru-RU") -> None:
        self.language = language
        self.binary = find_server()
        self.port = 0
        self.proc: subprocess.Popen | None = None
        self.last_used = 0.0
        self.reason = "" if self.binary else "languagetool не установлен"

    def alive(self) -> bool:
        if not self.port:
            return False
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{self.port}/v2/languages",
                    timeout=3) as answer:
                return answer.status == 200
        except (urllib.error.URLError, OSError, TimeoutError):
            return False

    def ensure(self) -> bool:
        """Start the server if needed and report whether checks are available."""
        if self.alive():
            return True
        if not self.binary:
            return False
        self.port = self.port or _free_port()
        try:
            self.proc = subprocess.Popen(
                [self.binary, "--http", "--port", str(self.port)],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                start_new_session=True)
        except OSError as error:
            self.reason = f"сервер не запустился: {error}"
            return False
        started = time.time()
        while time.time() - started < START_TIMEOUT:
            if self.alive():
                self.reason = ""
                return True
            if self.proc.poll() is not None:
                err = (self.proc.stderr.read().decode("utf-8", "replace")[:200]
                       if self.proc.stderr else "")
                self.reason = f"сервер умер при запуске: {err}"
                return False
            time.sleep(0.5)
        self.reason = f"сервер не поднялся за {START_TIMEOUT:.0f} с"
        return False

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc, self.port = None, 0

    def reap_if_idle(self, timeout: float = IDLE_TIMEOUT) -> bool:
        """Stop the Java server after an idle period."""
        if self.proc is None or not self.last_used:
            return False
        if time.time() - self.last_used < timeout:
            return False
        self.stop()
        return True

    def check(self, text: str) -> list[dict]:

        if not text.strip() or not self.ensure():
            return []
        payload = urllib.parse.urlencode({
            "text": text, "language": self.language,
            "disabledRules": DISABLED_RULES,

            "disabledCategories": "TYPOGRAPHY,CASING",
        }).encode()
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{self.port}/v2/check", data=payload)
            with urllib.request.urlopen(request, timeout=20) as answer:
                data = json.loads(answer.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError,
                TimeoutError) as error:
            self.reason = f"проверка не прошла: {error}"
            return []
        self.last_used = time.time()
        found = []
        for match in data.get("matches", []):
            rule = match.get("rule", {}) or {}
            found.append({
                "фрагмент": text[match.get("offset", 0):
                                 match.get("offset", 0) +
                                 match.get("length", 0)],
                "смещение": match.get("offset", 0),
                "длина": match.get("length", 0),
                "замены": [r.get("value", "")
                           for r in match.get("replacements", [])][:5],
                "правило": rule.get("id", ""),
                "вид": (rule.get("category", {}) or {}).get("id", ""),
                "пояснение": match.get("message", ""),
            })
        return found

    def state(self) -> str:
        if not self.binary:
            return "не установлен"
        if not self.alive():
            return f"погашен{f' ({self.reason})' if self.reason else ''}"
        idle = time.time() - self.last_used if self.last_used else 0.0
        return f"поднят на {self.port}, простой {idle:.0f} с"

def report(found: list[dict], limit: int = 6) -> list[str]:
    """Format findings for logs and readers."""
    lines = []
    for item in found[:limit]:
        replacement = (f" → {', '.join(item['замены'][:2])}"
                       if item["замены"] else "")
        lines.append(f"«{item['фрагмент']}»{replacement} "
                     f"({item['пояснение'][:60]})")
    return lines
