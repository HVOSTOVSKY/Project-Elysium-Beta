"""Route generated files to their originating private conversation."""

import re
from subprocess import SubprocessError

from ely.core.music_root import music_path
from ely.core.scope import current_scope
from ely.core.work import input_destination
from ely.kernel import hook

_IMAGE = {".png", ".jpg", ".jpeg", ".webp"}


def private_address(scope):
    match = re.fullmatch(
        r"(?:telegram|tg):([1-9][0-9]{0,18})(?:#t([1-9][0-9]{0,18}))?", scope
    )
    if not match or int(match[1]) >= 2**63 or int(match[2] or 0) >= 2**63:
        return None, None
    return int(match[1]), int(match[2]) if match[2] else None


def private_recipient(scope):
    return private_address(scope)[0]


class MediaRouting:
    def _generated_image(self, path):
        return (
            path.parent == self.cfg.paths.home.resolve() / "imagegen" / "out"
            and path.suffix.lower() in _IMAGE
        )

    def _studio_output(self, path, source):
        """Automatic studio results have narrower roots than explicit file tools."""
        home = self.cfg.paths.home.resolve()
        ext = path.suffix.lower()
        if source == "music":
            music = music_path(home)
            return ext in {
                music / "renders": {".wav", ".mp3"},
                music / "export": {".mid"},
                music / "generations": {".mp3", ".mid"},
            }.get(path.parent, ())
        if source == "tts":
            voice = getattr(self.app.registry.plugins.get("tts"), "instance", None)
            root = getattr(voice, "out", None)
            return bool(
                root
                and path.parent == root.resolve()
                and path.name.startswith("say-")
                and ext == ".ogg"
            )
        if source in ("imagine", "imagine-repeat") and ext in _IMAGE:
            comfy = getattr(self.app.registry.plugins.get("comfyui"), "instance", None)
            root = getattr(comfy, "output_dir", None)
            if root and root.is_absolute() and not root.is_symlink():
                base = root.resolve()
                return (
                    base.parent != base
                    and not home.is_relative_to(base)
                    and path.is_relative_to(base)
                    and all(
                        not part.startswith(".")
                        for part in path.relative_to(base).parts
                    )
                )
        return False

    def _sendable(self, path, role, chat_id=None, *, generated_for=None, source=None):
        try:
            real = path.resolve(strict=True)
            if not real.is_file() or real.stat().st_size > 50 * 2**20:
                return False
            if role == "admin":
                return (
                    self._owner_file(real, self.cfg.paths.home)
                    or self._generated_image(real)
                    or self._studio_output(real, source)
                )
            return (
                chat_id is not None
                and self._generated_image(real)
                and (generated_for == chat_id or self._media_owner.get(real) == chat_id)
            )
        except (OSError, RuntimeError, ValueError):
            return False

    @hook("media.ready", priority=80, blocking=True)
    def on_media_ready(self, ev):
        if not getattr(self, "attachments", False) or not self.bot:
            return
        scope = str(ev.get("scope") or "")
        incoming = self.incoming.get()
        if not scope and incoming:
            scope = current_scope()
            if str(private_recipient(scope)) != str(incoming[0]):
                return
        chat, thread = private_address(scope)
        job = self.active_turn.get()
        if job and ((chat, thread) != (job.chat_id, job.thread) or self._stopping()):
            return
        if not chat or not self._allowed(chat):
            return
        if incoming and str(incoming[0]) != str(chat):
            return
        web = None
        if input_destination()[0] == "web":
            web = getattr(self.app.registry.plugins.get("local_web"), "instance", None)
            if not web or web.shared_destination(scope) != (self, chat):
                return
        role = self.role_of(chat)
        owner = str(chat) == self._owner()
        source = ev.get("source")
        if not owner and (
            not incoming or private_address(current_scope()) != (chat, thread) or source != "imagine"
        ):
            return
        paths = ev.get("paths")
        if not isinstance(paths, (list, tuple)):
            return
        data = getattr(ev, "data", ev)
        active = current_scope()
        receipt_scope = (
            active if job and incoming and private_address(active) == (chat, thread) else scope
        )
        force = owner and ev.get("force") is True
        bot = self.bot

        def allowed():
            return (
                self.attachments and bot and self.bot is bot and self._allowed(chat)
                and (not owner or self._owner() == str(chat))
                and (not job or not self._stopping())
                and (web is None or web.shared_destination(scope) == (self, chat))
            )

        def send(dest, file):
            if not allowed():
                return False
            if source == "tts":
                from .voice import send_audio

                return send_audio(bot, dest, file, allowed, thread)
            bot.send_file(dest, file, **({"thread": thread} if thread else {}))
            return True

        for raw in paths[:10]:
            try:
                path = (self.cfg.paths.home / raw).resolve(strict=True)
                if self._generated_image(path) and source not in (
                    "imagine",
                    "imagine-repeat",
                ):
                    continue
                if not self._sendable(
                    path,
                    role if owner else "guest",
                    chat,
                    generated_for=None if owner else int(incoming[0]),
                    source=source,
                ):
                    continue
                if not self._deliver_file(
                    chat, path, send, automatic=True, force=force, thread=thread
                ):
                    continue
            except (ValueError, TypeError, OSError, RuntimeError, SubprocessError):
                continue
            if source == "tts" and incoming and job:
                job.spoke = True
            data["scope"] = receipt_scope
            data["delivered"] = data.get("delivered", 0) + 1
            data.setdefault("receipts", []).append(
                {"scope": receipt_scope, "recipient": chat, "path": str(path)}
            )
