"""Select and install compatible modules from a verified catalog."""

import argparse
import hashlib
import json
import os
import re
import stat
import tarfile
import tomllib
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urljoin
from urllib.request import build_opener
from zipfile import BadZipFile

from . import __version__
from .i18n import LANGUAGES, installation_locale
from .install import MAX_BYTES, MAX_MODULE_FILES, RESERVED, install, payload_digest
from .paths import resolve_paths
from .transport import SecureRedirect


def download(url: str, limit: int) -> bytes:
    with build_opener(SecureRedirect()).open(url, timeout=30) as response:
        return response.read(limit + 1)


def valid_name(name):
    return (isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name)
            and not RESERVED.fullmatch(name))


def read_catalog(data: bytes, digest: str) -> tuple[dict, list]:
    if len(data) > 256 * 1024 or hashlib.sha256(data).hexdigest() != digest.lower():
        raise ValueError("Catalog size or SHA-256 mismatch")
    doc = json.loads(data)
    if not isinstance(doc, dict) or doc.get("core") != __version__:
        raise ValueError(f"Expected catalog for core {__version__}")
    modules = doc.get("modules")
    if not isinstance(modules, dict) or len(modules) > 256:
        raise ValueError("Invalid module catalog")
    for name, row in modules.items():
        if not valid_name(name) or not isinstance(row, dict):
            raise ValueError("Invalid module entry")
        if not (isinstance(row.get("version"), str) and row["version"]
                and type(row.get("size")) is int and 0 < row["size"] <= MAX_BYTES
                and isinstance(row.get("requires"), list)
                and all(valid_name(dep) for dep in row["requires"])
                and isinstance(row.get("sha256"), str)
                and re.fullmatch("[a-f0-9]{64}", row["sha256"])):
            raise ValueError(f"Invalid metadata for {name}")
        if "installed_sha256" in row:
            hashes = row["installed_sha256"]
            if (not isinstance(hashes, dict) or not hashes or not hashes.keys() <= set(LANGUAGES)
                    or not all(isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v) for v in hashes.values())):
                raise ValueError(f"Invalid installed hashes for {name}")
    resources = doc.get("resources", [])
    if not isinstance(resources, list) or any(r != "vcsl" for r in resources):
        raise ValueError("Invalid resource catalog")
    return modules, resources


