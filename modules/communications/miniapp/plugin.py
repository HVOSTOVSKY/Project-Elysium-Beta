"""Bind the Mini App to loopback and refresh the menu for allowed private chats."""

import logging
import os
import threading
import time
from contextlib import ExitStack, contextmanager

from ely.connect import miniapp_url
from ely.i18n import pack
from ely.kernel import Plugin

from . import server, tunnel

log = logging.getLogger(__name__)


class MiniApp(Plugin):
    url = ""
    patience = 60
    poll = 0.5

    def setup(self, ctx):
        self.ctx = ctx
        self.app = None
        self._publish_lock = threading.Lock()
        self._published = set()

    def start(self):
        """Classic profiles run services directly. Explicit clients use run.launch."""
        ctx = self.ctx
        if ctx is None:
            return
        cfg = self.app.cfg
        if (not cfg.legacy_profile or getattr(self, "_running", None)
                or {"clients", "services"}.intersection(cfg.raw_sections)):
            return
        options = cfg.raw_sections.get("miniapp", {})
        tg = cfg.telegram
        web = self.app.registry.channels.get("local_web")
        if (not tg.enabled or not tg.token or not web or not web.enabled
                or options.get("enabled", True) is not True):
            return
        origin = tg.webapp_url
        quick = options.get("quick_tunnel", not origin and
                            os.environ.get("ELY_MINIAPP_QUICK_TUNNEL") == "1") is True
        with ExitStack() as stack:
            listener = self.make(int(options.get("port", 8771)))
            stack.callback(listener.server_close)
            worker = threading.Thread(target=listener.serve_forever, name="miniapp-http", daemon=True)
            worker.start()
            stack.callback(worker.join, 5)
            stack.callback(listener.shutdown)
            stack.enter_context(self.active(listener, origin, quick=quick))
            if self.ctx is not ctx:
                return
            self._server = listener
            self._running = stack.pop_all()

    def stop(self):
        stack = getattr(self, "_running", None)
        if stack:
            self._running = self._server = None
            stack.close()

    def teardown(self):
        super().teardown()
        try:
            self.stop()
        finally:
            self.on_url("")

    def health(self):
        if getattr(self, "_quick", False):
            if not self.url:
                return False, "Mini App tunnel pending"
            if not self._published:
                return False, "Mini App menu pending"
            return True, "Mini App tunnel and menu active"
        return True, "Mini App configured" if self.url else "Mini App local"

    def _upstream(self):
        web = self.app.registry.channels.get("local_web")
        return f"http://127.0.0.1:{web.port}" if web and web.port else ""

    def make(self, port):
        web = self.app.registry.channels["local_web"]
        if not web.access_key:
            raise ValueError("Missing Local Web key")

        def current():
            if self.app.registry.channels.get("local_web") is not web:
                return ""
            return self._upstream()

        return server.make(("127.0.0.1", port), current, access_key=web.access_key)

    @contextmanager
    def active(self, listener, origin, *, quick=False):
        if quick and origin:
            raise ValueError("Choose an origin or a temporary Mini App tunnel")
        self._quick = quick
        route = tunnel.Tunnel(listener, self.on_url) if quick else None
        if route:
            route.start()
        else:
            self.on_url(origin)
        try:
            yield
        finally:
            if route:
                route.stop()
            self.on_url("")
            self._quick = False

    def _clear_buttons(self):
        with self._publish_lock:
            for bot, room in self._published:
                try:
                    bot.call(
                        "setChatMenuButton",
                        chat_id=room,
                        menu_button={"type": "commands"},
                    )
                except (OSError, ValueError, RuntimeError) as error:
                    log.warning("Cannot reset Mini App menu (%s)", type(error).__name__)
            self._published.clear()

    def on_url(self, base):
        if base and self.ctx is None:
            return None
        url = miniapp_url(base)
        if self.url == url:
            return None
        self.url = url
        if not url:
            if getattr(self, "_quick", False):
                self._clear_buttons()
            return None
        worker = threading.Thread(
            target=self._announce, args=(url,), name="miniapp-button", daemon=True
        )
        worker.start()
        return worker

    def _announce(self, url):
        ctx = self.ctx
        for _ in range(self.patience):
            if ctx is None or self.ctx is not ctx or self.url != url:
                return
            channel = self.app.registry.channels.get("telegram")
            try:
                bot = getattr(channel, "bot", None)
            except RuntimeError:
                bot = None
            if bot:
                break
            time.sleep(self.poll)
        else:
            log.warning("Mini App menu unavailable, Telegram did not start")
            return
        label = pack(getattr(getattr(self.app, "cfg", None), "locale", "ru"))["ui"][
            "name"
        ]
        rooms = list(dict.fromkeys(map(str, channel._audience())))
        for attempt in range(4):
            retry = []
            with self.__dict__.setdefault("_publish_lock", threading.Lock()):
                for room in rooms:
                    if (self.ctx is not ctx or self.url != url
                            or channel is not self.app.registry.channels.get("telegram")):
                        return
                    if not (room.isascii() and room.isdecimal() and len(room) <= 19
                            and 0 < int(room) < 2**63):
                        continue
                    if hasattr(channel, "_allowed") and not channel._allowed(room):
                        continue
                    if getattr(getattr(channel, "tg", channel), "owner_only", False) and channel.role_of(room) != "admin":
                        continue
                    try:
                        if channel.bot is not bot or self.ctx is not ctx or self.url != url:
                            return
                        bot.call(
                            "setChatMenuButton",
                            chat_id=int(room),
                            menu_button={
                                "type": "web_app",
                                "text": label,
                                "web_app": {"url": url},
                            },
                        )
                        if getattr(self, "_quick", False):
                            self._published.add((bot, int(room)))
                    except (OSError, ValueError, RuntimeError) as error:
                        log.warning("Mini App menu unavailable (%s)", type(error).__name__)
                        retry.append(room)
            if not retry or attempt == 3:
                break
            rooms = retry
            time.sleep(self.poll * 2**attempt)


MiniAppPlugin = MiniApp
