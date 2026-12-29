"""Reversible updates of managed code in an existing modular profile."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from distribution import identity
from ely.core.heavy import heavy_job
from ely.core.studio_store import atomic_write, write_guard
from ely.i18n import installation_locale
from ely.install import install
from ely.workstation import executable_name
from tools.package_modules import package

WORKSTATION = "bin/" + executable_name()
CORE = ("lib/ely", "LICENSE", "run.py")


def _local(root, path):
    if path.resolve() != root.resolve() / path.relative_to(root) or path.is_symlink():
        raise ValueError(f"Redirected update path: {path.name}")
    return path


def _paths(home, available):
    _local(home, home / "plugins")
    selected = []
    for name in sorted(available):
        path = _local(home, home / "plugins" / name)
        if not path.exists():
            continue
        manifest = _local(home, path / "plugin.toml")
        if tomllib.loads(manifest.read_text(encoding="utf8"))["name"] != name:
            raise ValueError(f"Unexpected module: {name}")
        selected.append("plugins/" + name)
    return [*CORE, *selected]


def _check(root, paths):
    for rel in paths:
        p = _local(root, root / rel)
        if not (
            p.is_file() if rel in ("LICENSE", "run.py", WORKSTATION) else p.is_dir()
        ):
            raise ValueError(f"Incomplete profile: {rel}")
        if p.is_dir() and any(f.is_symlink() for f in p.rglob("*")):
            raise ValueError(f"Link in code directory: {rel}")


def _verify(stage, paths):
    _check(stage, paths)
    for file in stage.rglob("*.py"):
        compile(file.read_bytes(), str(file), "exec")
    with tempfile.TemporaryDirectory(dir=stage.parent) as tmp:
        env = dict(os.environ, HOME=tmp, ELY_HOME=tmp, PYTHONUTF8="1")
        env.pop("ELY_PLUGIN_DIR", None)
        subprocess.run(
            [sys.executable, "-I", "-B", str(stage / "run.py"), "--help"],
            cwd=tmp,
            env=env,
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=40,
        )


def _manifest(home, base, marker, available):
    name = _local(home, marker).read_text(encoding="utf8")
    if not re.fullmatch(r"update-[a-z0-9_]+", name):
        raise ValueError("Invalid update identifier")
    work = _local(home, base / name)
    paths = json.loads(_local(home, work / "paths.json").read_bytes())
    if (
        not isinstance(paths, list)
        or paths[: len(CORE)] != list(CORE)
        or not all(
            isinstance(p, str)
            and p in {WORKSTATION} | {"plugins/" + n for n in available}
            for p in paths[len(CORE) :]
        )
        or len(set(paths)) != len(paths)
    ):
        raise ValueError("Invalid update manifest")
    return work, paths


def _restore(home, work, paths):
    for rel in reversed(paths):
        old = _local(home, work / "old" / rel)
        active = _local(home, home / rel)
        new = _local(home, work / "new" / rel)
        if old.exists():
            if active.exists():
                active.rename(new)
            old.rename(active)


def _activate(home, base, work, paths, defaults=None):
    pending = base / "pending"
    for rel in paths:
        (work / "old" / rel).parent.mkdir(parents=True, exist_ok=True)
    atomic_write(pending, work.name)
    try:
        for rel in paths:
            (home / rel).rename(work / "old" / rel)
            (work / "new" / rel).rename(home / rel)
        if defaults is not None:
            identity.fill_missing(home, defaults)
        atomic_write(base / "latest", work.name)
    except BaseException:
        if not _committed(base, work):
            _restore(home, work, paths)
        pending.unlink()
        raise
    pending.unlink()


def _committed(base, work):
    latest = base / "latest"
    return latest.is_file() and latest.read_text(encoding="utf8") == work.name


def update(home, action, available, prepare, dry_run=False, binary=None):
    if (
        not home.is_dir()
        or home.is_symlink()
        or not _local(home, home / "ely.toml").is_file()
    ):
        raise ValueError("Expected an installed profile")
    base = _local(home, home / "backups/updates")
    pending = _local(home, base / "pending")
    latest = _local(home, base / "latest")
    if dry_run:
        return _plan(home, base, pending, latest, action, available, binary)[1]
    with heavy_job(home, action, keep_model=True), write_guard(base, wait=False):
        previous, paths = _plan(home, base, pending, latest, action, available, binary)
        if pending.exists():
            if not _committed(base, previous):
                _restore(home, previous, paths)
            pending.unlink()
            return paths
        work = Path(tempfile.mkdtemp(prefix="update-", dir=base))
        stage = work / "new"
        try:
            stage.mkdir()
            if previous:
                shutil.copytree(
                    previous / "old", stage, dirs_exist_ok=True, symlinks=True
                )
            else:
                locale = installation_locale(_local(home, home / "ely.toml"))
                prepare(stage)
                if binary:
                    (stage / "bin").mkdir()
                    target = stage / WORKSTATION
                    shutil.copyfile(binary, target)
                    target.chmod(0o755)
                    with tempfile.TemporaryDirectory(dir=work) as tmp:
                        probe = subprocess.run(
                            [str(target), "--forge-catalog"],
                            cwd=tmp,
                            env={
                                **{
                                    key: os.environ[key]
                                    for key in (
                                        "PATH",
                                        "SystemRoot",
                                        "WINDIR",
                                        "LD_LIBRARY_PATH",
                                        "LANG",
                                    )
                                    if key in os.environ
                                },
                                "HOME": tmp,
                                "USERPROFILE": tmp,
                                "ELY_HOME": tmp,
                                "TMPDIR": tmp,
                                "TMP": tmp,
                                "TEMP": tmp,
                            },
                            timeout=30,
                            check=True,
                            capture_output=True,
                        )
                        catalog = json.loads(probe.stdout)
                        if not isinstance(catalog, dict) or "sirin" not in catalog:
                            raise ValueError("Invalid workstation catalog")
                with tempfile.TemporaryDirectory(dir=work) as tmp:
                    for rel in paths[len(CORE) :]:
                        if rel == WORKSTATION:
                            continue
                        archive = package(Path(rel).name, Path(tmp), locale=locale)
                        install(
                            archive,
                            hashlib.sha256(archive.read_bytes()).hexdigest(),
                            stage,
                            locale=locale,
                        )
            _verify(stage, paths)
            atomic_write(work / "paths.json", json.dumps(paths))
        except BaseException:
            shutil.rmtree(work)
            raise
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            defaults = None
            if not previous:
                defaults = Path(tmp)
                identity.prepare(defaults, locale)
            _activate(home, base, work, paths, defaults)
        return paths


def _plan(home, base, pending, latest, action, available, binary):
    if pending.exists():
        if action != "recover":
            raise ValueError("Interrupted update. Run --recover first.")
        return _manifest(home, base, pending, available)
    if action == "recover":
        raise ValueError("No interrupted update")
    paths = _paths(home, available)
    if binary:
        if action != "update" or not binary.is_file() or binary.is_symlink():
            raise ValueError("Expected a workstation release")
        paths.append(WORKSTATION)
    if action == "rollback":
        previous, prior_paths = _manifest(home, base, latest, available)
        if WORKSTATION in prior_paths:
            paths.append(WORKSTATION)
        _check(home, paths)
        if paths != prior_paths:
            raise ValueError("Installed modules changed since update")
        _local(home, previous / "old")
        _check(previous / "old", paths)
        return previous, paths
    if action != "update":
        raise ValueError(action)
    _check(home, paths)
    return None, paths
