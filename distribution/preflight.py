"""External dependencies are opt-in. Probe before staging and after acquisition."""

import importlib.util
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
from pathlib import Path

from ely import dependencies as deps
from ely.connect import endpoint, miniapp_url
from ely.providers import ENGINES, local_model_endpoint

PYTHON = {
    "PySide6": "PySide6-Essentials>=6.7,<7",
    "PIL": "Pillow>=10",
    "numpy": "numpy>=1.26",
    "scipy": "scipy>=1.11",
    "faster-whisper": "faster-whisper",
    "gigaam": "gigaam",
    "janome": "Janome==0.5.0",
}
ENGINES_STT = {
    "whisper.cpp": "whisper-cli",
    "gigaam": "gigaam",
    "faster-whisper": "faster_whisper",
}
PACKAGES = {
    "apt-get": {
        "ffmpeg": "ffmpeg",
        "blender": "blender",
        "wine_or_proton": "wine",
        "speech_engine": "espeak-ng",
        "steam": "steam-installer",
        "faust": "faust",
    },
    "pacman": {
        "ffmpeg": "ffmpeg",
        "blender": "blender",
        "wine_or_proton": "wine",
        "speech_engine": "espeak-ng",
        "steam": "steam",
        "faust": "faust",
    },
    "dnf": {
        "ffmpeg": "ffmpeg-free",
        "blender": "blender",
        "wine_or_proton": "wine",
        "speech_engine": "espeak-ng",
        "faust": "faust",
    },
    "brew": {
        "ffmpeg": "ffmpeg",
        "blender": "blender",
        "wine_or_proton": "wine-stable",
        "speech_engine": "espeak-ng",
        "steam": "steam",
        "faust": "faust",
    },
    "winget": {
        "ffmpeg": "Gyan.FFmpeg",
        "blender": "BlenderFoundation.Blender",
        "steam": "Valve.Steam",
        "speech_engine": "eSpeak-NG.eSpeak-NG",
    },
}


LINUX_HEADERS = ("alsa", "egl", "xkbcommon", "fontconfig")
for manager, packages in (
    (
        "apt-get",
        (
            "pkg-config",
            "libasound2-dev",
            "libegl-dev",
            "libxkbcommon-dev",
            "libfontconfig1-dev",
        ),
    ),
    ("pacman", ("pkgconf", "alsa-lib", "libglvnd", "libxkbcommon", "fontconfig")),
    (
        "dnf",
        (
            "pkgconf-pkg-config",
            "alsa-lib-devel",
            "libglvnd-devel",
            "libxkbcommon-devel",
            "fontconfig-devel",
        ),
    ),
):
    PACKAGES[manager].update(zip(("pkg-config", *LINUX_HEADERS), packages, strict=True))


for manager, rust, compiler in (
    ("apt-get", "cargo", "build-essential"),
    ("dnf", "cargo", "gcc-c++"),
    ("pacman", "rust", "base-devel"),
    ("brew", "rust", "gcc"),
    ("winget", "Rustlang.Rustup", "Microsoft.VisualStudio.2022.BuildTools"),
):
    packages = PACKAGES[manager]
    packages.update({"cargo": rust, "c++": compiler})
    packages.update(
        {"git": "Git.Git", "cmake": "Kitware.CMake"}
        if manager == "winget"
        else {"git": "git", "cmake": "cmake"}
    )


def package_command(name):
    tools = (
        ["winget"]
        if sys.platform == "win32"
        else ["brew"]
        if sys.platform == "darwin"
        else ["apt-get", "dnf", "pacman"]
    )
    for key in tools:
        if key in PACKAGES and name in PACKAGES[key] and shutil.which(key):
            args = {
                "winget": ["install", "--exact", "--id"],
                "brew": ["install"],
                "apt-get": ["install"],
                "dnf": ["install"],
                "pacman": ["-S", "--needed"],
            }[key]
            if key == "brew" and name in {"steam", "blender", "wine_or_proton"}:
                args.append("--cask")
            prefix = ["sudo"] if sys.platform == "linux" and os.geteuid() != 0 else []
            return [*prefix, key, *args, PACKAGES[key][name]]
    return []


