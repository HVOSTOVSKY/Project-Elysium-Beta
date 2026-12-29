"""Run code in a restricted workspace."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from ely.kernel import Context, Manifest, Plugin, Risk, tool

from . import jail
from .controls import ControlProbe
from .practice import PracticeRunner

MAX_OUT = 8000
MAX_SIZE_MB = 512
MAX_TIMEOUT = 600
MAX_FILE_CHARS = 1_000_000
RUN_DIR = ".run"
KEEP_RUNS = 6
SNAPSHOT_MAX = 5000

LANGS = {
    "python": ("py", "python3"),
    "bash": ("sh", "bash"),
    "node": ("js", "node"),
    "c": ("c", "gcc"),
    "cpp": ("cpp", "g++"),
    "java": ("java", "java"),
}
BUILD = {
    "c": "gcc -O1 -Wall -o /tmp/a.out {src} -lm && /tmp/a.out",
    "cpp": "g++ -O1 -Wall -std=c++20 -o /tmp/a.out {src} && /tmp/a.out",
}
KEEP_MOUNTS = 6
SMOKE = 15
PIP_TIMEOUT = 300

_PIP_SPEC = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*(\[[A-Za-z0-9,._\-]+\])?"
                       r"([<>=!~]=?[A-Za-z0-9.*+!\-]+(,[<>=!~]=?[A-Za-z0-9.*+!\-]+)*)?$")

_CRASH = re.compile(r"Traceback|Error|Exception|error:|Segmentation|"
                    r"core dumped|panic", re.I)

class SandboxPlugin(PracticeRunner, ControlProbe, Plugin):
    manifest = Manifest(name="sandbox", version="0.2.0")

    run_check = staticmethod(jail.run)

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.root: Path = Path(ctx.cfg.paths.home) / "sandbox"
        self.root.mkdir(parents=True, exist_ok=True)

        self.mounts: Path = Path(ctx.cfg.paths.home) / "sandbox-runs"

    def health(self) -> tuple[bool, str]:
        trouble = jail.unavailable()
        if trouble:
            return False, trouble
        limits = "с лимитами" if jail.scope_available() else \
            "без лимитов cgroup: нет пользовательской шины systemd, " \
            "пределы ставит оболочка"
        return True, f"песочница {self.root}, {limits}"

    @tool("Run isolated code or tests with a timeout. Choose the supported language and project "
          "directory explicitly.",
          risk=Risk.SAFE, core=True)
    def sandbox_run(self, code: str, lang: str = "python",
                    timeout: int = 60, project: str = "") -> str:
        trouble = jail.unavailable()
        if trouble:
            return f"ПЕСОЧНИЦА НЕДОСТУПНА: {trouble}"
        if lang not in LANGS:
            return f"язык {lang!r} не знаю, есть: {', '.join(LANGS)}"
        if overflow := self._overflow():
            return overflow
        suffix, binary = LANGS[lang]
        runner = shutil.which(binary)
        if runner is None:
            return f"{binary} в системе нет — на этом языке запускать нечего"
        mount = self._mount(project) if project.strip() else None
        if isinstance(mount, str):
            return mount
        run_dir = self._run_dir()
        script = run_dir / f"snippet.{suffix}"
        script.write_text(textwrap.dedent(code), encoding="utf-8")
        inside = f"{jail.INSIDE}/{RUN_DIR}/{run_dir.name}/{script.name}"
        argv = (["bash", "-c", BUILD[lang].format(src=inside)]
                if lang in BUILD else [runner, inside])
        before = self._snapshot()
        limit = max(1, min(int(timeout), MAX_TIMEOUT))
        started = time.time()
        try:
            done = jail.run(argv, self.root, timeout=limit,
                            mounts=(mount,) if mount else (),
                            cwd=mount.dest if mount else jail.INSIDE)
        except subprocess.TimeoutExpired:
            return f"ТАЙМАУТ: код работал дольше {limit} с и был убит"
        except OSError as error:
            return f"ОШИБКА запуска песочницы: {error}"
        spent = time.time() - started
        after = self._snapshot()
        changed = ([name for name, stamp in after.items()
                    if before.get(name) != stamp]
                   if before is not None and after is not None else [])
        head = f"[{spent:.1f} с, песочница, код в {RUN_DIR}/{run_dir.name}]"
        if changed:
            head += "\nфайлы после запуска: " + ", ".join(changed[:8])
        if mount:
            head += self._project_note(mount)
        result = head + "\n" + self._format(done.returncode, done.stdout, done.stderr)
        self._journal(code, lang, done.returncode, result, spent, changed)
        return result

    def _journal(self, code: str, lang: str, rc: int, result: str, spent: float,
                 changed: list) -> None:

        try:
            from ely.core.scope import current_scope
            lab = self.root.parent / "lab"
            lab.mkdir(parents=True, exist_ok=True)
            row = {"at": time.time(), "scope": current_scope(), "lang": lang, "rc": rc,
                   "spent": round(spent, 2), "code": code[:6000], "out": result[:4000],
                   "files": list(changed[:12])}
            with (lab / "runs.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as error:
            self.log.warning("песочница: журнал запусков не записался: %s", error)

    @tool("Проверить НАСТОЯЩИЙ проект или файл в песочнице, без "
          "подтверждений: прогнать его тесты (pytest, npm test, make test) "
          "или запустить программу (main.py, игра, скрипт) на "
          f"{SMOKE} с. Файлы проекта видны в клетке, запись в них идёт в "
          "слой поверх и настоящие файлы не меняет; сети нет. Зови после "
          "того, как написала или поправила код на диске, — до того, как "
          "сдавать человеку. command — своя команда вместо угаданной.",
          risk=Risk.SAFE, core=True)
    def sandbox_test(self, path: str, command: str = "",
                     timeout: int = 0) -> str:
        trouble = jail.unavailable()
        if trouble:
            return f"ПЕСОЧНИЦА НЕДОСТУПНА: {trouble}"
        target = Path(path).expanduser()
        if not target.exists():
            return f"нет такого пути: {target}"
        folder = target if target.is_dir() else target.parent
        mount = self._mount(str(folder))
        if isinstance(mount, str):
            return mount
        how, smoke = (command.strip(), False) if command.strip() else \
            self._guess(target)
        if not how:
            return (f"не поняла, чем проверять {target.name}: нет тестов и "
                    "точки входа. Передай command, например "
                    "command='python3 app.py --help'.")
        limit = max(1, min(int(timeout or (SMOKE if smoke else 120)),
                           MAX_TIMEOUT))
        started = time.time()
        try:
            done = jail.run(["bash", "-c", how], self.root, timeout=limit,
                            mounts=(mount,), cwd=mount.dest)
        except subprocess.TimeoutExpired:
            return f"ТАЙМАУТ: проверка шла дольше {limit} с и была убита"
        except OSError as error:
            return f"ОШИБКА запуска песочницы: {error}"
        spent = time.time() - started
        head = (f"[{spent:.1f} с, песочница, {folder} → {mount.dest}, "
                f"команда: {how}]") + self._project_note(mount)
        ran_out = spent >= limit - 0.5 and done.returncode != 0
        if smoke and ran_out and not _CRASH.search(done.stderr or ""):

            return (head + f"\n[ок: проработала {limit} с без падения и "
                    "остановлена сроком]\n"
                    + self._format(0, done.stdout, done.stderr)
                    .split("\n", 1)[-1])
        return head + "\n" + self._format(done.returncode, done.stdout,
                                          done.stderr)

    def jailed_tests(self, cmd: list[str], cwd, timeout: float = 0.0):

        from pathlib import Path as _Path

        cwd = _Path(cwd)
        trouble = jail.unavailable() or jail.project_trouble(cwd)
        if trouble:
            return None
        mount = jail.new_mount(self.mounts, cwd)
        self.root.mkdir(parents=True, exist_ok=True)
        argv = ["python3", "-m", "pytest", "-p", "no:cacheprovider",
                *cmd[1:]] if cmd and cmd[0] == "pytest" else cmd

        argv = [a.replace(str(cwd), mount.dest) for a in argv]
        try:
            done = jail.run(argv, self.root, timeout=max(1, int(timeout)),
                            mounts=(mount,), cwd=mount.dest)
        except subprocess.TimeoutExpired:
            return False, f"не уложилось в {int(timeout)} с"
        except OSError as error:
            return False, f"не запустилось: {error}"
        out = (done.stdout + done.stderr).strip().replace(mount.dest, str(cwd))
        return done.returncode == 0, out or "(без вывода)"

    @tool("Install requested Python packages inside the sandbox only.", risk=Risk.SAFE, side_effects=True)
    def sandbox_pip(self, packages: str) -> str:
        trouble = jail.unavailable()
        if trouble:
            return f"ПЕСОЧНИЦА НЕДОСТУПНА: {trouble}"
        specs = packages.split()
        bad = [x for x in specs if not _PIP_SPEC.match(x)]
        if not specs or bad:
            return ("пакеты — именами через пробел, без флагов и ссылок"
                    + (f"; не годится: {', '.join(bad)}" if bad else ""))
        if overflow := self._overflow():
            return overflow
        wheels = self.root / ".wheels"
        wheels.mkdir(parents=True, exist_ok=True)

        try:
            got = subprocess.run(
                [sys.executable, "-m", "pip", "download", "--only-binary=:all:",
                 "--disable-pip-version-check", "-q", "-d", str(wheels),
                 *specs],
                capture_output=True, text=True, timeout=PIP_TIMEOUT,
                errors="replace")
        except (OSError, subprocess.TimeoutExpired) as error:
            return f"не скачалось: {error}"
        if got.returncode != 0:
            return ("не скачалось (нужны готовые колёса под эту систему):\n"
                    + (got.stderr or got.stdout).strip()[-1500:])
        try:
            done = jail.run(
                ["python3", "-m", "pip", "install", "--no-index",
                 "--no-cache-dir", "--disable-pip-version-check", "-q",
                 "--find-links", f"{jail.INSIDE}/.wheels", "--target",
                 jail.DEPS, "--upgrade", *specs],
                self.root, timeout=PIP_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as error:
            return f"не поставилось: {error}"
        if done.returncode != 0:
            return "не поставилось:\n" + (done.stderr or done.stdout)[-1500:]
        if overflow := self._overflow():
            return overflow
        return (f"в песочнице: {' '.join(specs)} — видны sandbox_run и "
                "sandbox_test")

    @tool("Write a file inside the sandbox.",
          risk=Risk.SAFE)
    def sandbox_write(self, path: str, content: str) -> str:
        target = self._inside(path)
        if isinstance(target, str):
            return target
        if len(content) > MAX_FILE_CHARS:
            return (f"файл больше {MAX_FILE_CHARS} знаков — такой в "
                    f"песочницу не пишем, разбей на части")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        except OSError as error:
            return f"не записалось: {error}"
        if overflow := self._overflow():
            return overflow
        return (f"в песочнице: {target.relative_to(self.root)} "
                f"({len(content)} символов)")

    @tool("Copy a selected file into the sandbox under a local name.",
          risk=Risk.SAFE)
    def sandbox_import(self, path: str, name: str = "") -> str:
        source = Path(path).expanduser()
        if not source.exists():
            return f"нет такого пути: {source}"
        target = self._inside(name or source.name)
        if isinstance(target, str):
            return target
        try:
            if source.is_dir():

                shutil.copytree(source, target, dirs_exist_ok=True,
                                symlinks=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        except OSError as error:
            return f"не скопировалось: {error}"
        if overflow := self._overflow():
            return overflow
        return f"в песочнице: {target.relative_to(self.root)} (копия {source})"

    @tool("Export one sandbox result to an approved destination.",
          risk=Risk.WRITE, side_effects=True)
    def sandbox_export(self, source: str, path: str) -> str:
        origin = self._inside(source)
        if isinstance(origin, str):
            return origin
        if not origin.exists():
            return f"в песочнице нет {source}"

        if self._has_symlink(origin):
            return ("ЗАПРЕЩЕНО: в выносимом есть символическая ссылка. "
                    "Скопируй нужный файл в песочницу содержимым "
                    "(sandbox_import или чтение-запись в коде) и выноси "
                    "копию.")
        target = Path(path).expanduser()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if origin.is_dir():
                shutil.copytree(origin, target, dirs_exist_ok=True)
            else:
                shutil.copy2(origin, target)
        except OSError as error:
            return f"не вынеслось: {error}"
        return f"вынесено из песочницы: {target}"

    @tool("Reset the sandbox only after confirming that its working files may be discarded.", risk=Risk.SAFE)
    def sandbox_reset(self) -> str:
        try:
            shutil.rmtree(self.root, ignore_errors=True)
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return f"не очистилось: {error}"
        return "песочница пуста"

    def _mount(self, project: str) -> jail.Mount | str:
        """Create a writable layer for a real directory and sweep old layers."""
        source = Path(project).expanduser()
        trouble = jail.project_trouble(source)
        if trouble:
            return f"ЗАПРЕЩЕНО: {trouble}"
        return jail.new_mount(self.mounts, source, KEEP_MOUNTS)

    @staticmethod
    def _project_note(mount: jail.Mount) -> str:
        touched, removed = jail.changes(mount.upper)
        touched = [t for t in touched if "__pycache__" not in t
                   and not t.startswith(".pytest_cache")]
        if not touched and not removed:
            return ""
        note = ("\nв проекте после запуска (в слое поверх — настоящие файлы "
                f"не тронуты, копии в {mount.upper}): ")
        if touched:
            note += "новые/изменённые: " + ", ".join(touched[:10])
        if removed:
            note += ("; " if touched else "") + "удалённые: " + \
                ", ".join(removed[:10])
        return note

    @staticmethod
    def _guess(target: Path) -> tuple[str, bool]:
        """Infer the command and whether it runs the application or tests."""
        if target.is_file():
            run = {".py": "python3", ".js": "node", ".sh": "bash",
                   ".mjs": "node"}.get(target.suffix.lower())
            if run:
                return f"{run} {json.dumps(target.name)}", True
            if target.suffix.lower() in (".c", ".cpp"):
                cc = "gcc" if target.suffix.lower() == ".c" else "g++"
                return (f"{cc} -O1 -Wall -o /tmp/a.out "
                        f"{json.dumps(target.name)} -lm && /tmp/a.out"), True
            return "", False
        names = {p.name for p in target.iterdir()}
        if "package.json" in names:
            try:
                scripts = json.loads((target / "package.json").read_text(
                    encoding="utf-8")).get("scripts") or {}
            except (OSError, ValueError):
                scripts = {}
            if "test" in scripts:
                return "npm test --silent", False
        tests = "tests" in names or "test" in names or any(
            n.startswith("test_") and n.endswith(".py") for n in names)
        if tests and shutil.which("pytest"):
            return "python3 -m pytest -x -q -p no:cacheprovider", False
        if "Makefile" in names:
            try:
                make = (target / "Makefile").read_text(encoding="utf-8",
                                                       errors="replace")
            except OSError:
                make = ""
            if re.search(r"^test\s*:", make, re.M):
                return "make test", False
        for entry in ("main.py", "__main__.py", "app.py", "game.py",
                      "run.py", "index.js", "main.js"):
            if entry in names:
                run = "node" if entry.endswith(".js") else "python3"
                return f"{run} {entry}", True
        return "", False

    def _run_dir(self) -> Path:

        base = self.root / RUN_DIR
        base.mkdir(parents=True, exist_ok=True)
        old = sorted((p for p in base.iterdir() if p.is_dir()),
                     key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in old[KEEP_RUNS - 1:]:
            shutil.rmtree(stale, ignore_errors=True)
        mine = base / f"{time.time_ns():x}"
        mine.mkdir(parents=True, exist_ok=True)
        return mine

    def _snapshot(self) -> dict[str, float] | None:

        out: dict[str, float] = {}
        for path in self.root.rglob("*"):
            rel = path.relative_to(self.root)

            if rel.parts and rel.parts[0] in (RUN_DIR, ".deps", ".wheels"):
                continue
            if path.is_file() and not path.is_symlink():
                out[str(rel)] = path.stat().st_mtime
                if len(out) > SNAPSHOT_MAX:
                    return None
        return out

    @staticmethod
    def _has_symlink(path: Path) -> bool:
        if path.is_symlink():
            return True
        if path.is_dir():
            return any(p.is_symlink() for p in path.rglob("*"))
        return False

    def _inside(self, path: str) -> Path | str:
        """Resolve a path within the workspace or explain the rejection."""
        if not path.strip():
            return "путь пустой"
        try:
            root = self.root.resolve()

            target = (root / path).resolve()
            target.relative_to(root)
        except (ValueError, OSError):
            return f"путь {path!r} уводит за пределы песочницы — так нельзя"
        return target

    def _overflow(self) -> str:
        """Enforce disk usage limits for the workspace."""
        used = 0
        for item in self.root.rglob("*"):
            try:
                if item.is_file() and not item.is_symlink():
                    used += item.stat().st_size
            except OSError:
                continue
        if used <= MAX_SIZE_MB * 2**20:
            return ""
        return (f"песочница занимает {used // 2**20} МБ при потолке "
                f"{MAX_SIZE_MB} МБ. Позови sandbox_reset или убери лишнее "
                f"и повтори.")

    def _format(self, code: int, out: str, err: str) -> str:
        parts = []
        if out.strip():
            parts.append(self._clip(out, "stdout"))
        if err.strip():
            parts.append(self._clip(err, "stderr"))
        if not parts:
            parts.append("(без вывода)")
        if code == 0:
            status = "ок"
        elif code < 0 or code == 137:

            status = ("убит: упёрся в предел — память, время или число "
                      "процессов")
        else:
            status = f"код возврата {code}"
        return f"[{status}]\n" + "\n".join(parts)

    @staticmethod
    def _clip(text: str, label: str) -> str:
        if len(text) <= MAX_OUT:
            return f"--- {label} ---\n{text.rstrip()}"
        half = MAX_OUT // 2
        return (f"--- {label} (середина вырезана, было {len(text)} символов) ---\n"
                f"{text[:half]}\n…\n{text[-half:]}")
