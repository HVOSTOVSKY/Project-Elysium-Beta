"""Durable intake for one bot. Only the consumer generates and delivers replies."""

import json
import logging
import re
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from threading import Event, Lock, Thread
from uuid import uuid4
from weakref import ref

from ely.core.initiative import DRAWINGS, OPENERS
from ely.core.personal import private_chat
from ely.telegram_updates import topic_key

from .photo_history import PhotoHistory
from .preview import Preview
from .turns import Job

log = logging.getLogger(__name__)


@dataclass
class Request:
    text: str | None
    message: int | None
    callback: str | None = None
    attachment: dict | None = None
    owner: bool = False
    work_id: int = 0
    notice: bool = False
    ready_at: float = 0
    moderator: bool = False
    initiative_at: float | None = None
    panel_link: str = ""
    thread: int | None = None
    player: str = ""
    photo_reply: int | None = None

    def encode(self):
        return json.dumps(asdict(self), ensure_ascii=False)


class Inbox:
    def __init__(self, transport):
        self.transport = transport
        self.key = transport.key
        if getattr(transport, "token", None) and hasattr(transport.rich, "game_menu"):
            transport.rich._game_transport = ref(transport)
        self._initial_bot_token = getattr(transport.rich.bot, "token", None)
        self.db = transport.db
        self.guard = Lock()
        self.photos = PhotoHistory()
        self.ready = Event()
        self.current = None
        self.background = False
        with self.db.transaction():
            self.db.execute("""CREATE TABLE IF NOT EXISTS telegram_inbox(
                channel TEXT NOT NULL, event TEXT NOT NULL, room TEXT NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY(channel,event))""")

            self.db.execute("""CREATE TABLE IF NOT EXISTS telegram_voice_replies(
                channel TEXT NOT NULL, event TEXT NOT NULL, asked INTEGER NOT NULL,
                PRIMARY KEY(channel,event))""")

    def remember_voice(self, ids, job, answer):
        t = self.transport
        if (
            not job
            or not answer or answer != job.answer
            or getattr(t.rich.bot, "token", None) != t.token
        ):
            return
        service = t.chat.app.registry.services.get("tts")
        asked = t.rich.voice_intent(job, service)
        if asked is not None:
            self.db.execute(
                "INSERT INTO telegram_voice_replies VALUES(?,?,?)", (*ids, int(asked))
            )

    def take_voice(self, ids):
        row = self.db.execute(
            "SELECT asked FROM telegram_voice_replies WHERE channel=? AND event=?", ids
        ).fetchone()
        if row:
            self.db.execute(
                "DELETE FROM telegram_voice_replies WHERE channel=? AND event=?", ids
            )
            return bool(row[0])
        return None

    def speak(self, room, answer, asked, *, thread=None):
        t = self.transport
        service = t.chat.app.registry.services.get("tts")
        job = self.current

        def allowed():
            return (
                not t.stop.is_set()
                and t._allowed(room, room)
                and (not job or not job.stop.is_set())
                and (not job or not job.authorized or job.authorized())
                and getattr(t.rich.bot, "token", None) == t.token
            )

        if service and allowed():
            t.rich._speak_back(int(room), answer, asked, service=service, guard=allowed, thread=thread)

    def work_allowed(self, room):
        t = self.transport
        return (
            not t.stop.is_set()
            and t._allowed(room, room)
            and t.rich.bot is not None
            and self._initial_bot_token == t.rich.bot.token == t.token == t.rich.tg.token
            and private_chat(t.chat.app, "owner_work_chat") == f"telegram:{room}"
        )

    def moderator_allowed(self, room):
        channel = self.transport.rich
        return (
            self.recipient_allowed(room)
            and channel.tg.enabled is True
            and self._initial_bot_token == self.transport.token == channel.tg.token
            and channel.role_of(room) == "moderator"
        )

    def seated(self, room, thread=None):
        return bool(self.db.execute(
            "SELECT 1 FROM telegram_tables WHERE channel=? AND sender=?",
            (topic_key(self.key, room, thread), room),
        ).fetchone())

    def panel_link(self, room):
        t = self.transport
        panel = t.chat.app.registry.channels.get("local_web")
        if not (panel and getattr(panel, "enabled", False) and self.work_allowed(room)
                and self._initial_bot_token == t.token == t.rich.tg.token
                and not self.seated(room)):
            return ""
        return panel.telegram_link(t.rich, room)

    def initiative_allowed(self, room, request=None):
        t = self.transport
        tg = t.rich
        will = t.chat.app.registry.services.get("will")
        if not (
            self.background and not t.stop.is_set() and getattr(tg, "work_queue", None) is self
            and tg.notifications and tg.tg.notifications is True
            and self._initial_bot_token == t.token == tg.tg.token
            and self.work_allowed(room) and not self.seated(room)
            and will and will.telegram_initiatives_enabled()
        ):
            return False
        if request is None:
            return True
        return bool(
            request.owner and not (request.moderator or request.work_id or request.notice
                or request.callback or request.attachment or request.message)
            and isinstance(request.text, str) and len(request.text) <= 16000
            and request.text.startswith(OPENERS)
            and (not request.text.startswith(DRAWINGS)
                 or (will.draw and tg.attachments and tg.tg.attachments is True))
            and 0 <= will.clock() - request.initiative_at < 600
        )

    def enqueue_initiative(self, room, text):
        if not self.initiative_allowed(room):
            return False
        will = self.transport.chat.app.registry.services["will"]
        request = Request(text, 0, owner=True, initiative_at=will.clock(), panel_link=self.panel_link(room))
        if not self.initiative_allowed(room, request):
            return False
        with self.db.transaction():
            if self.db.execute(
                "SELECT 1 FROM telegram_inbox WHERE channel=? AND room=?",
                (self.key, room),
            ).fetchone():
                return False
            self.db.execute(
                "INSERT INTO telegram_inbox VALUES(?,?,?,?)",
                (self.key, "initiative:" + uuid4().hex, room, request.encode()),
            )
        self.ready.set()
        return True

    def authorized(self, room, request):
        if request.thread is not None and (
            type(request.thread) is not int or not 0 < request.thread < 2**63
            or request.owner or request.moderator or request.panel_link
            or request.work_id or request.notice or request.initiative_at is not None
        ):
            return False
        if room.startswith("-") or request.player:
            return bool(
                room.startswith("-") and request.player
                and not (request.owner or request.moderator or request.attachment
                         or request.panel_link or request.work_id or request.notice
                         or request.initiative_at is not None)
                and self.transport._allowed(room, request.player)
            )
        if request.panel_link and (
            not request.owner or request.moderator or request.callback or request.attachment
            or request.work_id or request.notice or self.panel_link(room) != request.panel_link
        ):
            return False
        if request.initiative_at is not None:
            return self.initiative_allowed(room, request)
        if request.moderator:
            return (
                not (request.owner or request.work_id or request.callback or request.attachment)
                and self.moderator_allowed(room)
            )
        if request.owner:
            return self.work_allowed(room)
        return self.recipient_allowed(room)

    def work_session(self, room):
        return f"{self.key}-{room}"

    def recipient_allowed(self, room):
        t = self.transport
        return (
            t._allowed(room, room)
            and getattr(t.rich.bot, "token", None) == self._initial_bot_token
        )

    def can_send(self, event, room):
        if not room.startswith("-") and not self.recipient_allowed(room):
            return False
        row = self.db.execute(
            "SELECT payload FROM telegram_inbox WHERE channel=? AND event=? AND room=?",
            (self.key, event, room),
        ).fetchone()
        if not row:
            return not room.startswith("-") and not event.startswith(("work:", "initiative:"))
        return self.authorized(room, Request(**json.loads(row[0])))

    def enqueue_work(self, row, text, *, notice=False):
        room = row["scope"].removeprefix("telegram:")
        if (
            not self.work_allowed(room)
            or not self.background
            or row["work_session"] != self.work_session(room)
        ):
            return False
        key = row["id"]
        prefix = f"work:{key}:"
        payload = Request(text, 0, owner=True, work_id=key, notice=notice).encode()
        with self.db.transaction():
            if not self.db.execute(
                "SELECT 1 FROM telegram_inbox WHERE channel=? AND event LIKE ?",
                (self.key, prefix + "%"),
            ).fetchone():
                self.db.execute(
                    "INSERT INTO telegram_inbox VALUES(?,?,?,?)",
                    (self.key, prefix + uuid4().hex, room, payload),
                )
        self.ready.set()
        return True

    def _valid_work(self, room, key, notice):
        if not self.work_allowed(room):
            return False
        entry = self.transport.chat.app.registry.plugins.get("goals")
        goals = getattr(entry, "instance", None)
        if goals is None:
            return False
        row = goals.work.get(key)
        return (
            row.get("scope") == "telegram:" + room
            and row.get("work_session") == self.work_session(room)
            and row.get("work_origin") == "telegram"
            and not row.get("work_token")
            and row.get("status") == ("blocked" if notice else "active")
            and bool(row.get("work_pending")) == notice
        )

    def _collect_album(self, ids, room, message, attachment, thread):
        row = self.db.execute(
            "SELECT payload FROM telegram_inbox WHERE channel=? AND event=? AND room=?",
            (*ids, room),
        ).fetchone()
        parts = json.loads(row[0])["attachment"]["album"] if row else {}
        if str(message) in parts or len(parts) >= 10:
            return
        parts[str(message)] = attachment
        request = Request(
            None, min(map(int, parts)), attachment={"album": parts},
            ready_at=time.time() + 1.5, thread=thread,
        )
        self.db.execute(
            "INSERT INTO telegram_inbox VALUES(?,?,?,?) "
            "ON CONFLICT(channel,event) DO UPDATE SET payload=excluded.payload",
            (*ids, room, request.encode()),
        )

    def accept(
        self,
        event,
        room,
        user,
        text,
        message_id,
        *,
        callback=None,
        attachment=None,
        direct=False,
        thread=None,
        photo_reply=None,
    ):
        if thread is not None and (type(thread) is not int or not 0 < thread < 2**63):
            return
        group_chat = room.startswith("-")
        if group_chat:
            if not self.transport._allowed(room, user) or attachment:
                return
            if not callback and isinstance(text, str) and not text.lstrip().startswith("/"):
                game = self.transport.rich.forum(self.transport, room, user, thread)
                if not self.db.execute(
                    "SELECT 1 FROM telegram_tables WHERE channel=? AND sender=?",
                    (game.table, room),
                ).fetchone():
                    return
        elif (
            not self.transport._allowed(room, user)
            or not room.isascii()
            or not room.isdigit()
            or len(room) > 19
            or room.startswith("0")
        ):
            return
        album = None
        if attachment:
            group = attachment.get("media_group_id")
            if (
                isinstance(group, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,96}", group)
                and type(message_id) is int and message_id > 0
                and ("photo" in attachment or "document" in attachment)
            ):
                album = f"album:{room}:{group}" + (f"#t{thread}" if thread else "")
            attachment = {
                key: attachment[key]
                for key in ("caption", "photo", "voice", "audio", "video_note", "document", "sticker")
                if key in attachment
            }
        elif not isinstance(text, str) or not 0 < len(text.strip()) <= 16000:
            return
        eligible = bool(
            direct and not group_chat and thread is None
            and not callback
            and not attachment
            and not text.lstrip().startswith("/")
        )
        owner = eligible and self.work_allowed(room)
        moderator = eligible and not owner and self.moderator_allowed(room)
        payload = Request(
            text, message_id, callback, attachment, owner, moderator=moderator,
            panel_link=self.panel_link(room) if owner else "",
            player=user if group_chat else "", thread=thread,
            photo_reply=photo_reply if direct and not (attachment or group_chat or callback) else None,
        ).encode()
        ids = self.key, album or str(event)
        command = text.strip() if not callback and not attachment else ""
        stopping = command in ("/stop", "/forcestop")
        with self.guard:
            with self.db.transaction():
                if self.db.execute(
                    "SELECT 1 FROM channel_delivery WHERE channel=? AND event=?",
                    ids,
                ).fetchone():
                    return
                if album:
                    self._collect_album(ids, room, message_id, attachment, thread)
                    self.ready.set()
                    return
                if not self.db.execute(
                    "INSERT OR IGNORE INTO telegram_inbox VALUES(?,?,?,?)",
                    (*ids, room, payload),
                ).rowcount:
                    return
                if stopping:
                    self.db.execute(
                        "DELETE FROM telegram_inbox WHERE channel=? AND room=? AND event<>? "
                        "AND json_extract(payload,'$.thread') IS ? "
                        "AND NOT EXISTS (SELECT 1 FROM channel_delivery d WHERE "
                        "d.channel=telegram_inbox.channel AND d.event=telegram_inbox.event)",
                        (self.key, room, str(event), thread),
                    )
            if (stopping and self.current and str(self.current.chat_id) == room
                    and self.current.thread == thread):
                self.transport.rich._on_command(
                    int(room), command, message_id, active=self.current
                )
        self.ready.set()

    def stop_preview(self, data):
        if not isinstance(data, dict):
            return
        room = data.get("chat")
        draft = data.get("draft_id")
        if not isinstance(room, dict) or room.get("type") != "private":
            return
        actor = data.get("from", room)
        if (not isinstance(actor, dict) or actor.get("is_bot")
                or type(actor.get("id")) is not int or actor["id"] != room.get("id")):
            return
        topic = data.get("message_thread_id")
        if "message_thread_id" in data and (type(topic) is not int or not 0 < topic < 2**63):
            return
        with self.guard:
            job = self.current
            if (
                job and job.preview and job.thread == topic
                and type(draft) is int and draft == job.preview.draft_id
                and type(room.get("id")) is int and room["id"] == job.chat_id
                and job.preview.allowed()
            ):
                job.cancel(force=True)

    def drain(self):
        t = self.transport
        t._retry_pending()
        wait = 0.0
        while not t.stop.is_set():
            if wait:
                self.ready.wait(wait)
                wait = 0.0
            with self.guard:
                row = self.db.execute(
                    "SELECT event,room,payload FROM telegram_inbox WHERE channel=? ORDER BY rowid LIMIT 1",
                    (self.key,),
                ).fetchone()
                if row is None:
                    return
                event, room, payload = row
                request = Request(**json.loads(payload))
                if request.ready_at > time.time():
                    self.ready.clear()
                    wait = max(0.0, min(1.5, request.ready_at - time.time()))
                    continue
                if not self.authorized(room, request) or (
                    request.work_id
                    and not self._valid_work(room, request.work_id, request.notice)
                ):
                    self.photos.forget(room, request.thread)
                    with self.db.transaction():
                        self.db.execute(
                            "DELETE FROM telegram_inbox WHERE channel=? AND event=?",
                            (self.key, event),
                        )
                    continue
                followup = self.photos.followup(room, request)
                if followup and (
                    "imagine" not in t.chat.app.registry.tools or self.seated(room, request.thread)
                ):
                    followup = None
                job = self.current = Job(
                    int(room),
                    request.text or "",
                    request.message or 0,
                    "",
                    stop=Event(), thread=request.thread,
                    session=self.work_session(room) if request.owner and not followup else None,
                    recover_work_id=request.work_id,
                    notice=request.notice,
                    own=request.initiative_at is not None,
                    shared=bool(request.panel_link) and not followup,
                    moderator=request.moderator and not followup,
                    authorized=lambda chat=room, req=request: self.authorized(chat, req),
                )
            if (request.text or (request.callback or "").startswith("gm:")) and not (
                request.attachment or followup or job.notice or job.own
            ):
                job.preview = Preview(t, job, player=request.player)
            token = t.rich.active_turn.set(job)
            try:
                t.deliver(
                    event,
                    room,
                    request.player or room,
                    request.text,
                    request.message,
                    callback=request.callback,
                    attachment=followup or request.attachment, thread=request.thread,
                )
                if request.attachment:
                    self.photos.remember(room, job)
                with self.db.transaction():
                    self.db.execute(
                        "DELETE FROM telegram_inbox WHERE channel=? AND event=?",
                        (self.key, event),
                    )
            finally:
                t.rich.active_turn.reset(token)
                if job.preview:
                    job.preview.close()
                with self.guard:
                    self.current = None

    def _consume(self):
        while not self.transport.stop.is_set():
            self.ready.clear()
            try:
                self.drain()
                self.photos.expire()
                self.transport.rich._evict_idle(self.transport.chat)
            except Exception as error:
                log.warning("Telegram queue · %s", type(error).__name__)
                self.transport.stop.wait(2)
                continue
            self.ready.wait(8)

    @contextmanager
    def worker(self):
        self.background = True
        self.transport.rich.work_queue = self
        thread = Thread(target=self._consume, daemon=True, name="telegram-delivery")
        thread.start()
        try:
            yield
        finally:
            self.transport.rich.work_queue = None
            self.transport.stop.set()
            with self.guard:
                if self.current:
                    self.current.cancel(force=True)
            self.ready.set()
            thread.join()
            self.background = False