def probe(name, a):
    if name == "python":
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE VIRTUAL TABLE probe USING fts5(text)")
        return sys.version_info >= (3, 11)
    if name in LINUX_HEADERS:
        pkg = shutil.which("pkg-config")
        return bool(
            pkg
            and subprocess.run(
                [pkg, "--exists", name], capture_output=True, timeout=10
            ).returncode
            == 0
        )
    if name == "c++":
        return any(shutil.which(cmd) for cmd in ("c++", "g++", "clang++", "cl"))
    if name == "audio_device":
        return deps.audio_device()
    if name == "workstation":
        return sys.platform in {"linux", "win32", "darwin"} and bool(
            a.workstation_binary.is_file()
            if a.workstation_binary
            else shutil.which("cargo")
        )
    if name == "desktop":
        return bool(
            shutil.which("cargo") or a.desktop_binary and a.desktop_binary.is_file()
        )
    if name == "sample_library":
        return a.vcsl_source is None or a.vcsl_source.exists()
    if name == "steam":
        return bool(deps.steam(a.steam))
    if name == "wine_or_proton":
        return deps.compatibility(deps.steam(a.steam))
    if name == "comfyui":
        try:
            return bool(deps.comfy(a.comfyui))
        except (OSError, RuntimeError, ValueError):
            return False
    if name == "https_origin":
        if getattr(a, "quick_tunnel", False):
            return not a.origin and bool(shutil.which("cloudflared"))
        return bool(miniapp_url(a.origin))
    if name.endswith("_credentials"):
        channel = name.split("_")[0]
        if not getattr(a, channel + "_users") or not (
            os.environ.get(f"ELY_{channel.upper()}_TOKEN")
            or getattr(a, "secrets", {}).get(f"ELY_{channel.upper()}_TOKEN")
        ):
            return False
        if channel == "matrix" and not (a.matrix_url and endpoint(a.matrix_url)):
            return False
        return channel == "telegram" or bool(getattr(a, channel + "_rooms"))
    if name == "speech_engine":
        if a.tts_model:
            return bool(
                deps.executable("piper")
                and a.tts_model.is_file()
                and Path(str(a.tts_model) + ".json").is_file()
            )
        binary = deps.executable("espeak-ng")
        if not binary:
            return False
        voice = {"en": "en-us", "ru": "ru", "ja": "ja", "zh": "cmn"}[a.locale]
        check = subprocess.run(
            [binary, "-v", voice, "--stdout", "--stdin"],
            input=b"test",
            capture_output=True,
            timeout=10,
        )
        return check.returncode == 0 and check.stdout.startswith(b"RIFF")
    if name == "whisper":
        if a.stt == "whisper.cpp":
            return bool(
                deps.executable("whisper-cli")
                and a.stt_model
                and Path(a.stt_model).expanduser().is_file()
            )
        if a.stt == "gigaam":
            if a.locale != "ru":
                return False
            if interpreter := getattr(a, "stt_python", None):
                executable = interpreter.expanduser()
                return executable.is_file() and os.access(executable, os.X_OK)
        return bool(importlib.util.find_spec(ENGINES_STT[a.stt]))
    if name in {"PIL", "numpy", "scipy", "psutil", "tkinter", "PySide6", "janome"}:
        return bool(importlib.util.find_spec(name))
    if name in ("native_audio", "native_design"):
        return bool(a.native and shutil.which("cargo"))
    if name == "vcsl":
        return "vcsl" in a.modules
    return bool(deps.executable(name))


def provider_profiles(a):
    default = {"cloud": a.provider, "hybrid": "ollama"}.get(a.inference, a.inference)
    roles = {"chat": {"provider": default, "model": a.model}}
    if a.url:
        roles["chat"]["url"] = endpoint(a.url)
    if a.inference == "hybrid":
        roles["code"] = {"provider": a.provider, "model": a.code_model}
        if a.cloud_url:
            roles["code"]["url"] = endpoint(a.cloud_url)
    if a.inference in ("hybrid", "cloud"):
        roles["code" if a.inference == "hybrid" else "chat"]["key_env"] = "ELY_API_KEY"
    for role, engine, model, url, key in a.role:
        if role not in ("chat", "vision", "fast", "code") or engine not in ENGINES:
            raise ValueError("role")
        roles[role] = {"provider": engine, "model": model}
        if url != "-":
            roles[role]["url"] = endpoint(url)
        if key != "-":
            roles[role]["key_env"] = key
    if getattr(a, "context", None) is not None:
        roles["chat"]["context"] = a.context
    for role, size in getattr(a, "role_context", ()):
        if role not in roles:
            raise ValueError(f"Unconfigured role {role}")
        roles[role]["context"] = int(size)
    from ely.kernel.config import ModelCfg
    from ely.providers import role_model

    for spec in roles.values():
        role_model(ModelCfg(), spec, {**os.environ, **getattr(a, "secrets", {})})
    return roles


