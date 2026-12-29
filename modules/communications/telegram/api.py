"""Access the Telegram Bot API with the standard library."""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import socket
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ely.telegram_receipt import acknowledged

from .cards import present
from .format import markdown_v2_plain, render_chunks, to_markdown_v2
from .rich import split_rich, to_rich

API = os.environ.get("ELY_TELEGRAM_API", "https://api.telegram.org")
CHUNK = 4096
CHUNK_PAUSE = 0.5

log = logging.getLogger("ely.telegram.api")

class TelegramError(RuntimeError):
    def rejected_format(self) -> bool:
        detail = str(self).lower()
        if getattr(self, "transient", False):
            return False
        status = re.search(r"\bhttp (\d{3})\b", detail)
        if status:
            return status[1] in ("400", "404")
        return any(reason in detail for reason in (
            "bad request", "can't parse", "method not found",
            "button_data_invalid", "message is too long"))

def _blame(error: Exception) -> str:

    text = str(error)
    if "BUTTON_DATA_INVALID" in text:
        return "клавиатура (адрес кнопки длиннее 64 БАЙТ)"
    if "can't parse entities" in text or "ENTITY" in text:
        return "разметка MarkdownV2"
    if "too long" in text.lower():
        return "длина сообщения"
    return "сообщение"

