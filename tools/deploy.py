"""Update an explicit profile from a trusted local Git revision."""

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from ely.core.heavy import holder
from ely.paths import profile_home
from tools.install_code import PARTS, activate, sync, validate
from tools.stamp_build import stamp

HOME = profile_home()


def _url(route):
    port = int(os.environ.get("ELY_LOCAL_MODEL_PORT", "8000"))
    if not 0 < port < 65536:
        raise ValueError("Invalid local model port")
    return f"http://127.0.0.1:{port}/{route}"


def model_busy():
    try:
        with urllib.request.urlopen(_url("slots"), timeout=5) as response:
            jobs = json.loads(response.read(1048576))
    except urllib.error.HTTPError as error:
        return True if error.code == 503 else None
    except (OSError, ValueError):
        return None
    if not isinstance(jobs, list) or not all(isinstance(job, dict) for job in jobs):
        return None
    return any(job.get("is_processing") for job in jobs)


def running_profile():
    path = HOME / "current-model"
    if not path.is_file() or path.is_symlink():
        return ""
    try:
        with urllib.request.urlopen(_url("health"), timeout=5) as response:
            if response.status == 200:
                return path.read_text(encoding="utf8").strip()
    except (OSError, ValueError):
        return ""
    return ""


def heavy_busy():
    return holder(HOME)


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def revision(ref):
    return subprocess.run(
        ["git", "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"],
        cwd=ROOT,
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()


def _archive(stage, sha, parts):
    with tempfile.TemporaryFile(dir=stage.parent) as stream:
        subprocess.run(
            ["git", "archive", "--format=tar", sha, "--", *parts],
            cwd=ROOT,
            stdout=stream,
            check=True,
        )
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:") as tar:
            members = tar.getmembers()
            if not members or any(
                not (m.isdir() or m.isfile())
                or ".." in Path(m.name).parts
                or m.name.startswith("/")
                or "\\" in m.name
                or ":" in m.name
                for m in members
            ):
                raise RuntimeError("Invalid source archive")
            tar.extractall(stage, members=members, filter="data")


def _idle(wait):
    while model_busy() or heavy_busy():
        if not wait:
            return False
        time.sleep(10)
    return True


def _snapshot(label, stamp_id):
    database = HOME / "ely.db"
    if not database.exists():
        return
    dest = HOME / "backups/db"
    if database.is_symlink() or dest.is_symlink():
        raise ValueError("Redirected database or backup")
    dest.mkdir(exist_ok=True, parents=True)
    with (
        closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(dest / f"{label}-{stamp_id}.db")) as dst,
    ):
        src.backup(dst)


def deploy(label: str, ref: str, wait: bool, before: Path | None) -> int:
    if not re.fullmatch(r"[\w.-]+", label):
        raise ValueError("Invalid deployment label")
    sha = revision(ref)
    if not HOME.is_dir() or HOME.is_symlink():
        raise ValueError("Expected a local installation")
    if any(
        (HOME / name).is_symlink()
        for name in ("app", "backups", "backups/app", "skills")
    ):
        raise ValueError("Redirected installation")
    legacy = (HOME / "app/ely").is_dir()
    if not legacy and (not (HOME / "run.py").is_file() or before is not None):
        raise ValueError("Expected a modular profile")
    if not _idle(wait):
        return 1
    with tempfile.TemporaryDirectory(dir=HOME.parent, prefix=".ely-source-") as temp:
        stage = Path(temp) / "app"
        stage.mkdir()
        _archive(stage, sha, PARTS if legacy else ())
        if not legacy:
            if not (stage / "install.py").is_file():
                raise RuntimeError("Missing modular installer")
            if not _idle(wait):
                return 1
            env = dict(os.environ, ELY_SOURCE_REVISION=sha)
            run(
                [
                    sys.executable,
                    "-B",
                    str(stage / "install.py"),
                    "--home",
                    str(HOME),
                    "--update",
                    "--yes",
                ],
                cwd=stage,
                env=env,
            )
            return 0
        validate(stage)
        stamp(ROOT, stage, sha, ref)
        if not _idle(wait):
            return 1
        previous = running_profile()
        stamp_id = time.time_ns()
        backup = HOME / "backups/app" / f"{label}-{stamp_id}"
        run(["systemctl", "--user", "stop", "elysium"])
        try:
            _snapshot(label, stamp_id)
            with activate(stage, HOME, backup) as app:
                if before:
                    run(
                        [sys.executable, str(before)],
                        env=dict(os.environ, ELY_HOME=str(HOME)),
                    )
                sync(app, HOME)
        finally:
            run(["systemctl", "--user", "start", "elysium"])
        if previous:
            run(
                [sys.executable, "-m", "ely.cli", "models", "start", previous],
                cwd=HOME / "app",
                env=dict(os.environ, ELY_HOME=str(HOME)),
                timeout=600,
            )
        return 0


