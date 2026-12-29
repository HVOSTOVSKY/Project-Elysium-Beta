'Elysium'
from __future__ import annotations

import hashlib
import re
from pathlib import Path

STATIC = Path(__file__).with_name("static")
STATIC_NAME = re.compile(
    r"(?:fonts/)?[a-z0-9-]+\.(woff2|svg|js|css)"

    r"|vendor/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_][A-Za-z0-9_.-]*\.(js)"

    r"|eliza-face\.(png)")

GAME_VERSION = hashlib.sha1(b"".join(
    (STATIC / name).read_bytes() for name in ("avatar.js", "avatar.css", "avatar3d.js", "iris.js", "eliza-face.png")
    if (STATIC / name).is_file())).hexdigest()[:10]
STATIC_KIND = {"woff2": "font/woff2", "svg": "image/svg+xml",
               "js": "text/javascript; charset=utf-8",
               "css": "text/css; charset=utf-8",
               "png": "image/png"}

def client_gone_errors() -> tuple[type[BaseException], ...]:
    """Treat early client disconnects separately from panel failures."""
    return (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