def redirected(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def verify_payload(folder: Path, row: dict, locale: str):
    """Verify the installed, language-filtered tree without loading plugin code."""
    name = folder.name
    expected = row.get("installed_sha256", {}).get(locale)
    if not expected:
        raise ValueError(f"No installed checksum for {name} ({locale})")
    error = f"Module differs from catalog: {name} ({locale})"
    if redirected(folder.parent) or redirected(folder) or not folder.is_dir():
        raise ValueError(error)
    files: dict[str, str] = {}
    remaining = MAX_BYTES
    pending = [folder]
    while pending:
        parent = pending.pop()
        for path in parent.iterdir():
            mode = path.lstat().st_mode
            if redirected(path):
                raise ValueError(error)
            if stat.S_ISDIR(mode):
                if path.name != "__pycache__":
                    if len(path.relative_to(folder).parts) >= 7:
                        raise ValueError(error)
                    pending.append(path)
                continue
            if not stat.S_ISREG(mode) or len(files) >= MAX_MODULE_FILES.get(name, 128):
                raise ValueError(error)
            with path.open("rb") as stream:
                data = stream.read(remaining + 1)
            remaining -= len(data)
            if remaining < 0:
                raise ValueError(error)
            files[path.relative_to(folder).as_posix()] = hashlib.sha256(data).hexdigest()
    if payload_digest(files) != expected:
        raise ValueError(error)


def plan(modules: dict, names: list[str], root: Path, *, reuse=False, reused=None) -> list[str]:
    ordered = []
    visiting = set()
    visited = set()

    def visit(name):
        if name in visiting:
            raise ValueError(f"Dependency cycle at {name}")
        if name not in modules:
            raise ValueError(f"Unknown module: {name}")
        if name in visited:
            return
        target = root / name
        present = target.exists()
        if redirected(target) or present:
            if (name in names and not reuse) or redirected(target):
                raise FileExistsError(f"Already present: {name}")
            if any(redirected(target / f) or not (target / f).is_file()
                   for f in ("plugin.toml", "plugin.py")):
                raise ValueError(f"Invalid installed module: {name}")
            manifest = tomllib.loads((target / "plugin.toml").read_text(encoding="utf-8"))
            if (manifest.get("name") != name or manifest.get("version") != modules[name]["version"]
                    or not manifest.get("enabled", True) or manifest.get("requires", []) != modules[name]["requires"]):
                raise ValueError(f"Installed dependency is incompatible: {name}")
        visiting.add(name)
        for dep in modules[name]["requires"]:
            visit(dep)
        visiting.remove(name)
        visited.add(name)
        if not present:
            ordered.append(name)
        elif reused is not None:
            reused.append(name)

    for name in names:
        visit(name)
    return ordered


def standard_plan(spec, modules, names, root, config, *, reused=None):
    """Complete a smaller profile without replacing plugins or user settings."""
    if not isinstance(spec, dict):
        raise ValueError("Standard profile unavailable in this catalog")
    if config.is_symlink():
        raise ValueError("Redirected profile configuration")
    original = config.read_bytes() if config.exists() else None
    settings = tomllib.loads((original or b"").decode("utf8"))
    for section in ("plugins", "services", "clients"):
        if not isinstance(settings.get(section, {}), dict):
            raise ValueError(f"Invalid [{section}]")

    def field(obj, key):
        items = obj.get(key) if isinstance(obj, dict) else None
        if not isinstance(items, list) or not all(valid_name(item) for item in items):
            raise ValueError(f"Invalid standard profile field: {key}")
        return list(items)

    requested = field(spec, "modules")
    language = installation_locale(config)
    if language != "ru":
        requested = [key for key in requested if key != "voice"]
    inactive = field(spec, "disabled")
    services = field(spec, "services")
    channels = spec.get("channels")
    clients = settings.get("clients", {}).get("enabled", [])
    if not isinstance(channels, dict) or not isinstance(clients, list) or not requested or not inactive:
        raise ValueError("Invalid standard profile")
    for channel, extra in channels.items():
        if channel in clients or (channel == "telegram" and "miniapp" in clients):
            requested.extend(field(extra, "modules"))
            services.extend(field(extra, "services"))
    if not set(inactive + services) <= set(requested):
        raise ValueError("Unknown standard profile member")
    selected = plan(modules, requested + [k for k in names if k != "standard"], root, reuse=True, reused=reused)
    disabled = [k for k in inactive if k in selected]
    plugins = settings.get("plugins", {})
    preserved = field(plugins, "disabled") if "disabled" in plugins else []
    unavailable = set(preserved + disabled)
    for name in selected:
        if name in unavailable:
            continue
        blocked = unavailable.intersection(modules[name]["requires"])
        if blocked:
            print(f"Disabled {name} · requires {', '.join(sorted(blocked))}")
            unavailable.add(name)
            disabled.append(name)
    services = [name for name in services if name not in unavailable]
    additions = []
    updated = original or b""
    if original is None and language != "en":
        if language not in LANGUAGES:
            raise ValueError("Unsupported locale")
        updated = f'locale = "{language}"\n'.encode()
    if "plugins" in settings:
        missing = set(disabled) - set(preserved)
        if missing:
            from .plugin_selection import patch_exclusions

            updated = patch_exclusions(updated, sorted(missing) + preserved)
    elif disabled:
        additions.append("[plugins]\ndisabled = " + json.dumps(disabled))
    if "services" not in settings and services:
        additions.append("[services]\nenabled = " + json.dumps(services))
    if disabled:
        print("Disabled", ", ".join(disabled))
    if additions:
        updated += ("\n" + "\n\n".join(additions) + "\n").encode()
    if updated != (original or b""):
        print("Profile defaults", config)
        tomllib.loads(updated.decode("utf8"))
        return selected, (original, updated)
    return selected, None


def write_defaults(config, changes):
    original, updated = changes
    config.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=config.parent) as tmp:
        staged = Path(tmp) / "ely.toml"
        staged.write_bytes(updated)
        staged.chmod(0o600)
        if config.is_symlink() or (config.read_bytes() if config.exists() else None) != original:
            raise FileExistsError("Profile configuration changed during installation")
        staged.replace(config)