def _desktop_command(path):
    value = str(path.absolute())
    if any(not c.isprintable() for c in value):
        raise ValueError("Invalid launcher path")
    if re.fullmatch(r"[a-zA-Z0-9/_+.-]+", value):
        return value
    quoted = value.replace("%", "%%")
    for ch in ("\\", '"', "`", "$"):
        quoted = quoted.replace(ch, "\\" + ch)
    return '"' + quoted.replace("\\", "\\\\") + '"'


def _desktop_entry(original, command):
    lines = original.splitlines()
    try:
        first = lines.index("[Desktop Entry]") + 1
    except ValueError as error:
        raise ValueError("Invalid desktop entry") from error
    end = next(
        (i for i in range(first, len(lines)) if lines[i].startswith("[")), len(lines)
    )
    section = [line for line in lines[first:end] if not line.startswith("Exec=")]
    return "\n".join([*lines[:first], *section, "Exec=" + command, *lines[end:]]) + "\n"


def install_desktop_binary(
    ref: str,
    *,
    source: Path | None = None,
    lib: Path | None = None,
    desktop_file: Path | None = None,
    _build: bool = True,
) -> Path:
    from ely.core.desktop_binary import release_binary

    if _build:
        if ref != "HEAD" or source is not None:
            raise ValueError(
                "Build from the checked out revision or supply a release binary"
            )
        run(["cargo", "build", "--locked", "--release"], cwd=ROOT / "desktop")
    source = source or release_binary(ROOT / "desktop")
    if not source.is_file() or source.is_symlink():
        raise FileNotFoundError(source)
    sha = ref if re.fullmatch(r"[a-f0-9]{7,64}", ref) else revision(ref)[:12]
    lib = lib or HOME / "bin"
    desktop_file = (
        desktop_file
        or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        / "applications/elysium-desktop.desktop"
    )
    if (
        lib.is_symlink()
        or desktop_file.is_symlink()
        or desktop_file.parent.is_symlink()
    ):
        raise ValueError("Redirected shortcut or binary directory")
    lib.mkdir(parents=True, exist_ok=True)
    desktop_file.parent.mkdir(parents=True, exist_ok=True)
    installed = lib / ("elysium-desktop-" + sha)
    if installed.is_symlink():
        raise ValueError("Redirected binary")
    original = desktop_file.read_bytes() if desktop_file.exists() else None
    descriptor = (
        original.decode("utf8")
        if original is not None
        else "[Desktop Entry]\nType=Application\nName=Elysium\nTerminal=false\n"
    )
    updated = _desktop_entry(descriptor, _desktop_command(installed)).encode("utf8")
    if original is not None and original != updated:
        backup = desktop_file.with_name(desktop_file.name + ".before-" + sha)
        if not backup.exists():
            with backup.open("xb") as saved:
                saved.write(original)
    with tempfile.TemporaryDirectory(dir=lib) as tmp:
        staging = Path(tmp) / "executable"
        shutil.copyfile(source, staging)
        staging.chmod(0o755)
        staging.replace(installed)
    if original != updated:
        with tempfile.TemporaryDirectory(dir=desktop_file.parent) as tmp:
            entry = Path(tmp) / "entry"
            entry.write_bytes(updated)
            if original is not None:
                entry.chmod(desktop_file.stat().st_mode & 0o777)
            entry.replace(desktop_file)
    return installed


def main():
    global HOME
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--home", required=True, type=Path)
    cli.add_argument("--ref", required=True)
    cli.add_argument("--label", default="deploy")
    cli.add_argument("--wait", action="store_true")
    cli.add_argument("--legacy-service", action="store_true")
    cli.add_argument("--before", type=Path)
    cli.add_argument(
        "--desktop-file",
        type=Path,
        help="Only install a versioned Linux desktop binary and refresh this shortcut",
    )
    cli.add_argument("--binary", type=Path)
    args = cli.parse_args()
    HOME = args.home.expanduser().absolute()
    if args.binary or args.desktop_file:
        if (
            not sys.platform.startswith("linux")
            or not args.binary
            or not args.desktop_file
            or args.before
            or args.legacy_service
            or not HOME.is_dir()
            or HOME.is_symlink()
        ):
            cli.error("Provide --binary, --desktop-file and an existing Linux profile")
        print(
            install_desktop_binary(
                args.ref,
                source=args.binary,
                lib=HOME / "bin",
                desktop_file=args.desktop_file,
                _build=False,
            )
        )
        return 0
    if args.legacy_service != (HOME / "app/ely").is_dir():
        cli.error("Legacy service updates require a matching --legacy-service profile")
    try:
        return deploy(args.label, args.ref, args.wait, args.before)
    except (
        OSError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
        tarfile.TarError,
        sqlite3.Error,
    ) as exc:
        print(
            "Could not deploy revision", args.ref, type(exc).__name__, file=sys.stderr
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
