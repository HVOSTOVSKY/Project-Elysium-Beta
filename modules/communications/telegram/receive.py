"""Receive attachments after chat authorization and durable update reservation."""

import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from ely.core.documents import DOCUMENT_SUFFIXES, read_attachment
from ely.core.vision import photo_note, picture_mime, turn_photos

LIMIT = 20 * 1024 * 1024
IMAGE_LIMIT = 8_000_000


def select(message):
    for kind in ("voice", "audio", "video_note", "document"):
        if isinstance(message.get(kind), dict):
            return kind, message[kind]
    photos = message.get("photo")
    if isinstance(photos, list):
        for photo in reversed(photos):
            if isinstance(photo, dict) and valid_size(photo, IMAGE_LIMIT):
                return "photo", photo
    raise ValueError("Unsupported file")


def valid_size(item, limit):
    size = item.get("file_size", 0)
    return type(size) is int and 0 <= size <= limit


def within_duration(item, speech):
    duration = item.get("duration", 0)
    return type(duration) in (int, float) and 0 <= duration <= speech.max_sec


def transcript(caption, text):
    return "\n\n".join(filter(None, (caption.strip(), text.strip())))


def interrupted(channel):
    job = channel.active_turn.get()
    if job and job.authorized and not job.authorized():
        job.cancel()
    return channel._stopping()


def file_kind(message):
    kind, item = select(message)
    suffix = ""
    if kind == "document":
        name = item.get("file_name")
        suffix = Path(name).suffix.lower() if isinstance(name, str) else ""
        if suffix in {".jpg", ".jpeg", ".png"}:
            kind = "photo"
        elif suffix not in DOCUMENT_SUFFIXES:
            raise ValueError("Unsupported document")
    return kind, item, suffix


def incoming_files(channel, chat, scope, message):
    group = message.get("album")
    items = [group[key] for key in sorted(group, key=int)] if group else [message]
    if len(items) > 10:
        return chat.ui["attachment_error"]
    captions = [p.get("caption") or "" for p in items]
    if any(not isinstance(c, str) or len(c) > 2048 for c in captions):
        return chat.ui["attachment_error"]
    request = " ".join(captions).strip()
    files = [file_kind(p) for p in items]
    sample = (
        "imagine" in chat.app.registry.tools
        and all(kind == "photo" for kind, _, _ in files)
        and channel._draw_from_image(request)
    )
    job = channel.active_turn.get()
    if (job and job.message_id and "imagine" in chat.app.registry.tools
            and all(kind == "photo" and valid_size(item, IMAGE_LIMIT)
                    and isinstance(item.get("file_id"), str) and 0 < len(item["file_id"]) <= 1024
                    for kind, item, _ in files)):
        ids = sorted(map(int, group)) if group else [job.message_id]
        handles = {mid: item["file_id"] for mid, (_, item, _) in zip(ids, files, strict=True)}
    else:
        handles = None
    pictures, lines = [], []
    remaining = LIMIT
    for (kind, item, suffix), caption in zip(files, captions, strict=True):
        if interrupted(channel):
            return chat.ui["stopped"]
        file_id = item.get("file_id")
        if (
            not isinstance(file_id, str)
            or not file_id
            or not valid_size(item, remaining)
        ):
            return chat.ui["attachment_error"]
        if caption.strip():
            lines.append(caption.strip())
        speech = chat.app.registry.services.get("stt")
        if kind not in ("document", "photo"):
            if not speech:
                return chat.ui["need_stt"]
            if not within_duration(item, speech):
                return chat.ui["speech_too_long"]
        if kind == "photo" and not sample and not chat.app.cfg.model.vision:
            if handles:
                job.reference_ids = handles
            return chat.ui["vision_disabled"]
        if kind == "photo" and not valid_size(item, IMAGE_LIMIT):
            return chat.ui["attachment_error"]
        with TemporaryDirectory(prefix="ely-incoming-") as folder:
            root = Path(folder)
            path = channel.bot.download(file_id, root)
            if interrupted(channel):
                return chat.ui["stopped"]
            if (
                not path
                or not path.is_file()
                or path.is_symlink()
                or path.resolve().parent != root.resolve()
            ):
                return chat.ui["attachment_error"]
            size = path.stat().st_size
            if not 0 < size <= remaining:
                return chat.ui["attachment_error"]
            remaining -= size
            if kind == "document":
                limit = 12000 // len(items)
                content = read_attachment(path, suffix, limit=limit)
                if not content.strip():
                    return chat.ui["attachment_error"]
                lines.extend([chat.ui["document_content"], content[:limit]])
                if len(content) > limit:
                    lines.append(chat.ui["document_cut"])
            elif kind == "photo":
                if size > IMAGE_LIMIT:
                    return chat.ui["attachment_error"]
                pictures.append(path.read_bytes())
            else:
                try:
                    text = speech.transcribe(path)
                except RuntimeError as error:
                    if getattr(error, "incomplete_transcript", False):
                        return chat.ui["incomplete_speech"]
                    raise
                if not isinstance(text, str) or not text.strip():
                    return chat.ui["no_speech"]
                job = channel.active_turn.get()
                if job:
                    job.voice = kind in ("voice", "video_note")
                lines.append(text.strip())
    if interrupted(channel):
        return chat.ui["stopped"]
    content = "\n\n".join(lines)
    if len(content) > 16000:
        return chat.ui["attachment_error"]
    if pictures and handles and all(map(picture_mime, pictures)):
        job.reference_ids = handles
    if pictures and sample:
        with TemporaryDirectory(prefix="ely-reference-") as folder:
            paths = []
            for idx, picture in enumerate(pictures):
                mime = picture_mime(picture)
                if not mime:
                    return chat.ui["attachment_error"]
                suffix = ".jpg" if mime == "image/jpeg" else ".png"
                path = Path(folder) / f"{idx}{suffix}"
                path.write_bytes(picture)
                paths.append(path)
            if interrupted(channel):
                return chat.ui["stopped"]
            if chat.app.cfg.locale == "ru":
                prompt = channel._image_as_sample(content) + photo_note(len(paths))
            else:
                prompt = (
                    content
                    + "\n\n"
                    + chat.labels["prompt"]["edit_references"].format(count=len(paths))
                )
            with turn_photos(chat.app.registry, scope, paths):
                return chat.reply(scope, prompt, dictated=True)
    if pictures:
        return chat.reply(scope, content or chat.ui["describe_photo"], photo=pictures)
    return chat.reply(scope, content, dictated=True)


