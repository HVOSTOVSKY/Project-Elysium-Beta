"""Validate Telegram update addresses before admitting text, replies or callbacks."""

import logging
from http.client import HTTPException

log = logging.getLogger(__name__)


def topic_key(channel, room, thread):
    if room.startswith("-"):
        return f"{channel}/forum/{room}/{thread or 1}"
    return f"{channel}#t{thread}" if thread else channel


def _photo_reply(msg, actor, thread):
    parent = msg.get("reply_to_message")
    if not parent:
        return 0
    if not isinstance(parent, dict):
        return None
    if not parent.get("photo"):
        doc = parent.get("document")
        if not isinstance(doc, dict) or not str(doc.get("file_name")).lower().endswith((".jpg", ".jpeg", ".png")):
            return None
    sender, chat = parent.get("from"), parent.get("chat")
    message = parent.get("message_id")
    if (isinstance(sender, dict) and sender.get("id") == actor and not sender.get("is_bot")
            and isinstance(chat, dict) and chat.get("id") == actor and chat.get("type") == "private"
            and parent.get("message_thread_id") == thread and type(message) is int and message > 0):
        return message
    return None


def dispatch(transport, update, submit):
    query = update.get("callback_query") or {}
    msg = (query or update).get("message") or {}
    actor = (query or msg).get("from") or {}
    chat = msg.get("chat") or {}
    group = chat.get("type") == "supergroup" and chat.get("is_forum") is True
    if not group and chat.get("type") != "private":
        return
    thread = msg.get("message_thread_id")
    if "message_thread_id" in msg and (
        type(thread) is not int or not 0 < thread < 2**63
    ):
        return
    if (
        actor.get("is_bot")
        or type(chat.get("id")) is not int
        or type(actor.get("id")) is not int
    ):
        return
    room, user = str(chat["id"]), str(actor["id"])
    if group != (chat["id"] < 0) or not transport._allowed(room, user):
        return
    event = update["update_id"]
    if query:
        data = query.get("data")
        if not (
            transport.rich
            and isinstance(data, str)
            and len(data) <= 64
            and (
                data.startswith("gm:")
                or not group
                and (
                    data.startswith("nav:")
                    and hasattr(transport.rich, "home_menu")
                    or data.startswith("mem:")
                    and hasattr(transport.rich, "memory_menu")
                )
            )
        ):
            return
        try:
            transport.api(
                "POST", "/answerCallbackQuery", {"callback_query_id": query["id"]}
            )
        except (OSError, HTTPException, ValueError):
            log.info("Telegram callback acknowledgement unavailable")
        submit(
            event,
            room,
            user,
            {"mem": "/memory", "nav": "/menu"}.get(data.partition(":")[0], "/gm"),
            msg.get("message_id"),
            callback=data,
            thread=thread,
        )
        return

    indirect = any(
        k in msg
        for k in (
            "forward_origin",
            "forward_from",
            "forward_sender_name",
            "forward_date",
            "via_bot",
            "sender_chat",
            "is_automatic_forward",
        )
    )
    if group:
        value = msg.get("text")
        handle = getattr(transport, "telegram_handle", "")
        if (
            handle
            and isinstance(value, str)
            and value.strip().casefold() == "/game@" + handle
        ):
            value = "/game"
            msg = {**msg, "text": value}
        if (
            indirect
            or not isinstance(value, str)
            or value.lstrip().startswith("/")
            and value.strip() != "/game"
        ):
            return
    else:
        transport.telegram_name(chat["id"], actor, thread=thread)
    incoming = transport._telegram_text(msg, room, user, thread)
    bound, text = incoming if isinstance(incoming, tuple) else (None, incoming)
    if group and (bound or not text):
        return
    media = not group and any(
        k in msg
        for k in ("voice", "audio", "photo", "video_note", "document", "sticker")
    )
    direct = not indirect and not group
    options = {"direct": direct} if transport.inbox else {}
    if transport.inbox and direct and not media and not bound and isinstance(text, str):
        options["photo_reply"] = _photo_reply(msg, actor["id"], thread)
    submit(
        event,
        room,
        user,
        text,
        msg.get("message_id"),
        callback=bound,
        thread=thread,
        **options,
        attachment=msg if media else None,
    )
