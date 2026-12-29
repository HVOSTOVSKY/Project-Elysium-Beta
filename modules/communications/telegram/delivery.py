"""User-scoped media delivery, owner notices and initiative receipts."""

import threading
import time

from ely.core.personal import owner_chat_id
from ely.i18n import pack
from ely.kernel import hook
from ely.kernel.turnctx import get_turn_id

from .api import acknowledged
from .initiative import InitiativeDelivery
from .media import MediaRouting
from .receipts import _lock


class Delivery(MediaRouting, InitiativeDelivery):
    def setup_delivery(self, ctx):
        self.cfg = ctx.cfg
        self._media_owner = {}
        self.notices = pack(getattr(ctx.cfg, "locale", "en"))["mini"]
        self._initiative_delivery = {}
        self._sent_turns = {}
        self._notices = {}
        self._notice_lock = threading.Lock()
        self._outage = None

    @property
    def notifications(self):
        return self.tg.notifications is True

    @notifications.setter
    def notifications(self, value):
        self.tg.notifications = value is True

    @property
    def attachments(self):
        return self.tg.attachments is True

    @attachments.setter
    def attachments(self, value):
        self.tg.attachments = value is True

    def _require_upload(self, chat):
        if not self.attachments or self.destination() != chat:
            raise PermissionError("Telegram file delivery is disabled or the owner changed")

    def _polish(self, chat, text):
        bus = getattr(getattr(self, "ctx", None), "bus", None)
        emit = getattr(bus, "emit_sync", None) or getattr(bus, "emit", None)
        if not emit or not text:
            return text
        event = emit("message.out", chat_id=int(chat), text=text, raw=False, hook_timeout=2.0)
        result = event.get("text") if event is not None else None
        return result if isinstance(result, str) and result.strip() else text

    def _send_once(self, chat, text, image=None):
        """Only committed deliveries suppress a subsequent send in this turn."""
        with _lock(chat):
            sent = self._sent_turns.get(get_turn_id())
            options = self._delivery_options(chat)
            key = (chat, options.get("thread"), text.strip())
            caption = "" if sent is not None and key in sent else self._polish(chat, text)

            def upload(dest, path):
                self._require_upload(dest)
                self.bot.send_file(dest, path, caption, **options)

            if image is not None and self._deliver_file(chat, image, upload, **options):
                if caption and sent is not None:
                    sent.add(key)
                return "OK"
            if not caption.strip():
                return "Already sent"
            message = self.bot.send(chat, caption, **options)
            if not acknowledged(message, chat, **options):
                raise RuntimeError("Telegram did not acknowledge the message")
            if sent is not None:
                sent.add(key)
            return "OK"

    def _progress(self, chat, text, state):
        if self._owner() != str(chat):
            return False
        if mid := state.get("message_id"):
            state["message_id"] = self.bot.edit(chat, mid, text)
            return bool(state["message_id"])
        message = self.bot.send(chat, text, silent=True)
        if not acknowledged(message, chat):
            return False
        state["message_id"] = message["message_id"]
        return True

    def _reporter(self, chat):
        from ely.core.work import record_progress

        state = {}

        def report(kind, data):
            if kind != "work_progress" or not self.menu.setting("progress", True):
                return
            with _lock(chat):
                candidate = {"progress_marks": dict(state.get("progress_marks", {}))}
                if not record_progress(candidate, data):
                    return
                try:
                    sent = self._progress(chat, str(data["text"])[:1500], state)
                except (OSError, RuntimeError):
                    return
                if sent is not False:
                    state["progress_marks"] = candidate["progress_marks"]

        return report

    def scheduled_chat(self, scope):
        channel, _, chat = scope.partition(":")
        if (self.bot and self.tg.enabled and channel in {"telegram", "tg"}
                and chat.isascii() and chat.isdigit() and len(chat) <= 19
                and not chat.startswith("0") and self._allowed(chat)):
            return int(chat)
        return None

    def send_scheduled(self, scope, text, *, notice=False):
        chat = self.scheduled_chat(scope)
        if not chat or not text:
            return False
        bot = self.bot
        text = self._polish(chat, text)
        if bot is not self.bot or self.scheduled_chat(scope) != chat:
            return False
        if notice and (not self.notifications or self._owner() != str(chat)):
            return False
        result = bot.send(chat, text, prose=True)
        return acknowledged(result, chat)

    def panel_notice(self, data):
        owner = owner_chat_id(self)
        if (not owner or not self.notifications or not self.tg.enabled
                or not self.bot or not self._allowed(owner)):
            raise PermissionError("Owner notifications are disabled")
        text = data.get("text", "")
        files = data.get("files", [])
        if (not isinstance(text, str) or len(text) > 4000
                or not isinstance(files, list) or len(files) > 10
                or not all(isinstance(path, str) and path.strip() for path in files)
                or not (text.strip() or files) or files and not self.attachments):
            raise ValueError("Invalid notification")
        bot = self.bot

        def check_policy():
            if (not self.notifications or not self.tg.enabled or self.bot is not bot
                    or owner_chat_id(self) != owner or not self._allowed(owner)
                    or (files and not self.attachments)):
                raise PermissionError("Telegram notification permissions changed")

        exports = [self.exported(path) for path in files]
        with _lock(owner):
            caption = self._polish(owner, text.strip()) if text.strip() else ""
            if caption and (not exports or len(caption.encode("utf-16-le")) > 2048):
                check_policy()
                if not acknowledged(bot.send(owner, caption), owner):
                    raise RuntimeError("Telegram did not acknowledge the notification")
                caption = ""
            for path in exports:
                check_policy()
                bot.send_file(owner, path, caption)
                caption = ""
        return {"ok": True}

    def system_notice(self, text, chat_id=None):
        if not self.bot or not text:
            return False
        dest = self._owner() if chat_id is None else chat_id
        if not dest or not self._allowed(dest):
            return False
        return self._safe_send(dest, text)

    def _safe_send(self, chat_id, text):
        """System messages go only to the configured owner with notifications enabled."""
        if not self.notifications or self._owner() != str(chat_id):
            return False
        return self.send_scheduled(f"telegram:{chat_id}", text, notice=True)

    def _owner(self):
        first = next(iter(self.tg.admin_chats), "")
        if self.bot and first and self._allowed(first):
            return str(first)
        return None

    def _notify(self, key, message, *, scope=None, interval=60):
        owner = self._owner()
        if not self.notifications or not self.tg.enabled or not owner or not message:
            return None
        if scope and scope not in {"default", "system", "telegram:" + owner}:
            return None
        key = (owner, key)
        with self._notice_lock:
            now = time.monotonic()
            if now - self._notices.get(key, -interval) < interval:
                return None
            self._notices[key] = now
        sent = False
        try:
            sent = self._safe_send(int(owner), message[:500])
            return owner if sent else None
        finally:
            if not sent:
                with self._notice_lock:
                    if self._notices.get(key) == now:
                        self._notices.pop(key)

    @hook("gm.canon_notice")
    def canon_notice(self, ev):
        from uuid import uuid4

        from ely.core.scope import current_scope

        owner = self._owner()
        if not owner or not self.notifications or not self.tg.enabled:
            return
        if ev.get("scope") != f"telegram:{owner}" or current_scope() != ev["scope"]:
            return
        ref = getattr(self, "_game_transport", None)
        transport = ref() if ref else None
        if (not transport or transport.stop.is_set() or transport.token != self.bot.token
                or not transport._allowed(owner, owner)):
            return
        plugin = transport.chat.app.registry.plugins.get("gm")
        if not plugin or not plugin.instance:
            return
        gm = plugin.instance
        key, revision = ev["campaign"], ev["revision"]
        state = gm._read(key)
        if not state or state["turn"] != revision:
            return
        warning = gm.reviews.view(key, state).get("canon_warning")
        if not warning:
            return
        menu = transport._menu(1, (transport.key, "canon:" + uuid4().hex), owner)
        menu.row(menu.button("rewrite_scene", key, "", revision, warning["rewrite"]))
        with transport.db.transaction():
            menu.persist()
            keyboard = menu.markup()["inline_keyboard"]
        self.bot.send(int(owner), warning["message"], keyboard=keyboard, prose=True)

    @hook("model.down")
    def unavailable(self, ev):
        if not ev.get("planned"):
            recipient = self._notify("offline", self.notices["model_down"])
            if recipient:
                self._outage = recipient

    @hook("model.up")
    def available(self, ev):
        recipient, self._outage = self._outage, None
        if recipient:
            self._notify("online", self.notices["model_up"], scope=f"telegram:{recipient}")

    @hook("model.swap.notice")
    def swapping(self, ev):
        self._notify("swap", self.notices["model_swap"], scope=ev.get("scope"))

    @hook("owner.alert")
    def alert(self, ev):
        self._notify("alert", str(ev.get("text") or ev.get("message") or ""), scope=ev.get("scope"))

    @hook("comfy.progress")
    def progress(self, ev):
        if self.menu.setting("progress", True):
            self._notify("progress", str(ev.get("text") or ""), scope=ev.get("scope"), interval=30)