def receive(channel, chat, scope, message):
    if not channel.bot:
        return chat.ui["offline"]
    if interrupted(channel):
        return chat.ui["stopped"]
    if message.get("expired_reference"):
        return chat.ui["reference_expired"]
    sticker = message.get("sticker")
    if isinstance(sticker, dict):
        fields = [chat.ui["incoming_sticker"]]
        emoji = sticker.get("emoji")
        if isinstance(emoji, str) and re.fullmatch(r"[^\s/]{1,32}", emoji):
            fields.append(emoji)
        name = sticker.get("set_name")
        if isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_]{1,64}", name):
            fields.append(name)
        return chat.reply(scope, "[" + " · ".join(fields) + "]", dictated=True)
    try:
        return incoming_files(channel, chat, scope, message)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return chat.ui["attachment_error"]


def hear_later(channel, chat_id, message):
    """Callback transport for hosts that dispatch marked transcripts themselves."""
    from threading import Thread

    dispatch = getattr(channel, "_dispatch", None)
    if not dispatch or message.get("chat", {}).get("id") != chat_id:
        return False
    if hasattr(channel, "tg") and not channel._allowed(chat_id):
        return False
    speech = channel.app.registry.services.get("stt")
    try:
        kind, item = select(message)
    except ValueError:
        return False
    if (
        not speech
        or not speech.ready()
        or kind in ("photo", "document")
        or not item.get("file_id")
        or not valid_size(item, LIMIT)
        or not within_duration(item, speech)
    ):
        return False
    bot = channel.bot
    scratch = channel.cfg.paths.scratch.resolve()

    def run():
        try:
            path = bot.download(item["file_id"], scratch)
            if (
                not path
                or path.is_symlink()
                or path.resolve().parent != scratch
                or not path.is_file()
                or not 0 < path.stat().st_size <= LIMIT
            ):
                return
            text = speech.transcribe(path).strip()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            text = ""
        if hasattr(channel, "tg") and not channel._allowed(chat_id):
            return
        bot.send(
            chat_id,
            "🎙 " + text[:800] if text else "Не расслышала.",
            reply_to=message.get("message_id"),
        )
        if text:
            heard = {
                k: v
                for k, v in message.items()
                if k not in ("voice", "audio", "video_note", "caption")
            }
            heard.update(
                text=transcript(message.get("caption") or "", text), _heard=True
            )
            dispatch({"message": heard})

    Thread(target=run, name="ely-tg-hear", daemon=True).start()
    return True
