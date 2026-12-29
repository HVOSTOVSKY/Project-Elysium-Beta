"""Private chat polling with persistent cursors, scoped identities and a delivery journal."""

import hashlib
import json
import logging
import threading
from contextlib import nullcontext
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import quote, urlencode, urlsplit

from .connect import endpoint
from .telegram_receipt import acknowledged
from .telegram_updates import dispatch, topic_key

log = logging.getLogger(__name__)


class NotSubmitted(OSError):
    """Connection failed before writing the request, or the server rejected it."""


def _telegram_message(response, room, thread=None):
    if not isinstance(response, dict):
        raise OSError("Telegram delivery unconfirmed")
    if response.get("ok") is True and acknowledged(response.get("result"), room, thread):
        return response["result"]
    if response.get("ok") is False and response.get("error_code") == 429:
        raise NotSubmitted("Telegram rate limit")
    raise OSError("Telegram delivery unconfirmed")


def request(method, url, headers, data=None):
    parts = urlsplit(url)
    cls = HTTPSConnection if parts.scheme == "https" else HTTPConnection
    connection = cls(parts.hostname, parts.port, timeout=20)
    try:
        path = parts.path + ("?" + parts.query if parts.query else "")
        body = None if data is None else json.dumps(data).encode()
        try:
            connection.connect()
        except OSError as error:
            raise NotSubmitted("Connection unavailable") from error
        connection.request(
            method, path, body, {"Content-Type": "application/json", **headers}
        )
        response = connection.getresponse()
        if response.status == 429:
            raise NotSubmitted("HTTP 429")
        if not 200 <= response.status < 300:
            raise OSError(f"HTTP {response.status}")
        raw = response.read(8_000_001)
        if len(raw) > 8_000_000:
            raise ValueError("response too large")
        return json.loads(raw)
    finally:
        connection.close()


def chunks(text, limit):
    start = 0
    size = 0
    for i, c in enumerate(text):
        n = 1 + int(ord(c) > 65535)
        if size + n > limit:
            yield text[start:i]
            start = i
            size = 0
        size += n
    if size:
        yield text[start:]


def validate_credentials(name: str, token: str) -> None:
    if (
        name not in ("telegram", "matrix", "discord")
        or not isinstance(token, str)
        or not token
        or not token.isascii()
        or any(x.isspace() for x in token)
    ):
        raise ValueError("channel credentials")
    if name == "telegram" and any(c in token for c in "/?#"):
        raise ValueError("token")


