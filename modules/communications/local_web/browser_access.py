"""Owner-only browser chat for a configured Linux loopback listener."""

import os
import re
import secrets
import socket
import sys
from pathlib import Path

_READ = {"/api/status", "/api/chat/mark", "/api/chat_history"}
_WRITE = {
    "/api/chat/send",
    "/api/chat/reset",
    "/api/chat/note",
    "/api/chat/unified",
    "/api/chat/stop",
}
_HEADERS = (
    "Host",
    "Origin",
    "Sec-Fetch-Site",
    "Sec-Fetch-Mode",
    "Sec-Fetch-Dest",
    "X-Elysium-Chat",
    "Content-Type",
    "Content-Length",
)


def _endpoint(address, port, mapped):
    family = socket.AF_INET6 if mapped else socket.AF_INET
    ip = socket.inet_pton(family, "::ffff:" + address if mapped else address)
    words = (int.from_bytes(ip[i : i + 4], sys.byteorder) for i in range(0, len(ip), 4))
    return "".join(f"{word:08X}" for word in words) + f":{port:04X}"


def owner_connection(connection):
    """Look up the client end of the established connection, never the server UID."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        peer, local = connection.getpeername(), connection.getsockname()
        if peer[0] != "127.0.0.1" or local[0] != "127.0.0.1":
            return False
        for name in ("tcp", "tcp6"):
            client = _endpoint(*peer, name == "tcp6")
            server = _endpoint(*local, name == "tcp6")
            with (Path("/proc/net") / name).open(encoding="ascii") as rows:
                for line in rows:
                    fields = line.split()
                    if fields[1:4] == [client, server, "01"]:
                        return (
                            len(fields) >= 10
                            and int(fields[9]) > 0
                            and int(fields[7]) == os.geteuid()
                        )
    except (OSError, ValueError):
        return False
    return False


class BrowserAccess:
    def __init__(self, port):
        self.host = f"127.0.0.1:{port}"
        self.key = secrets.token_urlsafe(32)

    def allows(self, handler):
        h = handler.headers
        if h.get("Host") != self.host or any(
            len(h.get_all(k, [])) > 1 for k in _HEADERS
        ):
            return False
        if any(k.lower().startswith(("forwarded", "x-forwarded", "cf-")) for k in h):
            return False
        if "Transfer-Encoding" in h or "X-Elysium-Key" in h:
            return False
        origin = "http://" + self.host
        site, mode, dest = (h.get("Sec-Fetch-" + k) for k in ("Site", "Mode", "Dest"))
        if h.get("Origin", origin) != origin:
            return False
        path = handler.path
        if handler.command == "GET" and path == "/":
            return (
                site in ("none", "same-origin")
                and mode == "navigate"
                and dest == "document"
                and owner_connection(handler.connection)
            )
        if site != "same-origin":
            return False
        if handler.command == "GET":
            if dest == "font" and re.fullmatch(r"/static/fonts/[\w.-]+\.woff2", path):
                return owner_connection(handler.connection)
            if dest in ("image", "document") and re.fullmatch(r"/img/[\w.-]+", path):
                return owner_connection(handler.connection)
            if path not in _READ and not re.fullmatch(
                r"/api/chat/job\?id=(current|[a-f0-9]{24})", path
            ):
                return False
        elif handler.command == "POST":
            if path not in _WRITE or h.get("Origin") != origin:
                return False
            if h.get_content_type() != "application/json":
                return False
        else:
            return False
        return (
            mode == "cors"
            and dest == "empty"
            and secrets.compare_digest(
                h.get("X-Elysium-Chat", "").encode(), self.key.encode()
            )
        )

    def page(self, handler, html):
        nonce = secrets.token_urlsafe()
        html = html.replace(
            "const localChatKey=null;", f'const localChatKey="{self.key}";'
        )
        body = html.replace("<script>", f'<script nonce="{nonce}">').encode()
        handler.send_response(200)
        handler.send_header("Content-Type", "text/html; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Referrer-Policy", "no-referrer")
        handler.send_header("Cross-Origin-Opener-Policy", "same-origin")
        handler.send_header(
            "Content-Security-Policy",
            f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; "
            "font-src 'self'; img-src 'self' data: blob:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        handler.end_headers()
        handler.wfile.write(body)
