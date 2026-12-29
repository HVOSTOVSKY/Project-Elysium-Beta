"""Isolate execution of untrusted code."""

from __future__ import annotations

import shutil
import site
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ely.paths import profile_home

BWRAP = "bwrap"
SYSTEMD_RUN = "systemd-run"

INSIDE = "/work"

TOOLS_INSIDE = "/opt/ely-tools"

_PLUGINS = Path(__file__).resolve().parent.parent
if _PLUGINS.name == "development" and _PLUGINS.parent.name == "modules":
    _PLUGINS = _PLUGINS.parent.parent / "plugins"
_VERIFY = _PLUGINS / "verify"
CONFIGS = {
    _VERIFY / "ruff.default.toml": f"{TOOLS_INSIDE}/config/ruff/ruff.toml",
    _VERIFY / "mypy.default.ini": f"{TOOLS_INSIDE}/config/mypy/config",
}

@dataclass(frozen=True)
class Limits:
    """Limit resource use while leaving room for a resident model."""

    memory_mb: int = 1024
    cpu_percent: int = 100
    tasks: int = 64
    tmpfs_mb: int = 64

DEFAULT = Limits()

PROJECT = "/project"

DEPS = f"{INSIDE}/.deps"

@dataclass(frozen=True)
class Mount:
    """Mount source at dest with changes redirected to upper."""

    source: Path
    upper: Path
    work: Path
    dest: str = PROJECT

def _secret_paths() -> list[Path]:
    home = Path.home()
    return [home / ".ssh", home / ".gnupg", home / ".password-store",
            home / ".local" / "share" / "keyrings", home / ".mozilla",
            home / ".config", home / ".elysium" / "ely.toml", profile_home(),
            home / ".elysium" / "ely.db", home / ".elysium" / "keys",
            home / ".elysium" / "backups", Path("/etc"), Path("/root")]

def secret_paths() -> list[Path]:

    return list(_secret_paths())

