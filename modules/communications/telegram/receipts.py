"""Keep a short attachment delivery history shared by events and tools."""

from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from pathlib import Path
from threading import RLock

_TTL = 15 * 60
_LIMIT = 128
_LOCKS = [RLock() for _ in range(64)]


def _lock(chat: int):
    return _LOCKS[chat % len(_LOCKS)]


class MediaReceipts:
    @staticmethod
    def _print_of(path: Path) -> str:
        try:
            with path.open("rb") as stream:
                return hashlib.file_digest(stream, "sha256").hexdigest()
        except OSError:
            return ""

    def forget_media(self, chat: int) -> None:
        with _lock(chat):
            self.__dict__.get("_uploads", {}).pop(chat, None)

    def _recent(
        self, chat: int
    ) -> OrderedDict[tuple[int | None, Path], tuple[float, str, bool]]:
        cache = self.__dict__.setdefault("_uploads", {}).setdefault(chat, OrderedDict())
        oldest = time.monotonic() - _TTL
        while cache and (len(cache) > _LIMIT or next(iter(cache.values()))[0] < oldest):
            cache.popitem(last=False)
        return cache

    def _remember_media(
        self, chat: int, path: Path, digest: str, sent: bool, thread: int | None = None
    ) -> None:
        cache = self._recent(chat)
        key = (thread, path)
        cache[key] = time.monotonic(), digest, sent
        cache.move_to_end(key)
        self._recent(chat)

    def _sent_digest(self, chat: int, thread: int | None, digest: str) -> bool:
        return bool(digest) and any(
            topic == thread and sent and known == digest
            for (topic, _), (_, known, sent) in self._recent(chat).items()
        )

    def _note_sent(self, chat_id: int, paths: Iterable[Path], *, thread: int | None = None) -> None:
        with _lock(chat_id):
            for path in paths:
                self._remember_media(chat_id, path, self._print_of(path), True, thread)

    def _was_sent(self, chat_id: int, path: Path, *, thread: int | None = None) -> bool:
        with _lock(chat_id):
            return self._sent_digest(chat_id, thread, self._print_of(path))

    def _deliver_file(
        self,
        chat: int,
        path: Path,
        send: Callable[[int, Path], object],
        *,
        force: bool = False,
        automatic: bool = False,
        thread: int | None = None,
    ) -> bool:
        with _lock(chat):
            digest = self._print_of(path)
            previous = self._recent(chat).get((thread, path))
            if not force and digest:
                if self._sent_digest(chat, thread, digest):
                    return False
                if automatic and previous and previous[1] == digest:
                    return False
            try:
                if send(chat, path) is False:
                    return False
            except Exception:
                if not previous or previous[1:] != (digest, True):
                    self._remember_media(chat, path, digest, False, thread)
                raise
            self._remember_media(chat, path, digest, True, thread)
            return True
