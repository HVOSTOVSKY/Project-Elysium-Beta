"""Project Elysium version and build identifier."""

from __future__ import annotations

import json
from pathlib import Path

__version__ = "0.9.0b1"


BUILD_FILE = Path(__file__).resolve().with_name("BUILD.json")
if not BUILD_FILE.is_file():
    BUILD_FILE = BUILD_FILE.parent.parent / "BUILD.json"


def build_info() -> dict:

    info: dict = {"version": __version__}
    try:
        data = json.loads(BUILD_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info["source"] = True
        return info
    if isinstance(data, dict):
        info.update({k: data[k] for k in ("commit", "branch", "dirty",
                                          "installed") if k in data})
    return info


def version_line() -> str:

    info = build_info()
    parts = [str(info["version"])]
    if info.get("commit"):
        parts.append(str(info["commit"]) + ("+правки" if info.get("dirty")
                                            else ""))
    if info.get("installed"):
        parts.append(f"установлена {info['installed']}")
    if info.get("source"):
        parts.append("из исходника")
    return " · ".join(parts)