def local_profiles(files, chat):
    if not files:
        return {}
    if (
        chat["provider"] != "llama.cpp"
        or "key_env" in chat
        or not local_model_endpoint(chat.get("url", ENGINES["llama.cpp"]))
    ):
        raise ValueError("GGUF profiles require local llama.cpp on http://127.0.0.1:PORT/v1")
    profiles = {}
    for name, filename in files:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", name) or name in profiles:
            raise ValueError("Use unique GGUF profile names (1–48 letters A-Z, digits, _ or -)")
        path = Path(filename).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() != ".gguf":
            raise ValueError(f"Expected a local GGUF file for {name}")
        with path.open("rb") as stream:
            header = stream.read(24)
        if len(header) != 24:
            raise ValueError(f"Incomplete GGUF header for {name}")
        magic, version, tensors, metadata = struct.unpack("<4sIQQ", header)
        if magic != b"GGUF" or version not in (2, 3) or not tensors or not metadata:
            raise ValueError(f"Invalid or unsupported GGUF header for {name}")
        profiles[name] = {"gguf": str(path), "alias": name, "ctx": chat.get("context")}
    if chat["model"] not in profiles:
        raise ValueError("Select a GGUF profile name with --model")
    return {chat["model"]: profiles[chat["model"]], **profiles}


def cached_whisper(model):
    """Find the requested Hub snapshot before installing Python dependencies."""
    from plugins.stt.whisper_audio import missing_asset

    name = model or "small"
    if "/" in name:
        repo = name
    elif re.fullmatch(r"(?:tiny|base|small|medium)(?:\.en)?|large-v[123]", name):
        repo = "Systran/faster-whisper-" + name
    else:
        return None
    cache = Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache")
    home = Path(os.getenv("HF_HOME") or cache / "huggingface")
    hub = Path(os.getenv("HF_HUB_CACHE") or os.getenv("HUGGINGFACE_HUB_CACHE") or home / "hub")
    base = hub.expanduser() / ("models--" + repo.replace("/", "--"))
    try:
        with (base / "refs" / "main").open(encoding="ascii") as ref:
            revision = ref.read(42).strip()
        if not re.fullmatch("[a-f0-9]{40}", revision):
            return None
        folder = base / "snapshots" / revision
        if not missing_asset(folder):
            return folder.resolve(strict=True)
    except (OSError, UnicodeError, RuntimeError):
        return None
    return None


def speech_config(a):
    model = a.stt_model
    profile = {"engine": a.stt, "model": model}
    if interpreter := getattr(a, "stt_python", None):
        if a.stt != "gigaam":
            raise ValueError("--stt-python requires --stt gigaam")
        # Resolving a venv symlink would select the system Python.
        profile["python"] = str(interpreter.expanduser().absolute())
    if a.stt == "gigaam":
        from plugins.stt.checkpoints import installed_checkpoint

        if checkpoint := installed_checkpoint(model):
            profile.update(model=str(checkpoint), download=False)
    elif model:
        folder = Path(model).expanduser()
        if a.stt == "whisper.cpp":
            if not folder.is_file() or not folder.stat().st_size:
                raise ValueError("Expected a non-empty whisper.cpp model file")
            profile.update(model=str(folder.resolve()), download=False)
        elif folder.is_dir():
            from plugins.stt.whisper_audio import missing_asset

            if missing := missing_asset(folder):
                raise ValueError(f"Missing or empty Whisper file: {missing}")
            profile.update(model=str(folder.resolve()), download=False)
        elif folder.is_file() or not re.fullmatch(r"[\w-][\w.-]*(?:/[\w-][\w.-]*)?", model):
            raise ValueError("Expected a Whisper model name, repository ID or local directory")
    if a.stt == "faster-whisper" and "download" not in profile:
        if snapshot := cached_whisper(model):
            profile.update(model=str(snapshot), download=False)
    return profile


