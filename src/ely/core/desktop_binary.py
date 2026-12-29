"""Find a desktop build relative to the Cargo workspace."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path


def release_binary(desktop: Path) -> Path:
    target = os.environ.get("CARGO_TARGET_DIR") or os.environ.get("CARGO_BUILD_TARGET_DIR")
    if not target:
        config = desktop / ".cargo/config.toml"
        try:
            table = tomllib.loads(config.read_text(encoding="utf-8")).get("build", {})
        except FileNotFoundError:
            table = {}
        target = table.get("target-dir", "target")
    name = "elysium-desktop.exe" if os.name == "nt" else "elysium-desktop"
    return desktop / target / "release" / name

def check_binary_path() -> Path:
    override = os.environ.get("ELYSIUM_DESKTOP_BIN")
    if override:
        return Path(override).expanduser()
    return release_binary(Path(__file__).resolve().parents[2] / "desktop")
