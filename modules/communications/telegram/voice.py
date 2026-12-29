"""One optional audio follow-up per confirmed private reply."""

import logging
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore, Event, Lock, Thread

from .receive import hear_later

log = logging.getLogger(__name__)


def send_audio(bot, room, path, allowed, thread=None):
    options = {"thread": thread} if thread else {}
    if path.suffix.lower() in {".ogg", ".opus"}:
        if allowed():
            bot.send_file(room, path, **options)
            return True
    elif path.suffix.lower() == ".wav":
        with TemporaryDirectory(prefix="ely-voice-") as folder:
            target = Path(folder) / "reply.ogg"
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "wav",
                    "-i",
                    str(path),
                    "-vn",
                    "-ac",
                    "1",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "48k",
                    str(target),
                ],
                check=True,
                timeout=90,
                capture_output=True,
            )
            if 0 < target.stat().st_size <= 50 * 2**20 and allowed():
                bot.send_file(room, target, **options)
                return True
    return False


class VoiceReplies:
    _hear_later = hear_later

    @property
    def bot(self):
        return self._bot

    @bot.setter
    def bot(self, value):
        self._bot = value

    def setup_voice(self):
        self._closing_voice = Event()
        self._speech_slots = BoundedSemaphore(4)
        self._speaking = Lock()

    def teardown(self):
        self._closing_voice.set()

    def voice_enabled(self, room):
        default = self.menu.setting("voice_reply", True)
        if hasattr(self.menu, "scoped"):
            return self.menu.scoped(f"telegram:{room}", "voice_reply", default)
        return default

    def voice_intent(self, job, service):
        if not self.attachments or not service or not job.answer or job.spoke:
            return None
        if job.notice or job.recover_work_id or job.stop.is_set():
            return None
        if not hasattr(service, "skip_voice_reply") or service.skip_voice_reply(job.text):
            return None
        if service.asks_voice(job.text):
            return True
        if job.voice and self.voice_enabled(job.chat_id):
            return False
        return None

    def _speak_back(self, chat_id, text, asked=False, *, service=None, guard=None, thread=None):
        if not hasattr(self, "_closing_voice"):
            self.setup_voice()
        tts = service or self.app.registry.services.get("tts")
        bot = self.bot

        def allowed():
            return (
                not self._closing_voice.is_set()
                and self.bot is bot
                and (
                    not hasattr(self, "tg")
                    or (self.attachments and self._allowed(chat_id))
                )
                and (guard is None or guard())
                and (asked or self.voice_enabled(chat_id))
            )

        def generate():
            try:
                with self._speaking:
                    if not allowed() or not getattr(tts, "reply_ready", tts.ready)():
                        return
                    render = getattr(tts, "speak_reply", None) or tts.speak
                    path = Path(render(text))
                    if (
                        path.is_symlink()
                        or not path.is_file()
                        or not 0 < path.stat().st_size <= 50 * 2**20
                    ):
                        return
                    if hasattr(self, "tg"):
                        root = Path(tts.out).resolve()
                        if (
                            not root.is_relative_to(self.cfg.paths.home.resolve())
                            or path.resolve().parent != root
                        ):
                            return
                    send_audio(bot, chat_id, path, allowed, thread)
            except Exception as exc:
                log.warning("Telegram voice reply unavailable (%s)", type(exc).__name__)
            finally:
                self._speech_slots.release()

        if (
            tts
            and bot
            and text.strip()
            and allowed()
            and self._speech_slots.acquire(False)
        ):
            try:
                Thread(target=generate, name="ely-tg-speak", daemon=True).start()
            except RuntimeError:
                self._speech_slots.release()
                log.warning("Could not start Telegram voice worker")
