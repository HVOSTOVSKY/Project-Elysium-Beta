"""Resolve the public profile without searching other Elysium installations."""

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    data: Path
    config: Path
    cache: Path
    state: Path


def resolve_paths(
    env: Mapping[str, str] | None = None,
    system: str | None = None,
    home: Path | None = None,
) -> AppPaths:
    env = os.environ if env is None else env
    system = system or sys.platform
    home = home or Path.home()
    if value := env.get("ELY_HOME"):
        data = Path(value).expanduser().resolve()
        return AppPaths(data, data, data / "cache", data / "state")

    def under(name, fallback):
        root = Path(env.get(name, ""))
        return (root if root.is_absolute() else home / fallback) / "Elysium"

    if system == "win32":
        data = under("LOCALAPPDATA", "AppData/Local")
        return AppPaths(data, data, data / "Cache", data / "State")
    if system == "darwin":
        data = home / "Library/Application Support/Elysium"
        return AppPaths(data, data, home / "Library/Caches/Elysium", data / "State")
    return AppPaths(
        under("XDG_DATA_HOME", ".local/share"),
        under("XDG_CONFIG_HOME", ".config"),
        under("XDG_CACHE_HOME", ".cache"),
        under("XDG_STATE_HOME", ".local/state"),
    )


def profile_home():
    return resolve_paths().data
