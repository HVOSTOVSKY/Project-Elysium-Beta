"""Stage a release beside the application and support reversible activation."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

PARTS = (
    "ely",
    "plugins",
    "tests",
    "tools",
    "bundled_skills",
    "gamesmith",
    "evals/coding",
    "pyproject.toml",
    ".gitignore",
    "desktop/app/src",
    "desktop/app/ui",
    "desktop/app/assets/icon-256.png",
    "desktop/tools",
    "scripts/run_chunk.py",
)
IGNORE = shutil.ignore_patterns(
    "__pycache__",
    "*.pyc",
    "*.pyo",
    ".runs",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".git",
    ".venv",
    "target",
    "*.bak.md",
)


def validate(app: Path) -> None:
    for name in ("ely/cli.py", "ely/__init__.py", "plugins", "tools/stamp_build.py"):
        path = app / name
        if not path.exists() or path.is_symlink():
            raise RuntimeError(f"Неполная поставка, проверь {name}")
    if any(p.is_symlink() for p in app.rglob("*")):
        raise ValueError("Unexpected link in source distribution")
    compile((app / "ely/cli.py").read_bytes(), "ely/cli.py", "exec")


def copy_source(source: Path, stage: Path, home: Path) -> None:
    for name in PARTS:
        src, dest = source / name, stage / name
        if not src.exists():
            if name == ".gitignore":
                continue
            raise FileNotFoundError(src)
        if home.resolve().is_relative_to(src.resolve()):
            raise ValueError("Каталог установки внутри копируемой папки")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():

            def ignore(path, names):
                omit = set(IGNORE(path, names))
                if Path(path) == source / "evals/coding":
                    omit.add("results")
                return omit

            shutil.copytree(src, dest, ignore=ignore, symlinks=True)
        else:
            shutil.copy2(src, dest)
    validate(stage)


def sync(app: Path, home: Path) -> None:
    if any((app / "bundled_skills").glob("*/SKILL.md")):
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                "import sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n"
                "from plugins.skills.library import sync_bundled\n"
                "print('Встроенных навыков', sync_bundled(Path(sys.argv[1]) / 'bundled_skills', "
                "Path(sys.argv[2]) / 'skills'))",
                str(app),
                str(home),
            ],
            check=True,
            cwd=app,
        )


@contextmanager
def activate(stage: Path, home: Path, backup: Path):
    validate(stage)
    app = home / "app"
    old = home / f".previous-{time.time_ns()}"
    if app.is_symlink() or old.exists() or backup.exists() or backup.is_symlink():
        raise ValueError("Конфликт пути установки или резервной копии")
    backup.parent.mkdir(parents=True, exist_ok=True)
    had_app = app.exists()
    if had_app:
        if not app.is_dir():
            raise ValueError("Вместо приложения найден файл")
        app.rename(old)
    try:
        stage.rename(app)
        yield app
    except BaseException:
        if not stage.exists() and app.exists():
            app.rename(stage)
        if had_app:
            old.rename(app)
        raise
    if had_app:
        try:
            shutil.move(str(old), str(backup))
        except OSError as error:
            print(
                f"Предыдущая версия осталась в {old}. Ошибка архивации {error}",
                file=sys.stderr,
            )


def install(source: Path, home: Path) -> None:
    if home.is_symlink() or not str(home):
        raise ValueError("Invalid installation directory")
    source, home = source.resolve(), home.resolve()
    for rel in ("bin", "backups", "backups/app", "skills", "app"):
        folder = home / rel
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise ValueError(rel)
    if source == home or source.is_relative_to(home / "app"):
        raise ValueError("Укажи отдельный каталог установки")
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home, prefix=".install-") as tmp:
        stage = Path(tmp) / "app"
        stage.mkdir()
        copy_source(source, stage, home)
        subprocess.run(
            [
                sys.executable,
                str(stage / "tools/stamp_build.py"),
                str(source),
                str(stage),
            ],
            check=True,
        )
        backup = home / "backups" / "app" / f"app-install-{time.time_ns()}"
        checks = sorted((stage / "tests").glob("test_phase*.py"))
        for test in checks:
            with tempfile.TemporaryDirectory(dir=tmp) as isolated:
                env = dict(
                    os.environ, ELY_HOME=isolated, HOME=isolated, PYTHONPATH=str(stage)
                )
                env.pop("ELY_PLUGIN_DIR", None)
                subprocess.run(
                    [sys.executable, "-B", str(test)],
                    cwd=stage,
                    env=env,
                    check=True,
                    timeout=300,
                )
        if checks:
            print("все наборы фаз прошли")
        (home / "bin").mkdir(exist_ok=True)
        launcher = Path(tmp) / "ely"
        launcher.write_text(
            "#!/bin/sh\nexport ELY_HOME=" + shlex.quote(str(home)) + "\n"
            "export PYTHONPATH=" + shlex.quote(str(home / "app")) + "\n"
            "exec " + shlex.quote(sys.executable) + ' -P -m ely.cli "$@"\n',
            encoding="utf8",
        )
        launcher.chmod(0o755)
        with activate(stage, home, backup) as app:
            sync(app, home)
            launcher.replace(home / "bin/ely")


if __name__ == "__main__":
    install(Path(sys.argv[1]), Path(sys.argv[2]))
