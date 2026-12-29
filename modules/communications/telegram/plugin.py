"""Telegram capabilities shared with the durable transport and Mini App."""

from contextvars import ContextVar
from queue import Queue
from threading import RLock

from ely.core.personal import owner_chat_id
from ely.core.scope import current_role, current_scope
from ely.core.vision import draw_from_image, image_as_sample
from ely.kernel import Plugin, Risk, tool

from .api import Bot
from .delivery import Delivery
from .format import extract_media
from .forum import Forum, group_allowed
from .game import GameMenu
from .home import HomeMenu
from .inbox import Inbox
from .media import private_address, private_recipient
from .memory_menu import MemoryMenu
from .receipts import MediaReceipts, _lock
from .receive import receive
from .rich import plain_folds, split_rich, to_rich
from .sticker_pack import MIN_GAP_TURNS, Gap, Pack, _norm, _sticker_key
from .turns import IDLE_EVICT as IDLE_EVICT
from .turns import Job as Job
from .turns import Turns
from .ui import Menu
from .voice import VoiceReplies


class Telegram(VoiceReplies, Turns, Delivery, MediaReceipts, Plugin):
    game_menu = GameMenu
    forum = Forum
    group_allowed = staticmethod(group_allowed)
    memory_menu = MemoryMenu
    home_menu = HomeMenu
    _draw_from_image = staticmethod(draw_from_image)
    _image_as_sample = staticmethod(image_as_sample)
    receive = receive
    inbox = Inbox

    def setup(self, ctx):
        self.ctx = ctx
        self.app = None
        self.tg = ctx.cfg.telegram
        self._stickers = ctx.cfg.paths.home / "stickers"
        self._sticker_lock = RLock()
        self._gap = Gap(min_turns=MIN_GAP_TURNS, path=self._stickers / "usage.json")
        self._agents_lock = RLock()
        self.agents = {}
        self.jobs = Queue()
        self.conversation = ContextVar("telegram_chat")
        self.active_turn = ContextVar("telegram_active_turn", default=None)
        self.cancelled = set()
        self.incoming = ContextVar("telegram_incoming", default=None)
        self.setup_delivery(ctx)
        self.menu = Menu(self)
        self.setup_voice()
        self.bot = Bot(self.tg.token) if self.tg.token else None

    def attachment_text(self, room, text, unavailable, *, thread=None):
        body, paths = extract_media(text)
        if not paths:
            return text
        if body:
            return body
        chat = int(room)
        with _lock(chat):
            cache = self._recent(chat)
            sent = {
                str(path) for (topic, path), (_, _, ok) in cache.items()
                if topic == thread and ok
            }
        return "" if all(path in sent for path in paths) else unavailable

    plain_folds = staticmethod(plain_folds)

    @staticmethod
    def parts(text):
        if not text:
            return []
        return split_rich(to_rich(text, prose=True), limit=1900)

    def webapp_url(self):
        from ely.connect import miniapp_url

        service = self.app.registry.services.get("miniapp")
        return getattr(service, "url", "") or miniapp_url(
            self.tg.webapp_url, studio=service is not None
        )

    @property
    def owner_only(self):
        return self.tg.owner_only

    @owner_only.setter
    def owner_only(self, value):
        self.tg.owner_only = value

    def _audience(self):
        return [str(v) for v in self.tg.allowed_chats]

    def _allowed(self, chat):
        return str(chat) in self._audience() and (not self.owner_only or str(chat) in map(str, self.tg.admin_chats))

    def role_of(self, chat):
        if not self._allowed(chat):
            return "guest"
        if str(chat) in map(str, self.tg.admin_chats):
            return "admin"
        return "moderator" if str(chat) in map(str, self.tg.moderator_chats) else "guest"

    def access_decide(self, chat, action):
        if action not in ("approve", "deny") or action == "approve" and not self._allowed(chat):
            raise ValueError("Configure access in the local allowlist first")
        if not self.app.store.decide_access(chat, action == "approve"):
            raise ValueError("No pending request")
        return self.app.store.access_status(chat)

    def destination(self, chat_id=""):
        if current_role() != "admin" or not self.bot:
            raise PermissionError("Telegram unavailable")
        chat = chat_id or next(iter(self.tg.admin_chats), "")
        job = self.active_turn.get()
        if job and (job.own or job.shared) and (
            str(chat) != str(job.chat_id) or self._stopping()
        ):
            raise PermissionError("Telegram recipient changed")
        if not chat or not self._allowed(chat):
            raise PermissionError("Unlisted destination")
        return int(chat)

    @tool("Send an explicitly requested message to an allowed Telegram chat.", risk=Risk.DANGER)
    def telegram_notify(self, text: str, chat_id: str = "") -> str:
        dest = self.destination(chat_id)
        return self._send_once(dest, text)

    @tool("Notify the configured owner by Telegram after confirmation.", risk=Risk.DANGER)
    def tell_owner(self, text: str, image: str = "") -> str:
        if not image:
            return self.telegram_notify(text)
        dest = self.destination()
        source = self.exported(image)
        if source.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
            raise ValueError("Expected an image export")
        return self._send_once(dest, text, source)

    def learning_catalog(self):
        pack = Pack.active(self._stickers.parent)
        if pack is None and ((self._stickers / "active").exists() or (self._stickers / "active").is_symlink()):
            return Pack("unavailable", [])
        return pack

    def active_sticker_pack(self):
        pack = self.learning_catalog()
        if pack is None:
            return None
        owner = owner_chat_id(self)
        if (owner and current_scope() == f"telegram:{owner}" and current_role() == "admin"
                and self.role_of(owner) == "admin"):
            return pack
        return Pack(pack.name, [row for row in pack.rows if not row.get("owner_only")])

    @staticmethod
    def sticker_words(text):
        return set(_norm(text).split())

    def sticker_turn(self, room, message_id):
        with self._sticker_lock:
            self._gap.turn(room, message_id)

    @tool("Search sticker situations. Use * and offset to page through the full catalog.")
    def list_stickers(self, query: str = "", offset: int = 0) -> str:
        pack = self.active_sticker_pack()
        if pack is not None:
            return pack.describe(query, offset)
        names = [n for n in self.tg.stickers if query == "*" or query.casefold() in n.casefold()]
        return ", ".join(names[max(0, offset):max(0, offset) + 30])

    def _delivery_options(self, dest):
        job = self.active_turn.get()
        if not job:
            return {}
        if self._stopping():
            raise PermissionError("Telegram turn stopped")
        if job.chat_id != dest:
            return {}
        if private_address(current_scope()) != (dest, job.thread):
            raise PermissionError("Telegram topic changed")
        return {"thread": job.thread} if job.thread else {}

    def _current_destination(self):
        scope = current_scope()
        chat = private_recipient(scope)
        if not chat or not scope.startswith("telegram:"):
            raise ValueError("No current Telegram chat")
        job = self.active_turn.get()
        topic = job.thread if job else None
        if scope != f"telegram:{chat}" + (f"#t{topic}" if topic else ""):
            raise ValueError("Telegram topic changed")
        if job and (job.chat_id != chat or self._stopping()):
            raise PermissionError("Telegram recipient changed")
        return self.destination(chat), ({"thread": topic} if topic else {})

    @tool("Send a configured sticker to the current Telegram chat.", risk=Risk.DANGER)
    def send_sticker(self, emotion: str) -> str:
        with self._sticker_lock:
            dest, options = self._current_destination()
            pack = self.active_sticker_pack()
            if pack is not None:
                file_id = pack.pick(emotion)
            else:
                key = _sticker_key(emotion, list(self.tg.stickers))
                file_id = self.tg.stickers.get(key) if key else None
            if not file_id:
                raise ValueError("No matching sticker")
            reason = self._gap.allow(dest, file_id=file_id)
            if reason:
                return reason
            self.bot.sticker(dest, file_id, **options)
            self._gap.sent(dest, file_id=file_id)
        return "OK"

    def _original(self):
        data = self.incoming.get()
        dest, options = self._current_destination()
        job = self.active_turn.get()
        if (not data or not data[1] or str(dest) != str(data[0])
                or (job and job.message_id != data[1])):
            raise ValueError("No original Telegram message")
        return dest, data[1], options

    @tool("React to the current message after confirmation.", risk=Risk.DANGER)
    def react_to_message(self, emoji: str) -> str:
        dest, message_id, _ = self._original()
        self.bot.react(dest, message_id, emoji)
        return "OK"

    @tool("Quote part of the current message after confirmation.", risk=Risk.DANGER)
    def reply_with_quote(self, text: str, quote: str) -> str:
        dest, message_id, options = self._original()
        self.bot.send(dest, text, reply_to=message_id, quote=quote, **options)
        return "OK"

    @tool("Send a poll after confirmation. quiz_answer is one-based, or zero for an ordinary poll.",
          risk=Risk.DANGER)
    def ask_poll(self, question: str, options: list[str], quiz_answer: int = 0) -> str:
        dest, _, address = self._original()
        choices = [x.strip() for x in options if x.strip()]
        if not 2 <= len(choices) <= 12 or not 0 <= quiz_answer <= len(choices):
            raise ValueError("Poll choices")
        self.bot.poll(dest, question, choices, quiz_answer - 1 if quiz_answer else None, **address)
        return "OK"

    @staticmethod
    def _owner_file(real, root=None):
        from ely.paths import profile_home

        root = (root or profile_home()).resolve()
        try:
            path = real.resolve(strict=True)
            return path.is_file() and path.stat().st_size <= 50 * 2**20 and any(
                path.is_relative_to(root / folder) for folder in
                ("exports", "output", "music/exports", "video/exports", "design/exports", "speech")
            )
        except (OSError, RuntimeError):
            return False

    def exported(self, name):
        root = self.cfg.paths.home.resolve()
        path = (root / name).resolve(strict=True)
        if not self._owner_file(path, root):
            raise PermissionError("Select a file from the profile exports")
        return path

    @tool("Deliver a file to the requesting panel or send an export to the owner after confirmation.", risk=Risk.DANGER)
    def send_file(self, path: str) -> str:
        from .window_files import offer

        if result := offer(self, path):
            return result
        if not getattr(self, "bot", None):
            return "ОШИБКА: Telegram недоступен"
        dest = self.destination()
        source = self.exported(path)
        options = self._delivery_options(dest)

        def send(chat, file):
            self._require_upload(chat)
            self.bot.send_file(chat, file, **options)

        if not self._deliver_file(dest, source, send, **options):
            return "Already sent"
        return "OK"

    @tool("Send a group of exported images to the owner after confirmation.", risk=Risk.DANGER)
    def send_media_group(self, paths: str, caption: str = "") -> str:
        dest = self.destination()
        files = [self.exported(p.strip()) for p in paths.splitlines() if p.strip()]
        with _lock(dest):
            if self.destination() != dest:
                raise PermissionError("Owner changed")
            options = self._delivery_options(dest)
            if any(self._was_sent(dest, p, **options) for p in files):
                return "Already sent"
            self._require_upload(dest)
            self.bot.media_group(dest, files, caption, **options)
            self._note_sent(dest, files, **options)
        return "OK"

    @tool("Publish an explicitly approved public article to Telegraph.", risk=Risk.DANGER)
    def publish_article(self, title: str, body: str, update: bool = False) -> str:
        from .telegraph import Telegraph
        self.destination()
        article = Telegraph(self.app.cfg.paths.home / "telegraph.token")
        scope = current_scope()
        if update:
            url = self.app.store.user_setting(scope, "last_article", "")
            if not url:
                raise ValueError("No article in this conversation")
            return article.edit(url, title, body)
        url = article.publish(title, body)
        self.app.store.set_user_setting(scope, "last_article", url)
        return url


TelegramPlugin = Telegram
