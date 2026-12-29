"""Allow an explicit music library relocation without following arbitrary links."""

import os
from pathlib import Path


def music_root(folder: Path) -> Path:
    """Only accept a direct link to the configured, existing canonical directory."""
    value = os.environ.get("ELY_MUSIC_ROOT", "")
    if not value or not folder.is_symlink():
        return folder
    target = Path(value)
    try:
        if (target.is_absolute() and target != target.parent
                and folder.readlink() == target and target.is_dir()
                and target.resolve(strict=True) == target):
            return target
    except (OSError, RuntimeError, ValueError):
        pass
    # Keep the original path so the studio's normal write guard refuses the link.
    return folder


def music_path(home: Path, relative: str | Path = "") -> Path:
    """Resolve only the approved root, rejecting redirects below the library."""
    root = music_root(home.resolve() / "music")
    path = root / relative
    try:
        if path.is_relative_to(root) and not Path(relative).is_absolute() and path.resolve() == path:
            return path
    except (OSError, RuntimeError):
        pass
    raise ValueError("Invalid music library path")
