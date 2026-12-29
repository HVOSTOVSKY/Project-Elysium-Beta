"""List authorized projects and their registered Git worktrees."""
import os
import stat
from pathlib import Path

from ely.core.source_version import worktree_roots


def roots(configured):
    return worktree_roots(configured)


def stamp(root):
    """Prune generated directories before descent and tolerate concurrent updates."""
    from .plugin import SKIP_DIRS

    files = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in names:
            if not name.endswith(".py"):
                continue
            path = Path(base) / name
            try:
                info = path.lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                files.append((str(path), info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    return tuple(sorted(files))
