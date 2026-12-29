"""Serve the Mini App through a tunnel."""
from __future__ import annotations

import gzip
import html
import hashlib
import http.server
import json
import re
from collections.abc import Callable
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from ely.i18n import LANGUAGES, pack

STATIC = Path(__file__).with_name("static")
MAX_BODY = 64 * 1024
TIMEOUT = 300
_API = re.compile(r"/telegram/api/([a-z_]{1,32})(\?[^#]*)?")
KINDS = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png"}

def static_files() -> dict[str, Path]:
    """Allow only named assets present in the static directory."""
    return {p.relative_to(STATIC).as_posix(): p for p in STATIC.rglob("*")
            if p.is_file() and p.suffix in KINDS}

def translations() -> bytes:
    labels = {lang: [pack(lang)["mini"], pack(lang)["mini_game"]["labels"]] for lang in LANGUAGES}
    return (
        "const [mini,miniGame]=(()=>{const labels=" + json.dumps(labels, separators=(",",":")) +
        ";const lang=(window.Telegram?.WebApp?.initDataUnsafe?.user?.language_code || navigator.language || 'en')"
        ".toLowerCase().split(/[-_]/)[0];"
        "document.documentElement.lang=Object.hasOwn(labels,lang)?lang:'en';"
        "return labels[document.documentElement.lang];})();"
    ).encode("utf-8")


def version() -> str:
    """Generate a version query parameter to refresh Telegram's page cache."""
    digest = hashlib.sha1()
    digest.update(translations())
    for path in sorted(STATIC.glob("*.js")) + sorted(STATIC.glob("*.css")):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:10]

def opening_page() -> bytes:
    """Serve and verify the same version of the bootstrap assets."""
    startup = {}
    for lang in LANGUAGES:
        mini = pack(lang)["mini"]
        startup[lang] = [mini["load_error"], mini["reconnect"]]
    page = (STATIC / "index.html").read_text(encoding="utf-8").replace("__V__", version())
    return page.replace("__BOOT__", html.escape(json.dumps(startup, ensure_ascii=False))).encode()


def make(address: tuple[str, int], upstream: Callable[[], str],
         log=None, *, access_key: str = "") -> http.server.ThreadingHTTPServer:
    """Return the loopback Local Web upstream URL or an empty string."""

    if address[0] != "127.0.0.1":
        raise ValueError("Mini App must listen on loopback")

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "Eliza"
        sys_version = ""

        def log_message(self, fmt, *args):
            if log is not None:
                log.debug("miniapp: " + fmt, *args)

        def reply(self, code: int, body: bytes, kind: str = "application/json; charset=utf-8",
                  cache: str = "no-store") -> None:

            packed = (len(body) > 1400 and "gzip" in self.headers.get("Accept-Encoding", "")
                      and not kind.startswith(("font/", "image/")))
            if packed:
                body = gzip.compress(body, 6)
            self.send_response(code)
            self.send_header("Content-Type", kind)
            if packed:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            try:
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True

        def refuse(self, code: int, why: str) -> None:
            self.reply(code, json.dumps({"error": why}, ensure_ascii=False).encode())

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/telegram", "/telegram/static/index.html"):
                self.reply(200, opening_page(), KINDS[".html"])
                return
            if path == "/telegram/locales.js":
                self.reply(200, translations(), KINDS[".js"], "no-cache")
                return
            if path.startswith("/telegram/static/"):

                found = static_files().get(path[len("/telegram/static/"):])
                if found is None:
                    self.refuse(404, "нет такого файла")
                    return
                cache = "public, max-age=604800, immutable" if found.suffix == ".woff2" else "no-cache"
                self.reply(200, found.read_bytes(), KINDS[found.suffix], cache)
                return
            if not _API.fullmatch(self.path):
                self.refuse(404, "нет такого пути")
                return
            self.forward(None)

        def do_POST(self) -> None:
            if not _API.fullmatch(self.path) or "?" in self.path:
                self.refuse(404, "нет такого пути")
                return
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or "Transfer-Encoding" in self.headers or not re.fullmatch(r"[0-9]{1,10}", lengths[0]):
                self.refuse(400, "неверный размер запроса")
                return
            size = int(lengths[0])
            cap = {"/telegram/api/studio": 2_000_000, "/telegram/api/voice": 13_000_000,
                   "/telegram/api/music": 20_000_000}.get(self.path, MAX_BODY)
            if not 0 <= size <= cap:
                self.refuse(413, "слишком большой запрос")
                return
            payload = self.rfile.read(size)
            if len(payload) != size:
                self.refuse(400, "неполный запрос")
                return
            self.forward(payload)

        def forward(self, body: bytes | None) -> None:
            base = upstream()
            match = re.fullmatch(r"http://127[.]0[.]0[.]1:([0-9]{1,5})", base or "")
            if not match or not 0 < int(match[1]) <= 65535:
                self.refuse(503, "Элиза ещё поднимается")
                return

            headers = {"X-Telegram-Init-Data": self.headers.get("X-Telegram-Init-Data", "")}
            if access_key:
                headers["X-Elysium-Key"] = access_key
            if body is not None:
                headers["Content-Type"] = "application/json"
            conn = HTTPConnection("127.0.0.1", int(match[1]), timeout=TIMEOUT)
            try:
                conn.request("GET" if body is None else "POST", self.path, body, headers)
                with conn.getresponse() as got:
                    if 300 <= got.status < 400:
                        self.refuse(502, "переадресация недоступна")
                        return
                    code, data, kind = got.status, got.read(), got.headers.get("Content-Type", "")
            except (OSError, HTTPException, ValueError):
                self.refuse(502, "Элиза не ответила")
                return
            finally:
                conn.close()
            self.reply(code, data, kind or "application/json; charset=utf-8")

    srv = http.server.ThreadingHTTPServer(address, Handler)
    srv.daemon_threads = True
    return srv
