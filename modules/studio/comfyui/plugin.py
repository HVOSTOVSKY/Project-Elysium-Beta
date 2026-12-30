"""Generate images with ComfyUI while sharing GPU memory."""

from __future__ import annotations

import contextvars
import json
import logging
import os
import random
import re
import select
import shlex
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPException
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, TypeGuard

from ely import hardware
from ely.core import quiet
from ely.core.creative import local_art
from ely.core.process import local_script_environment
from ely.core.refusal import CHILD_ART, minor_in_art
from ely.core.scope import current_scope
from ely.core.vram import managed_models
from ely.i18n import pack, profile_locale
from ely.kernel import Context, Manifest, Plugin, Risk, tool

_log = logging.getLogger("ely.comfyui.plugin")
_art: contextvars.ContextVar[tuple[object, Any] | None] = contextvars.ContextVar("comfy_art", default=None)

if TYPE_CHECKING:
    from ely.app import App

POLL_INTERVAL = 3.0
DEFAULT_TIMEOUT = 900
START_TIMEOUT = 300
MAX_STEPS = 50
COMFY_RESPONSE_LIMIT = 16 * 1024 * 1024

MEDIA_DELIVERY_WAIT = 180.0
ASPECTS = {
    "16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0, "2:1": 2.0,
    "3:2": 3 / 2, "2:3": 2 / 3, "4:5": 4 / 5,
}
RATIO_RE = re.compile(r"\((\d+(?:\.\d+)?)\)\s*$")

class ComfyUnavailable(ConnectionError):
    """The service is unreachable. Retrying with a different prompt will not help."""

class ComfyGraphRejected(RuntimeError):
    """ComfyUI accepted the connection but rejected the workflow."""

class _Rendered(NamedTuple):
    message: str
    files: list[str]


class _DrawAborted(RuntimeError):
    """A failed precondition after the language model may already have stopped."""


