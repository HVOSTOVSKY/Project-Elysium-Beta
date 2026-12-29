"""Expose the active Telegram sticker pack in desktop chat."""
from __future__ import annotations

import logging
import mimetypes
import time
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

_log = logging.getLogger(__name__)

class StickerMixin:
    app: Any
    ctx: Any
    mirror_epoch: Any
    owner_scope: Any
    shared_destination: Any
    _jobs_lock: Any
    _jobs: dict[str, dict]

    if TYPE_CHECKING:
        import threading

        _settings_lock: threading.RLock

        def check_conversation(self, revision: str | None) -> None: ...

    def _telegram(self) -> Any:
        registry = self.app.registry
        channel = getattr(registry, "channels", {}).get("telegram")
        return channel if channel is not None else getattr(registry, "services", {}).get("telegram")

    def _sticker_pack(self) -> Any:
        tg = self._telegram()
        return tg.active_sticker_pack() if tg is not None else None

    @staticmethod
    def _sticker_row(pack: Any, file_id: str) -> dict | None:
        if pack is None:
            return None
        return next((row for row in pack.rows if str(row.get("file_id")) == file_id), None)

    def sticker_catalog(self, query: dict) -> dict:
        tg = self._telegram()
        pack = self._sticker_pack()
        words = tg.sticker_words(str((query.get("q") or [""])[0])) if tg is not None else set()
        rows = []
        for row in (pack.rows if pack else []):
            about = " ".join(str(row.get(key, "")) for key in ("emotion", "words", "when", "caption"))
            about_words = tg.sticker_words(about) if tg is not None else set()
            stems = {word[:4] for word in about_words if len(word) >= 4}
            if words and not (words & about_words or any(w.startswith(stem) for w in words for stem in stems)):
                continue
            file_id = str(row["file_id"])
            rows.append({"id": file_id, "emotion": row["emotion"],
                         "when": row.get("when") or row.get("caption") or "",
                         "url": f"/api/stickers/file?id={urllib.parse.quote(file_id)}"})
        return {"items": rows, "total": len(pack.rows) if pack else 0}

    def _sticker_file(self, file_id: str) -> tuple[Path, dict]:
        tg = self._telegram()
        if tg is None or getattr(tg, "bot", None) is None:
            raise ValueError("Telegram не подключён — файлы стикеров недоступны")
        row = self._sticker_row(self._sticker_pack(), file_id)
        if row is None:
            raise ValueError("такого стикера нет в активном наборе")
        folder = Path(self.ctx.cfg.paths.scratch) / "stickers"
        path = tg.bot.download(file_id, folder)
        if path is None or not path.is_file():
            raise ValueError("Telegram не скачал стикер")
        return path, row

    def sticker_bytes(self, query: dict) -> tuple[bytes, str] | None:
        try:
            path, _row = self._sticker_file(str((query.get("id") or [""])[0]))
        except (ValueError, OSError):
            return None
        kind = mimetypes.guess_type(path.name)[0] or "image/webp"
        return path.read_bytes(), kind

    def _mirror_sticker_to_tg(self, file_id: str, scope: str, epoch: str) -> None:
        dest = self.shared_destination(scope, epoch=epoch)
        if dest is None:
            return
        tg, chat = dest
        try:
            with tg._sticker_lock:
                if (tg.attachments and self._sticker_row(self._sticker_pack(), file_id)
                        and self.shared_destination(scope, epoch=epoch) == dest):
                    tg.bot.sticker(chat, file_id)
        except Exception as error:
            _log.warning("стикер из Desktop не продублирован в Telegram: %s", type(error).__name__)

    def sticker_send(self, data: dict) -> dict:
        with self._settings_lock:
            self.check_conversation(data.get("revision"))
            epoch = self.mirror_epoch()
            scope = self.owner_scope()
        file_id = str(data.get("id") or "")
        path, row = self._sticker_file(file_id)
        emotion = row["emotion"]
        url = f"/api/stickers/file?id={urllib.parse.quote(file_id)}"
        text = f"![{emotion}]({url})"
        job_id = f"sticker-{uuid4().hex}"
        job = {
            "_chat_scope": scope, "_feed_end": 0,
            "id": job_id, "state": "done", "question": "", "started": time.time(),
            "finished": time.time(), "feed_from": 0, "text": text, "preview": "",
            "live_tool": "", "stopped": "", "steps": 0, "tool_calls": 0, "error": "",
            "files": [path.name],
        }
        with self._jobs_lock:
            self._jobs[job_id] = job
        self._mirror_sticker_to_tg(file_id, scope, epoch)
        return {"job": job_id, "emotion": emotion}
