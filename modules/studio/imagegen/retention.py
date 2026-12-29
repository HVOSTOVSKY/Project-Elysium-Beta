"""Plan generation folder cleanup without modifying the filesystem."""
from __future__ import annotations

import logging
import math
import stat
from os import stat_result
from pathlib import Path

_BYTES_PER_MB = 1024 * 1024

def plan_cleanup(folder, keep_recent=20, free_needed_mb=0):

    return [path for path, _ in _candidates(Path(folder), keep_recent, free_needed_mb)]

def _candidates(root: Path, keep_recent: int, free_needed_mb: float) -> list[tuple[Path, stat_result]]:
    if not isinstance(keep_recent, int) or keep_recent < 0:
        raise ValueError("keep_recent должен быть целым неотрицательным числом")
    if not math.isfinite(free_needed_mb) or free_needed_mb < 0:
        raise ValueError("free_needed_mb должен быть конечным и неотрицательным")
    if root.is_symlink():
        raise ValueError("Нельзя чистить каталог по символической ссылке")
    entries = []
    for path in root.iterdir():
        try:
            info = path.lstat()
        except OSError as error:
            logging.getLogger(__name__).warning("Пропущен %s при ротации: %s", path, error)
            continue
        if stat.S_ISREG(info.st_mode):
            entries.append((path, info))
    entries.sort(key=lambda item: (item[1].st_mtime_ns, item[0].name))
    removable = entries[:max(0, len(entries) - keep_recent)]
    if not free_needed_mb:
        return removable
    need = math.ceil(free_needed_mb * _BYTES_PER_MB)
    for index, (_, info) in enumerate(removable):
        need -= info.st_size
        if need <= 0:
            return removable[:index + 1]
    return removable

def apply_cleanup(folder, keep_recent=20, free_needed_mb=0, *, home=None) -> list[str]:
    """Keep the original entry point for separately executed, reversible cleanup."""
    from .cleanup import move_to_trash

    return move_to_trash(_candidates(Path(folder), keep_recent, free_needed_mb), home=home)
