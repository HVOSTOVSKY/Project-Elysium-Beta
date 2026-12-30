"""Provide a loopback-only web interface using the standard library."""
from __future__ import annotations

import heapq
import http.server
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import stat
import threading
import time
import tomllib
import urllib.parse
from collections.abc import Callable
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ely.core.panel_history import MESSAGE_SCOPE_SQL, visible_text
from ely.core.panel_session import history_rows, journal_name, start_key
from ely.i18n import profile_locale
from ely.kernel import Context, Manifest, Plugin, hook
from ely.kernel.journal import Journal

if TYPE_CHECKING:
    from ely.app import App
    from ely.core.loop import Agent

import logging

from ely import hardware
from ely.core import quiet

from . import stalls
from .attach import AttachMixin
from .avatar import AVATAR_PAGE, AvatarMixin
from .feed import Feed, describe
from .game import GameMixin
from .garden import GardenMixin
from .page import localized_page
from .routes import get_routes, post_routes
from .stickers import StickerMixin
from .telegram_api import TelegramMixin, _queue_size
from .telegram_webapp import InitDataError
from .unified import UnifiedMixin, seen_mark, set_seen
from .voice_studio import VoiceStudioMixin
from .webstatic import (  # noqa: F401
    GAME_VERSION,
    STATIC,
    STATIC_KIND,
    STATIC_NAME,
    client_gone_errors,
)
from .workshop import WorkshopMixin

_log = logging.getLogger("ely.local_web")
_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg", ".webp": "image/webp"}


def _recent_images(folder: Path, limit: int, since: float = 0) -> tuple[int, list[tuple[float, str, int]]]:
    """Count recent frames and retain only the newest gallery rows, regardless of age."""
    rows: list[tuple[float, str, int]] = []
    count = 0
    if limit <= 0:
        return count, rows
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if "\\" in entry.name or Path(entry.name).suffix.lower() not in _IMAGE_TYPES:
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if not stat.S_ISREG(info.st_mode):
                    continue
                if info.st_mtime > since:
                    count += 1
                row = (info.st_mtime, entry.name, info.st_size)
                if len(rows) < limit:
                    heapq.heappush(rows, row)
                else:
                    heapq.heappushpop(rows, row)
    except OSError:
        pass  # A removable volume can disappear during iteration.
    return count, sorted(rows, reverse=True)


def _trace_payload(raw: str) -> dict | None:
    """Validate a saved turn before adding any of its measurements to totals."""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("tools", []), list):
            return None
        for key in ("steps", "model_calls"):
            group = data.get(key, [])
            if not isinstance(group, list) or not all(isinstance(item, dict) for item in group):
                return None
        values = [data.get("elapsed")]
        for call in data.get("model_calls", []):
            values.extend(call.get(key) for key in (
                "prompt_n", "prompt_ms", "cache_n", "predicted_n", "predicted_ms"))
        for value in values:
            if value is not None and (type(value) not in (int, float)
                                      or not math.isfinite(value) or value < 0):
                return None
        return data
    except (TypeError, ValueError, OverflowError, RecursionError):
        return None


def _access_log_level(fmt: str, args: tuple) -> int:

    if fmt == '"%s" %s %s' and len(args) > 1:
        try:
            status = int(args[1])
        except (TypeError, ValueError):
            pass
        else:
            return logging.INFO if status >= 400 else logging.DEBUG
    return logging.INFO

BIG_BODY = {"/telegram/api/voice", "/telegram/api/music", "/api/chat/send", "/api/voice/listen",
            "/api/voice/studio"}

_SECRET_KEY = re.compile(
    r"(?i)^(\s*([A-Za-z0-9_-]*(?:token|api[_-]?key|password|secret|authorization)[A-Za-z0-9_-]*)\s*=\s*)(.*)$")

