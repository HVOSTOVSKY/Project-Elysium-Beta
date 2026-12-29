"""Render a composition snapshot with the desktop engine in headless mode."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path


def installed(home: Path) -> Path | None:
    suffix = ".exe" if os.name == "nt" else ""
    for name in ("elysium-desktop", "ely-studio"):
        binary = home / "bin" / (name + suffix)
        if binary.is_file() and os.access(binary, os.X_OK):
            return binary
    return None


def executable(home: Path | None = None) -> Path | None:
    from ely.paths import profile_home
    if explicit := os.getenv("ELYSIUM_DESKTOP_RENDERER"):
        return Path(explicit).expanduser()
    if binary := installed(home or profile_home()):
        return binary
    if studio := os.getenv("ELY_STUDIO"):
        return Path(studio).expanduser()
    from ely.core.desktop_binary import release_binary
    module = Path(__file__).resolve()
    project = module.parents[3] / "desktop"
    checkout = module.parts[-4:-1] == ("modules", "studio", "music")
    target = os.getenv("CARGO_TARGET_DIR") or os.getenv("CARGO_BUILD_TARGET_DIR")
    if (target and Path(target).is_absolute()) or (checkout and (project / "Cargo.toml").is_file()):
        candidate = release_binary(project)
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    path = shutil.which("ely-studio")
    return Path(path).expanduser() if path else None


def render(binary: Path, project, home: Path, output: Path) -> None:
    from .piece import Piece

    data = Piece.from_json(project.to_json())
    if any(track.notes for track in data.tracks):
        data.to_fl()

    env = {key: value for key, value in os.environ.items()
           if key not in {"DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET"}}
    env.update(ELY_HOME=str(home), XDG_RUNTIME_DIR=str(output.parent))
    proc = subprocess.run([str(binary), "--render-daw", str(output)],
                          input=json.dumps(data.to_json(), ensure_ascii=False).encode("utf-8"),
                          capture_output=True, env=env, timeout=300)
    if proc.returncode or not output.is_file():
        raise ValueError(proc.stderr.decode("utf-8", "replace").strip()[-400:] or "нет WAV от движка десктопа")


def forge_catalog(binary: Path, *, home: Path | None = None) -> dict:
    env = {key: value for key, value in os.environ.items()
           if key not in {"DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "ELY_LOUD_ID"}}
    if home is not None:
        env["ELY_HOME"] = str(home)
    result = subprocess.run([str(binary), "--forge-catalog"], capture_output=True,
                            env=env, timeout=25, check=True)
    catalog = json.loads(result.stdout.decode("utf-8"))
    if not isinstance(catalog, dict) or not all(k in catalog for k in ("sirin", "razlom", "orfey")):
        raise ValueError("неполная опись Forge")
    return catalog
