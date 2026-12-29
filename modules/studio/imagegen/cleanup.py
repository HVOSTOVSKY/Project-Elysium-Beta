"""Rotate verified generator files with a recovery path."""

from __future__ import annotations

import logging
import os
import shutil
import stat
import subprocess
import tempfile
import threading
from pathlib import Path

_log = logging.getLogger(__name__)
_lock = threading.Lock()

def _unchanged(path: Path, before: os.stat_result) -> bool:
    now = path.lstat()
    return (not path.parent.is_symlink() and stat.S_ISREG(now.st_mode)
            and os.path.samestat(now, before) and now.st_size == before.st_size
            and now.st_mtime_ns == before.st_mtime_ns and now.st_ctime_ns == before.st_ctime_ns)

def move_to_trash(entries: list[tuple[Path, os.stat_result]], *, home: Path | None) -> list[str]:
    moved = []
    root = home or os.environ.get("ELY_HOME")
    with _lock:
        for path, before in entries:
            try:
                if not _unchanged(path, before):
                    _log.warning("Файл изменился после проверки: %s", path)
                    continue
                try:
                    subprocess.run(["gio", "trash", "--", str(path.absolute())],
                                   check=True, capture_output=True, timeout=60)
                except (OSError, subprocess.SubprocessError) as error:
                    if not root or not _unchanged(path, before):
                        _log.warning("Не удалось убрать %s в корзину: %s", path, error)
                        continue
                    spare = Path(root) / "backups" / "trash"
                    if spare.is_symlink() or spare.parent.is_symlink():
                        raise OSError("Ссылка вместо резервной корзины") from error
                    spare.mkdir(parents=True, exist_ok=True)
                    folder = Path(tempfile.mkdtemp(dir=spare, prefix="image-"))
                    shutil.move(str(path), str(folder / path.name))
                    _log.info("Резервная корзина для %s: %s", path, folder)
                moved.append(str(path))
            except OSError as error:
                _log.warning("Пропущен %s при ротации: %s", path, error)
    return moved