def config(a, names):
    def quote(value):
        return json.dumps(value, ensure_ascii=False)

    lines = [f"locale = {quote(a.locale)}"]

    def section(key, values):
        lines.append(f"\n[{key}]")
        lines.extend(
            f"{k} = {quote(v)}" for k, v in values.items() if v not in ("", None)
        )

    if getattr(a, "address", "") or getattr(a, "personality", ""):
        if len(a.address) > 80 or len(a.personality) > 800:
            raise ValueError("Address ≤ 80 · Personality ≤ 800")
        section("identity", {"address": a.address, "personality": a.personality})
    for key, values in getattr(a, "components", {}).items():
        if key in names:
            section(key, values)
    if getattr(a, "disabled", None):
        section("plugins", {"disabled": a.disabled})
    if getattr(a, "services", None):
        section("services", {"enabled": [key for key in a.services if key in names]})
    roles = provider_profiles(a)
    for role, spec in roles.items():
        section("roles." + role, spec)
    for name, profile in local_profiles(getattr(a, "gguf_profile", ()), roles["chat"]).items():
        section("profiles." + name, profile)
    section(
        "clients",
        {
            "quick_tunnel": True
            if (
                getattr(a, "quick_tunnel", False)
                and {"miniapp", "miniapp_studio", "telegram"}.issubset(names)
            )
            else None,
            "enabled": [
                name
                for name in names
                if name
                in {
                    "web",
                    "miniapp",
                    "desktop",
                    "workstation",
                    "telegram",
                    "discord",
                    "matrix",
                }
            ],
        },
    )
    if "workstation" in names or "miniapp_studio" in names:
        section("webui", {"enabled": True, "port": 0, "role": "admin"})
    if "telegram" in names:
        section(
            "telegram",
            {
                "enabled": True,
                "allowed_chats": a.telegram_users,
                "admin_chats": [a.telegram_owner]
                if getattr(a, "telegram_owner", "")
                else None,
                "webapp_url": a.origin,
            },
        )
        if "gm" in names and "telegram_tools" in names and getattr(a, "game_groups", None):
            section("telegram.game_groups", {quote(k): v for k, v in a.game_groups.items()})
    if "imagine" in names:
        section("comfyui", {"url": a.comfyui, "checkpoint": a.checkpoint})
    if "gamesmith" in names and a.steam:
        section("gamesmith", {"root": str(a.steam.expanduser().resolve())})
    if "matrix" in names:
        section(
            "matrix",
            {"server": a.matrix_url, "rooms": a.matrix_rooms, "users": a.matrix_users},
        )
    if "discord" in names:
        section("discord", {"rooms": a.discord_rooms, "users": a.discord_users})
    if "stt" in names:
        section("stt", speech_config(a))
    if "tts" in names and "tts" not in getattr(a, "components", {}):
        section(
            "tts",
            {"engine": "piper", "model": str(a.tts_model.resolve())}
            if a.tts_model
            else {
                "engine": "espeak-library"
                if getattr(a, "local_speech", False)
                else "espeak-ng"
            },
        )
    return "\n".join(lines) + "\n"


def install_comfy(base):
    """Run the upstream interactive setup in a dedicated environment on request."""
    import time
    import venv

    if base.rstrip("/") not in ("http://127.0.0.1:8188", "http://localhost:8188"):
        raise ValueError("Local ComfyUI only")
    cli = shutil.which("comfy")
    if not cli:
        from ely.paths import resolve_paths

        directory = resolve_paths().data.with_name("Elysium-Comfy-CLI")
        if directory.exists():
            raise FileExistsError(directory)
        venv.EnvBuilder(with_pip=True).create(directory)
        folder = directory / ("Scripts" if os.name == "nt" else "bin")
        subprocess.run(
            [
                str(folder / ("python.exe" if os.name == "nt" else "python")),
                "-m",
                "pip",
                "install",
                "comfy-cli",
            ],
            check=True,
        )
        cli = str(folder / ("comfy.exe" if os.name == "nt" else "comfy"))
    subprocess.run([cli, "install"], check=True)
    subprocess.run([cli, "launch", "--background"], check=True)
    for _ in range(60):
        try:
            deps.comfy(base)
            return
        except (ValueError, OSError, RuntimeError):
            time.sleep(1)
    raise ValueError("ComfyUI did not start")