class Transport:
    def __init__(self, chat, name, options, token, call=request):
        validate_credentials(name, token)
        self.name = name
        self.chat = chat
        self.call = call
        self.token = token
        registry = getattr(chat.app, "registry", None)
        self.rich = (
            registry.channels.get("telegram")
            if name == "telegram" and registry is not None
            else None
        )
        self.users = set(map(str, options.get("users", [])))
        self.rooms = set(map(str, options.get("rooms", [])))
        if (
            not self.users
            or "" in self.users
            or (name != "telegram" and not self.rooms)
        ):
            raise ValueError("empty allowlist")
        if name == "matrix":
            url = options["server"].rstrip("/")
            endpoint(url)
            self.base = url + "/_matrix/client/v3"
            self.headers = {"Authorization": "Bearer " + token}
        elif name == "discord":
            self.base = "https://discord.com/api/v10"
            self.headers = {"Authorization": "Bot " + token}
        else:
            self.base = "https://api.telegram.org/bot" + token
            self.headers = {}
        self.key = (
            name
            + "-"
            + hashlib.sha256(self.base.encode() + token.encode()).hexdigest()[:20]
        )
        self.db = chat.app.store.db
        self.stop = threading.Event()
        with self.db.transaction():
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS channel_cursor(channel TEXT PRIMARY KEY, value TEXT)"
            )
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS channel_delivery(channel TEXT,event TEXT,body TEXT,part INTEGER DEFAULT 0,PRIMARY KEY(channel,event))"
            )

            self.db.execute("""CREATE TABLE IF NOT EXISTS channel_pending(
                channel TEXT NOT NULL, event TEXT NOT NULL, room TEXT NOT NULL, sender TEXT NOT NULL,
                menu INTEGER NOT NULL, PRIMARY KEY(channel,event))""")

            if self.name == "telegram":
                self.db.execute("""CREATE TABLE IF NOT EXISTS telegram_topics(
                    channel TEXT, event TEXT, thread INTEGER NOT NULL, PRIMARY KEY(channel,event))""")
            if self.rich:
                self.db.execute("""CREATE TABLE IF NOT EXISTS telegram_tables(
                    channel TEXT NOT NULL, sender TEXT NOT NULL, campaign TEXT NOT NULL,
                    PRIMARY KEY(channel,sender))""")
                self.db.execute("""CREATE TABLE IF NOT EXISTS channel_prompts(
                    channel TEXT NOT NULL, event TEXT NOT NULL, room TEXT NOT NULL,
                    sender TEXT NOT NULL, message INTEGER, prefix TEXT NOT NULL,
                    PRIMARY KEY(channel,event), UNIQUE(channel,room,sender,message))""")

            # Startup holds clients.lock. A pending generation may already have
            # committed a tool call, so never generate that turn a second time.
            if self.db.execute(
                "SELECT 1 FROM channel_delivery WHERE channel=? AND part=-2 LIMIT 1",
                (self.key,),
            ).fetchone():
                self.db.execute(
                    "UPDATE channel_delivery SET body=CASE WHEN event LIKE 'initiative:%' "
                    "THEN '' ELSE ? END,part=0 WHERE channel=? AND part=-2",
                    (chat.ui["interrupted"], self.key),
                )

        self.inbox = self.rich.inbox(self) if hasattr(self.rich, "inbox") else None
        if self.name == "telegram":
            # A crash between POST and acknowledgement cannot be distinguished
            # from one just before POST. Telegram has no client nonce here.
            for (event,) in self.db.execute(
                "SELECT event FROM channel_delivery WHERE channel=? AND part=-3",
                (self.key,),
            ).fetchall():
                self._finish((self.key, event), uncertain=True)

    def api(self, method, path, data=None):
        return self.call(method, self.base + path, self.headers, data)

    def send(self, room, text, nonce, markup=None, *, event=None, thread=None):
        address = quote(room, safe="")
        if self.name == "telegram":
            extra = {"reply_markup": markup} if markup else {}
            if thread is not None:
                extra["message_thread_id"] = thread
            if self.rich:
                try:
                    response = self.api(
                        "POST",
                        "/sendRichMessage",
                        {"chat_id": room, "rich_message": {"markdown": text}, **extra},
                    )
                except OSError as error:
                    if str(error) not in {"HTTP 400", "HTTP 404"}:
                        raise
                else:
                    if not (
                        isinstance(response, dict)
                        and response.get("ok") is False
                        and response.get("error_code") in (400, 404)
                    ):
                        return _telegram_message(response, room, thread)
                if self.inbox and event is not None and not self.inbox.can_send(event, room):
                    return False
                if hasattr(self.rich, "plain_folds"):
                    text = self.rich.plain_folds(text)
            answer = self.api(
                "POST",
                "/sendMessage",
                {
                    "chat_id": room,
                    "text": text,
                    "link_preview_options": {"is_disabled": True},
                    **extra,
                },
            )
            return _telegram_message(answer, room, thread)
        if self.name == "discord":
            response = self.api(
                "POST",
                f"/channels/{address}/messages",
                {
                    "content": text,
                    "allowed_mentions": {"parse": []},
                    "nonce": nonce,
                    "enforce_nonce": True,
                },
            )
            if not (
                isinstance(response, dict)
                and isinstance(response.get("id"), str)
                and response["id"].isascii()
                and response["id"].isdigit()
                and response.get("channel_id") == room
                and response.get("nonce", nonce) == nonce
            ):
                raise OSError("Discord delivery unconfirmed")
        else:
            response = self.api(
                "PUT",
                f"/rooms/{address}/send/m.room.message/{nonce}",
                {"msgtype": "m.text", "body": text},
            )
            if not (
                isinstance(response, dict)
                and "errcode" not in response
                and isinstance(response.get("event_id"), str)
                and response["event_id"].strip()
            ):
                raise OSError("Matrix delivery unconfirmed")
            return response
        return None

    def telegram_name(self, room, author, *, thread=None):
        if type(room) is not int or type(author.get("id")) is not int or author["id"] != room:
            return
        if author.get("is_bot") or not self._allowed(str(room), str(room)):
            return
        handle = author.get("username")
        name = ("@" + handle if isinstance(handle, str) and handle.isascii()
                and handle.replace("_", "").isalnum() else author.get("first_name", ""))
        if isinstance(name, str):
            identity = f"telegram:{room}" + (f"#t{thread}" if thread else "")
            self.chat.app.store.set_user_setting(identity, "display", name[:80])

    def _allowed(self, room, user):
        if self.name == "telegram" and room.startswith("-"):
            return bool(hasattr(self.rich, "group_allowed") and self.rich.group_allowed(self, room, user))
        if user not in self.users:
            return False
        if self.name == "telegram":
            return room == user and (not self.rich or self.rich._allowed(user))
        return room in self.rooms

    def _topic(self, ids):
        if self.name != "telegram":
            return None
        row = self.db.execute(
            "SELECT thread FROM telegram_topics WHERE channel=? AND event=?", ids
        ).fetchone()
        return row[0] if row else None

    def _menu(self, kind, ids, user, callback=None):
        factory = getattr(self.rich, {1: "game_menu", 2: "memory_menu", 3: "home_menu"}[kind])
        return factory(self.db, ids, user, self.chat.labels["game"], callback)

    def deliver(
        self,
        event,
        room,
        user,
        text,
        message_id=None,
        *,
        callback=None,
        attachment=None,
        thread=None,
    ):
        if thread is not None and (
            self.name != "telegram" or type(thread) is not int or not 0 < thread < 2**63
        ):
            return
        if attachment is not None:
            if (
                self.name != "telegram"
                or getattr(getattr(self.rich, "bot", None), "token", None) != self.token
            ):
                return
            text = "attachment"
        if (
            not self._allowed(room, user)
            or not isinstance(text, str)
            or not 0 < len(text.strip()) <= 16000
        ):
            return
        command = text.strip().partition(" ")[0]
        group = self.name == "telegram" and room.startswith("-")
        menu_key = topic_key(self.key, room, thread) if self.name == "telegram" else self.key
        forum = self.rich.forum(self, room, user, thread) if group else None
        job = self.rich.active_turn.get() if self.inbox else None
        with_menu = 0
        seated = None
        if self.rich:
            if attachment is None and not (job and job.recover_work_id) and "gm" in self.chat.app.registry.plugins:
                seat = self.db.execute(
                    "SELECT campaign FROM telegram_tables WHERE channel=? AND sender=?",
                    (forum.table, room) if forum else (menu_key, user),
                ).fetchone()
                seated = seat[0] if seat else None
                if seated and not command.startswith("/"):
                    with_menu = 1
            if group:
                if attachment or callback and not callback.startswith("gm:"):
                    return
                if not (command == "/game" or callback or text.startswith(("/gm compose ", "/gm answer "))
                        or seated and not command.startswith("/")):
                    return
                with_menu = 1
            elif hasattr(self.rich, "home_menu") and (
                (callback or "").startswith("nav:") or
                not callback and command in ("/start", "/menu", "/help")
            ):
                with_menu = 3
            elif command == "/memory" and hasattr(self.rich, "memory_menu"):
                with_menu = 2
            elif callback or command == "/gm" or (
                command in ("/start", "/menu", "/help", "/game")
                and "gm" in self.chat.app.registry.plugins
            ):
                with_menu = 1
        ids = (self.key, str(event))
        with self.db.transaction():
            row = self.db.execute(
                "SELECT body,part FROM channel_delivery WHERE channel=? AND event=?",
                ids,
            ).fetchone()
            if row and row[1] < 0:
                return
            target = self.db.execute(
                "SELECT room,sender,menu FROM channel_pending WHERE channel=? AND event=?",
                ids,
            ).fetchone()
            if target and (target[0] != room or target[1] != user):
                return
            if target:
                if thread != self._topic(ids):
                    return
                with_menu = target[2]
            else:
                self.db.execute(
                    "INSERT INTO channel_pending VALUES(?,?,?,?,?)",
                    (*ids, room, user, int(with_menu)),
                )
                if thread is not None:
                    self.db.execute("INSERT INTO telegram_topics VALUES(?,?,?)", (*ids, thread))
            if not row:
                self.db.execute(
                    "INSERT INTO channel_delivery(channel,event,part) VALUES(?,?,-2)",
                    ids,
                )
        menu = None
        if self.rich and with_menu:
            menu = self._menu(with_menu, (menu_key, ids[1]), user, callback)
            if group:
                menu.forum = forum
            if with_menu == 1 and job and job.preview and job.preview.allowed():
                menu.preview = job.preview
        if row:
            answer, index = row
        else:
            scope = (
                self.name + ":" + user + (":" + room if self.name != "telegram" else "")
            )
            if thread:
                scope += f"#t{thread}"
            try:
                if group:
                    answer = self.chat.reply(forum.scope, text, game_ui=menu)
                elif self.rich:
                    if not callback and hasattr(self.rich, "sticker_turn"):
                        self.rich.sticker_turn(room, message_id)
                    token = self.rich.incoming.set((room, message_id))
                    try:
                        if job and job.notice:
                            answer = text
                        elif self.inbox and not callback and text.strip() in ("/stop", "/forcestop"):
                            answer = self.chat.ui["stopped"]
                        elif attachment is not None:
                            answer = self.rich.receive(self.chat, scope, attachment)
                        elif with_menu == 3:
                            button = menu.resolve() if callback else None
                            destination = button[1] if button else None
                            if destination == "game":
                                menu = self._menu(1, (menu_key, ids[1]), user)
                                answer = self.chat.reply(scope, "/game", game_ui=menu)
                            elif destination == "memory":
                                menu = self._menu(2, (menu_key, ids[1]), user)
                                answer = menu.review(self.chat.app, self.chat.ui)
                            else:
                                answer = menu.navigate(self.chat, button, seated, text)
                        elif with_menu == 2:
                            answer = menu.review(self.chat.app, self.chat.ui)
                        elif command in ("/start", "/menu", "/help"):
                            answer = self.chat.ui["help"]
                            if "memory" in self.chat.app.registry.plugins:
                                answer += "\n" + self.chat.ui["memory_help"]
                            if menu:
                                menu.row(menu.button("parties", caption=menu.labels["btn_game"]))
                                if seated:
                                    menu.row(menu.button("leave", seated))
                        elif menu:
                            answer = self.chat.reply(scope, text, game_ui=menu)
                            if callback and (run := getattr(menu, "after_reply", None)):
                                answer = run()
                        else:
                            answer = self.chat.reply(scope, text)
                        if not menu and hasattr(self.rich, "attachment_text"):
                            answer = self.rich.attachment_text(
                                room, answer, self.chat.ui["attachment_error"], thread=thread
                            )
                    finally:
                        self.rich.incoming.reset(token)
                else:
                    answer = self.chat.reply(scope, text)
            except (RuntimeError, ValueError, OSError):
                answer = self.chat.ui["error"]
            if self.inbox and self.rich._stopping():
                self._finish(ids)
                return
            index = 0
            with self.db.transaction():
                if hasattr(self.inbox, "remember_voice") and not menu:
                    self.inbox.remember_voice(ids, job, answer)
                if menu:
                    menu.persist()
                    if with_menu == 3:
                        kind = {"gm": 1, "mem": 2, "nav": 3}[menu.prefix]
                        self.db.execute(
                            "UPDATE channel_pending SET menu=? WHERE channel=? AND event=?",
                            (kind, *ids),
                        )
                    if prefix := getattr(menu, "reply_prefix", ""):
                        self.db.execute(
                            "INSERT INTO channel_prompts(channel,event,room,sender,prefix) VALUES(?,?,?,?,?)",
                            (*ids, room, user, prefix),
                        )
                self.db.execute(
                    "UPDATE channel_delivery SET body=?,part=0 WHERE channel=? AND event=?",
                    (getattr(menu, "replay_text", answer), *ids),
                )
        self._send_parts(ids, room, answer, index, menu)

    def _send_parts(self, ids, room, answer, index, menu):
        thread = self._topic(ids)
        parts = list(
            self.rich.parts(answer)
            if self.rich
            else chunks(answer, 1900 if self.name == "discord" else 3900)
        )
        for i, part in enumerate(parts):
            if i < index:
                continue
            if self.inbox and not self.inbox.can_send(ids[1], room):
                self._finish(ids)
                return
            nonce = hashlib.sha256(f"{ids}/{i}".encode()).hexdigest()[:24]
            markup = menu.markup() if menu and i == len(parts) - 1 else None
            telegram = self.name == "telegram"
            if telegram:
                # Nonnegative offsets can resume. Reserve the part durably before
                # sending so an interrupted POST never looks like an unsent one.
                with self.db.transaction():
                    claimed = self.db.execute(
                        "UPDATE channel_delivery SET part=-3 WHERE channel=? AND event=? AND part=?",
                        (*ids, i),
                    )
                    if not claimed.rowcount:
                        return
            try:
                receipt = self.send(room, part, nonce, markup, event=ids[1], thread=thread)
                if receipt is False:
                    self._finish(ids)
                    return
            except Exception as error:
                if telegram:
                    if isinstance(error, (NotSubmitted, ConnectionRefusedError)):
                        with self.db.transaction():
                            self.db.execute(
                                "UPDATE channel_delivery SET part=? WHERE channel=? AND event=? AND part=-3",
                                (i, *ids),
                            )
                    else:
                        self._finish(ids, uncertain=True)
                raise
            with self.db.transaction():
                if self.name == "matrix":
                    # A homeserver also returns this client's own events in /sync.
                    self.db.execute(
                        "INSERT OR IGNORE INTO channel_delivery(channel,event,part) VALUES(?,?,-1)",
                        (self.key, receipt["event_id"]),
                    )
                if menu and i == len(parts) - 1 and isinstance(receipt, dict):
                    message = receipt.get("message_id")
                    if type(message) is int and message > 0:
                        self.db.execute(
                            "UPDATE channel_prompts SET message=? WHERE channel=? AND event=?",
                            (message, *ids),
                        )
                self.db.execute(
                    "UPDATE channel_delivery SET part=? WHERE channel=? AND event=?",
                    (i + 1, *ids),
                )
        asked = self._finish(ids)
        if self.inbox and asked is not None:
            self.inbox.speak(room, answer, asked, thread=thread)

    def _finish(self, ids, *, uncertain=False):
        if uncertain:
            log.warning("Telegram delivery unconfirmed, automatic resend suppressed")
        with self.db.transaction():
            if uncertain and self.inbox:
                self.db.execute(
                    "DELETE FROM telegram_inbox WHERE channel=? AND event=?", ids
                )
            asked = self.inbox.take_voice(ids) if hasattr(self.inbox, "take_voice") else None
            self.db.execute(
                "DELETE FROM channel_pending WHERE channel=? AND event=?", ids
            )
            self.db.execute(
                "UPDATE channel_delivery SET body=NULL,part=? WHERE channel=? AND event=?",
                (-4 if uncertain else -1, *ids),
            )
            # One Matrix cursor can cover more than the normal deduplication window.
            if self.name == "matrix":
                return asked
            trimmed = self._trim_delivery()

            if self.name == "telegram" and trimmed.rowcount:
                self.db.execute(
                    "DELETE FROM telegram_topics WHERE channel=? AND event NOT IN "
                    "(SELECT event FROM channel_delivery WHERE channel=?)",
                    (self.key, self.key),
                )
            if self.rich and trimmed.rowcount:
                self.db.execute(
                    "DELETE FROM channel_prompts WHERE channel=? AND event NOT IN "
                    "(SELECT event FROM channel_delivery WHERE channel=?)",
                    (self.key, self.key),
                )

        return asked

    def _trim_delivery(self):
        return self.db.execute(
            "DELETE FROM channel_delivery WHERE channel=? AND part IN (-1,-4) "
            "AND rowid NOT IN (SELECT rowid FROM channel_delivery WHERE channel=? "
            "ORDER BY rowid DESC LIMIT 2048)",
            (self.key, self.key),
        )

    def _telegram_text(self, msg, room, sender, thread=None):
        value = msg.get("text")
        parent = msg.get("reply_to_message")
        if not (
            self.rich
            and isinstance(value, str)
            and value.strip()
            and not value.lstrip().startswith("/")
            and self._allowed(room, sender)
            and isinstance(parent, dict)
            and isinstance(parent.get("from"), dict)
            and parent["from"].get("is_bot")
            and type(parent.get("message_id")) is int
        ):
            return value
        row = self.db.execute(
            "SELECT prefix,event,sender FROM channel_prompts WHERE channel=? AND room=? AND message=?",
            (self.key, room, parent["message_id"]),
        ).fetchone()
        if row and (row[2] != sender or self._topic((self.key, row[1])) != thread):
            return None
        if row and row[0].startswith("nav:"):
            return row[0], value
        return f"{row[0]} {value}" if row else value

    def cursor(self, room=""):
        row = self.db.execute(
            "SELECT value FROM channel_cursor WHERE channel=?", (self.key + room,)
        ).fetchone()
        return row[0] if row else ""

    def save(self, value, room=""):
        with self.db.transaction():
            self.db.execute(
                "INSERT OR REPLACE INTO channel_cursor VALUES(?,?)",
                (self.key + room, str(value)),
            )
            if self.name == "matrix":
                self._trim_delivery()

    def _retry_pending(self, redelivered=()):
        rows = self.db.execute(
            """
            SELECT p.event,p.room,p.sender,p.menu,d.body,d.part
            FROM channel_pending p JOIN channel_delivery d USING(channel,event)
            WHERE p.channel=? AND d.part>=0 ORDER BY p.rowid
        """,
            (self.key,),
        ).fetchall()
        for event, room, sender, with_menu, answer, index in rows:
            ids = (self.key, event)
            if not self._allowed(room, sender):
                self._finish(ids)
                continue
            if event in redelivered:
                continue
            menu = None
            if with_menu and self.rich:
                key = topic_key(self.key, room, self._topic(ids))
                menu = self._menu(with_menu, (key, event), sender)
            self._send_parts(ids, room, answer, index, menu)

    def poll(self):
        if self.name != "telegram":
            self._retry_pending()
        if self.name == "telegram":
            batch = self.api(
                "POST",
                "/getUpdates",
                {
                    "timeout": 8,
                    "offset": int(self.cursor() or 0),
                    "allowed_updates": ["message", "callback_query", "stopped_message_generation"]
                    if self.rich
                    else ["message"],
                },
            )
            if not batch.get("ok"):
                raise OSError("Telegram polling")
            submit = self.inbox.accept if self.inbox else self.deliver
            if not self.inbox:
                self._retry_pending({str(update["update_id"]) for update in batch["result"]})
            for update in batch["result"]:
                if self.inbox and "stopped_message_generation" in update:
                    self.inbox.stop_preview(update["stopped_message_generation"])
                    self.save(int(update["update_id"]) + 1)
                    continue
                dispatch(self, update, submit)
                self.save(int(update["update_id"]) + 1)
            if self.inbox and not self.inbox.background:
                self.inbox.drain()
        elif self.name == "discord":
            for room in sorted(self.rooms):
                last = self.cursor(room)
                query = urlencode({"limit": 100, "after": last}) if last else "limit=1"
                batch = self.api(
                    "GET", "/channels/" + quote(room, safe="") + "/messages?" + query
                )
                if not last and not batch:
                    self.save("0", room)
                for msg in sorted(batch, key=lambda x: int(x["id"])):
                    author = msg.get("author", {})
                    if last and not author.get("bot") and not msg.get("webhook_id"):
                        self.deliver(
                            msg["id"], room, str(author.get("id")), msg.get("content")
                        )
                    self.save(msg["id"], room)
        else:
            from . import matrix_sync

            matrix_sync.poll(self)

    def _register_shortcuts(self):
        commands = [{"command": "menu", "description": self.chat.ui["main_menu"]}]
        plugins = self.chat.app.registry.plugins
        if "gm" in plugins:
            commands.append({"command": "game", "description": self.chat.labels["game"]["btn_game"]})
        if "memory" in plugins and hasattr(self.rich, "memory_menu"):
            commands.append({"command": "memory", "description": self.chat.ui["profile_memory"]})
        self.api("POST", "/setMyCommands", {
            "scope": {"type": "all_private_chats"},
            "commands": commands,
        })
        if "gm" in plugins and hasattr(self.rich, "forum"):
            self.rich.forum.register(self)

    def run(self):
        if self.rich and not self.stop.is_set():
            try:
                self._register_shortcuts()
            except (OSError, HTTPException, ValueError):
                log.warning("Telegram command menu unavailable")
        with self.inbox.worker() if self.inbox else nullcontext():
            self._poll_loop()

    def _poll_loop(self):
        delay = 1
        while not self.stop.is_set():
            try:
                self.poll()
                delay = 1
            except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
                log.warning("%s · %s", self.name, type(error).__name__)
                delay = min(delay * 2, 60)
            self.stop.wait(delay if self.name != "discord" else max(3, delay))