class Bot:
    def __init__(self, token: str, timeout: int = 50):
        self.token = token
        self.timeout = timeout
        self.offset = 0
        self._base = f"{API}/bot{token}"

        self.rich = os.environ.get("ELY_TELEGRAM_RICH", "1") != "0"

    @staticmethod
    def _transient(err: Exception) -> bool:

        if isinstance(err, (ConnectionResetError, socket.timeout, TimeoutError)):
            return True
        if isinstance(err, urllib.error.HTTPError):
            return err.code in (429, 500, 502, 503, 504)
        if isinstance(err, urllib.error.URLError):
            return True
        return isinstance(err, OSError)

    def _retry(self, what: str, fn, attempts: int = 3):
        last: Exception | None = None
        for attempt in range(attempts):
            try:
                return fn()
            except Exception as e:
                last = e
                rejected = isinstance(e, urllib.error.HTTPError) and e.code == 429
                if what.startswith("send") and not rejected:
                    break
                if not self._transient(e) or attempt == attempts - 1:
                    break
                wait = 1.5 * (attempt + 1)
                if isinstance(e, urllib.error.HTTPError) and e.code == 429:

                    try:
                        body = e.read().decode("utf-8", "replace")[:500]
                    except OSError:
                        body = str(e)
                    e._ely_body = body  # type: ignore[attr-defined]
                    try:
                        told = float(json.loads(body or "{}")
                                     .get("parameters", {})
                                     .get("retry_after", wait))
                        wait = min(max(told, 0.5), 30.0)
                    except (ValueError, AttributeError):
                        pass
                time.sleep(wait)
        if isinstance(last, urllib.error.HTTPError):
            detail = str(getattr(last, "_ely_body", "") or "")
            if not detail:
                try:
                    detail = last.read().decode("utf-8", "replace")[:500]
                except OSError:
                    detail = str(last)
            raise TelegramError(f"{what}: HTTP {last.code} {detail}") from None

        err = TelegramError(f"{what}: {last}")
        err.transient = bool(last and self._transient(last))  # type: ignore[attr-defined]
        raise err

    def call(self, method: str, timeout: float | None = None, **params) -> Any:
        payload = json.dumps({k: v for k, v in params.items() if v is not None},
                             ensure_ascii=False).encode()

        def once():
            req = urllib.request.Request(
                f"{self._base}/{method}", data=payload, method="POST",
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(
                    req, timeout=timeout or (self.timeout + 15)) as r:
                return json.loads(r.read().decode("utf-8", "replace"))

        data = self._retry(method, once)
        if not isinstance(data, dict) or type(data.get("ok")) is not bool:
            raise TelegramError(f"{method}: invalid response")
        if not data["ok"]:
            code = data.get("error_code")
            status = f"HTTP {code} " if type(code) is int else ""
            raise TelegramError(f"{method}: {status}{data.get('description')}")
        return data.get("result")

    def upload(self, method: str, chat_id: int | str, field: str, path: Path,
               caption: str = "", *, thread: int | None = None) -> Any:
        """Encode multipart form data without external dependencies."""
        boundary = f"----ely{uuid.uuid4().hex}"
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        parts: list[bytes] = []

        def field_part(name: str, value: str) -> None:
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                f"{value}\r\n".encode())

        field_part("chat_id", str(chat_id))
        if thread is not None:
            field_part("message_thread_id", str(thread))
        if caption:
            field_part("caption", render_chunks(caption, 1024)[0])
            field_part("parse_mode", "MarkdownV2")
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
            f"filename=\"{path.name}\"\r\nContent-Type: {mime}\r\n\r\n".encode())
        parts.append(path.read_bytes())
        parts.append(f"\r\n--{boundary}--\r\n".encode())

        req = urllib.request.Request(
            f"{self._base}/{method}", data=b"".join(parts), method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})

        def once():
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            if not data.get("ok"):
                raise TelegramError(f"{method}: {data.get('description')}")
            return data.get("result")

        return self._retry(method, once, attempts=4)

    def me(self) -> dict:
        return self.call("getMe", timeout=15)

    def updates(self) -> Iterator[dict]:
        result = self.call("getUpdates", offset=self.offset, timeout=self.timeout,
                           allowed_updates=["message", "edited_message",
                                            "callback_query",
                                            "stopped_message_generation"])
        for upd in result or []:
            self.offset = max(self.offset, upd["update_id"] + 1)
            yield upd

    def _rich_failed(self, error: Exception, where: str) -> None:

        text = str(error)
        if "Not Found" in text or "method not found" in text.lower() \
                or "HTTP 404" in text:
            self.rich = False
            log.info("rich-сообщения сервером не поддержаны — MarkdownV2")
            return
        log.warning("rich отвергнуто (%s): %s — шлю MarkdownV2", where, error)

    def _send_rich(self, chat_id: int | str, text: str, markup: dict | None,
                   reply_to: int | None, quote: str, silent: bool,
                   prose: bool) -> dict | None:
        last = None
        pieces = split_rich(to_rich(text, prose=prose))
        for number, piece in enumerate(pieces, 1):
            buttons = markup if number == len(pieces) else None
            try:
                last = self.call(
                    "sendRichMessage", chat_id=chat_id, rich_message={"markdown": piece},
                    disable_notification=silent,
                    reply_parameters=({"message_id": reply_to,
                                       **({"quote": quote[:1024]} if quote else {})}
                                      if reply_to else None),
                    reply_markup=buttons)
            except TelegramError as error:
                if not error.rejected_format():
                    raise
                self._rich_failed(error, "отправка")
                if not self.rich:
                    rest = text if number == 1 else "\n".join(pieces[number - 1:])
                    return self._send_markdown(chat_id, rest, markup, reply_to, quote, silent, prose)
                raw = text if len(pieces) == 1 else piece
                last = self._send_markdown(chat_id, raw, buttons, reply_to, quote, silent, prose)
            if not acknowledged(last, chat_id):
                raise TelegramError("Telegram did not acknowledge the message part")
            reply_to = None
            if number < len(pieces):
                time.sleep(CHUNK_PAUSE)
        return last

    def send(self, chat_id: int | str, text: str, *, keyboard: list | None = None,
             reply_to: int | None = None, quote: str = "",
             silent: bool = False, panel: list | str | None = None,
             prose: bool = False, thread: int | None = None) -> dict | None:

        markup: dict | None = None
        if panel == "убрать":
            markup = {"remove_keyboard": True}
        elif panel:
            markup = {"keyboard": panel, "resize_keyboard": True,
                      "is_persistent": True}
        elif keyboard:
            markup = {"inline_keyboard": keyboard}

        if self.rich and prose and thread is None:
            return self._send_rich(chat_id, text, markup, reply_to, quote, silent, prose)
        return self._send_markdown(chat_id, text, markup, reply_to, quote, silent, prose, thread)

    def _send_markdown(self, chat_id: int | str, text: str, markup: dict | None,
                       reply_to: int | None, quote: str, silent: bool, prose: bool, thread: int | None = None) -> dict | None:
        pieces = render_chunks(present(text) if prose else text, CHUNK)
        last = None
        for number, piece in enumerate(pieces, 1):
            params: dict[str, Any] = {
                "chat_id": chat_id, "disable_notification": silent,
                "reply_parameters": ({"message_id": reply_to,
                                      **({"quote": quote[:1024]} if quote else {})}
                                     if reply_to else None),
                "link_preview_options": {"is_disabled": True},
                "reply_markup": markup}
            if thread is not None:
                params["message_thread_id"] = thread
            try:
                last = self.call("sendMessage", text=piece,
                                 parse_mode="MarkdownV2", **params)
            except TelegramError as error:
                if not error.rejected_format():
                    raise

                log.warning("%s отвергнуто: %s; фрагмент %d, длина %d, %r",
                            _blame(error), error, number, len(piece),
                            piece[:240])
                if "BUTTON_DATA_INVALID" in str(error):

                    params = {**params, "reply_markup": None}
                last = self.call("sendMessage", text=markdown_v2_plain(piece),
                                 **params)
            if not acknowledged(last, chat_id, thread):
                raise TelegramError("Telegram did not acknowledge the message part")
            reply_to = None
            if number < len(pieces):

                time.sleep(CHUNK_PAUSE)
        return last

    def draft(self, chat_id: int, draft_id: int, text: str,
              thread: int | None = None, can_stop: bool = True) -> bool:

        result = self.call("sendMessageDraft", chat_id=chat_id, draft_id=draft_id,
                           text=text[:4096], message_thread_id=thread,
                           can_stop=can_stop or None, timeout=20)
        if type(result) is not bool:
            raise TelegramError("sendMessageDraft: missing receipt")
        return result

    def edit(self, chat_id: int | str, message_id: int, text: str,
             keyboard: list | None = None) -> int | None:

        pieces = render_chunks(text, CHUNK)
        if len(pieces) != 1:
            log.warning("правка длиннее сообщения (%d кусков): заменяю "
                        "сообщение %s целиком", len(pieces), message_id)
            self.delete(chat_id, message_id)
            msg = self.send(chat_id, text, keyboard=keyboard)
            return int(msg["message_id"]) if msg else None
        params: dict[str, Any] = {
            "chat_id": chat_id, "message_id": message_id,
            "reply_markup": ({"inline_keyboard": keyboard} if keyboard
                             else None)}
        try:
            self.call("editMessageText", text=pieces[0],
                      parse_mode="MarkdownV2", **params)
            return message_id
        except TelegramError as error:
            if "message is not modified" in str(error).lower():
                return message_id
            log.warning("%s отвергнуто при правке: %s; длина %d, %r",
                        _blame(error), error, len(pieces[0]), pieces[0][:240])
            try:
                self.call("editMessageText", text=markdown_v2_plain(pieces[0]),
                          **params)
                return message_id
            except TelegramError as second:
                log.warning("сообщение не отредактировано: %s", second)
                return None

    def chat_action(self, chat_id: int | str, action: str = "typing") -> None:
        """Show the chat action that corresponds to the current task."""
        allowed = {"typing", "upload_photo", "upload_document", "record_voice",
                   "upload_voice", "upload_video", "choose_sticker"}
        try:
            self.call("sendChatAction", chat_id=chat_id,
                      action=action if action in allowed else "typing", timeout=10)
        except TelegramError:
            pass

    def typing(self, chat_id: int | str) -> None:
        self.chat_action(chat_id, "typing")

    def poll(self, chat_id: int | str, question: str, options: list[str],
             correct: int | None = None, reply_to: int | None = None,
             *, thread: int | None = None) -> dict:
        params: dict[str, Any] = {"chat_id": chat_id, "question": question[:300],
                                  "options": [{"text": item[:100]} for item in options],
                                  "is_anonymous": False,
                                  "reply_parameters": {"message_id": reply_to}
                                  if reply_to else None}
        if correct is not None:
            params.update(type="quiz", correct_option_id=correct)
        if thread is not None:
            params["message_thread_id"] = thread
        message = self.call("sendPoll", **params)
        if not acknowledged(message, chat_id, thread):
            raise TelegramError("sendPoll: missing or mismatched receipt")
        return message

    def sticker(self, chat_id: int | str, file_id: str,
                reply_to: int | None = None, *, thread: int | None = None) -> dict:
        message = self.call("sendSticker", chat_id=chat_id, sticker=file_id,
                            message_thread_id=thread,
                            reply_parameters={"message_id": reply_to} if reply_to else None)
        if not acknowledged(message, chat_id, thread):
            raise TelegramError("sendSticker: missing or mismatched receipt")
        return message

    def react(self, chat_id: int | str, message_id: int, emoji: str) -> None:
        result = self.call("setMessageReaction", chat_id=chat_id, message_id=message_id,
                           reaction=[{"type": "emoji", "emoji": emoji}], is_big=False)
        if result is not True:
            raise TelegramError("setMessageReaction: missing receipt")

    def media_group(self, chat_id: int | str, paths: list[Path],
                    caption: str = "", *, thread: int | None = None) -> list:
        """Send one album through attach:// using the standard library."""
        if not 2 <= len(paths) <= 10:
            raise ValueError("в медиагруппе должно быть от 2 до 10 файлов")
        boundary = f"----ely{uuid.uuid4().hex}"
        media, parts = [], []
        for number, path in enumerate(paths):
            name = f"file{number}"
            item = {"type": "photo", "media": f"attach://{name}"}
            if number == 0 and caption:
                item.update(caption=to_markdown_v2(caption)[:1024],
                            parse_mode="MarkdownV2")
            media.append(item)
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            parts.extend([
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; "
                f"filename=\"{path.name}\"\r\nContent-Type: {mime}\r\n\r\n".encode(),
                path.read_bytes(), b"\r\n"])
        head = [f"--{boundary}\r\nContent-Disposition: form-data; "
                "name=\"chat_id\"\r\n\r\n".encode(), str(chat_id).encode(), b"\r\n",
                f"--{boundary}\r\nContent-Disposition: form-data; "
                "name=\"media\"\r\n\r\n".encode(),
                json.dumps(media, ensure_ascii=False).encode(), b"\r\n"]
        if thread is not None:
            if type(thread) is not int or not 0 < thread < 2**63:
                raise ValueError("Invalid Telegram topic")
            head.extend([
                f'--{boundary}\r\nContent-Disposition: form-data; name="message_thread_id"\r\n\r\n'.encode(),
                str(thread).encode(), b"\r\n",
            ])
        body = b"".join(head + parts + [f"--{boundary}--\r\n".encode()])
        request = urllib.request.Request(f"{self._base}/sendMediaGroup", data=body,
                                         method="POST", headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}"})

        def once():
            with urllib.request.urlopen(request, timeout=180) as response:
                payload = json.loads(response.read().decode("utf-8", "replace"))
            if not payload.get("ok"):
                raise TelegramError(payload.get("description", "sendMediaGroup"))
            return payload.get("result") or []
        messages = self._retry("sendMediaGroup", once, attempts=4)
        if (not isinstance(messages, list) or len(messages) != len(paths)
                or not all(acknowledged(item, chat_id, thread) for item in messages)
                or len({item["message_id"] for item in messages}) != len(paths)):
            raise TelegramError("Telegram did not acknowledge the complete album")
        return messages

    def delete(self, chat_id: int | str, message_id: int) -> None:

        try:
            self.call("deleteMessage", chat_id=chat_id,
                      message_id=message_id, timeout=10)
        except TelegramError:
            pass

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        try:
            self.call("answerCallbackQuery", callback_query_id=callback_id,
                      text=text[:180], timeout=10)
        except TelegramError:
            pass

    def send_file(self, chat_id: int | str, path: Path, caption: str = "",
                  *, thread: int | None = None) -> None:
        suffix = path.suffix.lower()
        if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
            method, field = "sendPhoto", "photo"
        elif suffix in {".mp3", ".flac"}:

            method, field = "sendAudio", "audio"
        elif suffix in {".ogg", ".opus", ".m4a"}:
            method, field = "sendVoice", "voice"
        elif suffix in {".mp4", ".mov", ".webm"}:
            method, field = "sendVideo", "video"
        else:
            method, field = "sendDocument", "document"
        options = {"thread": thread} if thread is not None else {}
        result = self.upload(method, chat_id, field, path, caption, **options)
        if not acknowledged(result, chat_id) or (
            thread is not None and (type(result.get("message_thread_id")) is not int
                                    or result["message_thread_id"] != thread)
        ):
            raise TelegramError("Telegram did not acknowledge the attachment")

    def set_menu(self, commands: list[tuple[str, str]]) -> None:
        self.call("setMyCommands",
                  commands=[{"command": c, "description": d} for c, d in commands])

    MAX_DOWNLOAD = 64 * 1024 * 1024

    def download(self, file_id: str, dest_dir: Path) -> Path | None:
        info = self.call("getFile", file_id=file_id)
        remote = info.get("file_path")
        if not isinstance(remote, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,512}",remote):
            return None
        if any(piece in ("", ".", "..") for piece in remote.split("/")):
            return None
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{uuid.uuid4().hex[:8]}-{Path(remote).name}"
        url = f"{API}/file/bot{self.token}/{remote}"
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                size = int(r.headers.get("Content-Length") or 0)
                if size > self.MAX_DOWNLOAD:
                    raise TelegramError(
                        f"вложение слишком большое: {size} байт")
                data = r.read(self.MAX_DOWNLOAD + 1)
            if len(data) > self.MAX_DOWNLOAD:
                raise TelegramError("вложение превысило допустимый размер")
            dest.write_bytes(data)
        except urllib.error.URLError as error:

            raise TelegramError(
                f"файл не скачался: {type(error).__name__}") from None
        return dest

def split_message(text: str, limit: int = CHUNK) -> list[str]:
    """Split by paragraph, then by line, using character boundaries only as a last resort."""
    text = text.strip() or "(пусто)"
    if len(text) <= limit:
        return [text]
    out, buf = [], ""
    for para in text.split("\n\n"):
        if len(para) > limit:
            if buf:
                out.append(buf.strip())
                buf = ""
            for line in para.splitlines(keepends=True):
                while len(line) > limit:
                    out.append(line[:limit])
                    line = line[limit:]
                if len(buf) + len(line) > limit:
                    out.append(buf.strip())
                    buf = ""
                buf += line
            continue
        if len(buf) + len(para) + 2 > limit:
            out.append(buf.strip())
            buf = ""
        buf += para + "\n\n"
    if buf.strip():
        out.append(buf.strip())
    return [p for p in out if p]
