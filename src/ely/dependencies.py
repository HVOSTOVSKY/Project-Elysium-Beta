"""Read-only probes used at install time and again when opening an integration."""

import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .connect import endpoint
from .core.http import get_json


def executable(name):
    found = shutil.which(name)
    if found:
        return found
    if name == "blender":
        if sys.platform == "darwin":
            app = Path("/Applications/Blender.app/Contents/MacOS/Blender")
            if app.is_file():
                return str(app)
        if sys.platform == "win32" and os.environ.get("PROGRAMFILES"):
            candidates = sorted(
                (Path(os.environ["PROGRAMFILES"]) / "Blender Foundation").glob(
                    "Blender */blender.exe"
                )
            )
            if candidates:
                return str(candidates[-1])
    return None


def steam(explicit=""):
    roots = []
    home = Path.home()
    if explicit:
        roots = [Path(explicit).expanduser()]
    elif sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"
            ) as key:
                roots.append(Path(winreg.QueryValueEx(key, "SteamPath")[0]))
        except OSError:
            roots = []
        roots.extend(
            Path(os.environ[k]) / "Steam"
            for k in ("PROGRAMFILES(x86)", "PROGRAMFILES")
            if k in os.environ
        )
    elif sys.platform == "darwin":
        roots = [home / "Library/Application Support/Steam"]
    else:
        roots = [
            home / ".local/share/Steam",
            home / ".steam/steam",
            home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
        ]
    for root in roots:
        client = (
            (root / "steam.exe").is_file()
            if sys.platform == "win32"
            else (
                (
                    Path("/Applications/Steam.app/Contents/MacOS/steam_osx").is_file()
                    or (root / "Steam.AppBundle").exists()
                )
                if sys.platform == "darwin"
                else (
                    (root / "steam.sh").is_file()
                    or (root / "ubuntu12_32/steam").is_file()
                    or bool(executable("steam"))
                )
            )
        )
        if client and (root / "steamapps").is_dir():
            return root.resolve()
    return None


def libraries(root):
    yield root / "steamapps"
    catalog = root / "steamapps/libraryfolders.vdf"
    if catalog.is_file():
        for path in re.findall(
            r'"path"\s*"([^"]+)"', catalog.read_text(encoding="utf8", errors="replace")
        ):
            child = Path(path.replace(chr(92) * 2, chr(92)))
            if child.is_absolute() and child != root and (child / "steamapps").is_dir():
                yield child / "steamapps"


def compatibility(root):
    if sys.platform == "win32" or executable("wine") or executable("wine64"):
        return True
    if not root:
        return False
    for folder in [
        root / "compatibilitytools.d",
        *(lib / "common" for lib in libraries(root)),
    ]:
        if any(
            path.is_file() and os.access(path, os.X_OK)
            for path in folder.glob("*/proton")
        ):
            return True
    return False


def audio_device():
    if sys.platform == "win32":
        import ctypes

        return bool(ctypes.windll.winmm.waveOutGetNumDevs())
    checks = (
        [["system_profiler", "SPAudioDataType"]]
        if platform.system() == "Darwin"
        else [["pactl", "list", "short", "sinks"], ["aplay", "-l"]]
    )
    for args in checks:
        try:
            r = subprocess.run(args, capture_output=True, timeout=4, check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if (
            r.returncode == 0
            and r.stdout.strip()
            and (sys.platform != "darwin" or b"Output" in r.stdout)
        ):
            return True
    return False


def comfy(url):
    endpoint(url)
    base = url.rstrip("/")
    data = get_json(base + "/system_stats", timeout=4)
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("system"), dict)
        or not isinstance(data.get("devices"), list)
    ):
        raise ValueError("ComfyUI system_stats")
    return base