class LocalWebPlugin(AttachMixin, GameMixin, GardenMixin, WorkshopMixin, VoiceStudioMixin, AvatarMixin,
                     UnifiedMixin, TelegramMixin, StickerMixin, Plugin):
    manifest = Manifest(name="local_web", version="0.4.0",
                        provides=["channel:webui", "hook:tool.pre",
                                  "hook:tool.post", "hook:turn.start",
                                  "hook:turn.end"])

    browser_page = staticmethod(localized_page)
    _application: App | None = None

    def plugin_of(self, name: str) -> Any:

        entry = self.app.registry.plugins.get(name)
        instance = getattr(entry, "instance", None)
        if instance is None:
            raise RuntimeError(
                f"панель просит плагин «{name}», а он не поднят: "
                f"проверь, включён ли он в настройке")
        return instance

    @property
    def app(self) -> App:

        if self._application is None:
            raise RuntimeError(
                "веб-панель обратилась к приложению до подъёма: "
                "app подставляется при запуске, обращаться раньше нечем")
        return self._application

    @app.setter
    def app(self, value: App) -> None:
        self._application = value

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log = ctx, ctx.log

        self._application = None
        raw = getattr(ctx.cfg, "webui", None) or {}
        self.enabled = bool(raw.get("enabled", False))
        self.host = "127.0.0.1"
        self.port = int(raw.get("port", 0))
        self._configured_port = self.port
        import secrets
        self.access_key = secrets.token_urlsafe(32)
        self.role = str(raw.get("role", "admin"))
        if self.role not in {"admin", "guest"}:
            self.role = "guest"
        if self.role != "admin":
            self.WEB_SESSION = "web-guest"
            self.CHAT_SETTINGS = "web:guest"

        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self._agent: Agent | None = None
        self._chat_lock = threading.Lock()
        self._stopping = False
        self._settings_lock = threading.RLock()
        self.feed = Feed()

        self._started_at: dict[str, float] = {}
        self._jobs: dict[str, dict] = {}
        self._jobs_lock = threading.Lock()
        self._wait_badge = 0
        self._avatar_init()

    def push_notice(self, text: str, kind: str = "info") -> None:
        """Add a scheduler, watchdog or notification message to the panel feed."""
        self.feed.add("notice", text=str(text or "")[:500],
                      level=kind or "info", about=str(text or "")[:200])

    @hook("tool.pre", priority=95)
    def _feed_tool_pre(self, ev) -> None:
        name = str(ev.get("tool") or "")
        session = str(ev.get("session") or "")

        self._started_at[f"{session}:{name}"] = time.monotonic()
        args = ev.get("args") or {}
        report = {}
        path = next((args.get(key) for key in ("path", "file", "filename", "target")
                     if isinstance(args.get(key), str) and args.get(key)), "")
        command = args.get("command") or args.get("cmd") or ""
        if path:
            report["path"] = str(path)[:500]
        if isinstance(command, str) and command:
            report["command"] = command[:500]
        self.feed.add("tool.start", tool=name, session=session, args=report,
                      about=describe(name, ev.get("args")))

    @hook("tool.post", priority=95)
    def _feed_tool_post(self, ev) -> None:
        name = str(ev.get("tool") or "")
        session = str(ev.get("session") or "")
        began = self._started_at.pop(f"{session}:{name}", None)
        result = str(ev.get("result") or "")

        stopped = result.startswith(("ОСТАНОВЛЕНО", "ОТМЕНЕНО", "ЗАПРЕЩЕНО",
                                     "ТО ЖЕ САМОЕ"))
        self.feed.add("tool.done", tool=name, ok=bool(ev.get("ok")),
                      stopped=stopped, session=session,
                      seconds=round(time.monotonic() - began, 2) if began else None,
                      about=result.split("\n", 1)[0][:120])

    @hook("turn.start", priority=0)
    def _capture_request(self, ev) -> None:
        """Keep the feed preview separate from context injected by later hooks."""
        ev.data["feed_request"] = " ".join(str(ev.get("text") or "").split())[:160]

    @hook("turn.start", priority=95)
    def _feed_turn_start(self, ev) -> None:
        text = ev.get("feed_request")
        if text is None:
            text = " ".join(str(ev.get("text") or "").split())
            text = re.sub(r"^(?:\[(?:похоже, сюда|в задаче есть)[^\]]*\]\s*)+", "", text) or text
        self.feed.add("turn.start", about=text[:160],
                      session=str(ev.get("session") or ""))

    @hook("turn.end", priority=95)
    def _feed_turn_end(self, ev) -> None:
        turn = ev.get("turn")
        self.feed.add("turn.end", session=str(ev.get("session") or ""),
                      seconds=round(getattr(turn, "elapsed", 0.0), 1),
                      calls=getattr(turn, "tool_calls", 0),
                      stopped=getattr(turn, "stopped", "") or "")

    def game_environment(self):
        if not self.server or not self.overlay_hints.enabled():
            return {}
        return {
            "GAMESMITH_ELYSIUM_PORT": str(self.port),
            "GAMESMITH_HINT_KEY": self.overlay_hints.key,
            "GAMESMITH_HINT_LOCALE": profile_locale(self._require_context().cfg),
            "GAMESMITH_RELEASE_KEY": self.overlay_hints.release_key,
        }

    def start(self) -> None:
        if not self.enabled:
            return
        from .browser_access import BrowserAccess
        from .overlay_hints import OverlayHints
        plugin = self
        browser = BrowserAccess(self.port) if self.port and self.port == self._configured_port else None
        hints = self.overlay_hints = OverlayHints(self)

        class Handler(http.server.BaseHTTPRequestHandler):
            browser_chat = False

            def log_message(self, fmt, *args):
                plugin.log.log(_access_log_level(fmt, args), "webui: " + fmt, *args)

            def send(self, status: int, payload, content_type="application/json"):
                body = (payload.encode() if isinstance(payload, str) else
                        json.dumps(payload, ensure_ascii=False).encode())
                self.send_response(status)
                self.send_header("Content-Type", content_type + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers(); self.wfile.write(body)

            def data(self) -> dict:
                try:

                    route = self.path.split("?", 1)[0]
                    cap = 48_000_000 if route in BIG_BODY else 2_000_000
                    length = max(0, min(int(self.headers.get("Content-Length", 0)), cap))
                    value = json.loads(self.rfile.read(length) or b"{}")
                    return value if isinstance(value, dict) else {}
                except (ValueError, json.JSONDecodeError):
                    return {}

            def foreign(self, post: bool, *, grant=None) -> bool:

                ours = {f"127.0.0.1:{plugin.port}", f"localhost:{plugin.port}"}
                host = (self.headers.get("Host") or "").strip().lower()
                origin = (self.headers.get("Origin") or "").strip().lower()
                kind = (self.headers.get("Content-Type") or "").lower()
                why = ""
                import secrets
                header, key = grant or ("X-Elysium-Key", plugin.access_key)
                if not secrets.compare_digest(self.headers.get(header, "").encode(), key.encode()):
                    if grant is None and browser and plugin.role == "admin" and browser.allows(self):
                        self.browser_chat = True
                        return False
                    self.send(403, {"error": "Access denied"})
                    return True
                if host not in ours:
                    why = "чужой Host"
                elif origin and origin.removeprefix("http://") not in ours:
                    why = "чужой Origin"
                elif post and not kind.startswith("application/json"):
                    why = "тело не JSON"
                if why:
                    plugin.log.warning("webui: отказ (%s): %s %s",
                                       why, host, origin)
                    self.send(403, {"error": f"запрос отклонён: {why}"})
                    return True
                return False

            def admin(self) -> bool:
                if plugin.role == "admin":
                    return True
                self.send(403, {"error": "гостю доступен только чат"})
                return False

            def telegram_auth(self) -> dict | None:
                try:
                    return plugin.telegram_auth(
                        self.headers.get("X-Telegram-Init-Data", ""))
                except InitDataError as error:
                    self.send(401, {"error": str(error)})
                    return None

            def guarded(self, handler) -> None:

                try:
                    stalls.timed(handler, plugin.log, self.command, self.path)
                except client_gone_errors() as gone:

                    plugin.log.info("webui: клиент ушёл раньше ответа (%s): %s", type(gone).__name__, self.path)
                except ValueError as error:
                    self.send(400, {"error": str(error)})
                except Exception as error:               # noqa: BLE001
                    plugin.log.exception("webui: %s упал", self.path)
                    try:
                        self.send(500, {"error": f"{type(error).__name__}: "
                                                 f"{error}"})
                    except OSError as gone:
                        plugin.log.debug("webui: клиент ушёл: %s", gone)

            def do_GET(self):
                self.guarded(self.get)

            def do_POST(self):
                self.guarded(self.post)

            def get(self):
                if self.foreign(post=False):
                    return None
                path = urllib.parse.urlsplit(self.path)
                if path.path == "/":
                    page = (
                        localized_page(profile_locale(plugin.ctx.cfg))
                        .replace("__ROLE__", plugin.role)
                        .replace("__GAMEV__", GAME_VERSION)
                    )
                    if self.browser_chat and browser:
                        return browser.page(self, page)
                    return self.send(200, page, "text/html")
                if self.browser_chat and path.path == "/api/status":
                    return self.send(200, {"runtime": plugin.chat_runtime()})
                if path.path == "/avatar/model.vrm":

                    got = plugin.avatar_model()
                    if got is None:
                        return self.send(404, {"error": "3D-модели нет"})
                    self.send_response(200)
                    self.send_header("Content-Type", "model/gltf-binary")
                    self.send_header("Content-Length", str(len(got)))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    return self.wfile.write(got)
                if path.path == "/avatar/moves.js":

                    got = plugin.avatar_moves()
                    if got is None:
                        return self.send(404, {"error": "движения не запечены"})
                    self.send_response(200)
                    self.send_header("Content-Type", "text/javascript; charset=utf-8")
                    self.send_header("Content-Length", str(len(got)))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    return self.wfile.write(got)
                if path.path == "/avatar":

                    return self.send(200, AVATAR_PAGE.replace(
                        "__GAMEV__", GAME_VERSION), "text/html")
                if path.path.startswith("/static/"):
                    got = plugin.static_bytes(path.path[len("/static/"):])
                    if got is None:
                        return self.send(404, {"error": "нет такого файла"})
                    body, kind = got
                    self.send_response(200)
                    self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "max-age=604800")
                    self.end_headers()
                    return self.wfile.write(body)
                if path.path.startswith("/telegram/api/"):
                    auth = self.telegram_auth()
                    return self.send(*plugin.telegram_call("GET", path.path[14:], auth, dict(
                        urllib.parse.parse_qsl(path.query)))) if auth else None
                query = urllib.parse.parse_qs(path.query)
                if path.path == "/api/chat/job":

                    return self.send(200, plugin.chat_job(
                        (query.get("id") or [""])[0]))
                if path.path != "/api/chat" and not self.admin():
                    return None
                if path.path == "/api/voice/audio":
                    got = plugin.voice_audio(
                        (query.get("id") or [""])[0],
                        int((query.get("n") or ["0"])[0] or 0))
                    if got is None:
                        return self.send(404, {"error": "нет такого куска речи"})
                    body, kind = got
                    self.send_response(200)
                    self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return self.wfile.write(body)
                if path.path.startswith("/design/"):

                    got = plugin.design_bytes(urllib.parse.unquote(
                        path.path[len("/design/"):]))
                    if got is None:
                        return self.send(404, {"error": "нет такого файла"})
                    body, kind = got
                    self.send_response(200)
                    self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")

                    self.send_header("Content-Security-Policy",
                                     "sandbox allow-scripts")
                    self.end_headers()
                    return self.wfile.write(body)
                if path.path.startswith("/music/"):

                    got = plugin.music_bytes(urllib.parse.unquote(
                        path.path[len("/music/"):]))
                    if got is None:
                        return self.send(404, {"error": "нет такого файла"})
                    body, kind = got
                    self.send_response(200)
                    self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", str(len(body)))

                    self.send_header("Cache-Control", "private, max-age=604800"
                                     if path.path.startswith("/music/ely/") else "no-store")
                    if kind == "audio/midi":
                        self.send_header("Content-Disposition",
                                         "attachment; filename*=UTF-8''"
                                         + urllib.parse.quote(path.path.rsplit("/", 1)[-1]))
                    self.end_headers()
                    return self.wfile.write(body)
                if path.path == "/api/stickers/file":
                    got = plugin.sticker_bytes(query)
                    if got is None:
                        return self.send(404, {"error": "нет такого стикера"})
                    body, kind = got
                    self.send_response(200)
                    self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "private, max-age=604800")
                    self.end_headers()
                    return self.wfile.write(body)
                if path.path.startswith("/file/"):
                    got = plugin.offered_bytes(path.path[len("/file/"):])
                    if got is None:
                        return self.send(404, {"error": "нет такого файла"})
                    body, kind, name = got
                    self.send_response(200)
                    self.send_header("Content-Type", kind)
                    self.send_header("Cache-Control", "private, no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Content-Disposition", "attachment; filename*=UTF-8''"
                                     + urllib.parse.quote(name))
                    self.end_headers()
                    return self.wfile.write(body)
                if path.path.startswith("/img/"):
                    name = urllib.parse.unquote(path.path[len("/img/"):])
                    if self.browser_chat:
                        scope = plugin.owner_scope()
                        with plugin._jobs_lock:
                            if not any(job.get("_chat_scope") == scope and name in job.get("images", ())
                                       for job in plugin._jobs.values()):
                                return self.send(404, {"error": "not found"})
                    got = plugin.image_bytes(name)
                    if got is None:
                        return self.send(404, {"error": "нет такой картинки"})
                    body, kind = got
                    self.send_response(200)
                    self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "max-age=86400")
                    self.end_headers()
                    return self.wfile.write(body)
                routes = get_routes(plugin, query)
                fn = routes.get(path.path)
                if fn is None:
                    return self.send(404, {"error": "not found"})
                try:
                    return self.send(200, fn())
                except ValueError as error:

                    return self.send(400, {"error": str(error)})

            def post(self):
                if self.path == "/api/gamesmith/hint" and "X-GameSmith-Hint" in self.headers:
                    if self.foreign(post=True, grant=("X-GameSmith-Hint", hints.key)):
                        return None
                    if not hints.enabled() or self.headers.get("Origin"):
                        return self.send(403, {"error": "Access denied"})
                    try:
                        if not 0 < int(self.headers.get("Content-Length", 0)) <= 16384:
                            return self.send(400, {"error": "Invalid game request"})
                        return self.send(200, hints.request(self.data()))
                    except ValueError:
                        return self.send(400, {"error": "Invalid or unavailable game hint"})
                    except Exception as error:
                        plugin.log.warning("GameSmith hint · %s", type(error).__name__)
                        return self.send(503, {"error": "Game hints unavailable"})
                if self.path == "/api/control" and "X-GameSmith-Release" in self.headers:
                    if self.foreign(post=True, grant=("X-GameSmith-Release", hints.release_key)):
                        return None
                    if (not hints.enabled() or self.headers.get("Origin")
                            or self.data() != {"action": "model_game_release"}):
                        return self.send(403, {"error": "Access denied"})
                    return self.send(200, plugin.control({"action": "model_game_release"}))
                if self.foreign(post=True):
                    return None
                path, data = urllib.parse.urlsplit(self.path).path, self.data()
                if path.startswith("/telegram/api/"):
                    auth = self.telegram_auth()
                    return self.send(*plugin.telegram_call("POST", path[14:], auth, data)) if auth else None
                if path == "/api/chat":
                    try:
                        return self.send(200, plugin.chat(str(data.get("text") or "")))
                    except Exception as error:
                        return self.send(500, {"error": str(error)})
                chat_routes = {
                    "/api/chat/send": lambda d: plugin.chat_send(
                        str(d.get("text") or ""), d.get("files") or None),
                    "/api/chat/note": lambda d: plugin.chat_note(
                        str(d.get("text") or "")),
                    "/api/chat/reset": lambda _d: plugin.chat_reset(),
                }
                if path == "/api/chat/unified":
                    if not self.admin():
                        return None
                    if type(data.get("on")) is not bool:
                        return self.send(400, {"error": "Expected boolean"})
                    chat_routes[path] = lambda d: plugin.set_unified(d["on"])
                if self.browser_chat and path == "/api/chat/stop":
                    def stop_chat(request):
                        if request.get("action") != "stop":
                            raise ValueError("Invalid chat action")
                        agent = plugin._agent
                        if agent and agent.busy and agent.scope == plugin.owner_scope():
                            agent.force_stop()
                        return {"ok": True}
                    chat_routes[path] = stop_chat
                if path in chat_routes:
                    try:
                        with plugin._settings_lock:
                            plugin.check_conversation(data.get("revision"))
                            result = chat_routes[path](data)
                        return self.send(200, result)
                    except ValueError as error:
                        return self.send(400, {"error": str(error)})
                if not self.admin():
                    return None
                try:
                    routes = post_routes(plugin)
                    fn = routes.get(path)
                    return self.send(200, fn(data)) if fn else self.send(404, {"error": "not found"})
                except (ValueError, OSError) as error:
                    return self.send(400, {"error": str(error)})

        self.server = http.server.ThreadingHTTPServer((self.host, self.port), Handler)
        stalls.watch(self.log)
        self.port = self.server.server_port
        hints.start()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True,
                                       name="ely-webui")
        self.thread.start()
        self.log.info("web UI слушает только %s:%d, роль %s",
                      self.host, self.port, self.role)

        if (getattr(self._require_context().cfg, "avatar", None) or {}).get("desktop", False):
            threading.Thread(target=self._desktop_boot, kwargs={"delay": 4.0},
                             daemon=True, name="avatar-desktop").start()

    def _desktop_boot(self, delay: float = 0.0) -> None:
        time.sleep(delay)
        try:
            self.desktop_sync()
        except Exception as error:                       # noqa: BLE001
            self.log.warning("аватар: окно на рабочем столе не поднялось: %s",
                             error)

    WEB_SESSION = "web-local"
    CHAT_SETTINGS = "web:local"

    def _web_agent(self) -> Agent:

        scope = self.owner_scope()
        if self._agent is not None and getattr(self._agent, "scope", scope) != scope:
            if getattr(self._agent, "busy", False):
                raise ValueError("Дождись завершения ответа в предыдущем чате")
            self._agent.close()
            self._agent = None
        if self._agent is None:
            self._agent = self.app.agent(session_id=self.WEB_SESSION,
                                         scope=scope,
                                         role=self.role)
            set_seen(self._agent, self.unified_safe())
            try:
                restored = self._agent.resume_from_journal()
                if restored:
                    self.log.info("webui: поднято %d сообщений прошлого "
                                  "разговора", restored)
            except Exception as error:                   # noqa: BLE001
                self.log.warning("webui: прошлый разговор не поднялся: %s", error)
        return self._agent

    def chat(self, text: str, job: dict | None = None,
             files: list[Path] | None = None) -> dict:
        text = text.strip()
        if not text and not files:
            raise ValueError("пустое сообщение")
        with self._chat_lock:
            if getattr(self, "_stopping", False):
                raise ValueError("The chat panel is shutting down.")

            if self._agent is not None and not getattr(
                    self._agent, "busy", False) and \
                    seen_mark(self._agent) < self.unified_safe():
                self._agent.close()
                self._agent = None
            agent = self._web_agent()
            if job is not None and job.get("_chat_scope", agent.scope) != agent.scope:
                raise ValueError("Режим общего чата изменился, отправь сообщение заново")
            if job is not None:
                job["history_before"] = self.unified_safe()
            upload = job.pop("_browser_upload", None) if job else None
            if upload is None:
                from ely.core.documents import DOCUMENT_SUFFIXES
                from ely.i18n import pack
                from ely.web_attachments import document_reference

                documents = [p for p in files or [] if p.suffix.lower() in DOCUMENT_SUFFIXES]
                reference = ""
                if documents:
                    ui = pack(self._require_context().cfg.locale)["ui"]
                    reference = document_reference(documents, ui, 16000 - len(text))
                text, images = self.attach_turn(text or "(вложение без подписи)",
                                                [p for p in files or [] if p not in documents], agent.scope)

            prev_notify = agent.notify
            prev_stream = agent.stream_text
            if job is not None:
                agent.stream_text = True
                epoch = job.get("_mirror_epoch")
                dest = self.shared_destination(agent.scope, epoch=epoch)
                report = dest[0]._reporter(dest[1]) if dest else None

                def _live(kind: str, data: dict) -> None:
                    try:
                        prev_notify(kind, data)
                    except Exception as fault:  # noqa: BLE001
                        _log.warning("plugin: сбой prev_notify: %s", fault)
                    if kind == "text_delta":
                        job["preview"] = str((data or {}).get("text") or "")
                    elif kind == "tool_start":
                        job["live_tool"] = str((data or {}).get("tool") or "")
                    elif kind == "tool_done":
                        job["live_tool"] = ""
                    elif kind == "work_progress":
                        from ely.core.work import record_progress
                        record_progress(job, data)
                        if report and self.shared_destination(agent.scope, epoch=epoch) == dest:
                            report(kind, data)
                        job['preview'] = ''

                agent.notify = _live
            try:
                from ely.core.work import input_context
                with input_context('web', (job or {}).get('_recover_work_id', 0),
                                   job_id=(job or {}).get('id', '')):
                    start = self.unified_safe() if job is not None and (upload or files) else None
                    if upload is not None:
                        turn = upload.ask(agent, self.app)
                    elif reference:
                        turn = agent.ask(text, images=images or None, reference=reference)
                    else:
                        turn = agent.ask(text, images=images) if images else agent.ask(text)
                    if job is not None and start is not None:
                        names = upload.names if upload else job.get("files", [])
                        row = self.app.store.db.execute(
                            "SELECT m.id FROM messages m LEFT JOIN sessions s ON s.id=m.session_id "
                            "WHERE m.session_id=? AND m.id>? AND m.role='user' "
                            f"AND {MESSAGE_SCOPE_SQL}=? ORDER BY m.id LIMIT 1",
                            (self.WEB_SESSION, start, agent.scope)).fetchone()
                        if row and names:
                            job["_upload_message"] = (row[0], names)
            finally:
                agent.notify = prev_notify
                agent.stream_text = prev_stream
                mark = self.unified_safe()
                set_seen(agent, mark)
                if job is not None:
                    job["history_mark"] = mark
                if job is not None and job.get("images"):
                    job["_response_id"] = mark
        if job is not None:
            from ely.core.initiative import delivered
            job["_telegram_delivered"] = delivered(turn)
        return {"text": turn.text, "stopped": turn.stopped,
                "steps": turn.steps, "tool_calls": turn.tool_calls}

    def chat_send(self, text: str, files: list[dict] | None = None, *, browser_upload=None,
                  recover_work_id: int = 0, initiative: bool = False,
                  on_answer: Callable[[], None] | None = None) -> dict:
        """Start a background turn or clarify the running turn."""
        if getattr(self, "_stopping", False):
            raise ValueError("The chat panel is shutting down.")
        text = text.strip()
        if not text and not files:
            raise ValueError("пустое сообщение")

        if files:
            with self._jobs_lock:
                if any(j["state"] == "running" for j in self._jobs.values()):
                    raise ValueError("Элиза ещё отвечает — пришли файл, когда она закончит")
        scope = self.owner_scope()
        epoch = self.mirror_epoch() if scope.startswith("tg:") else ""
        paths = self.save_attachments(files)
        with ExitStack() as pending, self._jobs_lock:
            for path in paths:
                pending.callback(path.unlink, missing_ok=True)
            if getattr(self, "_stopping", False):
                raise ValueError("The chat panel is shutting down.")
            running = next((j for j in self._jobs.values()
                            if j["state"] == "running"), None)
            if running is not None and (paths or browser_upload is not None):

                raise ValueError("Элиза ещё отвечает — пришли файл, когда она закончит")
            if running is not None:
                if recover_work_id or initiative:
                    return {'note': False, 'blocked': True}
                if running.get("_chat_scope", scope) != scope:
                    raise ValueError("Дождись завершения ответа в предыдущем чате")
                agent = self._agent
                added = bool(agent is not None and agent.add_note(text))
                if not added:
                    raise ValueError('Ответ уже завершается; отправь сообщение ещё раз после него')
                return {"job": running["id"], "note": added}
            _events, mark = self.feed.since(10 ** 12)
            job_id = secrets.token_hex(12)
            job: dict[str, Any] = {
                '_recover_work_id': recover_work_id,
                '_chat_scope': scope,
                '_mirror_epoch': epoch,
                "id": job_id, "state": "running", "question": "" if recover_work_id else text[:400],
                "started": time.time(), "finished": 0.0, "feed_from": mark,
                "text": "", "preview": "", "live_tool": "",
                "stopped": "", "steps": 0, "tool_calls": 0, "error": ""}
            if browser_upload is not None:
                job["_browser_upload"] = browser_upload
            if initiative:
                job["initiative"] = True
            if paths:
                job["files"] = [p.name.split("-", 3)[-1] for p in paths]
            self._jobs[job_id] = job
            try:
                threading.Thread(target=self._run_job, args=(job, text, paths, on_answer), daemon=True,
                                 name="webui-chat").start()
            except Exception:
                self._jobs.pop(job_id, None)
                raise
            pending.pop_all()
            for old in sorted(self._jobs.values(), key=lambda j: j["started"])[:-20]:
                if old["state"] != "running":
                    self._jobs.pop(old["id"], None)
        return {"job": job["id"], "note": False}

    @hook("media.ready", priority=5)
    def on_media_ready(self, ev) -> None:

        scope = self.owner_scope()
        if ev.get("scope") and str(ev.get("scope")) != scope:
            return
        with self._jobs_lock:
            running = [j for j in self._jobs.values()
                       if j.get("state") == "running" and j.get("_chat_scope") == scope]
        if not running:
            return
        home = self._out_dir()
        for raw in ev.get("paths", []) or []:
            try:
                path = Path(raw).expanduser().resolve(strict=True)
            except OSError:
                continue
            if path.parent == home.resolve() and path.suffix.lower() in (
                    ".png", ".jpg", ".jpeg", ".webp"):
                running[-1].setdefault("images", []).append(path.name)

    def _run_job(self, job: dict, text: str, files: list[Path] | None = None,
                 on_answer: Callable[[], None] | None = None) -> None:
        try:
            job.update(self.chat(text, job=job, files=files))
            answer = str(job.get("text") or "")
            shown = list(dict.fromkeys(job.get("images") or []))
            if shown:
                job["text"] = (str(job.get("text") or "").rstrip() + "\n\n"
                               + "\n".join(f"![картинка](/img/{name})" for name in shown))
            offered = job.get("offered") or []
            if offered:
                job["text"] = (str(job.get("text") or "").rstrip() + "\n\n"
                               + "\n".join(f"[📎 {name}](/file/{key})" for name, key in offered))
            scope = job.get("_chat_scope", "")
            if scope.startswith("tg:") and not job.pop("_telegram_delivered", False):
                question = "" if job.get("_recover_work_id") else text
                self.mirror_to_tg(question, answer, expected_scope=scope, epoch=job["_mirror_epoch"])
            job["preview"] = ""
            job["live_tool"] = ""
            if on_answer and answer.strip() and not job.get("stopped"):
                try:
                    on_answer()
                except (OSError, ValueError) as error:
                    self.log.warning("Could not acknowledge the answered question: %s", type(error).__name__)
            job["_feed_end"] = self.feed.since(10 ** 12)[1]
            job["state"] = "done"
        except Exception as error:                       # noqa: BLE001
            self.log.exception("webui: ход чата упал")
            job["_feed_end"] = self.feed.since(10 ** 12)[1]
            job.update(state="error", error=f"{type(error).__name__}: {error}")
        finally:
            job.pop("_browser_upload", None)
            job["finished"] = time.time()

    def chat_job(self, job_id: str) -> dict:
        """Report live turn status and progress steps."""
        scope = self.owner_scope()
        with self._jobs_lock:
            if job_id == "current":
                current = next((j for j in reversed(self._jobs.values())
                                if j["state"] == "running" and j.get("_chat_scope") == scope), None)
                if current is None:
                    return {"state": "none"}
                job_id = current["id"]
            row = self._jobs.get(str(job_id))
            if row is None or row.get("_chat_scope") != scope:
                raise ValueError("нет такого хода — возможно, панель перезапускали")
            job = row.copy()
        events, last = self.feed.since(int(job["feed_from"]), limit=400)
        until = job.get("_feed_end", last)
        steps = [e for e in events if e["id"] <= until and e.get("session") == self.WEB_SESSION
                 and e.get("kind") in ("tool.start", "tool.done")]
        end = job["finished"] or time.time()
        public = {k: v for k, v in job.items() if not k.startswith("_")}
        return {**public, "elapsed": round(end - job["started"], 1),
                "events": steps[-40:]}

    def chat_note(self, text: str) -> dict:
        text = text.strip()
        if not text:
            raise ValueError("пустое уточнение")
        agent = self._agent
        if agent is None or not getattr(agent, "busy", False) or agent.scope != self.owner_scope():
            return {"result": "сейчас ничего не идёт — отправь как сообщение",
                    "added": False}
        return {"result": "уточнение добавлено к ходу",
                "added": bool(agent.add_note(text))}

    def chat_reset(self) -> dict:

        with self._jobs_lock:
            if any(j["state"] == "running" for j in self._jobs.values()):
                raise ValueError("идёт ход — сначала дождись или прерви")
        with self._chat_lock:
            if self._agent is not None:
                self._agent.close()
                self._agent = None

            try:
                entry = self.app.registry.plugins.get("telegram")
                tg = getattr(entry, "instance", None)
                if self.WEB_SESSION == "web-local" and tg is not None and hasattr(tg, "drop_session"):
                    tg.drop_session(self.WEB_SESSION)
            except Exception as error:                   # noqa: BLE001
                self.log.warning("единый разговор: агент TG не снят: %s",
                                 error)
            folder = Path(self._require_context().cfg.paths.home) / "journal"
            scope = self.owner_scope()
            name = journal_name(self.WEB_SESSION, scope)
            current = folder / f"{name}.jsonl"
            if current.exists():
                current.rename(folder / f"{name}-"
                               f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns()}.jsonl")
            current.with_suffix(".dropped").unlink(missing_ok=True)
            row = self.app.store.db.execute(
                "SELECT MAX(id) FROM messages WHERE session_id=?",
                (self.WEB_SESSION,)).fetchone()
            with self.app.store.db.transaction("new conversation"):
                self.app.store.set_user_setting(self.CHAT_SETTINGS, start_key(self.WEB_SESSION, scope),
                                                int((row and row[0]) or 0))
                if self.WEB_SESSION == "web-local":
                    self.expire_conversation()
        return {"result": "разговор начат заново; прошлый сохранён в журнале"}

    def chat_history(self, limit: int = 40, *, include_media: bool = False) -> dict:
        media, uploads = {}, {}
        with self._jobs_lock:
            uploads = dict(j["_upload_message"] for j in self._jobs.values()
                           if "_upload_message" in j and j["state"] == "done"
                           and (include_media or j.get("files")))
            if include_media:
                media = {j["_response_id"]: j for j in self._jobs.values()
                         if j.get("_response_id") and j["state"] == "done"}

        rows = history_rows(self.app.store, self.WEB_SESSION, self.CHAT_SETTINGS,
                            self.owner_scope(), limit * 3)
        out: list[dict] = []
        for row in rows:
            role = str(row[0])
            text = visible_text(role, row[1], row[2])
            if not text:
                continue
            if role == "assistant" and (job := media.get(row[3])):
                if job["text"].startswith(text + "\n\n!["):
                    text = job["text"]
            message: dict[str, str | list[dict[str, str]]] = {"role": role, "text": text}
            if role == "user" and row[3] in uploads:
                message["files"] = [{"name": name} for name in uploads[row[3]]]
            out.append(message)
            if len(out) >= limit:
                break
        return {"messages": list(reversed(out))}

    def chat_runtime(self) -> dict:
        """Read the conversation indicator without polling hardware diagnostics."""
        models = self.app.registry.services.get("models")
        telegram = self.app.registry.channels.get("telegram")
        try:
            from ely.core.heavy import holder
            heavy = holder(self._require_context().cfg.paths.home) or ""
        except Exception as fault:  # noqa: BLE001
            quiet.warn(_log, "plugin.status: %s", fault)
            heavy = ""
        return {"profile": getattr(models, "current", ""),
                "queue": _queue_size(telegram), "heavy": heavy}

    def status(self) -> dict:
        result = self.app.status()
        models = self.app.registry.services.get("models")
        telegram: Any = self.app.registry.channels.get("telegram")
        watchdog = self.app.registry.services.get("watchdog")

        vram = hardware.panel_vram(models)
        result["runtime"] = {
            **self.chat_runtime(),
            "profiles": sorted(getattr(self._require_context().cfg, "profiles", {}) or {}),
            "vram_free_mb": vram[1] - vram[0] if vram else None,
            "vram_total_mb": vram[1] if vram else None,
            "disk": {"free_gb": round(shutil.disk_usage("/").free / 2**30, 1),
                     "used_percent": round((1 - shutil.disk_usage("/").free /
                                             shutil.disk_usage("/").total) * 100, 1)},
            "alarms": [key for key, state in getattr(watchdog, "state", {}).items()
                       if state.firing],
        }

        engine = self.app.registry.services.get("engine")
        brief = getattr(engine, "brief", None)
        result["runtime"]["engine"] = brief() if callable(brief) else {}

        with self._jobs_lock:
            web_run = [j for j in self._jobs.values() if j["state"] == "running"]
        result["runtime"]["web_jobs"] = len(web_run)
        agents = list((getattr(telegram, "agents", {}) or {}).values())
        result["runtime"]["tg_sessions"] = len(agents)

        result["runtime"]["busy"] = bool(web_run) or any((getattr(self, "_panel_turns", {}) or {}).values()) \
            or any(getattr(pair[0], "busy", False) for pair in agents)
        result["runtime"]["owner_only"] = bool(
            getattr(getattr(self._require_context().cfg, "telegram", None), "owner_only", False))
        return result

    def control(self, data: dict) -> dict:
        action = str(data.get("action") or "")
        models = self.app.registry.services.get("models")
        comfy_entry = self.app.registry.plugins.get("comfyui")
        comfy: Any = comfy_entry.instance if comfy_entry else None
        if action == "model_start" and models:
            result = models.model_start(str(data.get("profile") or ""))
        elif action == "model_stop" and models:
            result = models.model_stop()
        elif action == "model_game_release" and models:
            return models.release_for_game()
        elif action == "gamesmith_open":
            if self.role != "admin":
                raise ValueError("GameSmith доступен только хозяину")
            query = str(data.get("query") or "")
            if self._launcher_available(query):
                result = self._plug("desktop").gamesmith(action="play" if data.get("play") else "open", query=query)
            else:
                lib = self._plug("gamesmith")
                if data.get("play"):
                    return lib.control("play", query)
                result = lib.open_launcher(query)
        elif action == "gamesmith_game":
            if self.role != "admin":
                raise ValueError("GameSmith доступен только хозяину")
            args = [str(data.get(k) or "") for k in ("op", "root", "arg")]
            if not self._launcher_available(args[1]):
                return self._plug("gamesmith").control(*args)
            return self._plug("desktop").game_control(*args)
        elif action == "gamesmith_steam":
            if self.role != "admin":
                raise ValueError("GameSmith доступен только хозяину")
            result = self._plug("desktop").steam_control(str(data.get("op") or ""),
                                                         str(data.get("appid") or ""))
            if isinstance(result, dict):
                return result
        elif action == "model_release" and models:

            result = models.release_vram(
                str(data.get("reason") or "внешняя задача"))
        elif action == "model_restart" and models:
            profile = str(data.get("profile") or models.current or models.default_profile())
            result = models.model_start(profile)
        elif action == "comfy_start" and comfy:
            result = comfy.start_comfy()[1]
        elif action == "comfy_stop" and comfy:
            result = comfy.stop_comfy()
        elif action == "comfy_restart" and comfy:
            result = comfy.comfy_restart()
        elif action in ("stop", "forcestop"):

            channel = self.app.registry.channels.get("telegram")
            agents = []
            if self._agent is not None:
                agents.append(self._agent)
            for pair in (getattr(channel, "agents", None) or {}).values():
                agents.append(pair[0])

            agents.extend(
                target for target in
                (getattr(self, "_game_agents", None) or {}).values()
                if callable(getattr(target, "force_stop", None)))
            hits = 0
            for target in agents:
                fn = getattr(target, "force_stop", None)
                if callable(fn):
                    fn()
                    hits += 1

            if action == "stop" and channel is not None:
                for chat_id in list(getattr(channel, "agents", {}) or {}):
                    getattr(channel, "cancelled", set()).add(chat_id)
            result = (f"остановлено: {hits}" if hits
                      else "останавливать нечего — сейчас никто не работает")
        elif action == "daemon_restart":
            raise ValueError("Restart this profile from its own launcher")
        else:
            raise ValueError("неизвестное или недоступное действие")
        return {"result": result}

    def home_snapshot(self, after: str = "0") -> dict:
        """Return one desktop polling response with the current feed revision."""
        return {
            "status": self.status(),
            "pulse": self.pulse(),
            "today": self.today(),
            "feed": self.live_feed(after),
            "avatar": self.avatar_poll(),
        }

    def live_feed(self, after: str = "0") -> dict:
        """List events after the supplied sequence number for the once-per-second poll."""
        try:
            mark = int(after)
        except (TypeError, ValueError):
            mark = 0
        items, last = self.feed.since(mark)
        return {"events": items, "last": last}

    def work_list(self) -> dict:
        if self.role != "admin":
            raise PermissionError("Поручения доступны только хозяину")
        return {"work": self.plugin_of("goals").work.owner_cards(self._owner_chat()[1])}

    def work_action(self, data: dict) -> dict:
        if self.role != "admin":
            raise PermissionError("Поручения доступны только хозяину")
        return self.plugin_of("goals").control_work(self._owner_chat()[1], data)

    def _has_work_session(self) -> bool:
        return any(row[1] == "work_session" for row in self.app.store.db.execute("PRAGMA table_info(goals)"))

    def goals(self) -> dict:
        """Show long-running goals and progress on individual steps in the panel."""
        store = self.app.store
        condition = "WHERE work_session=''" if self._has_work_session() else ""
        rows = store.db.execute(
            f"SELECT * FROM goals {condition} ORDER BY "
            "CASE status WHEN 'active' THEN 0 WHEN 'blocked' THEN 1 ELSE 2 END, "
            "updated DESC LIMIT 20").fetchall()
        out = []
        for row in rows:
            goal = dict(row)
            goal["steps"] = [dict(s) for s in store.db.execute(
                "SELECT n, text, status, note FROM goal_steps "
                "WHERE goal_id=? ORDER BY n", (goal["id"],)).fetchall()]
            out.append(goal)
        return {"goals": out}

    def notify_owner(self, data: dict) -> dict:

        tg = self.app.registry.channels.get("telegram") if self.app else None
        text = str(data.get("text") or "").strip()
        files = [str(f) for f in data.get("files") or []]
        if tg is None or not hasattr(tg, "notify_owner"):
            return {"ok": False, "error": "telegram не поднят"}
        if not text and not files:
            return {"ok": False, "error": "пустой текст"}

        if data.get("from") == "studio":
            result = tg.notify_owner(f"🎚 Студия: {text}" if text else "", files, mark="")
            return {"ok": result.startswith("отправлено"), "result": result}
        result = tg.notify_owner(text, files, mark="codex")
        return {"ok": result.startswith("отправлено"), "result": result}

    def goal_action(self, action: str, goal_id: int) -> dict:
        """Let a person complete, abandon, reopen or delete a goal."""
        if self._has_work_session() and self.app.store.db.execute(
                "SELECT 1 FROM goals WHERE id=? AND work_session<>''", (goal_id,)).fetchone():
            return {"error": "Открой раздел «Поручения», чтобы управлять этой работой"}
        allowed = {"finish": "done", "abandon": "abandoned",
                   "reopen": "active"}
        if action == "delete":
            row = self.app.store.db.execute(
                "SELECT title FROM goals WHERE id=?", (goal_id,)).fetchone()
            if row is None:
                return {"error": f"нет цели #{goal_id}"}
            self.app.store.db.execute(
                "DELETE FROM goal_steps WHERE goal_id=?", (goal_id,))
            self.app.store.db.execute(
                "DELETE FROM goals WHERE id=?", (goal_id,))
            self.app.store.db.commit()
            self.log.info("цель #%s удалена рукой человека", goal_id)
            return {"result": f"цель «{row['title']}» удалена"}
        status = allowed.get(action)
        if status is None:
            return {"error": f"не знаю действия «{action}»"}
        row = self.app.store.db.execute(
            "SELECT title, status FROM goals WHERE id=?", (goal_id,)).fetchone()
        if row is None:
            return {"error": f"нет цели #{goal_id}"}
        self.app.store.db.execute(
            "UPDATE goals SET status=?, updated=? WHERE id=?",
            (status, time.time(), goal_id))
        self.app.store.db.commit()
        self.log.info("цель #%s: %s → %s (рукой человека)",
                      goal_id, row["status"], status)
        return {"result": f"цель «{row['title']}» теперь {status}"}

    def gallery(self, limit: int = 120) -> dict:

        home = self._out_dir()
        _, rows = _recent_images(home, limit)
        return {"dir": str(home),
                "images": [{"name": name, "at": stamp, "kb": round(size / 1024)}
                           for stamp, name, size in rows]}

    def _out_dir(self) -> Path:
        return Path(self._require_context().cfg.paths.home) / "imagegen" / "out"

    def image_bytes(self, name: str, *, limit: int | None = None) -> tuple[bytes, str] | None:

        home = self._out_dir()
        if "/" in name or "\\" in name or (limit is not None and limit < 0):
            return None
        target = home / name
        kind = _IMAGE_TYPES.get(target.suffix.lower())
        if kind is None:
            return None

        def open_frame(path: str, flags: int) -> int:
            return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))

        try:
            saved = target.lstat()
            if not stat.S_ISREG(saved.st_mode) or target.resolve().parent != home.resolve():
                return None
            with open(target, "rb", opener=open_frame) as image:
                if not os.path.samestat(saved, os.fstat(image.fileno())):
                    return None
                data = image.read() if limit is None else image.read(limit + 1)
        except (OSError, ValueError, OverflowError):
            return None
        return (data, kind) if limit is None or len(data) <= limit else None

    @staticmethod
    def static_bytes(name: str) -> tuple[bytes, str] | None:

        match = STATIC_NAME.fullmatch(name)
        if match is None:
            return None
        path = STATIC / name
        try:
            ext = next(g for g in match.groups() if g)
            return path.read_bytes(), STATIC_KIND[ext]
        except OSError:
            return None

    def pulse(self) -> dict:

        since = time.time() - 24 * 3600
        rows = [] if not self.app.registry.services.get("trace") and not getattr(
            self.app.registry.plugins.get("trace"), "instance", None) else self.app.store.db.execute(
            "SELECT at, payload FROM traces WHERE at>? ORDER BY at",
            (since,)).fetchall()
        elapsed: list[float] = []
        speeds: list[float] = []
        recent = []
        cached = fresh = rereads = 0
        for row in rows:
            data = _trace_payload(row[1])
            if data is None:
                continue
            elapsed.append(float(data.get("elapsed") or 0))
            calls = data.get("model_calls") or []
            if not calls:
                continue
            recent.append({
                "at": row[0], "elapsed": data.get("elapsed"),
                "pp": round(sum(c.get("prompt_ms") or 0 for c in calls) / 1000, 1),
                "tg": round(sum(c.get("predicted_ms") or 0 for c in calls) / 1000, 1)})
            for c in calls:
                cached += int(c.get("cache_n") or 0)
                fresh += int(c.get("prompt_n") or 0)
                if (c.get("prompt_n") or 0) >= 5000:
                    rereads += 1
                n, ms = c.get("predicted_n") or 0, c.get("predicted_ms") or 0
                if n >= 32 and ms:
                    speeds.append(n / (ms / 1000))

        def median(xs: list[float]) -> float | None:
            xs = sorted(xs)
            return xs[len(xs) // 2] if xs else None

        mem = self.app.registry.plugins.get("memory")
        mem_obj = getattr(mem, "instance", None) if mem else None
        verify = self.app.registry.plugins.get("verify")
        verify_obj = getattr(verify, "instance", None) if verify else None
        return {
            "turns": len(elapsed),
            "median": median(elapsed),
            "cache": round(cached / (cached + fresh), 3) if cached + fresh else None,
            "rereads": rereads,
            "tps": round(median(speeds) or 0, 2) if speeds else None,
            "recent": recent[-14:],
            "digest": (mem_obj.digest_line() if mem_obj is not None
                       and hasattr(mem_obj, "digest_line") else ""),
            "code": (verify_obj.code_watch() if verify_obj is not None
                     and hasattr(verify_obj, "code_watch") else None),
            "ram": self._ram(),
        }

    @staticmethod
    def _ram() -> dict | None:
        try:
            info = {}
            for line in Path("/proc/meminfo").read_text().splitlines():
                key, _, value = line.partition(":")
                info[key] = int(value.split()[0]) // 1024
            return {"total_mb": info["MemTotal"], "free_mb": info["MemAvailable"],
                    "swap_used_mb": info.get("SwapTotal", 0) - info.get("SwapFree", 0)}
        except (OSError, KeyError, ValueError):
            return None

    def today(self) -> dict:

        since = time.time() - 24 * 3600
        db = self.app.store.db

        turns = db.execute(
            "SELECT count(*) FROM messages WHERE role='user' AND ts>?",
            (since,)).fetchone()[0]
        sessions = db.execute(
            "SELECT count(DISTINCT session_id) FROM messages WHERE ts>?",
            (since,)).fetchone()[0]
        waiting = 0 if not getattr(self.app.registry.plugins.get("memory"), "instance", None) else db.execute(
            "SELECT count(*) FROM claims WHERE status='pending'").fetchone()[0]
        drawn, rows = _recent_images(self._out_dir(), 6, since)
        latest = [name for _, name, _ in rows]
        address = ""
        if self.role == "admin":
            chat = self._owner_chat()[1]
            profile = self.app.store.user(f"tg:{chat}") if chat else {}
            identity = getattr(self._require_context().cfg, "identity", {}) or {}
            address = str(identity.get("address") or profile.get("address") or profile.get("name") or "").strip()
        return {"turns": turns, "sessions": sessions, "drawn": drawn, "address": address,
                "waiting": waiting, "latest": latest}

    def memory(self) -> dict:
        users = self.app.store.users()
        scopes = [str(user.get("scope")) for user in users]

        for table in ("facts", "episodes"):
            for row in self.app.store.db.execute(
                    f"SELECT DISTINCT scope FROM {table} WHERE scope<>''"):
                if str(row[0]) not in scopes:
                    scopes.append(str(row[0]))
        if "default" not in scopes:
            scopes.append("default")

        waiting = []
        entry = self.app.registry.plugins.get("memory")
        mem = getattr(entry, "instance", None) if entry else None
        if mem is not None and hasattr(mem, "core"):
            try:
                waiting = mem.core.waiting_in(scopes)
            except Exception as error:                   # noqa: BLE001
                self.log.warning("очередь ядра не прочиталась: %s", error)
        digest = ""
        if mem is not None and hasattr(mem, "digest_line"):
            try:
                digest = mem.digest_line()
            except Exception as error:                   # noqa: BLE001
                self.log.warning("состояние разбора не прочиталось: %s", error)
        labels = {str(u.get("scope")): (u.get("name") or u.get("label") or "")
                  for u in users}
        labels.setdefault("default", "общее — видно всем")
        return {

            "digest": digest,
            "scopes": self.memory_scopes(scopes, labels),
            "facts": [fact for scope in scopes
                      for fact in self.app.store.facts_table(scope)],
            "candidates": self.app.store.candidates(limit=200),
            "waiting": waiting,
            "episodes": [item for scope in scopes for item in
                         self.app.store.episodes(scope=scope, limit=100)],
            "personas": [self.app.store.persona(scope) for scope in scopes],
        }

    def memory_search(self, query: str, scope: str = "") -> dict:

        query = query.strip()
        if not query:
            return {"text": ""}
        entry = self.app.registry.plugins.get("memory")
        mem = getattr(entry, "instance", None) if entry else None
        if mem is None or not hasattr(mem, "_recall_sync"):
            raise ValueError("память не подключена")
        return {"text": mem._recall_sync(query, scope or "default", 8),
                "scope": scope or "default"}

    def memory_action(self, data: dict) -> dict:
        action, item_id = str(data.get("action") or ""), int(data.get("id") or 0)
        text = str(data.get("text") or "")
        if action == "fact_delete":
            result = self.app.store.delete_fact(item_id)
        elif action in {"fact_pin", "fact_unpin"}:
            result = self.app.store.pin_fact(item_id, action == "fact_pin")
        elif action == "fact_update":
            result = self.app.store.update_fact(item_id, text)
        elif action == "fact_add":
            result = self.app.store.add_fact(
                text, scope=str(data.get("scope") or "default"))
        elif action == "persona_save":
            if len(text.strip()) < 10:
                raise ValueError("персона слишком короткая")
            self.app.store.persona_set(str(data.get("scope") or "default"),
                                       text, manual=True)
            result = "персона сохранена; автоматика её больше не перепишет"
        elif action in {"candidate_approve", "candidate_reject"}:
            result = self.app.store.resolve_candidate(item_id,
                                                       action == "candidate_approve")
        elif action in {"claim_keep", "claim_drop"}:
            entry = self.app.registry.plugins.get("memory")
            mem = getattr(entry, "instance", None) if entry else None
            if mem is None or not hasattr(mem, "core"):
                raise ValueError("ядро памяти не подключено")
            result = mem.core.confirm(item_id, keep=action == "claim_keep")
            if hasattr(mem, "after_confirm"):
                mem.after_confirm(item_id)
        else:
            raise ValueError("неизвестное действие памяти")
        return {"result": result}

    def _person_scopes(self) -> list[dict]:
        """Use memory scopes for chat participants and scopes with stored entries."""
        return self.memory()["scopes"]

    def habits_panel(self) -> dict:
        from ely.core.habits import WEEKDAY_DATIVE
        scopes = self._person_scopes()
        rows = []
        for item in scopes:
            scope = item["scope"]
            try:
                found = self.app.store.habits(scope)
            except Exception as error:                   # noqa: BLE001
                self.log.warning("привычки «%s» не прочитались: %s", scope, error)
                continue
            for row in found:
                day = int(row.get("weekday") or 0)
                row["когда"] = WEEKDAY_DATIVE[day] if 0 <= day < 7 else ""
                raw = row.get("episode_ids")
                if isinstance(raw, str):
                    try:
                        row["episode_ids"] = json.loads(raw)
                    except json.JSONDecodeError:
                        row["episode_ids"] = []
                rows.append(row)
        return {"scopes": scopes, "habits": rows}

    def habits_action(self, data: dict) -> dict:
        action = str(data.get("action") or "")
        habit_id = int(data.get("id") or 0)
        if action == "recompute":
            entry = self.app.registry.plugins.get("habits")
            plug = getattr(entry, "instance", None) if entry else None
            if plug is None or not hasattr(plug, "recompute"):
                raise ValueError("привычки не подключены")
            scope = str(data.get("scope") or "default")
            count = plug.recompute(scope)
            return {"result": f"пересчитано гипотез: {count}"}
        status = {"confirm": "confirmed", "reject": "rejected",
                  "reopen": "candidate"}.get(action)
        if status is None:
            raise ValueError("неизвестное действие привычек")
        if not self.app.store.habit_set_status(habit_id, status, time.time()):
            raise ValueError("привычка не найдена")
        return {"result": "готово"}

    def traits_panel(self) -> dict:
        scopes = self._person_scopes()
        rows = []
        for item in scopes:
            scope = item["scope"]
            try:
                rows.extend(self.app.store.traits(scope, "active"))
                rows.extend(self.app.store.traits(scope, "retired"))
            except Exception as error:                   # noqa: BLE001
                self.log.warning("черты «%s» не прочитались: %s", scope, error)
        return {"scopes": scopes, "traits": rows}

    def traits_action(self, data: dict) -> dict:
        action = str(data.get("action") or "")
        trait_id = int(data.get("id") or 0)
        if action == "retire":
            if not self.app.store.trait_set_status(trait_id, "retired", time.time()):
                raise ValueError("черта не найдена")
            return {"result": "черта отменена, запись осталась в истории"}
        if action == "restore":
            if not self.app.store.trait_set_status(trait_id, "active", time.time()):
                raise ValueError("черта не найдена")
            return {"result": "черта снова действует"}
        if action != "add":
            raise ValueError("неизвестное действие черт")
        text = " ".join(str(data.get("text") or "").split())
        origin = " ".join(str(data.get("origin") or "").split())
        kind = str(data.get("kind") or "preference")
        if kind not in ("preference", "decision", "principle"):
            raise ValueError("вид черты: preference, decision или principle")
        if len(text.split()) < 3:
            raise ValueError("черта — законченная фраза, не одно слово")
        if len(origin) < 3:
            raise ValueError("нужно происхождение: откуда эта черта")
        scope = str(data.get("scope") or "default")
        new_id = self.app.store.trait_add(
            scope, kind, text, origin=origin, source="panel", created=time.time())
        return {"result": f"черта #{new_id} записана"}

    def skills(self) -> dict:

        plugin = self.plugin_of("skills")
        used: dict[str, dict] = {}
        try:
            for row in self.app.store.db.execute(
                    "SELECT * FROM skill_usage").fetchall():
                used[str(row["name"])] = dict(row)
        except sqlite3.Error:
            used = {}
        votes = plugin.feedback() if hasattr(plugin, "feedback") else {}
        out = []
        for skill in plugin.all():
            vote = votes.get(skill.name, {})
            out.append({
                "name": skill.name, "description": skill.description,
                "stage": skill.stage, "body": skill.body,
                "tags": skill.tags, "tools": getattr(skill, "tools", []),
                "requires": getattr(skill, "requires", []),
                "origin": getattr(skill, "origin", ""),
                "path": str(skill.path),
                "files": [name for name, _size in skill.files()]
                if hasattr(skill, "files") else [],
                "tokens": round(len(skill.body) / 3.5),
                "usage": used.get(skill.name, {}),
                "issues": [{"level": level, "text": text}
                           for level, text in plugin.issues(skill)]
                if hasattr(plugin, "issues") else [],
                "helped": vote.get("helped", 0), "missed": vote.get("missed", 0),
                "notes": vote.get("notes", []),
                "history": plugin.history(skill.name)
                if hasattr(plugin, "history") else [],
            })
        return {"skills": out}

    def traces(self, turn: str = "", limit: int = 60) -> dict:

        db = self.app.store.db
        try:
            if turn:
                row = db.execute("SELECT id, at, session, scope, payload FROM "
                                 "traces WHERE id=?", (int(turn),)).fetchone()
                if row is None:
                    raise ValueError(f"нет хода #{turn}")
                payload = _trace_payload(row["payload"])
                if payload is None:
                    raise ValueError(f"Invalid trace #{turn}")
                return {"turn": {**dict(row), "payload": payload}}
            rows = db.execute(
                "SELECT id, at, session, scope, payload FROM traces "
                "ORDER BY at DESC LIMIT ?", (max(1, min(limit, 300)),)).fetchall()
        except sqlite3.OperationalError:
            return {"turns": []}
        out = []
        for row in rows:
            data = _trace_payload(row["payload"])
            if data is None:
                continue
            steps = data.get("steps") or []
            out.append({
                "id": row["id"], "at": row["at"], "session": row["session"],
                "scope": row["scope"], "model": data.get("model"),
                "elapsed": data.get("elapsed"),
                "offered": len(data.get("tools") or []),
                "called": len(steps),
                "blocked": sum(1 for s in steps if s.get("gate")),
                "stopped": data.get("stopped") or "",
                "input": str(data.get("input") or "")[:120],
            })
        return {"turns": out}

    def skill_action(self, data: dict) -> dict:
        """Reserve skill approval decisions for the person using the panel."""
        plugin = self.plugin_of("skills")
        action, name = str(data.get("action") or ""), str(data.get("name") or "")
        if action == "update":

            result = plugin.edit(
                name, str(data.get("body") or ""),
                str(data.get("description") or ""),
                tags=data.get("tags") if isinstance(data.get("tags"), str) else None,
                tools=data.get("tools") if isinstance(data.get("tools"), str) else None)
        elif action == "promote":
            result = plugin.promote(name, str(data.get("stage") or "tested"))
        elif action == "demote":
            result = plugin.promote(name, "draft")
        elif action == "drop":
            result = plugin.drop(name)
        elif action == "rollback":
            result = plugin.rollback(name, str(data.get("version") or ""))
        elif action == "create":
            result = plugin.create(name, str(data.get("description") or ""),
                                   str(data.get("body") or ""),
                                   str(data.get("tags") or ""),
                                   str(data.get("stage") or "tested"))
        elif action == "check":
            result = plugin.skill_check(name)
        else:
            raise ValueError("неизвестное действие скилла")
        return {"result": result}

    def journal(self, session: str = "") -> dict:
        root = Path(self._require_context().cfg.paths.home)
        if session:

            safe = session[:200]
            journal = Journal(root, safe)
            events = journal.read()

            talk = []
            for rec in events:
                message = rec.get("message") if rec.get("kind") == "message" else None
                if not isinstance(message, dict):
                    continue
                content = message.get("content")
                if isinstance(content, list):
                    content = " ".join(str(part.get("text") or "")
                                       for part in content if isinstance(part, dict))
                talk.append({
                    "t": rec.get("t"), "role": message.get("role", ""),
                    "text": str(content or "")[:4000],
                    "tool": message.get("name") or "",
                    "calls": [str((c.get("function") or {}).get("name") or "")
                              for c in message.get("tool_calls") or []],
                })
            return {"session": safe, "events": events[-400:], "talk": talk[-300:],
                    "complete": journal.is_complete()}
        return {"sessions": self.app.store.recent_sessions(limit=100),
                "unfinished": [path.stem for path in Journal.unfinished(root)]}

    def journal_search(self, q: str, limit: int = 60) -> dict:

        q = (q or "").strip()
        if len(q) < 3:
            return {"hits": []}

        like = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = self.app.store.db.execute(
            "SELECT session_id, role, ts, content FROM messages "
            "WHERE content LIKE ? ESCAPE '\\' ORDER BY ts DESC LIMIT ?",
            (f"%{like}%", limit)).fetchall()
        return {"hits": [{"session": r[0], "role": r[1], "ts": r[2],
                          "text": str(r[3] or "")[:240]} for r in rows]}

    @staticmethod
    def _masked_settings(text: str) -> str:
        lines = []
        for line in text.splitlines(keepends=True):
            match = _SECRET_KEY.match(line.rstrip("\r\n"))
            ending = "\n" if line.endswith("\n") else ""
            lines.append(f'{match.group(1)}"***"{ending}' if match else line)
        return "".join(lines)

    @staticmethod
    def _restore_settings_secrets(text: str, current: str) -> str:
        section = ""
        saved: dict[tuple[str, str], str] = {}
        for line in current.splitlines():
            if header := re.match(r"^\s*\[([^]]+)\]", line):
                section = header.group(1).strip()
            elif match := _SECRET_KEY.match(line):
                saved[(section, match.group(2).lower())] = match.group(3)
        section = ""
        out = []
        for line in text.splitlines(keepends=True):
            plain = line.rstrip("\r\n")
            ending = line[len(plain):]
            if header := re.match(r"^\s*\[([^]]+)\]", plain):
                section = header.group(1).strip()
                out.append(line)
                continue
            match = _SECRET_KEY.match(plain)
            if (match and match.group(3).strip() == '"***"' and
                    (section, match.group(2).lower()) in saved):
                out.append(match.group(1) +
                           saved[(section, match.group(2).lower())] + ending)
            else:
                out.append(line)
        return "".join(out)

    def settings(self) -> dict:
        path = Path(self._require_context().cfg.paths.home) / "ely.toml"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        return {"path": str(path), "toml": self._masked_settings(text)}

    def flags_list(self) -> dict:
        """List live switches for the settings panel."""
        from ely.kernel import flags as flags_mod
        out = []
        for key, label, about in flags_mod.SYSTEMS:
            raw = getattr(self._require_context().cfg, key, None)
            default = bool(raw.get("enabled", True)) if isinstance(raw, dict) else True
            out.append({"key": key, "label": label, "about": about,
                        "on": bool(flags_mod.get(key, "enabled", default)),
                        "override": flags_mod.overridden(key)})
        return {"systems": out}

    def flags_set(self, data: dict) -> dict:
        """Apply the system setting immediately and persist it across restarts."""
        from ely.kernel import flags as flags_mod
        key = str(data.get("key") or "")
        if key not in {k for k, _l, _a in flags_mod.SYSTEMS}:
            raise ValueError("не знаю такую систему")
        value = bool(data.get("value"))
        flags_mod.set_value(self._require_context().store, key, "enabled", value)
        return {"result": "ok", "key": key, "on": value}

    def settings_save(self, data: dict) -> dict:
        text = str(data.get("toml") or "")
        path = Path(self._require_context().cfg.paths.home) / "ely.toml"
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        text = self._restore_settings_secrets(text, current)
        tomllib.loads(text)

        temp = path.with_name(
            f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            temp.write_text(text, encoding="utf-8")
            Path(temp).replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return {"result": "настройки сохранены; применятся после перезапуска"}

    def tasks(self) -> dict:
        """Share the Mini App task schedule and reminders."""
        scheduler = self.app.registry.services.get("scheduler")
        tasks = []
        for task in getattr(scheduler, "tasks", {}).values():
            tasks.append({
                "id": task.id, "schedule": task.schedule, "kind": task.kind,
                "chat_id": getattr(task, "chat_id", None),
                "last_status": task.last_status or "ещё не запускалась",
                "last_run": getattr(task, "last_run", None) or 0,
            })
        reminders = []
        scopes = {str(u.get("scope") or "") for u in self.app.store.users()}
        scopes.add("default")
        for scope in sorted(scopes):
            if not scope:
                continue
            for item in self.app.store.daily_items(scope, limit=100):
                reminders.append({
                    "id": item["id"], "text": item.get("text") or "",
                    "scope": scope, "kind": item.get("kind") or "",
                    "due": item.get("due") or 0,
                })
        return {"tasks": tasks, "reminders": reminders}

    def tasks_action(self, data: dict) -> dict:
        action = str(data.get("action") or "")
        raw_id = str(data.get("id") or "")
        if action == "task_remove":
            scheduler = self.app.registry.services.get("scheduler")
            if scheduler is None or raw_id not in getattr(scheduler, "tasks", {}):
                raise ValueError("нет такой задачи")
            return {"result": scheduler.schedule_remove(raw_id)}
        if action == "reminder_cancel":
            self.app.store.daily_mark(int(raw_id), "cancelled")
            return {"result": "напоминание отменено"}
        raise ValueError(f"не знаю действия «{action}»")

    def queue_panel(self) -> dict:
        """Report active web turns, Telegram sessions and the heavy resource lock."""
        with self._jobs_lock:
            jobs = [{
                "id": j["id"], "state": j["state"],
                "question": j.get("question") or "",
                "started": j.get("started") or 0,
                "preview": (j.get("preview") or "")[:240],
                "live_tool": j.get("live_tool") or "",
            } for j in sorted(self._jobs.values(),
                              key=lambda x: x.get("started") or 0, reverse=True)[:12]]
        telegram: Any = self.app.registry.channels.get("telegram")
        tg = []
        for scope, pair in (getattr(telegram, "agents", None) or {}).items():
            agent = pair[0] if pair else None
            tg.append({
                "scope": scope,
                "busy": bool(getattr(agent, "busy", False)),
                "session": getattr(agent, "session_id", "") or "",
            })
        heavy = ""
        try:
            from ely.core.heavy import holder
            heavy = holder(self._require_context().cfg.paths.home) or ""
        except Exception as fault:  # noqa: BLE001
            _log.warning("plugin: сбой heavy.holder: %s", fault)
        return {"web": jobs, "telegram": tg,
                "queue": _queue_size(telegram), "heavy": heavy}

    def doctor(self) -> dict:
        """Summarize diagnostic issues directly in the panel."""
        checks: list[dict] = []

        def add(ok: bool, name: str, detail: str) -> None:
            checks.append({"ok": ok, "name": name, "detail": detail})

        try:
            ok, msg = self.app.llm.health()
            add(ok, "llama-server", msg)
        except Exception as error:  # noqa: BLE001
            add(False, "llama-server", str(error))

        for p in self.app.registry.status_table():
            if p["status"] in ("failed", "broken"):
                add(False, f"плагин {p['name']}", p.get("error") or p["status"])

        mem = self.app.registry.plugins.get("memory")
        mem_obj = getattr(mem, "instance", None) if mem else None
        if mem_obj is not None and hasattr(mem_obj, "digest_line"):
            try:
                line = mem_obj.digest_line()
                add("встал" not in line, "память", line)
            except Exception as error:  # noqa: BLE001
                add(False, "память", str(error))

        try:
            ver = int(self.app.store.db.execute(
                "PRAGMA user_version").fetchone()[0])
            want = getattr(type(self.app.store), "SCHEMA_VERSION", ver)
            add(ver >= want, "схема БД", f"v{ver}" + (f" (нужна ≥{want})"
                                                     if ver < want else ""))
        except Exception as error:  # noqa: BLE001
            add(False, "схема БД", str(error))

        mcp = self.app.registry.plugins.get("mcp")
        if mcp and mcp.instance and hasattr(mcp.instance, "health"):
            try:
                ok_m, msg_m = mcp.instance.health()
                add(ok_m, "mcp", msg_m)
            except Exception as error:  # noqa: BLE001
                add(False, "mcp", str(error))
            if hasattr(mcp.instance, "probe"):
                try:
                    for row in mcp.instance.probe(limit=2, timeout=5.0):
                        detail = (f"{row.get('tools', 0)} tools"
                                  if row.get("ok")
                                  else (row.get("error") or "?"))
                        add(bool(row.get("ok")),
                            f"mcp/{row.get('name')}", detail)
                except Exception as error:  # noqa: BLE001
                    add(False, "mcp probe", str(error))

        try:
            from ely.core.heavy import holder
            h = holder(self._require_context().cfg.paths.home)
            add(not h, "тяжёлая задача", h or "свободно")
        except Exception as error:  # noqa: BLE001
            add(True, "тяжёлая задача", str(error))

        if getattr(getattr(self._require_context().cfg, "telegram", None), "owner_only", False):
            add(True, "solo", "owner_only — гости молчат (/solo off)")

        bad = sum(1 for c in checks if not c["ok"])
        return {"checks": checks, "problems": bad}

    def health_table(self) -> dict:

        rows = []
        for row in self.app.registry.status_table():
            entry = self.app.registry.plugins.get(row["name"])
            instance = getattr(entry, "instance", None)
            line, ok = "", row["status"] == "loaded"
            if instance is not None:
                try:
                    ok_self, line = instance.health()
                    ok = ok and bool(ok_self)
                except Exception as error:               # noqa: BLE001
                    ok, line = False, f"health упал: {type(error).__name__}: {error}"
            rows.append({**row, "ok": ok, "health": str(line)[:300]})
        return {"plugins": rows}

    def _close_chat(self) -> None:
        with self._chat_lock:
            agent, self._agent = self._agent, None
            if agent is not None:
                agent.close()

    def stop(self) -> None:
        if getattr(self, "_stopping", False):
            return
        self._stopping = True
        if self._chat_lock.locked():
            threading.Thread(target=self._close_chat, name="ely-chat-close", daemon=True).start()
        else:
            self._close_chat()
        from .code_intelligence import SERVERS
        SERVERS.close()
        self.desktop_stop()
        cosy = getattr(self, "_cosy", None)
        if cosy is not None:
            cosy.stop()
        if self.server is not None:
            self.overlay_hints.stop.set()
            self.server.shutdown(); self.server.server_close(); self.server = None

    def teardown(self): self.stop()
    def health(self):
        return (True, "выключен" if not self.enabled else
                f"127.0.0.1:{self.port}, роль {self.role}")
