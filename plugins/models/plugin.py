"""Supervise model processes."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from ely import hardware
from ely.core import quiet
from ely.core.heavy import holder
from ely.core.http import get_json, get_ok
from ely.core.llm import LLM
from ely.core.studio_store import atomic_write
from ely.kernel import Context, Manifest, Plugin, Risk, tool
from ely.kernel.config import configured_profile
from ely.providers import managed_server

_log = logging.getLogger("ely.models.plugin")

SIGTERM_GRACE = 3.0
RECOVERY_UBATCH = 128

class ModelsPlugin(Plugin):
    manifest = Manifest(name="models", version="0.1.0",
                        provides=["service:supervisor", "tool:model_status"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.cfg = ctx.cfg
        self.client = getattr(ctx, "llm", None) or LLM
        self.client.use_profile(None)
        self.profiles = ctx.cfg.profiles
        self.proc: subprocess.Popen | None = None
        self._starting = threading.Event()
        self._smaller_batches: dict[str, bytes] = {}
        self._lifecycle_lock = threading.RLock()
        self.current: str = ""
        self.pidfile: Path = ctx.cfg.paths.home / "llama-server.pid"
        self.logfile: Path = ctx.cfg.paths.home / "llama-server.log"

        self.statefile: Path = ctx.cfg.paths.home / "current-model"

        self.lost: str = ""
        self._control_id = secrets.token_hex(16)
        if self.local_controls() and (previous := self._saved_profile()):
            prof = self.profiles[previous]
            if not self.alive():
                self.lost = previous
            elif self.ready(prof.alias):
                self.current = previous
                self.cfg.model.name = prof.alias
                self.cfg.model.ctx = prof.ctx
                self.client.use_profile(prof)

    def _saved_profile(self) -> str:
        """A stale or unreadable launch hint must not disable local model controls."""
        try:
            saved = self.statefile.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return ""
        except (OSError, UnicodeError) as fault:
            quiet.warn(_log, "Cannot read the current model marker: %s", type(fault).__name__)
            return ""
        resolved = configured_profile(saved, self.profiles)
        coder = (getattr(self.cfg, "router", None) or {}).get("coder_profile")
        return resolved if resolved != coder else ""

    def _remember_profile(self, profile: str) -> None:
        try:
            atomic_write(self.statefile, profile)
        except (OSError, ValueError) as fault:
            quiet.warn(_log, "Cannot save the current model marker: %s", fault)

    def _forget_profile(self) -> None:
        self.lost = ""
        try:
            self.statefile.unlink(missing_ok=True)
        except OSError as fault:
            quiet.warn(_log, "Cannot remove the current model marker: %s", fault)

    def expected_profile(self) -> str:

        if self.current:
            return self.current
        if getattr(self, "lost", ""):
            return self.lost
        return ""

    def starting(self) -> bool:
        return self._starting.is_set()

    def teardown(self) -> None:

        pass

    def alive(self) -> bool:
        root = self.cfg.model.base_url.rsplit("/v1", 1)[0]
        return get_ok(f"{root}/health", timeout=3.0)

    def loading(self) -> bool:

        import socket
        port = int(self.cfg.model.base_url.rsplit(":", 1)[-1].split("/")[0])
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                pass
        except OSError:
            return False
        return not self.alive()

    def ready(self, alias: str | None = None) -> bool:
        """Check whether the model accepts requests beyond basic port readiness."""
        try:
            data = get_json(f"{self.cfg.model.base_url}/models", timeout=5.0)
        except Exception as fault:
            quiet.warn(_log, "plugin.ready: %s", fault)
            return False
        expected = self.cfg.model.name if alias is None else alias
        records = data.get("data") if isinstance(data, dict) else None
        return bool(expected) and isinstance(records, list) and any(
            isinstance(item, dict) and item.get("id") == expected for item in records
        )

    def health(self) -> tuple[bool, str]:
        return (True, f"модель поднята ({self.current or 'внешняя'})") if self.alive() \
            else (False, "llama-server не отвечает")

    @tool("Show active and available model profiles and their status.")
    def model_status(self) -> str:
        lines = []
        if self.alive():
            lines.append(f"llama-server: работает, профиль «{self.current or 'внешний'}»")
            try:
                data = get_json(f"{self.cfg.model.base_url}/models", timeout=5.0)
                names = [m.get("id") for m in data.get("data", [])]
                lines.append(f"отдаёт модели: {names}")
            except Exception as e:
                lines.append(f"список моделей недоступен: {e}")
        else:
            lines.append("llama-server: не отвечает")
        if self.profiles:
            lines.append("профили: " + ", ".join(
                f"{n}{' ←' if n == self.current else ''}" for n in self.profiles))
        else:
            lines.append("профили не настроены (секция [profiles] в ely.toml)")
        return "\n".join(lines)

    def estimate(self, profile: str) -> float:
        """Estimate startup time from previous measurements."""
        return self._require_context().store.swap_estimate(profile)

    def local_controls(self) -> bool:
        """Only manage profiles on the local native server."""
        return bool(self.profiles and self._local_server())

    def _local_server(self) -> bool:
        return managed_server(self.cfg.model)

    def profile_panel(self):
        """Return safe display data and a revision for one explicit control request."""
        if not self.local_controls() or not self._lifecycle_lock.acquire(blocking=False):
            return None
        try:
            pid = self.server_pid()
            current = self.current
            if current:
                active = self.profiles.get(current)
                if not (pid and active and self.ready(active.alias)):
                    return None
            elif pid or self.alive() or self.loading():
                return None
            coder = (self.cfg.router or {}).get("coder_profile")
            choices = {}
            files = []
            for name, prof in self.profiles.items():
                if not name or name == coder or not prof.gguf:
                    continue
                try:
                    weights = Path(prof.gguf).expanduser()
                    if not weights.is_file():
                        continue
                    stat = weights.stat()
                except (OSError, RuntimeError, ValueError):
                    continue
                choices[name] = prof.ctx
                files.append((name, prof, stat.st_size, stat.st_mtime_ns))
            state = (self._control_id, self.cfg.model.base_url, pid, current, files)
            revision = hashlib.sha256(repr(state).encode()).hexdigest()
            return current, choices, revision
        finally:
            self._lifecycle_lock.release()

    def change_profile(self, target, revision, authorize):
        """Validate and consume a confirmation under the lifecycle lock."""
        if not self._lifecycle_lock.acquire(blocking=False):
            return "model_stale"
        try:
            panel = self.profile_panel()
            if not panel or panel[2] != revision:
                return "model_stale"
            current, choices, _ = panel
            if target == current or (target and target not in choices) or not authorize():
                return "model_stale"
            self._control_id = secrets.token_hex(16)
            if target:
                ok, _, _ = self.swap_to(target)
                return "model_loaded" if ok and self.current == target else "model_failed"
            self.model_stop()
            return "model_stopped" if not self.current else "model_failed"
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            self.log.exception("Local model control failed")
            return "model_failed"
        finally:
            self._lifecycle_lock.release()

    def swap_to(self, profile: str) -> tuple[bool, str, float]:

        started = time.time()
        message = self.model_start(profile)
        elapsed = time.time() - started
        ok = not message.startswith(("ОШИБКА", "ОТМЕНЕНО", "нет профиля"))
        self._require_context().store.record_swap(profile, elapsed, ok)
        return ok, message, elapsed

    @tool("Start the selected profile. Warn the user that switching unloads the current model and "
          "may take minutes.",
          risk=Risk.DANGER)
    def model_start(self, profile: str) -> str:
        lock = getattr(self, "_lifecycle_lock", None)
        if lock is None:
            lock = self._lifecycle_lock = threading.RLock()
        with lock:
            self._starting.set()
            try:
                return self._model_start(profile)
            finally:
                self._starting.clear()

    def _model_start(self, profile: str) -> str:
        if not self.local_controls():
            return "ОШИБКА: для запуска нужен локальный профиль llama.cpp"
        if profile == (getattr(self.cfg, "router", {}) or {}).get("coder_profile"):
            return "ОШИБКА: отдельный кодер доступен через delegate_to_coder"
        if game := self._game_holding_vram():
            return f"ОТМЕНЕНО: {game}"
        prof = self.profiles.get(profile)
        if prof is None:
            return f"нет профиля «{profile}». Есть: {', '.join(self.profiles) or '—'}"
        if not prof.gguf or not Path(prof.gguf).expanduser().exists():
            return f"ОШИБКА: файл модели не найден: {prof.gguf}"

        ev = self._require_context().bus.emit("model.swap.pre", profile=profile)
        if ev.cancelled:
            return f"ОТМЕНЕНО: {ev.reason}"

        if self.alive() or (self.proc is not None and self.proc.poll() is None):
            result = self.model_stop()
            if result.startswith(("ОШИБКА", "llama-server не умер")):
                return f"ОШИБКА: прежний сервер не остановлен. {result}"

        port = int(self.cfg.model.base_url.rsplit(":", 1)[-1].split("/")[0])
        if not self._wait_port_free(port, timeout=60):
            return f"ОШИБКА: порт {port} по-прежнему занят, запуск отменён"

        cmd, extras = self._engine_command(prof, profile)
        result, retry_extras = self._launch_plan(profile, prof, cmd, port)
        if retry_extras and extras:

            lighter, more = self._engine_command(prof, profile, attempt=2)
            if more and lighter != cmd:
                self.log.warning("модель не поднялась с добавками движка "
                                 "(%s) — пробую план полегче", " ".join(extras))
                if not self._wait_port_free(port, timeout=30):
                    return f"ОШИБКА: порт {port} занят, повторный запуск отменён"
                result, retry_extras = self._launch_plan(profile, prof, lighter, port)
                extras = more or extras
        if retry_extras and extras:
            self.log.warning("модель не поднялась с добавками движка (%s) — "
                             "пробую без них", " ".join(extras))
            if not self._wait_port_free(port, timeout=30):
                return f"ОШИБКА: порт {port} занят, повторный запуск отменён"
            result, _ = self._launch_plan(profile, prof, self._command(prof), port)
            if not result.startswith("ОШИБКА"):
                result += (f" (без добавок движка: с ними сервер падал — "
                           f"{' '.join(extras)})")
        return result

    @staticmethod
    def _batch_key(cmd: list[str], weights: str) -> bytes | None:
        """Honor user settings and avoid retrying with the same effective batch size."""
        if "LLAMA_ARG_UBATCH" in os.environ:
            return None
        batch = os.environ.get("LLAMA_ARG_BATCH")
        for i, arg in enumerate(cmd):
            flag, sep, value = arg.partition("=")
            flag = flag.replace("_", "-")
            if flag in ("--ubatch-size", "-ub"):
                return None
            if flag in ("--batch-size", "-b"):
                batch = value if sep else (cmd[i + 1] if i + 1 < len(cmd) else "")
        if batch is not None:
            try:
                if int(batch) <= RECOVERY_UBATCH:
                    return None
            except ValueError:
                return None
        try:
            info = Path(weights).expanduser().stat()
        except OSError:
            return None
        revision = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        command = "\0".join([*cmd, batch or "", str(revision)])
        return hashlib.sha256(os.fsencode(command)).digest()

    def _launch_plan(self, profile: str, prof, cmd: list[str], port: int) -> tuple[str, bool]:
        """Return the launch outcome and whether an engine fallback is still applicable."""
        key = self._batch_key(cmd, prof.gguf)
        reduced = [*cmd, "--ubatch-size", str(RECOVERY_UBATCH)]
        remembered = key is not None and self._smaller_batches.get(profile) == key
        result = self._launch(profile, prof, reduced if remembered else cmd)
        if remembered and result.startswith("ОШИБКА"):
            self._smaller_batches.pop(profile, None)
        if not result.startswith("ОШИБКА: llama-server упал"):
            return result, False
        if ("cudaMalloc failed: out of memory" not in result
                or "failed to allocate compute pp buffers" not in result):
            return result, True
        if remembered or key is None:
            return result, False
        if not self._wait_port_free(port, timeout=30):
            return f"ОШИБКА: порт {port} занят, повторный запуск отменён", False
        self.log.warning("CUDA prompt allocation failed. Retrying with --ubatch-size %d", RECOVERY_UBATCH)
        result = self._launch(profile, prof, reduced)
        if not result.startswith("ОШИБКА") and self.current == profile:
            self._smaller_batches[profile] = key
        return result, False

    def _launch(self, profile: str, prof, cmd: list[str]) -> str:
        """Start the prepared command and wait for readiness."""
        self.log.info("поднимаю модель: %s", " ".join(cmd[:6]) + " …")

        if self.logfile.exists() and self.logfile.stat().st_size > 2**20:
            self.logfile.replace(self.logfile.with_name(self.logfile.name + ".1"))
        fh = self.logfile.open("a", encoding="utf-8")
        try:
            log_start = os.fstat(fh.fileno())
            self.proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT,
                                         start_new_session=True)
        finally:
            fh.close()
        try:
            atomic_write(self.pidfile, str(self.proc.pid))
        except (OSError, ValueError) as error:
            self.log.warning("Cannot publish model PID: %s", error)
            return self._abort_launch("не удалось сохранить PID", published=False)

        deadline = time.time() + 600
        while time.time() < deadline:
            if self.proc.poll() is not None:

                tail = self._log_tail(log_start)
                self._remove_pid(self.proc.pid)
                self.proc = None
                busy = "couldn't bind" in tail or "Address already in use" in tail
                hint = ("\nПорт занят другим llama-server. Найди его: "
                        "ss -ltnp | grep 8000 — и останови." if busy else "")
                return f"ОШИБКА: llama-server упал при запуске.{hint}\n{tail}"
            if self.ready(prof.alias):
                if self.proc.poll() is not None:
                    continue
                self.current = profile
                self.lost = ""
                self._remember_profile(profile)
                self.cfg.model.name = prof.alias
                self.cfg.model.ctx = prof.ctx

                self.client.use_profile(prof)
                self._require_context().bus.emit("model.up", profile=profile, cmd=list(cmd))
                spent = int(600 - (deadline - time.time()))
                return f"модель «{profile}» поднята за {spent} с"
            time.sleep(3)

        return self._abort_launch("модель не поднялась за 10 минут")

    def _remove_pid(self, pid: int) -> None:
        """An old process must not clear another launch's marker."""
        try:
            if self.pidfile.is_symlink() or not self.pidfile.is_file():
                return
            with self.pidfile.open("rb") as marker:
                matches = marker.read(32) == str(pid).encode("ascii")
            if matches:
                self.pidfile.unlink(missing_ok=True)
        except OSError as fault:
            quiet.warn(_log, "Cannot remove the model PID marker: %s", fault)

    def _abort_launch(self, reason: str, *, published: bool = True) -> str:
        """Stop only the process created by the failed startup."""
        process = self.proc
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                if hasattr(process, "wait"):
                    process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                    process.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired) as fault:
                    self.log.warning("Не удалось завершить загрузку: %s", fault)
            except OSError as fault:
                self.log.warning("Остановка загрузки не удалась: %s", fault)
            if process.poll() is None:
                return f"ОШИБКА: {reason}, процесс {process.pid} ещё работает"
        self.proc = None
        if published and process is not None:
            self._remove_pid(process.pid)
        return f"ОШИБКА: {reason}, процесс остановлен. См. журнал запуска."

    def wait_until_ready(self, deadline: float) -> bool:
        """Wait only for a startup already known to the supervisor."""
        if not self._starting.is_set():
            return False
        if self.ready():
            return True
        while self._starting.is_set() and time.monotonic() < deadline:
            if self.ready():
                return True
            if self.proc is not None and self.proc.poll() is not None:
                return False
            time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
        return self.ready()

    def default_profile(self) -> str:

        if self.current:
            return self.current
        if saved := self._saved_profile():
            return saved
        router = getattr(self.cfg, "router", None) or {}
        coder = router.get("coder_profile")
        resolved = configured_profile(router.get("chat_profile") or "", self.profiles)
        if resolved and resolved != coder:
            return resolved
        return next((name for name in self.profiles if name != coder), "")

    def server_pid(self) -> int | None:
        """Identify the owner of the configured port without trusting stale PID files."""
        if self.proc is not None and self.proc.poll() is None:
            return self.proc.pid
        if sys.platform == "win32":
            return None
        try:
            url = urlsplit(self.cfg.model.base_url)
            if url.hostname not in ("127.0.0.1", "localhost", "::1") or not url.port:
                return None
            port = url.port
        except ValueError:
            return None

        for cmd in (["ss", "-ltnp"], ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpc"]):
            try:
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            except (OSError, subprocess.SubprocessError):
                continue
            pid = None
            for line in result.stdout.splitlines():
                if cmd[0] == "ss":
                    parts = line.split()
                    if len(parts) < 5 or parts[0] != "LISTEN" or not parts[3].endswith(f":{port}"):
                        continue
                    match = re.search(r'"llama-server",pid=(\d+)(?:,|\))', line)
                    if not match:
                        continue
                    pid = int(match.group(1))
                elif line.startswith("p") and line[1:].isdigit():
                    pid = int(line[1:])
                    continue
                elif line != "cllama-server":
                    continue
                if pid is None or pid <= 1 or pid == os.getpid():
                    continue
                try:
                    os.kill(pid, 0)
                    return pid
                except (ProcessLookupError, PermissionError):
                    continue
        return None

    @tool("Stop the active model only when requested.", risk=Risk.DANGER)
    def model_stop(self) -> str:
        lock = getattr(self, "_lifecycle_lock", None)
        if lock is None:
            lock = self._lifecycle_lock = threading.RLock()
        with lock:
            return self._model_stop(reason="остановлено вручную", planned=False)

    def release_vram(self, reason: str = "внешняя задача", *, resume: str = "") -> str:
        """Release VRAM temporarily to a service responsible for restoring the model."""
        lock = getattr(self, "_lifecycle_lock", None)
        if lock is None:
            lock = self._lifecycle_lock = threading.RLock()
        with lock:
            return self._model_stop(reason=reason, planned=True, resume=resume)

    def _game_holding_vram(self) -> str:
        busy = holder(self.pidfile.parent)

        return busy if busy.startswith(("GameSmith: ", "Игра: ")) else ""

    def release_for_game(self) -> dict:
        with self._lifecycle_lock:
            game = self._game_holding_vram()
            if not game:
                return {"ok": False, "error": "GameSmith не держит блокировку видеопамяти"}
            profile = self.expected_profile()
            if not profile or (not self.alive() and
                               (self.proc is None or self.proc.poll() is not None)):
                return {"ok": True, "result": "Нет загруженной модели Элизиума"}
            result = self._model_stop(reason=game, planned=True,
                                      resume=profile)
            return {"ok": not result.startswith(("ОШИБКА", "llama-server не умер")), "result": result}

    def _model_stop(self, *, reason: str, planned: bool, resume: str = "") -> str:
        if not self._local_server() or not (self.current or self.proc or self.profiles):
            return "ОШИБКА: этот сервер не управляется локальными профилями llama.cpp"
        pid = self.server_pid()
        if pid is None:
            if self.alive() or self.loading():
                return "ОШИБКА: владелец порта не подтверждён, сервер не остановлен"
            self.pidfile.unlink(missing_ok=True)
            self._after_stop(resume)
            return "нечего останавливать"

        try:
            if self.proc is not None and self.proc.pid == pid:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=SIGTERM_GRACE)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=30)
            else:
                os.kill(pid, signal.SIGTERM)
                if not self._wait_gone(pid, timeout=SIGTERM_GRACE):
                    if self.server_pid() != pid:
                        if not self._wait_gone(pid, timeout=0.5):
                            return "ОШИБКА: процесс всё ещё жив, повторно подтвердить владельца не удалось"
                    else:
                        os.kill(pid, signal.SIGKILL)
                        if not self._wait_gone(pid, timeout=30):
                            return f"llama-server не умер даже по SIGKILL (pid {pid})"
        except ProcessLookupError:
            self.log.info("Процесс %s завершился до отправки сигнала", pid)
        except (OSError, subprocess.TimeoutExpired) as fault:
            return f"ОШИБКА: остановка процесса {pid} не подтверждена. {fault}"

        self._wait_vram_free()

        self._remove_pid(pid)
        self._after_stop(resume)
        self._require_context().bus.emit("model.down", reason=reason, planned=planned)
        free = self.free_vram_mb()
        tail = f", свободно {free} МБ видеопамяти" if free is not None else ""
        return f"llama-server остановлен{tail}"

    def _after_stop(self, resume: str) -> None:
        self.current = ""
        self.client.use_profile(None)
        self.proc = None
        if resume:

            self.lost = resume
            self._remember_profile(resume)
        else:
            self._forget_profile()

    @staticmethod
    def _wait_port_free(port: int, timeout: float = 60) -> bool:
        """Wait until the port is actually free."""
        import socket
        deadline = time.time() + timeout
        while time.time() < deadline:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind(("127.0.0.1", port))
                    return True
                except OSError:
                    time.sleep(1)
        return False

    @staticmethod
    def _wait_gone(pid: int, timeout: float = 60) -> bool:

        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                done, _status = os.waitpid(pid, os.WNOHANG)
                if done == pid:
                    return True
            except ChildProcessError:
                pass
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            except PermissionError:
                return False
            try:
                state = Path(f"/proc/{pid}/stat").read_text().split(") ", 1)[1][:1]
                if state in ("Z", "X"):
                    return True
            except (OSError, IndexError):
                time.sleep(0.2)
                continue
            time.sleep(0.2)
        return False

    def _wait_vram_free(self, timeout: float = 30.0) -> bool:

        deadline = time.time() + timeout
        previous = self.free_vram_mb()
        if previous is None:
            return True
        steady = 0
        while time.time() < deadline:
            time.sleep(0.7)
            now = self.free_vram_mb()
            if now is None:
                return True
            if now <= previous + 32:
                steady += 1
                if steady >= 2:
                    return True
            else:
                steady = 0
            previous = max(previous, now)
        self.log.warning("видеопамять возвращалась дольше %.0f с", timeout)
        return False

    @staticmethod
    def vram_mb() -> tuple[int, int] | None:
        return hardware.nvidia_memory()

    @classmethod
    def free_vram_mb(cls) -> int | None:
        got = cls.vram_mb()
        return got[1] - got[0] if got else None

    def _command(self, prof) -> list[str]:
        """Build a command from the profile before engine adjustments."""
        cmd = [
            "llama-server",
            "--model", str(Path(prof.gguf).expanduser()),
            "--alias", prof.alias,
            "--host", "127.0.0.1",
            "--port", self.cfg.model.base_url.rsplit(":", 1)[-1].split("/")[0],
            "--ctx-size", str(prof.ctx),
            "--n-gpu-layers", str(prof.ngl),
            "--threads", str(prof.threads),

            "--flash-attn", "on",
            "--cache-type-k", "q8_0",
            "--cache-type-v", "q8_0",

            "--jinja",
            "--parallel", "1",
            "--metrics",
        ]

        if prof.n_cpu_moe:
            cmd += ["--n-cpu-moe", str(prof.n_cpu_moe)]
        if prof.mmproj and Path(prof.mmproj).expanduser().exists():
            cmd += ["--mmproj", str(Path(prof.mmproj).expanduser())]

        if prof.chat_template:
            template = Path(prof.chat_template).expanduser()
            if template.exists():
                cmd += ["--chat-template-file", str(template)]
            else:
                self.log.warning("шаблон профиля не найден: %s", template)
        cmd += list(prof.extra_args)
        if "--mlock" in cmd:
            self._check_memlock(prof)
        return cmd

    def _engine_command(self, prof, profile: str,
                        attempt: int = 1) -> tuple[list[str], list[str]]:
        """Return the command and engine additions, using a lighter plan on retry."""
        cmd = self._command(prof)

        base = len(cmd)
        self._require_context().bus.emit("model.command", hook_timeout=10.0, profile=profile,
                          prof=prof, cmd=cmd, attempt=attempt)
        return cmd, cmd[base:]

    def _check_memlock(self, prof) -> None:

        import resource

        soft, _hard = resource.getrlimit(resource.RLIMIT_MEMLOCK)
        if soft == resource.RLIM_INFINITY:
            return
        try:
            need = Path(prof.gguf).expanduser().stat().st_size
        except OSError:
            return
        if soft < need:
            self.log.warning(
                "--mlock не сработает: лимит memlock %d МБ, а весам нужно "
                "%d МБ. Поднять: LimitMEMLOCK=infinity в "
                "/etc/systemd/system/user@.service.d/ и перелогиниться",
                soft // 2**20, need // 2**20)

    def _log_tail(self, start: os.stat_result, n: int = 25) -> str:
        """Only include bytes appended by the current launch."""
        try:
            with self.logfile.open("rb") as log:
                end = os.fstat(log.fileno())
                if not os.path.samestat(start, end) or end.st_size <= start.st_size:
                    return "(лог пуст)"
                size = min(end.st_size - start.st_size, 16_384)
                log.seek(end.st_size - size)
                lines = log.read(size).decode("utf-8", errors="replace").splitlines()
        except OSError:
            return "(лог недоступен)"
        return "\n".join(lines[-n:]) or "(лог пуст)"

import json

from ely.providers import ROLES


class PublicModels(ModelsPlugin):
    @tool("List configured models for chat, code, fast routing and vision.")
    def model_roles(self) -> str:
        return json.dumps(
            {
                role: {
                    "model": model.name,
                    "protocol": model.protocol,
                    "context": model.ctx,
                }
                for role in ROLES
                for model in [self.cfg.roles.get(role, self.cfg.model)]
            },
            ensure_ascii=False,
        )