def select(source: str, digest: str, names: list[str], home: Path, *, dry_run=False, vcsl=False,
           vcsl_source=None, config_dir=None, ensure=False):
    remote = source.lower().startswith("https://")
    if not remote and "://" in source:
        raise ValueError("Use an HTTPS URL or local catalog path")

    def fetch(filename, limit):
        if remote:
            return download(urljoin(source, filename) if filename else source, limit)
        path = Path(source).expanduser()
        with (path.with_name(filename) if filename else path).open("rb") as stream:
            return stream.read(limit + 1)

    raw = fetch("", 256 * 1024)
    modules, resources = read_catalog(raw, digest)
    root = home / "plugins"
    destination = home.resolve() / "plugins"
    if redirected(root) or root.resolve() != destination:
        raise ValueError("Redirected plugins directory")
    wants_library = vcsl or vcsl_source is not None
    listing = not names and not wants_library
    changes = None
    config = (config_dir or home) / "ely.toml"
    reused: list[str] = []
    if "standard" in names:
        selected, changes = standard_plan(json.loads(raw).get("standard"), modules, names, root, config, reused=reused)
    else:
        if listing and "standard" in json.loads(raw):
            print("standard · assistant profile")
        selected = sorted(modules) if listing else plan(modules, names, root, reuse=ensure, reused=reused)
    locale = installation_locale(config) if not listing else "en"
    if not listing and locale != "ru" and ("voice" in selected or "voice" in reused):
        raise ValueError("voice is a Russian grammar module. Use tts for speech synthesis.")
    if ensure:
        for name in reused:
            verify_payload(root / name, modules[name], locale)
            print("Verified", name)
    if wants_library or (listing and "vcsl" in resources):
        from .studio import samples
        if "vcsl" not in resources:
            raise ValueError("VCSL is unavailable in this catalog")
        print("VCSL", samples.AUDIO_BYTES, "bytes of samples and license, 165 SFZ maps")
        if wants_library:
            print("Source", vcsl_source if vcsl_source is not None else samples.URL)
            print("Destination", samples.destination(home), flush=True)
            samples.check_space(home, samples.AUDIO_BYTES)
            if vcsl_source is not None and not vcsl_source.exists():
                raise FileNotFoundError(vcsl_source)
    for name in selected:
        row = modules[name]
        print(name, row["version"], row["size"], "bytes", "requires", ", ".join(row["requires"]) or "-")
    if not listing:
        print("Module archives", sum(modules[n]["size"] for n in selected), "bytes", flush=True)
    if listing or dry_run:
        return

    home.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=home) as tmp:
        stage = Path(tmp)
        for name in selected:
            row = modules[name]
            path = stage / (name + ".zip")
            data = fetch(path.name, row["size"])
            if len(data) != row["size"]:
                raise ValueError(f"Size mismatch: {name}")
            path.write_bytes(data)
            folder = install(path, row["sha256"], stage, locale=locale)
            manifest = tomllib.loads((folder / "plugin.toml").read_text(encoding="utf-8"))
            if manifest.get("version") != row["version"] or manifest.get("requires", []) != row["requires"]:
                raise ValueError(f"Catalog and manifest disagree: {name}")
            if "installed_sha256" in row:
                verify_payload(folder, row, locale)
        if wants_library:
            index = samples.manifest(fetch("vcsl-files.json", 1024**2))
            maps = samples.instruments(fetch("vcsl-instruments.json", 1024**2))
            print("Installed", samples.install(home, index, vcsl_source, maps))
        if selected or changes:
            # A download can outlive a profile edit or a storage move.
            if redirected(root) or root.resolve() != destination:
                raise ValueError("Redirected plugins directory")
            if installation_locale(config) != locale:
                raise ValueError("Profile language changed during installation")
            if plan(modules, selected + reused, root, reuse=True) != selected:
                raise ValueError("Module dependencies changed during installation")
            if ensure:
                for name in reused:
                    verify_payload(root / name, modules[name], locale)
        if selected:
            root.mkdir(exist_ok=True)
        if changes:
            write_defaults(config, changes)
        moved = []
        try:
            for name in selected:
                if os.path.lexists(root / name):
                    raise FileExistsError(f"Already present: {name}")
                (stage / "plugins" / name).rename(root / name)
                moved.append(name)
        except OSError:
            for name in reversed(moved):
                (root / name).rename(stage / "plugins" / name)
            if changes and not config.is_symlink() and config.read_bytes() == changes[1]:
                if changes[0] is None:
                    config.unlink()
                else:
                    write_defaults(config, (changes[1], changes[0]))
            raise
        for name in moved:
            print("Installed", name)


def main():
    parser = argparse.ArgumentParser(description="List or install modules from a trusted release")
    parser.add_argument("catalog")
    parser.add_argument("modules", nargs="*")
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--ensure", action="store_true",
                        help="Verify existing modules against the catalog and install only missing ones")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--vcsl", action="store_true", help="Download VCSL for the DAW (6.15 GB installed)")
    group.add_argument("--vcsl-source", type=Path, help="Import VCSL from a folder or tar.gz")
    args = parser.parse_args()
    try:
        layout = resolve_paths()
        select(args.catalog, args.sha256, args.modules, layout.data, config_dir=layout.config, dry_run=args.dry_run,
               vcsl=args.vcsl, vcsl_source=args.vcsl_source, ensure=args.ensure)
    except (OSError, ValueError, SyntaxError, BadZipFile, RuntimeError, HTTPException, tarfile.TarError, EOFError) as error:
        parser.error(str(error))
