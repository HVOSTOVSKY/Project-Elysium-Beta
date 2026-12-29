"""Provide terminal and code execution tools."""

from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import uuid
from pathlib import Path

from ely.kernel import Context, Manifest, Plugin, Risk, tool

MAX_OUT = 8000
KEEP_JOBS = 20
LOG_TAIL = 65536

_SECRET_ENV = re.compile(r"(?i)^ELY_.*(token|secret|password|passwd|key)")

_NEEDS_SHELL = re.compile(r"[|&;<>()$`*?~#%\n\\]|^\s*\w+=")

class ShellPlugin(Plugin):
    manifest = Manifest(name="shell", version="0.3.0")

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.scratch: Path = ctx.cfg.paths.scratch
        self.workdir = str(ctx.cfg.paths.workdir)

        self.jobs: dict[str, dict] = {}

        self.audit_path = Path(ctx.cfg.paths.home) / "audit" / "shell.jsonl"
        self._audit_lock = threading.Lock()

    def teardown(self) -> None:
        for job in self.jobs.values():
            proc = job.get("proc")
            if proc is not None and proc.poll() is None:
                self._kill(proc)

    def audit(self, kind: str, command: str, *, pid: int = 0,
              code: int | str = "", seconds: float = 0.0,
              cwd: str = "", background: bool = False) -> None:

        rec = {"t": round(time.time(), 3), "kind": kind,
               "command": str(command)[:500], "cwd": cwd[:200],
               "background": bool(background), "pid": pid,
               "code": code, "seconds": round(seconds, 2)}
        try:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self._audit_lock, self.audit_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as error:
            self._require_context().log.warning("аудит shell не записался: %s", error)

    @staticmethod
    def _argv(command: str) -> list[str] | None:

        if _NEEDS_SHELL.search(command):
            return None
        try:
            argv = shlex.split(command)
        except ValueError:
            return None
        return argv or None

    @tool("Run an authorized shell command in cwd with a time limit. Use background for long jobs "
          "and track the returned ID.",
          risk=Risk.DANGER, core=True, side_effects=True)
    def shell(self, command: str, cwd: str = "", timeout: int = 120,
              background: bool = False) -> str:
        workdir = cwd or self.workdir
        if background:
            return self._spawn(command, workdir)
        limit = max(1, int(timeout))
        started = time.time()

        argv = self._argv(command)
        proc = subprocess.Popen(
            argv if argv is not None else command,
            shell=argv is None, cwd=workdir,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, errors="replace",
            env=self._clean_env(),

            start_new_session=True)
        try:
            out, err = proc.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            self._kill(proc)
            try:
                out, err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                out, err = "", ""
            self.audit("shell", command, pid=proc.pid, code="timeout",
                       seconds=time.time() - started, cwd=workdir)
            return (f"ТАЙМАУТ после {limit} с: команда и её дети убиты.\n"
                    f"Если она долгая по природе (сборка, установка, тесты) "
                    f"— запусти с background=true и смотри job_status.\n"
                    + self._clip((out or "") + (err or ""), "последний вывод"))
        except OSError as e:
            self.audit("shell", command, pid=proc.pid, code=f"oserror: {e}",
                       seconds=time.time() - started, cwd=workdir)
            return f"ОШИБКА запуска: {e}"
        self.audit("shell", command, pid=proc.pid, code=proc.returncode,
                   seconds=time.time() - started, cwd=workdir)
        return self._format(proc.returncode, out or "", err or "") + \
            self._tool_not_command((out or "") + (err or ""))

    @staticmethod
    def _tool_not_command(output: str) -> str:

        missing = re.findall(
            r"([^\s:/]+): (?:command not found|не найдена команда|"
            r"команда не найдена)", output)
        toolish = [m for m in missing
                   if "_" in m or re.search(r"[а-яё]", m, re.I)]
        if not toolish:
            return ""
        return (f"\n\nПОДСКАЗКА: «{toolish[0]}» — не программа. Если это "
                f"инструмент Элизиума, вызови его как инструмент, а не через "
                f"shell; имя не знаешь — tool_search.")

    def _spawn(self, command: str, workdir: str) -> str:
        self._prune_jobs()
        job_id = f"job-{uuid.uuid4().hex[:6]}"
        logfile = self.scratch / f"{job_id}.log"
        logfile.parent.mkdir(parents=True, exist_ok=True)
        fh = logfile.open("w", encoding="utf-8")
        argv = self._argv(command)
        proc = subprocess.Popen(argv if argv is not None else command,
                                shell=argv is None, cwd=workdir,
                                stdout=fh, stderr=subprocess.STDOUT, text=True,
                                env=self._clean_env(),

                                start_new_session=True)
        fh.close()
        self.jobs[job_id] = {"proc": proc, "log": logfile,
                             "command": command, "started": time.time()}
        self.audit("shell", command, pid=proc.pid, cwd=workdir,
                   background=True)
        return (f"запущено в фоне: {job_id} (pid {proc.pid})\n"
                f"лог: {logfile}\nпроверка: job_status('{job_id}')\n"
                f"остановка: job_kill('{job_id}')")

    def _prune_jobs(self) -> None:

        done = [jid for jid, job in self.jobs.items()
                if job["proc"].poll() is not None]
        for jid in (done[:-KEEP_JOBS] if len(done) > KEEP_JOBS else []):
            job = self.jobs.pop(jid, None)
            if job is not None:
                try:
                    job["log"].unlink(missing_ok=True)
                except OSError:
                    pass

    @tool("Read status and recent output for a background job.")
    def job_status(self, job_id: str, tail: int = 40) -> str:
        job = self.jobs.get(job_id)
        if job is None:
            return (f"нет задачи {job_id} — возможно, уже снята чисткой "
                    f"завершившихся")
        proc = job["proc"]
        code = proc.poll()
        state = "работает" if code is None else f"завершена, код {code}"
        logfile: Path = job["log"]
        text = ""
        if logfile.exists():

            with logfile.open("rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - LOG_TAIL))
                text = fh.read().decode("utf-8", "replace")
        lines = text.splitlines()[-max(1, int(tail)):]
        spent = int(time.time() - job["started"])
        return (f"{job_id}: {state}, идёт {spent} с\n"
                f"команда: {job['command'][:200]}\n"
                f"--- последние строки ---\n" + "\n".join(lines))

    @tool("Stop a specified background job after checking its ID.")
    def job_kill(self, job_id: str) -> str:
        job = self.jobs.get(job_id)
        if job is None:
            return f"нет задачи {job_id}"
        proc = job["proc"]
        if proc.poll() is not None:
            return f"задача {job_id} уже завершена"
        self._kill(proc)
        return f"задача {job_id} остановлена вместе с детьми"

    @staticmethod
    def _kill(proc) -> None:

        try:
            group = os.getpgid(proc.pid)
        except (OSError, ProcessLookupError):
            return
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(group, sig)
            except (OSError, ProcessLookupError):
                return
            try:
                proc.wait(timeout=3)
                return
            except subprocess.TimeoutExpired:
                continue

    @tool("Execute a bounded code snippet and inspect its output. Respect workspace permissions.",
          risk=Risk.DANGER, core=True, side_effects=True)
    def execute_code(self, code: str, timeout: int = 300) -> str:
        self.scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", suffix=".py", dir=self.scratch,
                                         delete=False, encoding="utf-8") as f:
            f.write(textwrap.dedent(code))
            script = f.name
        started = time.time()
        try:
            r = subprocess.run([sys.executable, script], timeout=timeout,
                               capture_output=True, text=True, errors="replace",
                               cwd=self.workdir, env=self._clean_env())
        except subprocess.TimeoutExpired:
            self.audit("execute_code", code, code="timeout",
                       seconds=time.time() - started, cwd=self.workdir)
            return (f"ТАЙМАУТ: скрипт работал дольше {timeout} с. Долгое "
                    f"выполняй через shell с background=true и смотри "
                    f"job_status.")
        finally:
            Path(script).unlink(missing_ok=True)
        self.audit("execute_code", code, code=r.returncode,
                   seconds=time.time() - started, cwd=self.workdir)
        head = f"[{time.time() - started:.1f} с]\n"
        return head + self._format(r.returncode, r.stdout, r.stderr)

    def _clean_env(self) -> dict[str, str]:
        """Build an environment without daemon secrets."""
        return {k: v for k, v in os.environ.items()
                if not _SECRET_ENV.search(k)} | {"PYTHONUNBUFFERED": "1"}

    def _format(self, code: int, out: str, err: str) -> str:
        parts = []
        if out.strip():
            parts.append(self._clip(out, "stdout"))
        if err.strip():
            parts.append(self._clip(err, "stderr"))
        if not parts:
            parts.append("(без вывода)")
        status = "ок" if code == 0 else f"код возврата {code}"
        return f"[{status}]\n" + "\n".join(parts)

    def _clip(self, text: str, label: str) -> str:
        if len(text) <= MAX_OUT:
            return f"--- {label} ---\n{text.rstrip()}"
        path = self.scratch / f"out-{uuid.uuid4().hex[:6]}.txt"
        path.write_text(text, encoding="utf-8")
        return (f"--- {label} (обрезано, полностью в {path}) ---\n"
                f"{text[:MAX_OUT // 2]}\n…\n{text[-MAX_OUT // 2:]}")
