"""One transient preview for an authenticated Telegram turn."""

import logging
import re
import secrets

from ely.core.narration import EXTRAS

from .api import CHUNK, TelegramError, acknowledged
from .format import extract_media, render_chunks

log = logging.getLogger(__name__)
PARTIAL_MEDIA = re.compile(r"!\[[^\]\n]*\]\((?:/|~/|[A-Za-z]:[\\/])[^)\n]*\Z")


def _one_message(shown):
    """Keep the fallback disposable even when Markdown escaping expands it."""
    while len(render_chunks(shown + " ▍", CHUNK)) > 1:
        shown = shown[:len(shown) // 2]
    return shown + " ▍"


class Preview:
    def __init__(self, transport, job, *, player=""):
        self.transport = transport
        self.player = player
        self.stop = job.stop
        self.job = job
        self.bot = transport.rich.bot
        self.room = str(job.chat_id)
        self.draft_id = None
        self.message_id = None
        self.last = ""
        self.closed = False

    def allowed(self):
        t = self.transport
        return (
            not self.closed
            and not self.job.stop.is_set()
            and t.inbox.current is self.job
            and self.bot is not None
            and self.bot is t.rich.bot
            and getattr(self.bot, "token", None) == t.token
            and (
                t._allowed(self.room, self.player)
                if self.room.startswith("-") and self.player
                else t.inbox.recipient_allowed(self.room)
            )
            and (not self.job.authorized or self.job.authorized())
            and (not self.job.session or t.inbox.work_allowed(self.room))
            and t.rich.menu.setting("stream", True)
        )

    def update(self, text):
        narrative = EXTRAS.split(text, maxsplit=1)[0]
        shown, _ = extract_media(PARTIAL_MEDIA.sub("", narrative))
        shown = re.sub(r"[*_`#]+", "", shown).strip()
        shown = shown.encode("utf-16-le")[:7000].decode("utf-16-le", "ignore")
        if len(shown) < 40 or shown == self.last or not self.allowed():
            return
        self.last = shown
        body = shown + " ▍"
        chat = self.job.chat_id
        thread = getattr(self.job, "thread", None)
        options = {"thread": thread} if thread else {}
        try:
            if self.message_id is None:
                if chat > 0:
                    if self.draft_id is None:
                        self.draft_id = secrets.randbelow(2**31 - 1) + 1
                    try:
                        if self.bot.draft(chat, self.draft_id, body, **options) is not False:
                            return
                    except RuntimeError as error:
                        if not TelegramError.rejected_format(error) and str(error).lower() != "unsupported method":
                            raise
                    self.draft_id = None
                if self.allowed():
                    message = self.bot.send(chat, _one_message(shown), silent=True, **options)
                    if not acknowledged(message, chat, thread):
                        self.closed = True
                        return
                    self.message_id = message["message_id"]
            else:
                updated = self.bot.edit(chat, self.message_id, _one_message(shown))
                if type(updated) is int and updated > 0:
                    self.message_id = updated
                else:
                    self.closed = True
        except (OSError, RuntimeError) as error:
            self.closed = True
            log.debug("Telegram preview unavailable: %s", type(error).__name__)

    def close(self):
        self.closed = True
        self.draft_id = None
        message, self.message_id = self.message_id, None
        if message and getattr(self.bot, "token", None) == self.transport.token:
            try:
                self.bot.delete(self.job.chat_id, message)
            except (OSError, RuntimeError) as error:
                log.debug("Telegram preview cleanup: %s", type(error).__name__)
