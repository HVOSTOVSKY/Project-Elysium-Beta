"""Handle image, document and file attachments in panel and desktop chats."""
from __future__ import annotations

import base64
import logging
import os
import re
import secrets
import stat
import tempfile
from contextlib import ExitStack, nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ely.kernel import hook

if TYPE_CHECKING:
    from ely.app import App
    from ely.kernel import Context

_log = logging.getLogger("ely.plugins.local_web")

ATTACH_MAX = 25 * 1024 * 1024
ATTACH_COUNT = 10
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
DOC_EXT = {".pdf", ".docx", ".pptx", ".xlsx"}

def _safe_name(name: str) -> str:

    base = Path(str(name or "file")).name
    base = re.sub(r"[^\w.\- ]+", "_", base, flags=re.UNICODE).strip(" .")
    if len(base) <= 80 and len(base.encode("utf-8")) <= 210:
        return base or "file"
    suffix = Path(base).suffix[:16]
    stem = Path(base).stem[:80 - len(suffix)]
    while len((stem + suffix).encode("utf-8")) > 210:
        stem = stem[:-1]
    return stem + suffix

class AttachMixin:
    ctx: Context | None
    app: App
    _jobs: dict[str, dict]

    if TYPE_CHECKING:
        def owner_scope(self) -> str: ...

    def save_attachments(self, files: list[dict] | None) -> list[Path]:
        """Save incoming files supplied as names and base64 data in the inbox."""
        if files is None or files == []:
            return []
        if not isinstance(files, list) or len(files) > ATTACH_COUNT:
            raise ValueError(f"не больше {ATTACH_COUNT} файлов за раз")
        ctx = self.ctx
        if ctx is None:
            raise RuntimeError("local_web context unavailable")
        inbox = Path(ctx.cfg.paths.scratch) / "inbox"
        if inbox.is_symlink() or getattr(inbox, "is_junction", lambda: False)():
            raise ValueError("Папка входящих не должна быть ссылкой")
        inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
        saved: list[Path] = []
        with ExitStack() as partial:
            for i, item in enumerate(files):
                if not isinstance(item, dict) or not isinstance(item.get("name", ""), str):
                    raise ValueError("Некорректное вложение")
                raw = item.get("data")
                if not isinstance(raw, str):
                    raise ValueError("Нет данных вложения")
                if "," in raw[:80] and raw.startswith("data:"):
                    raw = raw.split(",", 1)[1]
                name = _safe_name(item.get("name", ""))
                if len(raw) > 4 * ((ATTACH_MAX + 2) // 3):
                    raise ValueError(f"файл {name!r} больше 25 МБ")
                try:
                    blob = base64.b64decode(raw, validate=True)
                except ValueError as error:
                    raise ValueError(f"файл {name!r} не прочитался: {error}") from error
                if not blob or len(blob) > ATTACH_MAX:
                    raise ValueError(f"файл {name!r} пустой или больше 25 МБ")
                with tempfile.NamedTemporaryFile(dir=inbox, prefix="web-", suffix=f"-{i}-{name}",
                                                 delete=False) as handle:
                    path = Path(handle.name)
                    partial.callback(path.unlink, missing_ok=True)
                    handle.write(blob)
                saved.append(path)
            partial.pop_all()
        return saved

    def _tg_instance(self) -> Any:
        entry = self.app.registry.plugins.get("telegram")
        return getattr(entry, "instance", None) if entry else None

    def attach_turn(self, text: str, paths: list[Path], scope: str) -> tuple[str, list[dict]]:

        from ely.core.documents import read_document
        from ely.core.vision import (
            IMAGE_NOTE,
            draw_from_image,
            image_as_sample,
            image_part,
            vision_unavailable,
        )

        images = [p for p in paths if p.suffix.lower() in IMAGE_EXT]
        for path in paths:
            if path in images:
                continue
            extracted = ""
            if path.suffix.lower() in DOC_EXT:
                try:
                    extracted = read_document(path)
                except Exception as error:               # noqa: BLE001
                    _log.warning("документ не прочитался: %s", error)
            text = (f"{text}\n\n{extracted}" if extracted
                    else f"{text}\n\n[файл сохранён: {path}]").strip()
        from ely.core.vision import photo_note, photo_set, remember_photos
        registry = getattr(getattr(self, "app", None), "registry", None)
        if not images:
            return text + photo_note(len(photo_set(registry, scope))), []
        remember_photos(registry, scope, images)
        text += photo_note(len(images))

        tg = self._tg_instance()
        if tg is not None and scope.startswith("tg:"):
            try:
                tg.last_image[int(scope.split(":", 1)[1])] = str(images[-1])
            except (AttributeError, ValueError, TypeError) as error:
                _log.warning("образец не запомнен: %s", error)

        if draw_from_image(text):
            return image_as_sample(text), []
        ctx = self.ctx
        if ctx is None:
            raise RuntimeError("local_web context unavailable")
        if not getattr(ctx.cfg.model, "vision", True):
            return vision_unavailable(text, "зрение выключено в конфиге"), []
        parts: list[dict] = []
        for image in images:
            try:
                parts.append(image_part(image))
            except Exception as error:                   # noqa: BLE001
                _log.warning("изображение не передано модели: %s", error)
                text = vision_unavailable(text, str(error))
        if parts:
            text = (text + IMAGE_NOTE).strip()
        return text, parts

    @hook("file.offer", priority=5)
    def on_file_offer(self, ev) -> None:

        try:
            real = Path(str(ev.get("path") or "")).expanduser().resolve(strict=True)
            info = real.stat()
        except (OSError, ValueError, RuntimeError):
            return
        if not stat.S_ISREG(info.st_mode) or info.st_size > 50 * 2**20:
            return
        scope = self.owner_scope()
        with getattr(self, "_jobs_lock", nullcontext()):
            active = [j for j in self._jobs.values() if j.get("state") == "running"]
            if len(active) != 1:
                return
            job = active[0]
            if job.get("_chat_scope", scope) != scope:
                return
            if ev.get("job_id", job["id"]) != job["id"]:
                return
            key = secrets.token_hex(16)
            job.setdefault("_offers", {})[key] = (real, info)
            job.setdefault("offered", []).append((real.name, key))
        data = ev if isinstance(ev, dict) else ev.data
        data["delivered"] = int(data.get("delivered", 0)) + 1

    def offered_bytes(self, key: str) -> tuple[bytes, str, str] | None:
        """Tie access to the turn and reject files replaced after linking."""
        import mimetypes

        scope = self.owner_scope()
        with getattr(self, "_jobs_lock", nullcontext()):
            offer = next((j["_offers"][key] for j in self._jobs.values()
                          if j.get("_chat_scope", scope) == scope and key in j.get("_offers", {})), None)
        if offer is None:
            return None
        real, before = offer

        def unchanged(info: os.stat_result) -> bool:
            return (os.path.samestat(info, before) and info.st_size == before.st_size
                    and info.st_mtime_ns == before.st_mtime_ns
                    and info.st_ctime_ns == before.st_ctime_ns)

        def open_file(path: str, flags: int) -> int:
            return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0)
                           | getattr(os, "O_NONBLOCK", 0))

        try:
            with open(real, "rb", opener=open_file) as stream:
                if not unchanged(os.fstat(stream.fileno())):
                    return None
                body = stream.read(before.st_size)
                if len(body) != before.st_size or not unchanged(os.fstat(stream.fileno())):
                    return None
        except OSError:
            return None
        kind = mimetypes.guess_type(real.name)[0] or "application/octet-stream"
        return body, kind, real.name
