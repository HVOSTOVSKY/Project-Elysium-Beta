"""An explicitly listed forum may share GM tables without opening personal tools."""

import json
import logging
import re
from http.client import HTTPException

from ely.core.scope import reset_scope, set_scope


def group_allowed(transport, room, user):
    channel = transport.rich
    if not channel or not hasattr(channel, "tg"):
        return False
    cfg = channel.tg
    return bool(
        re.fullmatch(r"-[1-9][0-9]{0,18}", room)
        and re.fullmatch(r"[1-9][0-9]{0,18}", user)
        and cfg.enabled is True
        and cfg.token == transport.token == getattr(channel.bot, "token", None)
        and "gm" in transport.chat.app.registry.plugins
        and user in cfg.game_groups.get(room, ())
        and user in transport.users
        and channel._allowed(user)
    )


class Forum:
    @staticmethod
    def register(transport):
        groups = transport.rich.tg.game_groups
        rooms = [
            room
            for room, users in groups.items()
            if any(group_allowed(transport, room, user) for user in users)
        ]
        if not rooms:
            return
        response = transport.api("POST", "/getMe", {})
        bot = (
            response.get("result")
            if isinstance(response, dict) and response.get("ok") is True
            else None
        )
        username = bot.get("username") if isinstance(bot, dict) else None
        if not isinstance(username, str) or not re.fullmatch(
            r"[a-zA-Z0-9_]{1,32}", username
        ):
            return
        transport.telegram_handle = username.lower()
        for room in rooms:
            try:
                transport.api(
                    "POST",
                    "/setMyCommands",
                    {
                        "scope": {"type": "chat", "chat_id": int(room)},
                        "commands": [
                            {
                                "command": "game",
                                "description": transport.chat.labels["game"][
                                    "btn_game"
                                ],
                            }
                        ],
                    },
                )
            except (OSError, HTTPException, ValueError):
                logging.getLogger(__name__).warning("Forum game menu unavailable")

    def __init__(self, transport, room, user, thread):
        self.transport = transport
        self.room = room
        self.user = user
        self.thread = thread
        self.root = f"{transport.key}/forum/{room}/"
        self.store = transport.chat.app.store
        self.separate = self.store.user_setting(self.root, "gm_topics", False) is True
        topic = thread if self.separate and thread and thread != 1 else None
        self.table = self.root + str(topic or 1)
        self.scope = "forum:" + self.table

    def owner(self):
        return self.transport.rich._owner() == self.user

    def busy(self):
        return self.transport.db.execute(
            "SELECT 1 FROM telegram_tables WHERE sender=? AND channel GLOB ? LIMIT 1",
            (self.room, self.root + "*"),
        ).fetchone()

    def toggle(self, menu, gm):
        with self.transport.db.transaction():
            if (
                not self.owner()
                or self.busy()
                or not group_allowed(self.transport, self.room, self.user)
            ):
                menu.row(menu.button("parties"))
                return menu.labels["stale"]
            self.store.set_user_setting(self.root, "gm_topics", not self.separate)
            self.transport.db.execute(
                "DELETE FROM telegram_game_menu WHERE channel GLOB ?",
                (self.root + "*",),
            )
        menu.forum = Forum(self.transport, self.room, self.user, self.thread)
        token = set_scope(menu.forum.scope)
        try:
            entries = json.loads(gm.gm_list())["parties"]
            summary = menu.parties(entries, menu.labels)
        finally:
            reset_scope(token)
        return (
            menu.labels["topics_split" if not self.separate else "topics_shared"]
            + "\n"
            + summary
        )