class ComfyPlugin(Plugin):
    manifest = Manifest(name="comfyui", version="0.2.0",
                        provides=["tool:imagine", "tool:comfy_status", "tool:comfy_control", "tool:comfy_restart"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log

        self.app: App | None = None

        self._draw_lock = threading.Lock()
        raw = getattr(ctx.cfg, "comfyui", None) or {}
        self.url = str(raw.get("url", "http://127.0.0.1:8188")).rstrip("/")
        self._lifecycle = threading.RLock()
        self._device = threading.local()
        self.workdir = os.path.expanduser(str(raw.get("workdir") or ""))
        base = Path(self.workdir) if self.workdir else Path.home() / "ComfyUI"
        self.workflow_path = Path(raw.get("workflow") or ctx.cfg.paths.home / "comfy-workflow.json").expanduser()
        self.output_dir = Path(raw.get("output_dir") or base / "output").expanduser()
        self.free_vram = bool(raw.get("free_vram", True))
        self.timeout = float(raw.get("timeout_sec", DEFAULT_TIMEOUT))

        self.command = raw.get("argv") or str(raw.get("command", ""))
        if isinstance(self.command, list):
            self.command = [os.path.expanduser(arg) if isinstance(arg, str) else arg
                            for arg in self.command]
        self.pid_file = Path(str(raw.get("pid_file", ""))).expanduser() if raw.get("pid_file") else None
        self.autostart = bool(raw.get("autostart", True))
        self.stop_after = bool(raw.get("stop_after", True))
        self.start_timeout = float(raw.get("start_timeout_sec", START_TIMEOUT))

        self.vram_needed_mb = int(raw.get("vram_needed_mb", 6000))
        self.vram_wait_sec = float(raw.get("vram_wait_sec", 120))
        self.logfile = ctx.cfg.paths.home / "comfyui.log"
        self.proc: subprocess.Popen | None = None
        self._starting = False
        self._launch_failed = False

        self.last_error = ""
        self.last_error_at = 0.0
        self.last_error_scope = ""
        self._invalid_model: str | None = None
        self.retry_cooldown = float(raw.get("retry_cooldown_sec", 600))

        self.last_success = ""
        self.last_success_images: list[str] = []
        self.last_success_at = 0.0
        self.last_success_scope = ""
        self.success_cooldown = float(raw.get("success_cooldown_sec", 300))

        self._gate_refused: dict[str, float] = {}
        self.gate_window = float(raw.get("prompting_gate_window_sec", 1800))
        self.client_id = f"elysium-{random.randint(1000, 9999)}"

    def health(self) -> tuple[bool, str]:
        state = self._health_state()
        return state in {"online", "idle"}, self._status_text(state)

    def _status_text(self, state: str) -> str:
        return pack(profile_locale(getattr(self.ctx, "cfg", None)))["comfy_health"][state]

    def _health_state(self) -> str:
        if self.ctx is None:
            return "disabled"
        probe = self._probe()
        if probe in {"online", "invalid", "unavailable"}:
            return probe
        if self._starting:
            return "starting"
        if self.process_running():
            return "unresponsive"
        if self._launch_failed or self.proc is not None:
            return "failed"
        if probe != "refused" or not self.autostart or not self.command:
            return "offline"
        try:
            endpoint = urllib.parse.urlsplit(self.url)
            if (endpoint.scheme not in {"http", "https"} or endpoint.port == 0
                    or endpoint.hostname not in {"127.0.0.1", "::1", "localhost"}):
                return "offline"
        except ValueError:
            return "configuration"
        if self._launch_argv() is None:
            return "offline"
        return "configuration" if self._launch_problem() else "idle"

    def alive(self) -> bool:
        return self._probe() == "online"

    def _probe(self) -> str:
        try:
            data = self._get("/system_stats", timeout=4)
        except (OSError, ValueError) as error:
            cause = error.__cause__ or error
            if isinstance(cause, urllib.error.HTTPError):
                return "unavailable" if cause.code == 429 or 500 <= cause.code < 600 else "invalid"
            if isinstance(cause, (HTTPException, ValueError)):
                return "invalid"
            if isinstance(getattr(cause, "reason", cause), ConnectionRefusedError):
                return "refused"
            return "offline"
        if not isinstance(data, dict) or not isinstance(data.get("system"), dict):
            return "invalid"
        # Health checks in another thread must not change the current draw's decision.
        devices = data.get("devices")
        primary = devices[0] if isinstance(devices, list) and devices else None
        self._device.cpu = isinstance(primary, dict) and primary.get("type") == "cpu"
        if isinstance(devices, list):
            return "online"
        if "devices" not in data and data["system"].get("comfyui_version"):
            return "online"
        return "invalid"

    def _get(self, path: str, timeout: float = 30):
        try:
            with urllib.request.urlopen(self.url + path, timeout=timeout) as r:
                raw = r.read(COMFY_RESPONSE_LIMIT + 1)
                if len(raw) > COMFY_RESPONSE_LIMIT:
                    raise ComfyUnavailable("ответ ComfyUI превысил 16 МБ")
                return json.loads(raw.decode("utf-8", "replace") or "{}")
        except (HTTPException, OSError) as error:
            raise ComfyUnavailable(str(error)) from error

    def _post(self, path: str, payload: dict, timeout: float = 30):
        req = urllib.request.Request(
            self.url + path, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read(COMFY_RESPONSE_LIMIT + 1)
                if len(raw) > COMFY_RESPONSE_LIMIT:
                    raise ComfyUnavailable("ответ ComfyUI превысил 16 МБ")
                return json.loads(raw.decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as error:

            detail = ""
            try:
                detail = error.read(801).decode("utf-8", "replace")[:800]
            except Exception as read_error:              # noqa: BLE001
                quiet.warn(_log, "plugin._post: %s", read_error)

                detail = f"(тело ответа не прочиталось: {read_error})"
            if error.code == 400:
                raise ComfyGraphRejected(
                    f"HTTP 400: это ошибка графа, а не промпта: {detail}") from None
            raise ComfyUnavailable(f"HTTP {error.code}: {detail}") from None
        except (HTTPException, OSError) as error:
            raise ComfyUnavailable(str(error)) from error

    def _launch_argv(self) -> list[str] | None:
        """Inspect simple legacy commands without evaluating shell expressions."""
        if isinstance(self.command, list):
            return self.command
        if not isinstance(self.command, str) or "\x00" in self.command:
            return []
        if os.name != "posix" or any(c in self.command for c in "|;&<>$`*?~\n"):
            return None
        try:
            args = shlex.split(self.command)
        except ValueError:
            return []
        if args and args[0] == "exec":
            args = args[1:]
        if args and "=" in args[0]:
            return None
        return args

    @staticmethod
    def _script_index(args: list[str]) -> int:
        index = 0 if Path(args[0]).name == "main.py" else 1
        while index < len(args) and args[index] in {"-u", "-B", "-s", "-I", "-E", "-O"}:
            index += 1
        return index

    def _cpu_launch(self) -> bool:
        """Check only script options, not interpreter flags or shell comments."""
        args = self._launch_argv()
        if not args or not args[0] or not all(isinstance(arg, str) and "\x00" not in arg for arg in args):
            return False
        index = self._script_index(args)
        if index >= len(args) or Path(args[index]).name != "main.py":
            return False
        for arg in args[index + 1:]:
            if arg == "--" or (isinstance(self.command, str) and arg.startswith("#")):
                break
            if arg == "--cpu":
                return True
        return False

    def _release_for_draw(self, running: bool) -> bool:
        if running:
            return self.free_vram and not getattr(self._device, "cpu", False)
        return self.free_vram and not self._cpu_launch()

    def _launch_problem(self) -> str:
        """Validate local paths before a model is asked to release its memory."""
        base = Path(self.workdir or ".")
        if not base.is_dir():
            return f"[comfyui] workdir — каталог недоступен: {base}"
        args = self._launch_argv()
        if args is not None:
            if not args or not args[0] or any(not isinstance(arg, str) or "\x00" in arg for arg in args):
                return "[comfyui] argv — неверный формат команды"
            executable = args[0]
            if os.path.dirname(executable):
                path = base / executable
                if not path.is_file() or not os.access(path, os.X_OK):
                    return f"[comfyui] argv — нет исполняемого файла: {path}"
            elif not shutil.which(executable):
                return f"[comfyui] argv — команда не найдена: {executable}"
            index = self._script_index(args)
            if index < len(args) and args[index].endswith(".py"):
                script = base / args[index]
                if not script.is_file():
                    return f"[comfyui] argv — скрипт не найден: {script}"
        return ""

    def start_comfy(self) -> tuple[bool, str]:
        with self._lifecycle:
            return self._start_comfy()

    def _start_comfy(self) -> tuple[bool, str]:
        if self.ctx is None:
            return False, "Плагин ComfyUI остановлен."
        probe = self._probe()
        if probe == "online":
            self._launch_failed = False
            return True, "уже работает"
        if probe != "refused":
            return False, self._status_text(probe)
        if self.process_running():
            return False, "процесс ComfyUI жив, но API не отвечает; перезапусти его"
        if not self.command:
            return False, "не задана команда запуска в секции [comfyui]"
        if problem := self._launch_problem():
            return False, problem
        self._starting = True
        self._launch_failed = True
        try:
            ok, report = self._launch_child()
            self._launch_failed = not ok
            return ok, report
        finally:
            self._starting = False

    def _launch_child(self) -> tuple[bool, str]:
        self.log.info("запускаю ComfyUI")
        try:
            with self.logfile.open("a", encoding="utf-8") as fh:
                fh.write(f"\n=== запуск {time.strftime('%d.%m %H:%M:%S')} ===\n")
                fh.flush()
                args = self._launch_argv()
                env = local_script_environment(args, self._script_index(args) if args else 0, self.workdir)
                env["PYTHONUNBUFFERED"] = "1"
                self.proc = subprocess.Popen(
                    self.command, shell=isinstance(self.command, str), cwd=self.workdir or None,
                    stdout=fh, stderr=subprocess.STDOUT, start_new_session=os.name == "posix",
                    env=env)
        except (ValueError, OSError) as exc:
            return False, f"Не удалось запустить ComfyUI: {exc}"

        deadline = time.monotonic() + self.start_timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                self.proc = None
                return False, f"ComfyUI упал при запуске:\n{self._log_tail()}"
            if self.alive():
                spent = int(self.start_timeout - (deadline - time.monotonic()))
                return True, f"ComfyUI поднялся за {spent} с"
            time.sleep(min(2, max(0, deadline - time.monotonic())))
        self._stop_child()
        return False, (f"ComfyUI не поднялся за {int(self.start_timeout)} с:\n"
                       f"{self._log_tail()}")

    def _stop_child(self) -> bool:
        """Reap the child directly. Only our own new session can receive group signals."""
        child = self.proc
        if child is None:
            return True
        for force in (False, True):
            if child.poll() is not None:
                break
            try:
                if os.name == "posix":
                    os.killpg(child.pid, signal.SIGKILL if force else signal.SIGTERM)
                elif force:
                    child.kill()
                else:
                    child.terminate()
                child.wait(timeout=5 if force else 15)
            except (subprocess.TimeoutExpired, ProcessLookupError):
                continue
            except OSError as exc:
                self.log.warning("Не удалось остановить ComfyUI: %s", exc)
                return False
        if child.poll() is None:
            return False
        self.proc = None
        return True

    def _external_pid(self) -> int | None:
        if not self.pid_file or os.name != "posix":
            return None
        try:
            if not self.pid_file.is_file():
                return None
            with self.pid_file.open("rb") as stream:
                raw = stream.read(65)
            if len(raw) > 64 or not raw.strip().isdigit():
                return None
            pid = int(raw)
        except (OSError, ValueError):
            return None
        if 1 < pid < 2**31 and pid not in (os.getpid(), os.getppid()):
            return pid
        return None

    def _matches_external(self, pid: int) -> bool:
        """A recycled PID alone cannot identify an external ComfyUI instance."""
        if not self.command or not self.workdir:
            return False
        proc = Path("/proc") / str(pid)
        root = Path(self.workdir)
        try:
            expected = (shlex.split(self.command) if isinstance(self.command, str)
                        else self.command)
            if not isinstance(expected, list) or len(expected) < 2:
                return False
            if expected[0] == "exec":
                expected = expected[1:]
            if len(expected) < 2 or not all(isinstance(item, str) for item in expected):
                return False
            if not (proc / "cwd").samefile(root):
                return False
            with (proc / "cmdline").open("rb") as stream:
                raw = stream.read(131073)
            if len(raw) > 131072 or not raw.endswith(b"\0"):
                return False
            actual = [os.fsdecode(item) for item in raw[:-1].split(b"\0")]
            if len(actual) != len(expected) or actual[2:] != expected[2:]:
                return False
            executable = (root / expected[0] if "/" in expected[0]
                          else shutil.which(expected[0]))
            main = root / "main.py"
            return bool(executable and (proc / "exe").samefile(executable)
                        and main.is_file() and main.samefile(root / expected[1])
                        and main.samefile(root / actual[1]))
        except (OSError, ValueError, RuntimeError):
            return False

    def _stop_external(self, pid: int) -> tuple[bool, str]:
        open_pid = getattr(os, "pidfd_open", None)
        send = getattr(signal, "pidfd_send_signal", None)
        if not open_pid or not send or not hasattr(select, "poll"):
            return False, "Останови внешний ComfyUI вручную. Нет поддержки pidfd."
        try:
            handle = open_pid(pid)
            try:
                if self._external_pid() != pid or not self._matches_external(pid):
                    return False, "PID не подтверждён. Проверь [comfyui] workdir и argv."
                poll = select.poll()
                poll.register(handle, select.POLLIN)
                send(handle, signal.SIGTERM)
                if not any(mask & select.POLLIN for _, mask in poll.poll(15000)):
                    return False, "Внешний процесс ComfyUI не подтвердил остановку"
            finally:
                os.close(handle)
        except ProcessLookupError:
            return True, "процесс ComfyUI уже завершился"
        except OSError as exc:
            return False, f"Не удалось остановить ComfyUI: {exc}"
        return True, "ComfyUI остановлен"

    def _stop_comfy(self) -> tuple[bool, str]:
        if self.proc is not None:
            if not self._stop_child():
                return False, "Не удалось подтвердить остановку ComfyUI"
            return True, "ComfyUI остановлен"
        pid = self._external_pid()
        if pid is None:
            return True, "нечего гасить"
        return self._stop_external(pid)

    def stop_comfy(self) -> str:
        with self._lifecycle:
            return self._stop_comfy()[1]

    def process_running(self) -> bool:
        child = self.proc
        if child is not None and child.poll() is None:
            return True
        pid = self._external_pid()
        return pid is not None and self._matches_external(pid)

    def _log_tail(self, n: int = 15) -> str:
        if not self.logfile.exists():
            return "(лог пуст)"
        return "\n".join(self.logfile.read_text(errors="replace").splitlines()[-n:])

    @staticmethod
    def _free_vram_mb() -> int | None:
        return hardware.nvidia_free_mb()

    def _wait_vram(self, need_mb: int, timeout: float = 120) -> bool:

        deadline = time.time() + timeout
        while time.time() < deadline:
            free = self._free_vram_mb()
            if free is None:
                return True
            if free >= need_mb:
                self.log.info("видеопамять свободна: %d МБ", free)
                return True
            time.sleep(2)
        self.log.warning("за %d с освободилось лишь %s МБ",
                         int(timeout), self._free_vram_mb())
        return False

    @tool("Restart the configured ComfyUI service. Check active jobs first.",
          risk=Risk.DANGER)
    def comfy_restart(self) -> str:
        with self._lifecycle:
            ok, message = self._stop_comfy()
            if not ok:
                return message
            if self.alive():
                return "ComfyUI продолжает отвечать. Перезапуск не выполнен."
            return self.start_comfy()[1]

    @tool("Start or stop ComfyUI using action start or stop.",
          risk=Risk.DANGER)
    def comfy_control(self, action: str) -> str:
        if action == "start":
            ok, msg = self.start_comfy()
            return msg
        if action == "stop":
            return self.stop_comfy()
        return "action бывает только 'start' или 'stop'"

    def validate(self, nodes: dict) -> list[str]:

        problems: list[str] = []

        fields = {"vae_name", "unet_name", "clip_name", "ckpt_name",
                  "lora_name", "control_net_name", "model_name",
                  "style_model_name", "upscale_model_name"}
        cache: dict[str, dict] = {}

        for nid, node in nodes.items():
            cls = node.get("class_type", "")
            for key, value in (node.get("inputs") or {}).items():
                if key not in fields or not isinstance(value, str):
                    continue
                if cls not in cache:
                    try:
                        cache[cls] = self._get(f"/object_info/{urllib.parse.quote(cls)}",
                                               timeout=20)
                    except Exception as fault:
                        quiet.warn(_log, "plugin.validate: %s", fault)
                        cache[cls] = {}
                info = (cache[cls].get(cls) or {}).get("input", {})
                options = None
                for group in ("required", "optional"):
                    spec = (info.get(group) or {}).get(key)
                    if isinstance(spec, list) and spec and isinstance(spec[0], list):
                        options = spec[0]
                        break
                if options is None or value in options:
                    continue
                near = [o for o in options
                        if o.split(".")[0].replace("_", "").lower()
                        in value.split(".")[0].replace("_", "").lower()
                        or value.split(".")[0].replace("_", "").lower()
                        in o.split(".")[0].replace("_", "").lower()]
                hint = f" Похоже на: {near[0]}." if near else ""
                problems.append(
                    f"узел {nid} ({cls}): «{value}» нет среди установленных."
                    f"{hint} Доступно: {', '.join(options[:6])}")
        return problems

    @tool("Check ComfyUI availability and current state.")
    def comfy_status(self) -> str:
        state = self._health_state()
        lines = [f"{self._status_text(state)} ({self.url})"]
        if self.workflow_path.exists():
            try:
                nodes = self._load_workflow()
                prompts = self._find_nodes(nodes, "CLIPTextEncode")
                lines.append(f"процесс: {self.workflow_path.name}, "
                             f"узлов {len(nodes)}, текстовых промптов {len(prompts)}")
            except Exception as e:
                lines.append(f"процесс не читается: {e}")
        else:
            lines.append(f"нет файла процесса: {self.workflow_path}\n"
                         f"экспортируй его в ComfyUI: Workflow → Export (API)")
        if self._release_for_draw(state == "online") and (models := self._models()):
            back = models.estimate(models.current or "fast")
            lines.append(f"перед генерацией выгружу модель, обратно подниму "
                         f"примерно за {int(back // 60)} мин" if back
                         else "перед генерацией выгружу модель")
        return "\n".join(lines)

    @tool("Create or edit an image from a prompt. Select a registered model, aspect or dimensions "
          "and seed as needed. Use from_last_image only for a requested edit. Keep denoise low to "
          "preserve identity. Use a mask to restrict the edit.",
          risk=Risk.SAFE, core=True)
    def imagine(self, prompt: str = "", negative: str = "", seed: int = 0,
                aspect: str = "", model: str = "", sampler: str = "",
                width: int = 0, height: int = 0, steps: int = 0,
                from_last_image: bool = False, denoise: float = 0.0,
                edit: bool = False, mask: str = "",
                hold: str = "", hold_strength: float = 0.0) -> str:

        if not edit:

            imagegen = self._imagegen()
            refuse = getattr(imagegen, "draw_refusal", None)
            if callable(refuse) and not from_last_image:
                refusal = refuse()
                if refusal:
                    return refusal
            gate = self._require_prompting()
            if gate is not None:
                return gate
        if edit and not prompt.strip():
            return ("для правки нужно указание: что именно поменять. "
                    "Коротко и повелительно, по-английски — "
                    "imagine(edit=True, prompt=\"remove the background\").")
        prepared = not prompt.strip()
        if prepared:
            plugin = self._imagegen()
            ready = getattr(plugin, "prepared_prompt", None)
            if callable(ready):
                prompt, ready_negative = ready()
                if prompt and not negative.strip():
                    negative = ready_negative
        if not prompt.strip():
            return ("нужен непустой промпт — либо назови его, либо сначала "
                    "позови image_prompting, и тогда imagine() возьмёт "
                    "готовый сам")

        wanted = model.strip()
        model = self._chosen_model(model)

        override = ""
        if wanted and model and model != wanted:
            override = (f"[модель из меню «{model}» важнее предложенной "
                        f"«{wanted}» — если нужна именно она, переключи "
                        f"модель в меню картинок]\n")

        framed = getattr(self._imagegen(), "frame_for", None)
        frame = framed(prompt) if callable(framed) else None
        if frame:
            prompt = frame["prompt"]
            negative = negative or frame["negative"]
            if not width and not height:
                width, height = frame["width"], frame["height"]
        # Imagine resolves its own prepared model. Keep the workflow default for fallback.
        render_model = "" if prepared and not wanted else model
        redirected = self._maybe_imagine(prompt, negative, seed, aspect,
                                        render_model, sampler, width, height, steps,
                                        from_last_image, denoise, edit, mask,
                                        hold, hold_strength)
        if redirected is not None:
            return redirected if edit else override + redirected

        if edit:
            return ("править по указанию умеет только движок Imagine, а "
                    "сейчас рисует ComfyUI. Либо переключи движок в меню "
                    "картинок, либо перерисуй по образцу: "
                    "imagine(from_last_image=True, denoise=…).")
        if mask:
            return ("инпейнт умеет только движок Imagine. Переключи его "
                    "в меню картинок и позови imagine с mask и "
                    "from_last_image.")
        if hold.strip():
            return ("удержание образца умеет только движок Imagine. "
                    "Переключи его в меню картинок и позови imagine "
                    "с from_last_image=True и hold=\"style\", "
                    "\"character\" или \"structure\".")
        preface = ""
        if from_last_image:
            self.log.warning("образец запрошен, но рисует ComfyUI — "
                             "он образец не принимает")
            preface = ("Оговорка: рисовал ComfyUI, а он образец не "
                       "принимает — картинка сделана по одному промпту, "
                       "сходства с присланной не жди.\n\n")

        if self._is_auto(model):
            self.log.info("«Авто» и ComfyUI несовместимы — беру чекпоинт "
                          "из comfy-workflow.json")
            model = ""

        if not self._draw_lock.acquire(timeout=1.0):
            return ("Сейчас уже иду рисовать по другому запросу. Дождись "
                    "конца — видеокарта одна, параллельно не выйдет.")

        try:
            vetted = getattr(self._imagegen(), "vet", None)
            notes: list[str] = []
            if callable(vetted):
                prompt, negative, notes = vetted(prompt, negative, model)

            child = minor_in_art(prompt)
            if child:
                return CHILD_ART.format(child)
            checked = ("[проверка промпта: " + "; ".join(notes) + "]\n") if notes else ""
            return override + preface + checked + self._imagine_locked(
                prompt, negative, seed, aspect,
                model, sampler, width, height, steps)
        finally:
            self._draw_lock.release()

    def _draw_backend(self):
        default = getattr(self._imagegen(), "default_backend", "comfy")
        ctx = self.ctx
        return ctx.store.user_setting("global", "draw_backend", default) if ctx else default

    def _chosen_model(self, asked: str) -> str:

        imagegen = self._imagegen()
        bundle = getattr(imagegen, "_active_chat_bundle", None)

        if (callable(bundle) and bundle()
                and self._draw_backend() == "imagine"):
            return imagegen._chosen_model(asked)[0]
        spoken = getattr(imagegen, "human_named_model", None)
        named = spoken() if callable(spoken) else ""
        if named:
            self.log.info("человек назвал модель «%s» — она важнее меню", named)
            return named
        ctx = self.ctx
        if ctx is None:
            return asked.strip()
        chosen = ""
        try:
            chosen = str(ctx.store.user_setting(
                current_scope(), "draw_model", "") or "").strip()
            if not chosen:
                chosen = str(ctx.store.user_setting(
                    "global", "draw_model", "") or "").strip()
        except Exception as error:
            self.log.warning("выбор модели не прочитался: %s", error)
        asked = asked.strip()
        if self._is_auto(chosen) and asked:
            self.log.info("меню на «авто» — беру предложенную «%s»", asked)
            return asked
        if chosen and asked and asked != chosen:
            self.log.info("модель из меню «%s» важнее предложенной «%s»",
                          chosen, asked)
        if not chosen and not asked and self._draw_backend() == "imagine":
            return getattr(imagegen, "default_checkpoint", "")
        return chosen or asked

    AUTO_MODEL = ("авто", "auto")

    def _is_auto(self, name: str) -> bool:
        return str(name or "").strip().lower() in self.AUTO_MODEL

    def imagine_art(self, imagegen: Any, **kwargs: Any) -> str:
        """Use the studio request only for this render on this instance."""
        token = _art.set((self, imagegen))
        try:
            return self.imagine(**kwargs)
        finally:
            _art.reset(token)

    def _prompting_attempted(self, scope: str) -> bool:
        if getattr(getattr(self, "app", None), "registry", None) is None:
            return True
        tried = getattr(self._imagegen(), "prompting_tried", None)
        return bool(tried(scope)) if callable(tried) else False

    def _require_prompting(self) -> str | None:
        if self._prompting_ready():
            return None

        now = time.time()
        scope = current_scope()
        refused_at = self._gate_refused.get(scope, 0.0)
        if refused_at and now - refused_at < self.gate_window:
            if self._prompting_attempted(scope):
                self.log.warning("ворота уступают: промпт готовили, не вышло")
                return None
            self.log.warning("ворота держат: промпт даже не пробовали готовить")
        for last_scope, last_time in list(self._gate_refused.items()):
            if now - last_time > self.gate_window * 2:
                self._gate_refused.pop(last_scope, None)
        self._gate_refused[scope] = time.time()
        return ("First call image_prompting(description=...) with the user's scene. "
                "It selects settings from the model registry and formats the prompt for "
                "the checkpoint. Then call imagine() without arguments to use the saved result.")

    def _prompting_ready(self) -> bool:
        if getattr(getattr(self, "app", None), "registry", None) is None:
            return True
        done = getattr(self._imagegen(), "prompting_done", None)
        return bool(done(current_scope())) if callable(done) else False

    def _maybe_imagine(self, prompt: str, negative: str, seed: int,
                       aspect: str, model: str = "", sampler: str = "",
                       width: int = 0, height: int = 0,
                       steps: int = 0, from_last_image: bool = False,
                       denoise: float = 0.0, edit: bool = False,
                       mask: str = "", hold: str = "",
                       hold_strength: float = 0.0) -> str | None:

        try:
            if not edit and self._draw_backend() != "imagine":
                return None
            plugin = self._imagegen()
            if plugin is None or not getattr(plugin, "registry", None) \
                    or not plugin.registry.entries:
                self.log.warning("выбран Imagine, но он не готов — рисую ComfyUI")
                return None
            if not width or not height:
                width, height = self._aspect_size(aspect)
            self.log.info("рисую движком Imagine, не ComfyUI")
            from ely.core.vision import photo_set
            sources = photo_set(getattr(getattr(self, "app", None), "registry", None), current_scope()) if edit else []
            ref = self._last_image() if from_last_image or edit or mask or hold else ""
            if any(not path or not Path(path).is_file() for path in sources):
                return "Набор фото неполный. Пришли его ещё раз одним альбомом."
            if sources and ref and ref not in sources:
                sources = []
            return plugin.imagine_draw(prompt=prompt, negative=negative,
                                       model=model, sampler=sampler,
                                       width=width, height=height, seed=seed,
                                       steps=steps,
                                       reference=ref,
                                       **({"references": sources} if sources else {}),
                                       denoise=denoise, edit=edit, mask=mask,
                                       hold=hold, hold_strength=hold_strength)
        except (NameError, AttributeError, TypeError) as error:

            self.log.exception("Imagine сломан, а не занят: %s", error)
            return None
        except Exception as error:
            self.log.warning("Imagine не справился (%s) — рисую ComfyUI", error)
            return None

    def _last_image(self) -> str:

        registry = getattr(getattr(self, "app", None), "registry", None)
        channel = registry.channels.get("telegram") if registry else None
        images = (getattr(channel, "last_image", {}) or {}) if channel is not None else {}
        chat_id = None
        scope = current_scope()
        if scope.startswith("tg:"):
            try:
                chat_id = int(scope.split(":", 1)[1])
            except (ValueError, IndexError):
                chat_id = None
        if (not scope or scope.startswith("cron:")) and channel is not None:

            chat_id = getattr(channel, "current_chat", None)
        path = images.get(chat_id, "") if chat_id is not None else ""
        from ely.core.vision import current_photos, photo_set
        selected = current_photos(registry, scope)
        if selected is not None:
            return selected[-1] if selected and Path(selected[-1]).is_file() else ""
        sources = photo_set(registry, scope)
        if sources:
            path = sources[-1]
        sent = str(path) if path and Path(path).exists() else ""

        drawn = ""
        imagegen = self._imagegen()
        if imagegen is not None and hasattr(imagegen, "last_drawn"):
            drawn = imagegen.last_drawn(scope)
        both = [p for p in (sent, drawn) if p]
        return max(both, key=lambda p: Path(p).stat().st_mtime) if both else ""

    def _inject_model(self, nodes: dict, model: str) -> tuple[str, str]:

        entry = self._registry_entry(model)
        if entry is None:
            return "", (f"Не нашла модель «{model}» в реестре картинок. "
                        f"Посмотри каталог: image_registry без аргументов.")
        title = entry.title or entry.name
        if entry.name.lower().endswith(".gguf"):
            return "", f"Для «{title}» выбери движок Imagine в разделе «Изображения»."
        unified = self._family_is_unified(entry.base)

        sampler_id = self._sampler_id(nodes)
        if sampler_id is None:
            return "", ("В процессе не нашёлся семплер (узел со входами "
                        "positive/negative/latent) — переключить модель не могу.")

        want = "CheckpointLoaderSimple" if unified else "UNETLoader"
        switched = self._switch_towards(
            nodes, nodes[sampler_id]["inputs"].get("model"), want)
        if not switched:
            direct = self._loader_of(nodes, nodes[sampler_id]["inputs"].get("model"))
            if direct is None or nodes[direct].get("class_type") != want:
                kind = ("самодостаточную модель одним файлом"
                        if unified else "голый UNet с отдельными VAE и энкодером")
                return "", (
                    f"Процесс {self.workflow_path.name} не умеет грузить "
                    f"{kind}, а «{title}» [{entry.base}] именно такая. "
                    f"Модель я не трогала.\n\n"
                    f"Либо выбери модель того же вида, что уже собран в "
                    f"процессе, либо переключись на движок Imagine "
                    f"(/menu → Картинки → Imagine): он собирает загрузку сам, "
                    f"без графа.")

        for slot_node, slot in self._text_and_vae_slots(nodes, sampler_id):
            self._switch_towards(nodes, slot_node.get(slot),
                                 want, also_clip=not unified)

        if not unified:
            trouble = self._encoder_mismatch(nodes, sampler_id, entry, title)
            if trouble:
                return "", trouble

        loader = self._loader_of(nodes, nodes[sampler_id]["inputs"].get("model"))
        if loader is None:
            return "", ("Не нашла загрузчик модели в процессе после "
                        "переключения — рисовать не берусь.")
        field = "ckpt_name" if unified else "unet_name"
        inputs = nodes[loader].setdefault("inputs", {})
        if field not in inputs:
            return "", (f"У узла {loader} ({nodes[loader].get('class_type')}) "
                        f"нет поля {field} — процесс собран иначе, чем я умею.")
        inputs[field] = Path(entry.path).name or entry.name
        return title, ""

    def _encoder_mismatch(self, nodes: dict, sampler_id: str, entry,
                          title: str) -> str:

        parts = import_module(".parts", type(entry).__module__.rpartition(".")[0])
        recipe = parts.FAMILY_PARTS.get(parts.family(entry.base)) or {}
        if recipe.get("unsupported"):
            return (f"«{title}» [{entry.base}] не рисуется этим путём: "
                    f"{recipe['unsupported']}. Модель я не трогала.")
        wanted = [str(recipe.get(key, "")) for key in ("text", "text_alt")]
        wanted = [w for w in wanted if w]
        if not wanted:
            return ""
        installed = self._active_clip_name(nodes, sampler_id)
        if not installed:
            return ""
        stem = installed.split(".")[0].lower()
        if any(w.lower() in stem or stem in w.lower() for w in wanted):
            return ""
        return (f"Процесс {self.workflow_path.name} рисует энкодером "
                f"«{installed}», а «{title}» [{entry.base}] нужен "
                f"«{wanted[0]}». С чужим энкодером выйдет не картинка, а "
                f"бессмыслица, поэтому не берусь. Модель я не трогала.\n\n"
                f"Что можно сделать: выбрать модель того же семейства, что "
                f"уже собрано в процессе, поправить процесс в ComfyUI под это "
                f"семейство или переключиться на движок Imagine "
                f"(/menu → Картинки → Imagine) — он собирает загрузку сам.")

    def _active_clip_name(self, nodes: dict, sampler_id: str) -> str:
        """Return the encoder filename on the active branch."""
        for slot in ("positive", "negative"):
            node = self._resolve(nodes, nodes[sampler_id]["inputs"].get(slot))
            if node is None:
                continue
            loader = self._clip_loader_of(nodes, (node.get("inputs") or {}).get("clip"))
            if loader:
                return str((nodes[loader].get("inputs") or {}).get("clip_name") or "")
        return ""

    def _clip_loader_of(self, nodes: dict, ref, depth: int = 0) -> str | None:
        """Follow switches to find the encoder loader on the active branch."""
        if depth > 8 or not isinstance(ref, list) or not ref:
            return None
        nid = str(ref[0])
        node = nodes.get(nid)
        if node is None:
            return None
        inputs = node.get("inputs") or {}
        if "clip_name" in inputs:
            return nid
        if "on_true" in inputs and "on_false" in inputs:
            chosen = inputs.get("on_true") if inputs.get("switch") \
                else inputs.get("on_false")
            return self._clip_loader_of(nodes, chosen, depth + 1)
        for value in inputs.values():
            if isinstance(value, list):
                if found := self._clip_loader_of(nodes, value, depth + 1):
                    return found
        return None

    def _imagegen(self):
        bound = _art.get()
        if bound is not None and bound[0] is self:
            return bound[1]
        app = getattr(self, "app", None)
        entry = app.registry.plugins.get("imagegen") if app else None
        instance: Any = entry.instance if entry else None
        return instance

    def _registry_entry(self, model: str):
        """Find a named entry in the imagegen registry."""
        imagegen = self._imagegen()
        registry = getattr(imagegen, "registry", None)
        if registry is None or not registry.entries:
            return None
        choose = import_module(".choose", type(registry).__module__.rpartition(".")[0])
        return choose._find(registry, model, ("checkpoints", "diffusion_models"))

    @staticmethod
    def _static_source(nodes: dict, ref: object) -> str:
        """Follow only literal switches. Computed routes need the server's execution context."""
        for _ in range(10):
            if not isinstance(ref, list) or len(ref) != 2 or ref[1] != 0:
                break
            key = str(ref[0])
            node = nodes.get(key)
            if not node:
                break
            if node.get("class_type") != "LazySwitchKJ":
                return key
            inputs = node.get("inputs") or {}
            switch = inputs.get("switch")
            if not isinstance(switch, bool):
                break
            ref = inputs.get("on_true" if switch else "on_false")
        return ""

    def _compatible_defaults(self, nodes: dict, sampler: str, available: set[str], registry) -> list[str]:
        source = self._static_source
        slots = nodes[sampler]["inputs"]
        encoders = set()
        for side in ("positive", "negative"):
            text = nodes.get(source(nodes, slots.get(side)), {})
            encoders.add(source(nodes, text.get("inputs", {}).get("clip")))
        if len(encoders) != 1:
            return []
        clip = nodes.get(encoders.pop(), {})
        if clip.get("class_type") != "CLIPLoader":
            return []
        decoders = self._find_nodes(nodes, "VAEDecode")
        if len(decoders) != 1:
            return []
        decode = nodes[decoders[0]]["inputs"]
        if source(nodes, decode.get("samples")) != sampler:
            return []
        vae = nodes.get(source(nodes, decode.get("vae")), {})
        if vae.get("class_type") != "VAELoader":
            return []
        encoder = Path(str(clip["inputs"].get("clip_name", ""))).stem.casefold()
        decoder = Path(str(vae["inputs"].get("vae_name", ""))).stem.casefold()
        package = type(registry).__module__.rpartition(".")[0]
        parts = import_module(".parts", package)
        engine = import_module(".engine", package)
        clip_type = str(clip["inputs"].get("type", "")).upper()
        choices: list[str] = []
        for entry in registry.models():
            if entry.kind != "diffusion_models" or entry.nsfw:
                continue
            path = Path(entry.path)
            if path.suffix.lower() != ".safetensors" or not path.is_file():
                continue
            family = parts.family(entry.base)
            if engine._CLIP_TYPES.get(family) != clip_type:
                continue
            recipe = parts.FAMILY_PARTS.get(family, {})
            if recipe.get("unsupported") or not recipe.get("vae"):
                continue
            if not decoder.startswith(recipe["vae"].casefold()):
                continue
            texts = [recipe.get(field) for field in ("text", "text_alt")]
            if not any(t and encoder.startswith(t.casefold()) for t in texts):
                continue
            choices.extend(name for name in available if isinstance(name, str)
                           and path.as_posix().endswith("/" + name.replace("\\", "/")))
        return sorted(set(choices))

    def _validate_draw(self, nodes: dict, model: str) -> tuple[list[str], str]:
        """Repair a missing workflow default only for an unambiguous local match."""
        problems = self.validate(nodes)
        if not problems or model:
            return problems, ""
        registry = getattr(self._imagegen(), "registry", None)
        sampler = self._sampler_id(nodes)
        if not registry or not sampler:
            return problems, ""
        loader = nodes.get(self._static_source(nodes, nodes[sampler]["inputs"].get("model")), {})
        if loader.get("class_type") != "UNETLoader":
            return problems, ""
        inputs = loader["inputs"]
        name = inputs.get("unet_name")
        if not isinstance(name, str):
            return problems, ""
        try:
            if urllib.parse.urlsplit(self.url).hostname not in {"127.0.0.1", "::1", "localhost"}:
                return problems, ""
            info = self._get("/object_info/UNETLoader", timeout=10)
            options = info["UNETLoader"]["input"]["required"]["unet_name"][0]
            if not isinstance(options, list) or name in options:
                return problems, ""
            choices = self._compatible_defaults(nodes, sampler, set(options), registry)
        except (ImportError, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            self.log.warning("ComfyUI model selection: %s", exc)
            return problems, ""
        if len(choices) != 1:
            if choices:
                problems.insert(0, self._status_text("choose").format(models=", ".join(choices[:6])))
            return problems, ""
        inputs["unet_name"] = choices[0]
        if self.validate(nodes):
            inputs["unet_name"] = name
            return problems, ""
        return [], choices[0]

    @staticmethod
    def _family_is_unified(base: str) -> bool:

        return str(base).strip() in ("Pony", "SDXL 1.0", "Illustrious", "SD 1.5")

    @staticmethod
    def _sampler_id(nodes: dict) -> str | None:
        for nid, node in nodes.items():
            inputs = node.get("inputs", {})
            if "positive" in inputs and "negative" in inputs and any(
                    k in inputs for k in ("latent_image", "latent", "samples")):
                return nid
        return None

    def _text_and_vae_slots(self, nodes: dict, sampler_id: str) -> list:
        """List other inputs that lead to loaders, including text CLIP and decoder VAE inputs."""
        out = []
        for slot in ("positive", "negative"):
            ref = nodes[sampler_id]["inputs"].get(slot)
            node = self._resolve(nodes, ref)
            if node is not None and "clip" in (node.get("inputs") or {}):
                out.append((node["inputs"], "clip"))
        for node in nodes.values():
            inputs = node.get("inputs") or {}
            if node.get("class_type") == "VAEDecode" and "vae" in inputs:
                out.append((inputs, "vae"))
        return out

    def _resolve(self, nodes: dict, ref, depth: int = 0) -> dict | None:
        """Resolve the linked node, following style nodes upstream."""
        if depth > 8 or not isinstance(ref, list) or not ref:
            return None
        node = nodes.get(str(ref[0]))
        if node is None:
            return None
        if "clip" in (node.get("inputs") or {}):
            return node
        for value in (node.get("inputs") or {}).values():
            if isinstance(value, list):
                if found := self._resolve(nodes, value, depth + 1):
                    return found
        return node

    def _switch_towards(self, nodes: dict, ref, want: str,
                        also_clip: bool = False, depth: int = 0) -> bool:

        if depth > 8 or not isinstance(ref, list) or not ref:
            return False
        node = nodes.get(str(ref[0]))
        if node is None:
            return False
        inputs = node.setdefault("inputs", {})
        if "on_true" not in inputs or "on_false" not in inputs:
            return False
        for value, flag in ((inputs.get("on_true"), True),
                            (inputs.get("on_false"), False)):
            if self._reaches(nodes, value, want):
                inputs["switch"] = flag

                self._switch_towards(nodes, value, want, also_clip, depth + 1)
                return True
        return False

    def _reaches(self, nodes: dict, ref, want: str, depth: int = 0) -> bool:
        """Check whether a link reaches the requested class through any switches."""
        if depth > 8 or not isinstance(ref, list) or not ref:
            return False
        node = nodes.get(str(ref[0]))
        if node is None:
            return False
        if node.get("class_type") == want:
            return True
        for value in (node.get("inputs") or {}).values():
            if isinstance(value, list) and self._reaches(nodes, value, want,
                                                         depth + 1):
                return True
        return False

    def _loader_of(self, nodes: dict, ref, depth: int = 0) -> str | None:

        if depth > 8 or not isinstance(ref, list) or not ref:
            return None
        nid = str(ref[0])
        node = nodes.get(nid)
        if node is None:
            return None
        inputs = node.get("inputs") or {}
        if any(k in inputs for k in ("ckpt_name", "unet_name")):
            return nid
        if "on_true" in inputs and "on_false" in inputs:
            chosen = inputs.get("on_true") if inputs.get("switch") \
                else inputs.get("on_false")
            return self._loader_of(nodes, chosen, depth + 1)
        for value in inputs.values():
            if isinstance(value, list):
                if found := self._loader_of(nodes, value, depth + 1):
                    return found
        return None

    def _aspect_size(self, aspect: str) -> tuple[int, int]:

        from ely.core.scope import current_scope

        chosen = aspect.strip()
        ctx = self.ctx
        if not chosen and ctx is not None:
            try:
                own = ctx.store.user_setting(current_scope(), "draw_aspect", None)
                shared = ctx.store.user_setting("global", "draw_aspect", None)
                chosen = str(own or shared or "авто")
            except Exception as error:
                self.log.warning("формат не прочитался: %s", error)
                chosen = "авто"
        self.log.info("формат картинки: %s", chosen)
        table = {"1:1": (1024, 1024), "16:9": (1344, 768), "9:16": (768, 1344),
                 "2:1": (1408, 704), "3:2": (1216, 832), "2:3": (832, 1216),
                 "4:5": (896, 1152)}
        return table.get(chosen.replace("x", ":"), (0, 0))

    def studio_draw(self, prompt: str, negative: str = "", seed: int = 0,
                    model: str = "", width: int = 0, height: int = 0,
                    steps: int = 0) -> str:

        if not self._draw_lock.acquire(timeout=1.0):
            return "ComfyUI уже рисует — дождись конца."
        try:
            vetted = getattr(self._imagegen(), "vet", None)
            if callable(vetted):
                prompt, negative, _notes = vetted(prompt, negative, model)
            child = minor_in_art(prompt)
            if child:
                return CHILD_ART.format(child)
            if getattr(self, "last_success_scope", "") == current_scope():
                self.last_success = ""
            return self._imagine_locked(prompt, negative, seed, "", model, "",
                                        width, height, steps)
        finally:
            self._draw_lock.release()

    def _imagine_locked(self, prompt: str, negative: str, seed: int,
                        aspect: str, model: str = "", sampler: str = "",
                        width: int = 0, height: int = 0,
                        steps: int = 0) -> str:

        outcome = self._draw_with_model(prompt, negative, seed, aspect, model,
                                        sampler, width, height, steps)
        message = outcome.message if isinstance(outcome, _Rendered) else outcome
        # Only validated outputs may become attachments in the studio or chat.
        message = message.replace("MEDIA:", "MEDIA — ")
        message = re.sub(r"(?m)^файл: ", "файл — ", message)
        if isinstance(outcome, _Rendered):
            return "\n".join([message, *(f"MEDIA:{path}" for path in outcome.files)])
        return message

    def _draw_with_model(self, prompt: str, negative: str, seed: int, aspect: str,
                         model: str, sampler: str, width: int, height: int,
                         steps: int) -> str | _Rendered:
        ctx = self.ctx
        if ctx is None:
            return "Плагин ComfyUI остановлен."
        chosen = str(ctx.store.user_setting(
            current_scope(), "draw_aspect", "") or "").strip()
        if chosen:
            if aspect.strip() and aspect.strip() != chosen:
                self.log.info("формат из меню %s важнее предложенного %s",
                              chosen, aspect.strip())
            aspect = chosen
        else:
            aspect = aspect.strip() or "1:1"

        if aspect == "авто":
            aspect = "1:1"
        if aspect not in ASPECTS:
            return (f"неизвестный формат {aspect!r}; допустимы: "
                    f"{', '.join(ASPECTS)}")

        scope = current_scope()
        if (not local_art.get() and self.last_success and
                getattr(self, "last_success_scope", "") == scope and
                time.time() - self.last_success_at < self.success_cooldown):
            delivered = 0
            if self.last_success_images:
                event = ctx.bus.emit(
                    "media.ready", paths=self.last_success_images,
                    source="imagine-repeat", force=True,

                    scope=current_scope(),
                    hook_timeout=MEDIA_DELIVERY_WAIT)
                delivered = int(event.get("delivered", 0))
            delivery = (
                "Предыдущее изображение отправлено пользователю повторно."
                if delivered else
                "Предыдущее изображение было передано каналу для повторной "
                "отправки, но подтверждения доставки нет.")
            return (f"НОВАЯ картинка не создавалась: защита от повтора остановила "
                    f"генерацию. {delivery} Не оценивай это как новый результат "
                    f"и прямо скажи, что новой генерации не было. Для новой "
                    f"картинки нужен отдельный новый запрос пользователя.")
        workflow_path = getattr(self, "workflow_path", None)
        if workflow_path is None or not workflow_path.exists():
            return (f"ОШИБКА: нет файла процесса {workflow_path or 'не настроен'}. "
                    f"В ComfyUI: Workflow → Export (API), сохранить сюда.")

        probe = self._probe()
        if probe not in {"online", "refused"}:
            return self._status_text(probe)
        running = probe == "online"
        if not running and self.process_running():
            return (f"Генератор недоступен: процесс ComfyUI жив, но {self.url} "
                    "не отвечает. Промпт здесь ни при чём — перезапусти ComfyUI.")
        if not running and not (self.autostart and self.command):
            return (f"ComfyUI не отвечает на {self.url}, а автозапуск не настроен "
                    f"([comfyui] command). Модель я трогать не стала.")
        if not running and (problem := self._launch_problem()):
            return problem
        try:
            nodes = self._load_workflow()
        except Exception as e:
            quiet.warn(_log, "plugin._imagine_locked: %s", e)
            return f"ОШИБКА в файле процесса: {e}"

        if self._is_auto(model):
            model = ""
        if model:
            picked, trouble = self._inject_model(nodes, model)
            if trouble:
                return trouble
            self.log.info("процесс переключён на «%s»", picked)

        self._omit_inactive_loaders(nodes)
        if (self.last_error and
                getattr(self, "last_error_scope", "") == scope and
                (self._invalid_model is None or self._invalid_model == model) and
                time.time() - self.last_error_at < self.retry_cooldown):
            return (f"Не берусь повторять: прошлая попытка сорвалась по той же "
                    f"причине, а каждая стоит выгрузки модели.\n{self.last_error}\n\n"
                    f"Скажи об этом пользователю и предложи починить процесс. "
                    f"Когда исправит — попробуем снова.")

        self._invalid_model = None
        problems, fallback = self._validate_draw(nodes, model) if running else ([], "")
        if problems:
            self._invalid_model = model
            self.last_error = "Процесс ссылается на то, чего нет:\n" + \
                    "\n".join(f"  — {p}" for p in problems)
            self.last_error_at = time.time()
            self.last_error_scope = scope
            return (f"{self.last_error}\n\nМодель я не трогала. "
                    f"Поправь имена в {self.workflow_path} или переэкспортируй "
                    f"процесс из ComfyUI.")

        models = self._models() if self._release_for_draw(running) else None

        profile = ""
        if models:
            profile = getattr(models, "current", "") or (
                models.default_profile() if hasattr(models, "default_profile") else "")
        freed = False
        started_child = None
        result = ""
        started = time.time()
        back = models.estimate(profile) if models and profile else 0.0
        images: list[str] = []

        stages: dict[str, float] = {"начало": started}

        delivery_box: dict[str, Any] = {}
        delivery_thread: threading.Thread | None = None

        try:

            if models and models.alive():
                eta = (f" Подъём обратно обычно занимает около "
                       f"{max(1, int(back / 60))} мин." if back else "")
                self._progress(
                    f"Выгружаю языковую модель и начинаю рисовать.{eta} "
                    f"После генерации профиль «{profile or 'по умолчанию'}» "
                    f"поднимется автоматически.")
                self.log.info("выгружаю модель ради ComfyUI")

                freed = True
                stop_msg = (models.release_vram("рисование в ComfyUI")
                            if hasattr(models, "release_vram") else models.model_stop())
                stages["модель выгружена"] = time.time()
                self._progress("Языковая модель выгружена. Рисую в ComfyUI.")

                if not self._wait_vram(self.vram_needed_mb, self.vram_wait_sec):

                    free = self._free_vram_mb()
                    self.last_error = (
                        f"Видеопамять не освободилась: свободно {free} МБ, "
                        f"нужно {self.vram_needed_mb}. Остановка модели "
                        f"сказала: «{stop_msg}». Похоже, её держит чужой "
                        f"процесс — проверь: nvidia-smi, ss -ltnp | grep 8000.")
                    self.last_error_at = time.time()
                    self.last_error_scope = scope
                    raise _DrawAborted(
                        f"{self.last_error}\n\nГенерацию не запускала — "
                        "она бы упала с out of memory.")
                stages["видеопамять свободна"] = time.time()

            if not running:
                with self._lifecycle:
                    previous = self.proc
                    ok, msg = self.start_comfy()
                    if not ok:
                        raise _DrawAborted(f"ComfyUI не запустился: {msg}")
                    if self.proc is not previous:
                        started_child = self.proc
                stages["ComfyUI поднят"] = time.time()

                problems, fallback = self._validate_draw(nodes, model)
                if problems:
                    self._invalid_model = model
                    self.last_error = "Процесс ссылается на то, чего нет:\n" + \
                        "\n".join(f"  — {p}" for p in problems)
                    self.last_error_at = time.time()
                    self.last_error_scope = scope
                    raise _DrawAborted(self.last_error)

            if fallback:
                self.log.info("ComfyUI workflow model: %s", fallback)
            outcome = self._run(prompt, negative, seed, aspect, nodes,
                                width, height, steps, sampler)
            if isinstance(outcome, _Rendered):
                result, images = outcome
                stages["нарисовано"] = time.time()
            else:
                result = outcome
            if images and not local_art.get():
                worker = threading.Thread(
                    target=contextvars.copy_context().run,
                    args=(self._deliver_async, images.copy(), scope, delivery_box),
                    daemon=True, name="imagine-delivery")
                try:
                    worker.start()
                except RuntimeError as error:
                    self.log.warning("Фоновая доставка недоступна: %s", error)
                else:
                    delivery_thread = worker
            self.last_error = "" if images else result
            self.last_error_at = time.time() if self.last_error else 0.0
            self.last_error_scope = scope if self.last_error else ""
        except _DrawAborted as error:
            result = str(error)
        except ComfyGraphRejected as error:
            result = ("ComfyUI отверг граф (HTTP 400):\n" + str(error)[:2000] +
                      "\nПереписывать текстовый промпт не поможет — исправь workflow.")
            self.last_error, self.last_error_at = result, time.time()
            self.last_error_scope = scope
        except ComfyUnavailable as error:
            result = (f"Генератор недоступен: {error}. Промпт не меняй и не "
                      "запускай повторно; сначала перезапусти ComfyUI.")
            self.last_error, self.last_error_at = result, time.time()
            self.last_error_scope = scope
        except Exception as error:
            self.log.exception("генерация упала")
            result = f"ОШИБКА генерации: {error}"
            self.last_error, self.last_error_at = result, time.time()
            self.last_error_scope = scope
        finally:

            if started_child is not None and self.stop_after:
                try:
                    stopped = False
                    with self._lifecycle:
                        if self.proc is started_child:
                            self.log.info("гашу ComfyUI, чтобы вернуть видеопамять")
                            if not self._stop_child():
                                raise RuntimeError("процесс не завершился")
                            stopped = True
                    if stopped:
                        time.sleep(3)
                        stages["ComfyUI погашен"] = time.time()
                except Exception as error:
                    self.log.warning("Не удалось остановить ComfyUI: %s", error)
                    result += "\n⚠️ Не удалось подтвердить остановку ComfyUI."

            if freed and models and profile:
                eta = (f", это обычно занимает около {max(1, int(back / 60))} мин"
                       if back else "")
                self._progress(f"Генерация закончилась. Поднимаю модель «{profile}»{eta}.")
                self.log.info("возвращаю модель %s", profile)
                try:
                    ok, msg, secs = models.swap_to(profile)
                except Exception as error:
                    ok, msg, secs = False, str(error), 0.0
                    self.log.exception("не удалось вернуть модель %s", profile)
                if ok:
                    stages["модель поднята"] = time.time()
                    self._progress(
                        f"Модель «{profile}» снова отвечает; подъём занял "
                        f"{int(secs)} с.")
                else:
                    result = (f"{result}\n\n⚠️ Модель не поднялась обратно: {msg}. "
                              f"Подними вручную: /menu → Модель")
                    self._progress(
                        f"Не смогла поднять модель «{profile}»: {msg}. "
                        f"Ручной запасной путь: /model {profile}.")

        if fallback:
            model = fallback
            result = self._status_text("fallback").format(model=model) + "\n" + result
        if images and local_art.get():
            self._write_stages(stages, model, steps, width, height, aspect)
            return _Rendered(result, images)
        if images:
            if delivery_thread is None:
                self._deliver_async(images.copy(), scope, delivery_box)
            else:
                delivery_thread.join(MEDIA_DELIVERY_WAIT)
            if delivery_box.get("delivered"):
                stages["доставлено"] = time.time()
            self.last_success = ", ".join(Path(path).name for path in images)
            self.last_success_images = images
            self.last_success_at = time.time()
            self.last_success_scope = scope
            delivered = int(delivery_box.get("delivered", 0))
            result += ("\nКартинки отправлены пользователю, повторять не надо."
                       if delivered else
                       "\nКартинки переданы каналу, но подтверждения доставки нет.")

        spent = int(time.time() - started)
        self._write_stages(stages, model, steps, width, height, aspect)
        result = f"{result}\n(всего {spent // 60} мин {spent % 60} с)"
        return _Rendered(result, images) if images else result

    def _deliver_async(self, paths: list[str], scope: str,
                       box: dict[str, Any]) -> None:

        ctx = self.ctx
        if ctx is None:
            box["delivered"] = 0
            return
        try:
            event = ctx.bus.emit("media.ready", paths=paths, source="imagine",
                                 scope=scope, hook_timeout=MEDIA_DELIVERY_WAIT)
            box["delivered"] = int(event.get("delivered", 0))
        except Exception as error:                       # noqa: BLE001
            self.log.warning("доставка картинки не вышла: %s", error)
            box["delivered"] = 0

    def _write_stages(self, stages: dict[str, float], model: str, steps: int,
                      width: int, height: int, aspect: str) -> None:

        marks = sorted(stages.items(), key=lambda kv: kv[1])
        spans = {name: round(at - prev_at, 1)
                 for (_, prev_at), (name, at) in zip(marks, marks[1:],
                                                      strict=False)}
        line = {"at": round(stages["начало"]), "всего":
                round(time.time() - stages["начало"], 1), "этапы": spans,
                "модель": model or "по умолчанию", "шаги": steps,
                "размер": f"{width}x{height}" if width else aspect}
        self.log.info("imagine по этапам: %s",
                      json.dumps(spans, ensure_ascii=False))
        home = getattr(getattr(getattr(self.ctx, "cfg", None), "paths", None),
                       "home", None)
        if home is None:
            return
        try:
            path = Path(home) / "imagine_timing.jsonl"
            with path.open("a", encoding="utf-8") as out:
                out.write(json.dumps(line, ensure_ascii=False) + "\n")
        except OSError as error:
            self.log.warning("этапы рисования не записались: %s", error)

    def _progress(self, text: str) -> None:
        ctx = self.ctx
        if ctx is not None and not local_art.get():
            try:
                ctx.bus.emit("comfy.progress", scope=current_scope(), text=text)
            except Exception as error:
                self.log.warning("Уведомление ComfyUI не доставлено: %s", error)

    def _run(self, prompt: str, negative: str, seed: int, aspect: str,
             nodes: dict | None = None, width: int = 0, height: int = 0,
             steps: int = 0, sampler: str = "") -> str | _Rendered:
        nodes = nodes if nodes is not None else self._load_workflow()
        report = self._inject(nodes, prompt, negative, seed, aspect,
                              width, height, steps, sampler)
        self.log.info("подстановка: %s", report)

        try:
            answer = self._post("/prompt", {"prompt": nodes, "client_id": self.client_id})
        except (ValueError, RecursionError):
            answer = None
        prompt_id = answer.get("prompt_id") if isinstance(answer, dict) else None
        if not isinstance(prompt_id, str) or not prompt_id.strip():
            return "ComfyUI не вернул prompt_id. Проверь очередь перед повторной отправкой."
        self.log.info("задача ComfyUI %s поставлена", prompt_id)
        endpoint = "/history/" + urllib.parse.quote(prompt_id, safe="")
        deadline = time.monotonic() + self.timeout
        failures = 0
        while time.monotonic() < deadline:
            time.sleep(POLL_INTERVAL)
            try:
                history = self._get(endpoint, timeout=15)
                entry = history.get(prompt_id, {}) if isinstance(history, dict) else None
                if not isinstance(entry, dict):
                    raise ValueError("неверная запись истории")
                status = entry["status"] if entry.get("status") is not None else {}
                if not isinstance(status, dict) or not isinstance(status.get("completed", False), bool):
                    raise ValueError("неверный формат истории")
            except (ComfyUnavailable, ValueError, RecursionError) as error:
                failures += 1
                if failures >= 3:
                    raise ComfyUnavailable(f"ComfyUI не вернул историю задачи {prompt_id}: {error}") from error
                continue
            failures = 0
            if status.get("status_str") == "error":
                return f"ComfyUI сообщил об ошибке: {self._error_of(entry)}"
            if status.get("completed") is False:
                continue
            images = self._images_of(entry)
            if images:

                lines = [f"готово, картинок {len(images)}"]
                if warning := report.get("предупреждение"):
                    lines.append(f"ВНИМАНИЕ: {warning}")
                return _Rendered("\n".join(lines), images)
            if status.get("completed"):
                return "ComfyUI отчитался о завершении, но картинок не отдал"
        return f"ComfyUI не уложился в {int(self.timeout / 60)} мин"

    def _images_of(self, entry: dict) -> list[str]:
        outputs = entry.get("outputs")
        if not isinstance(outputs, dict):
            return []
        try:
            root = self.output_dir.expanduser().resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            return []
        out: dict[Path, None] = {}
        for node in outputs.values():
            if not isinstance(node, dict) or not isinstance(node.get("images"), list):
                continue
            for image in node["images"]:
                if not isinstance(image, dict) or image.get("type", "output") != "output":
                    continue
                folder, name = image.get("subfolder", ""), image.get("filename")
                if not isinstance(folder, str) or not isinstance(name, str) or not name:
                    continue
                try:
                    path = (root / folder / name).resolve(strict=True)
                    if not path.is_relative_to(root) or not path.is_file():
                        continue
                except (OSError, RuntimeError, ValueError):
                    continue
                if str(path).splitlines() == [str(path)] and str(path).rstrip() == str(path):
                    out[path] = None
        return [str(path) for path in out]

    @staticmethod
    def _error_of(entry: dict) -> str:
        messages = (entry.get("status") or {}).get("messages")
        for message in messages if isinstance(messages, list) else ():
            if isinstance(message, list) and len(message) > 1 and "error" in str(message[0]):
                return str(message[1])[:300]
        return "подробностей нет"

    @staticmethod
    def _omit_inactive_loaders(nodes: dict) -> None:
        """Prepare the per-request graph. ComfyUI validates both inputs even on lazy switches."""
        loaders = {"CheckpointLoaderSimple", "UNETLoader", "CLIPLoader", "VAELoader"}
        required: set[str] = set()
        unused: dict[str, list[tuple[dict, str, list]]] = {}

        def linked(ref: object) -> TypeGuard[list]:
            return (isinstance(ref, list) and len(ref) == 2 and isinstance(ref[0], str)
                    and ref[0] in nodes and type(ref[1]) is int and ref[1] >= 0)

        for node in nodes.values():
            inputs = node.get("inputs") or {}
            switch = inputs.get("switch")
            skip = None
            if node.get("class_type") == "LazySwitchKJ" and isinstance(switch, bool):
                active = inputs.get("on_true" if switch else "on_false")
                other = "on_false" if switch else "on_true"
                inactive = inputs.get(other)
                if (linked(active) and linked(inactive)
                        and nodes[inactive[0]].get("class_type") in loaders):
                    skip = other
                    unused.setdefault(inactive[0], []).append((inputs, other, active))
            for name, ref in inputs.items():
                if name != skip and linked(ref):
                    required.add(ref[0])

        for loader in unused.keys() - required:
            # Preserve both mandatory sockets and every downstream link, including port indices.
            for inputs, socket, active in unused[loader]:
                inputs[socket] = active.copy()
            del nodes[loader]

    def _load_workflow(self) -> dict:
        data = json.loads(self.workflow_path.read_text(encoding="utf-8"))
        if "nodes" in data and "last_node_id" in data:
            raise ValueError(
                "это формат редактора, а не API. В ComfyUI нужно "
                "Workflow → Export (API), а не обычный Save")
        return data

    @staticmethod
    def _find_nodes(nodes: dict, class_type: str) -> list[str]:
        return [nid for nid, node in nodes.items()
                if node.get("class_type") == class_type]

    def _inject(self, nodes: dict, prompt: str, negative: str, seed: int,
                aspect: str, width: int = 0, height: int = 0,
                steps: int = 0, sampler: str = "") -> dict:

        report: dict[str, str] = {}

        sampler_id = self._sampler_id(nodes)
        if sampler_id is None:
            raise ValueError("в процессе не нашёлся семплер "
                             "(узел со входами positive/negative/latent)")
        report["семплер"] = f"{sampler_id} ({nodes[sampler_id].get('class_type')})"
        inputs = nodes[sampler_id]["inputs"]

        for slot, value, negative_slot in (("positive", prompt, False),
                                           ("negative", negative, True)):
            if not value:
                continue
            where = self._set_text(nodes, inputs.get(slot), value, negative_slot)
            report[slot] = where or "не нашлось, куда положить"

        target_seed = seed or random.randint(1, 2 ** 31)
        for key in ("seed", "noise_seed"):
            if key not in inputs:
                continue
            ref = inputs[key]
            if isinstance(ref, list):
                up = nodes.get(str(ref[0]), {})
                up_inputs = up.setdefault("inputs", {})
                for candidate in ("seed", "noise_seed", "value", "int"):
                    if candidate in up_inputs:
                        up_inputs[candidate] = target_seed
                        report["seed"] = f"узел {ref[0]} ({up.get('class_type')})"
                        break
            else:
                inputs[key] = target_seed
                report["seed"] = f"узел {sampler_id}"
            break

        if steps > 0:
            asked = min(int(steps), MAX_STEPS)
            if "steps" in inputs and not isinstance(inputs["steps"], list):
                inputs["steps"] = asked
                report["шаги"] = f"{asked} (узел {sampler_id})"
            else:
                report["шаги"] = "поле steps в семплере не найдено, оставлено своё"

        if sampler.strip():
            machine = sampler.strip().lower().replace(" ", "_")
            if "sampler_name" in inputs and not isinstance(
                    inputs["sampler_name"], list):
                inputs["sampler_name"] = machine
                report["выбор сэмплера"] = f"{machine} (узел {sampler_id})"
            else:
                report["выбор сэмплера"] = (
                    f"узел {nodes[sampler_id].get('class_type')} не принимает "
                    f"sampler_name — «{sampler.strip()}» не применён")

        for node_id in self._find_nodes(nodes, "SDXLPromptStyler"):
            styler = nodes[node_id].setdefault("inputs", {})

            styler["style"] = "base"
            report["style"] = f"base (узел {node_id})"

        for node_id in self._find_nodes(nodes, "SaveImageAdvanced"):
            saver = nodes[node_id].setdefault("inputs", {})

            for key in ("format.bit_depth", "bit_depth"):
                if key in saver:
                    saver[key] = "8-bit"
                    report["битность"] = f"8-bit (узел {node_id})"
                    break

        # A standard text-to-image workflow can set the canvas directly.
        # Preserve reference latents, computed dimensions and inactive branches.
        if all(type(n) is int and 128 <= n <= 4096 and n % 8 == 0 for n in (width, height)):
            for slot in ("latent_image", "latent", "samples"):
                if slot not in inputs:
                    continue
                key = self._static_source(nodes, inputs[slot])
                source = nodes.get(key, {})
                size = source.get("inputs") or {}
                if (source.get("class_type") in {"EmptyLatentImage", "EmptySD3LatentImage"}
                        and type(size.get("width")) is int and type(size.get("height")) is int):
                    size.update(width=width, height=height)
                    report["размер"] = f"{width}×{height} (узел {key})"
                    return report
                break

        size_nodes = self._find_nodes(nodes, "SDXLEmptyLatentSizePicker+")
        if size_nodes:
            node_id = size_nodes[0]
            picker = nodes[node_id].setdefault("inputs", {})

            if width > 0 and height > 0 and "width_override" in picker \
                    and "height_override" in picker:
                picker["width_override"] = int(width)
                picker["height_override"] = int(height)
                report["размер"] = f"{width}×{height} (узел {node_id})"
            resolution, warning = self._pick_resolution(nodes[node_id], aspect)
            if resolution:
                picker["resolution"] = resolution
                report["формат"] = f"{aspect} → {resolution} (узел {node_id})"
            if warning:
                report["предупреждение"] = warning
        else:
            report["предупреждение"] = (
                "в процессе нет SDXLEmptyLatentSizePicker+; "
                f"формат {aspect} не применён")
        return report

    def _pick_resolution(self, node: dict, aspect: str) -> tuple[str, str]:
        """Select the closest option from the installed node's metadata."""
        current = str((node.get("inputs") or {}).get("resolution") or "")
        cls = "SDXLEmptyLatentSizePicker+"
        try:
            info = self._get(f"/object_info/{urllib.parse.quote(cls, safe='')}",
                             timeout=15)
            spec = (((info.get(cls) or {}).get("input") or {})
                    .get("required", {}).get("resolution"))
            options = spec[0] if isinstance(spec, list) and spec else []
            parsed = []
            for value in options:
                match = RATIO_RE.search(str(value))
                if match:
                    parsed.append((str(value), float(match.group(1))))
            if not parsed:
                raise ValueError("ComfyUI не вернул варианты с отношением в скобках")
            target = ASPECTS[aspect]
            return min(parsed, key=lambda item: abs(item[1] - target))[0], ""
        except Exception as error:
            fallback = current or "значение из экспортированного процесса"
            return current, (f"не удалось получить размеры из ComfyUI ({error}); "
                             f"оставлен фолбэк {fallback}")

    def _set_text(self, nodes: dict, ref, value: str, negative: bool,
                  depth: int = 0) -> str:
        """Follow upstream links until a node has a text field."""
        if depth > 6 or not isinstance(ref, list) or not ref:
            return ""
        node_id, slot = str(ref[0]), (ref[1] if len(ref) > 1 else 0)
        node = nodes.get(node_id)
        if node is None:
            return ""
        inputs = node.setdefault("inputs", {})

        if "text_positive" in inputs or "text_negative" in inputs:
            field = "text_negative" if (negative or slot == 1) else "text_positive"
            if field in inputs:
                inputs[field] = value
                return f"узел {node_id} ({node.get('class_type')}) → {field}"

        for field in ("text", "string", "value", "prompt"):
            if field in inputs:
                if isinstance(inputs[field], list):

                    return self._set_text(nodes, inputs[field], value,
                                          negative, depth + 1)
                inputs[field] = value
                return f"узел {node_id} ({node.get('class_type')}) → {field}"

        for candidate in inputs.values():
            if isinstance(candidate, list):
                if found := self._set_text(nodes, candidate, value,
                                           negative, depth + 1):
                    return found
        return ""

    def _models(self):
        return managed_models(self.app.registry.services.get("models")) if self.app else None