def new_mount(base: Path, source: Path, keep: int = 6) -> Mount:
    """Prepare a fresh writable layer under base and remove obsolete layers."""
    import time
    base.mkdir(parents=True, exist_ok=True)
    old = sorted((p for p in base.iterdir() if p.is_dir()),
                 key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in old[max(0, keep - 1):]:
        shutil.rmtree(stale, ignore_errors=True)
    mine = base / f"{time.time_ns():x}"
    (mine / "upper").mkdir(parents=True)
    (mine / "work").mkdir()
    real = source.expanduser().resolve()
    (mine / "source").write_text(str(real), encoding="utf-8")
    return Mount(real, mine / "upper", mine / "work")

def project_trouble(path: Path) -> str:
    """Return an empty string for an allowed directory or the reason for rejection."""
    try:
        real = path.expanduser().resolve(strict=True)
    except OSError:
        return f"нет такого каталога: {path}"
    if not real.is_dir():
        return f"{real} — не каталог"
    home = Path.home().resolve()
    if real in (Path("/"), home, home.parent):
        return (f"{real} — слишком широко: покажи клетке сам проект, "
                "а не весь дом")
    for secret in _secret_paths():
        try:
            secret = secret.resolve()
        except OSError:
            continue
        if real == secret or real.is_relative_to(secret) \
                or secret.is_relative_to(real):
            return (f"в {real} лежит {secret} — ключи и переписка в клетку "
                    "не едут; покажи каталог самого проекта")
    return ""

def unavailable() -> str:
    """Return an empty string if isolation is available or describe the blocker."""
    if not shutil.which(BWRAP):
        return ("bwrap не установлен, а без него изоляции нет. "
                "Поставить: pacman -S bubblewrap")
    return ""

_scope: bool | None = None

def scope_available() -> bool:

    global _scope
    if _scope is None:
        _scope = False
        if shutil.which(SYSTEMD_RUN):
            try:
                probe = subprocess.run(
                    [SYSTEMD_RUN, "--user", "--scope", "-q", "--", "true"],
                    capture_output=True, timeout=15)
                _scope = probe.returncode == 0
            except (OSError, subprocess.SubprocessError):
                _scope = False
    return _scope

def _system_binds() -> list[str]:
    """Mount system directories read-only with or without a merged /usr."""
    args = ["--ro-bind", "/usr", "/usr"]
    if Path("/etc").is_dir():
        args += ["--ro-bind", "/etc", "/etc"]
    for name in ("/lib", "/lib64", "/bin", "/sbin"):
        path = Path(name)
        if path.is_symlink():
            args += ["--symlink", str(path.readlink()), name]
        elif path.is_dir():
            args += ["--ro-bind", name, name]
    return args

def _user_tools() -> tuple[list[str], str, str]:

    binds: list[str] = []
    user_bin = Path(site.getuserbase()) / "bin"
    user_site = Path(site.getusersitepackages())
    path = "/usr/bin:/bin"
    if user_bin.is_dir():
        binds += ["--ro-bind", str(user_bin), f"{TOOLS_INSIDE}/bin"]
        path = f"{TOOLS_INSIDE}/bin:{path}"
    ruff = shutil.which("ruff")
    local_ruff = user_bin / "ruff"
    if ruff and (local_ruff.is_symlink() or not local_ruff.is_file()):
        binds += ["--ro-bind", str(Path(ruff).resolve()), f"{TOOLS_INSIDE}/lint/ruff"]
        path = f"{TOOLS_INSIDE}/lint:{path}"
    pythonpath = ""
    if user_site.is_dir():
        binds += ["--ro-bind", str(user_site), f"{TOOLS_INSIDE}/site-packages"]

        pythonpath = f"{TOOLS_INSIDE}/site-packages"
    return binds, path, pythonpath

def jail_args(workdir: Path, limits: Limits = DEFAULT,
              mounts: tuple[Mount, ...] = (), cwd: str = INSIDE) -> list[str]:
    """Build bubblewrap arguments for inspection without running the command."""
    user_binds, path, pythonpath = _user_tools()
    args = [

        "--clearenv",
        "--setenv", "PATH", path,
        "--setenv", "HOME", INSIDE,
        "--setenv", "TMPDIR", "/tmp",
        "--setenv", "LANG", "C.UTF-8",
        "--setenv", "PYTHONUNBUFFERED", "1",

        "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
        "--setenv", "XDG_CONFIG_HOME", f"{TOOLS_INSIDE}/config",

        "--setenv", "SDL_VIDEODRIVER", "dummy",
        "--setenv", "SDL_AUDIODRIVER", "dummy",
        "--setenv", "MPLBACKEND", "Agg",
    ]

    roots = [m.dest for m in mounts] + [INSIDE, DEPS]
    args += ["--setenv", "PYTHONPATH",
             ":".join(roots + ([pythonpath] if pythonpath else []))]
    args += _system_binds()
    args += user_binds
    for source, inside in CONFIGS.items():
        if source.is_file():
            args += ["--ro-bind", str(source), inside]
    args += [
        "--proc", "/proc",
        "--dev", "/dev",

        "--size", str(limits.tmpfs_mb * 2**20), "--tmpfs", "/tmp",
        "--bind", str(workdir), INSIDE,
    ]
    for mount in mounts:
        args += ["--overlay-src", str(mount.source),
                 "--overlay", str(mount.upper), str(mount.work), mount.dest]
    args += [
        "--chdir", cwd,

        "--unshare-all",

        "--die-with-parent",

        "--new-session",
        "--cap-drop", "ALL",

        "--remount-ro", "/",
    ]
    return args

def command(argv: list[str], workdir: Path, limits: Limits = DEFAULT,
            timeout: int = 60, mounts: tuple[Mount, ...] = (),
            cwd: str = INSIDE) -> list[str]:
    """Wrap the isolated command with a timeout and resource limits."""
    cmd: list[str] = []
    if scope_available():
        cmd += [SYSTEMD_RUN, "--user", "--scope", "-q",
                "-p", f"MemoryMax={limits.memory_mb}M",

                "-p", "MemorySwapMax=0",
                "-p", f"CPUQuota={limits.cpu_percent}%",
                "-p", f"TasksMax={limits.tasks}"]

    if shutil.which("timeout"):
        cmd += ["timeout", "-s", "KILL", str(int(timeout))]
    cmd.append(BWRAP)
    cmd += jail_args(workdir, limits, mounts, cwd)
    cmd.append("--")
    if argv and argv[0] == "python" and Path("/usr/bin/python3").is_file():
        argv = ["/usr/bin/python3", *argv[1:]]
    cmd += argv
    return cmd

def run(argv: list[str], workdir: Path, limits: Limits = DEFAULT,
        timeout: int = 60, mounts: tuple[Mount, ...] = (),
        cwd: str = INSIDE) -> subprocess.CompletedProcess[str]:
    cmd = command(argv, workdir, limits, timeout, mounts, cwd)
    if not scope_available():

        kb = limits.memory_mb * 2 * 1024
        cmd = ["bash", "-c",
               f"ulimit -v {kb} 2>/dev/null; ulimit -c 0; exec \"$@\"",
               "--", *cmd]
    return subprocess.run(
        cmd,
        capture_output=True, text=True, errors="replace",

        timeout=timeout + 15)

def changes(upper: Path) -> tuple[list[str], list[str]]:

    import stat
    touched: list[str] = []
    removed: list[str] = []
    if not upper.is_dir():
        return touched, removed
    for path in sorted(upper.rglob("*")):
        try:
            mode = path.lstat().st_mode
        except OSError:
            continue
        rel = str(path.relative_to(upper))
        if stat.S_ISCHR(mode):
            removed.append(rel)
        elif stat.S_ISREG(mode):
            touched.append(rel)
    return touched, removed
