"""Validate and install one local module without running its code."""

import argparse
import hashlib
import io
import json
import re
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from .i18n import includes_asset, installation_locale
from .paths import resolve_paths

MAX_BYTES = 8 * 1024 * 1024
MAX_MODULE_FILES = {"gm": 256}
VOICE_FILES = frozenset({
    "voices/LICENSE",
    "voices/zonos/eliza-studio.embedding.npy",
    "voices/zonos/eliza-studio.codes.npy",
    "voices/eliza-anime/anime_5_studio_24k.wav",
})
RESERVED = re.compile(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", re.I)


def payload_digest(files: dict[str, str]) -> str:
    """Hash relative file names and content digests independently of ZIP metadata."""
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def static_asset(name: str, filename: str) -> bool:
    if name == "tts":
        return filename in VOICE_FILES
    if name == "imagegen":
        if filename in {"vendor/ddrk_omega/sampler.py", "vendor/ddrk_omega/DDRK.LICENSE"}:
            return True
        return bool(re.fullmatch(r"comics/(batch|book|dialogs|director|editor|labels|launch|matte|paper|planning|space|story|training|work)\.py", filename))
    if name == "gamesmith":
        return filename in {"app/gamesmith/LICENSE", "app/gamesmith/assets/gamesmith.svg",
                            "app/gamesmith/overlay/menu.js", "app/gamesmith/overlay/compat.js",
                            "app/gamesmith/overlay/gamesmith.gd", "app/gamesmith/overlay/gamesmith.rpy"} or bool(
            re.fullmatch(r"app/gamesmith/[a-z_][a-z0-9_]{0,63}\.py", filename))
    if name in {"skills", "design"}:
        if filename == ("bundled/presentation-design/lib/_src/_build.py" if name == "skills"
                        else "presentation/lib/_src/_build.py"):
            return True
        parts = filename.split("/")
        if len(parts) > 6 or any(RESERVED.fullmatch(x.split(".")[0]) for x in parts):
            return False
        prefix = "bundled/" if name == "skills" else "presentation/"
        return filename.startswith(prefix) and bool(re.fullmatch(
            r"(?:[a-zA-Z0-9_-]{1,64}/){2,5}[a-zA-Z0-9_-]{1,80}\.(?:md|html|css|js|mjs)", filename))
    if name not in {"local_web", "miniapp"} or not filename.startswith("static/"):
        return False
    parts = filename.split("/")
    if len(parts) > 7 or any(RESERVED.fullmatch(x.split(".")[0]) for x in parts):
        return False
    return (all(re.fullmatch("[A-Za-z0-9_-]{1,64}", d) for d in parts[:-1])
            and bool(re.fullmatch(r"LICENSE|[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.(js|css|html|woff2|txt|png|LICENSE)", parts[-1])))


def install(path: Path, digest: str, home: Path, *, locale: str | None = None) -> Path:
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Archive exceeds 8 MiB")
    if hashlib.sha256(data).hexdigest() != digest.lower():
        raise ValueError("SHA-256 mismatch")
    files: dict[str, bytes] = {}
    name = path.stem
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name) or RESERVED.fullmatch(name):
        raise ValueError("Invalid module name")
    with ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_MODULE_FILES.get(name, 128) or sum(item.file_size for item in entries) > MAX_BYTES:
            raise ValueError("Module exceeds size or file count limit")
        for item in entries:
            filename = item.filename.removeprefix(name + "/")
            if (filename == item.filename or filename.casefold() in {f.casefold() for f in files}
                    or item.external_attr >> 28 == 10
                    or not (re.fullmatch(r"[a-z_][a-z0-9_]{0,63}\.(py|toml)", filename)
                            or static_asset(name, filename)
                            or filename in {
                                "music": {"templates.json"},
                                "design": {"deck.cjs"},
                                "verify": {"eslint.config.mjs", "mypy.default.ini", "ruff.default.toml", "словарь.txt"},
                            }.get(name, set())
                            or name == "music" and re.fullmatch(r"[a-z][a-z0-9_]{0,63}\.dsp|ely\.lib", filename))
                    or RESERVED.fullmatch(Path(filename).stem)):
                raise ValueError("Invalid module layout")
            files[filename] = archive.read(item)
    if not {"plugin.toml", "plugin.py"} <= files.keys():
        raise ValueError("Missing manifest or entry point")
    if tomllib.loads(files["plugin.toml"].decode()).get("name") != name:
        raise ValueError("Manifest name mismatch")
    for filename, body in files.items():
        if filename.endswith(".py"):
            compile(body, filename, "exec")
    if locale is None:
        locale = installation_locale(home / "ely.toml")
    if name == "voice" and locale != "ru":
        raise ValueError("voice is a Russian grammar module. Use tts for speech synthesis.")
    root = home / "plugins"
    if root.is_symlink() or root.resolve() != home.resolve() / "plugins":
        raise ValueError("Redirected plugins directory")
    target = root / name
    root.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Already installed: {name}")
    with TemporaryDirectory(dir=home) as temp:
        stage = Path(temp) / name
        stage.mkdir()
        for filename, body in files.items():
            if not includes_asset(name, filename, locale):
                continue
            (stage / filename).parent.mkdir(exist_ok=True, parents=True)
            (stage / filename).write_bytes(body)
        stage.rename(target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Install a trusted Elysium module ZIP")
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:
        paths = resolve_paths()
        print(install(args.archive, args.sha256, paths.data,
                      locale=installation_locale(paths.config / "ely.toml")))
    except (OSError, ValueError, SyntaxError, BadZipFile, RuntimeError, KeyError) as error:
        parser.error(str(error))
