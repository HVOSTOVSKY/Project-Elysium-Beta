"""Shared delivery checks for Telegram polling and the optional bot module."""


def acknowledged(
    message: object, recipient: int | str | None = None, thread: int | None = None
) -> bool:
    value = message.get("message_id") if isinstance(message, dict) else None
    if type(value) is not int or value <= 0 or not isinstance(message, dict):
        return False
    if thread is not None and (
        type(message.get("message_thread_id")) is not int
        or message["message_thread_id"] != thread
    ):
        return False
    if recipient is None:
        return True
    if "chat" not in message:
        return not str(recipient).startswith("-")
    chat = message["chat"]
    return isinstance(chat, dict) and str(chat.get("id")) == str(recipient)
