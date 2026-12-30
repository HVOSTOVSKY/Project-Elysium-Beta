"""Run generation in a separate process with the ComfyUI Python interpreter."""
from __future__ import annotations

import errno
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from .budget import DYNAMIC_HEADROOM
from .paths import ModelRoots, file_present, library_paths

_log = logging.getLogger("ely.imagegen.worker")

WORKER_TIMEOUT = 3600.0


_ENV_DIRS = ("venv", ".venv")
_PYTHONS = ("Scripts/python.exe",) if os.name == "nt" else ("bin/python", "bin/python3")


def _venv_interpreter(comfy_root: str) -> str | None:
    """Return None only for a standalone install, even when a volume is offline."""
    root = Path(comfy_root)
    for executable in _PYTHONS:
        for env in _ENV_DIRS:
            path = root / env / executable
            if file_present(path) and os.access(path, os.X_OK):
                return str(path)

    for env in _ENV_DIRS:
        try:
            (root / env).lstat()
        except FileNotFoundError:
            continue
        except OSError as error:
            raise FileNotFoundError(errno.ENOENT, "Cannot inspect ComfyUI environment",
                                    str(root / env / _PYTHONS[0])) from error
        raise FileNotFoundError(errno.ENOENT, "No usable ComfyUI interpreter",
                                str(root / env / _PYTHONS[0]))
    return None


def venv_python(comfy_root: str) -> str:
    return _venv_interpreter(comfy_root) or sys.executable


def _standalone_available() -> bool:
    from importlib.util import find_spec

    try:
        return all(find_spec(lib) is not None for lib in ("torch", "safetensors"))
    except (ImportError, OSError, ValueError):
        return False


def runtime_problem(comfy_root: str, locale: str) -> str:
    """Check the launch paths without importing the GPU stack or starting a server."""
    from ely.i18n import pack

    root = Path(comfy_root)
    if not file_present(root / "main.py") and not file_present(root / "comfy" / "model_management.py"):
        missing = "main.py"
    else:
        try:
            if _venv_interpreter(comfy_root) or _standalone_available():
                return ""
        except FileNotFoundError as error:
            missing = Path(error.filename).relative_to(root).as_posix()
        else:
            missing = f"venv/{_PYTHONS[0]}"
    return pack(locale)["imagine_report"]["comfy_incomplete"].format(root=root, missing=missing)


WORKER_CODE = '''
import json, os, sys, tempfile, traceback
task = json.loads(open(sys.argv[1], encoding="utf-8").read())
sys.path.insert(0, task["comfy_root"])
sys.path.insert(0, task["core_root"])
import types
plugin = types.ModuleType("_ely_imagegen")
plugin.__path__ = [task["plugin_root"]]
sys.modules[plugin.__name__] = plugin
answer = {"ok": False, "reason": "", "path": "", "seconds": 0.0, "trace": []}
DYNAMIC_HEADROOM = 768 * 1024**2
# Initialize ComfyUI dynamic VRAM before importing torch, matching the server.
# Without it, models larger than VRAM fall back to the slower legacy loader.
aimdo = False
if task.get("dynamic_vram", False):
    try:
        import comfy_aimdo.control
        from comfy.cli_args import enables_dynamic_vram
        if enables_dynamic_vram():
            try:
                aimdo = bool(comfy_aimdo.control.init(
                    simple_vram_headroom=DYNAMIC_HEADROOM, nvml_pressure=True))
            except TypeError:
                aimdo = bool(comfy_aimdo.control.init())
    except Exception as error:
        answer["trace"].append(f"динамическая видеопамять не поднялась: {error}")
try:
    if task.get("cpu"):
        from comfy.cli_args import args
        args.cpu = True
    from _ely_imagegen.engine import Engine, Request
    engine = Engine(comfy_root=task["comfy_root"],
                    models_root=task["models_root"],
                    out_dir=task["out_dir"],
                    log=lambda text: print("ЛОГ " + text, flush=True),
                    dynamic_vram=aimdo)
    result = engine.generate(Request(**task["request"]))
    answer.update(ok=bool(result), reason=result.reason, path=result.path,
                  seconds=result.seconds, trace=list(result.trace))
    try:
        import torch
        if not task.get("cpu") and torch.cuda.is_available():
            answer["peak_vram"] = round(
                torch.cuda.max_memory_allocated() / 2**30, 2)
    except Exception as error:
        answer["trace"].append(f"пик памяти не снят: {error}")
    if result:
        from PIL import Image, PngImagePlugin
        with Image.open(result.path) as image:
            if image.format != "PNG":
                raise ValueError("Expected a PNG image")
            image.load()
            # Keep the original if adding the optional metadata fails.
            try:
                req = task["request"]
                line = (f"{req.get('prompt', '')}\\nNegative prompt: "
                        f"{req.get('negative', '')}\\nSteps: {req.get('steps')}, "
                        f"Sampler: {req.get('sampler') or req.get('sampler_engine')}, "
                        f"CFG scale: {req.get('cfg')}, Seed: {req.get('seed')}, "
                        f"Size: {req.get('width')}x{req.get('height')}, Model: "
                        f"{str(req.get('model_path', '')).rsplit('/', 1)[-1]}")
                passport = {"request": req, "seconds": answer["seconds"],
                            "peak_vram": answer.get("peak_vram", 0.0),
                            "trace": answer["trace"][-40:]}
                info = PngImagePlugin.PngInfo()
                info.add_text("parameters", line)
                info.add_text("elysium", json.dumps(passport, ensure_ascii=False))
                folder = os.path.dirname(os.path.abspath(result.path))
                with tempfile.TemporaryDirectory(dir=folder, prefix=".imagine-") as stage:
                    annotated = os.path.join(stage, "image.tmp")
                    image.save(annotated, format="PNG", pnginfo=info)
                    with Image.open(annotated) as saved:
                        saved.verify()
                    os.replace(annotated, result.path)
            except Exception as error:
                answer["trace"].append(f"паспорт в PNG не записан: {error}")
except Exception as error:
    answer.update(ok=False, path="")
    answer["reason"] = f"{type(error).__name__}: {error}"
    answer["trace"] = traceback.format_exc().splitlines()[-6:]
open(sys.argv[2], "w", encoding="utf-8").write(
    json.dumps(answer, ensure_ascii=False))
'''

DYNAMIC_FROM_GB = 7.0

def wants_dynamic_vram(model_path: str) -> bool:
    """Select split builds for models larger than available GPU memory."""
    from .budget import file_gb
    from .parts import components, tensor_names

    if file_gb(model_path) <= DYNAMIC_FROM_GB:
        return False
    inside = components(tensor_names(model_path))
    return not {"text", "vae"} <= inside

def _failure_file(out_dir: str) -> Path:
    return Path(out_dir).parent / "dynamic-vram-failed.json"

def dynamic_failed(model_path: str, out_dir: str) -> bool:
    path = _failure_file(out_dir)
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        _log.warning("журнал динамической VRAM не читается: %s", error)
        return False
    return (isinstance(data, dict) and data.get("headroom") == DYNAMIC_HEADROOM
            and isinstance(data.get("models"), list) and model_path in data["models"])

_failure_lock = threading.Lock()

def remember_dynamic_failure(model_path: str, out_dir: str) -> None:
    with _failure_lock:
        _remember_failure(model_path, _failure_file(out_dir))

def _remember_failure(model_path: str, path: Path) -> None:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError) as error:
        _log.warning("журнал динамической VRAM сброшен: %s", error)
        data = {}
    old = data.get("models") if isinstance(data, dict) and data.get("headroom") == DYNAMIC_HEADROOM else None
    models = {m for m in old if isinstance(m, str)} if isinstance(old, list) else set()
    models.add(model_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            temporary = Path(temp) / path.name
            temporary.write_text(json.dumps({"headroom": DYNAMIC_HEADROOM,
                                             "models": sorted(models)}), encoding="utf-8")
            temporary.replace(path)
    except OSError as error:
        _log.warning("нехватка VRAM не записана: %s", error)

def run_worker(request, comfy_root: str, models_root: ModelRoots, out_dir: str,
               app_root: str, log: Callable[[str], None] | None = None, *,
               cpu: bool = False) -> dict:
    """Generate in a separate process and return its response."""
    say = log or (lambda text: None)
    if cpu:
        return _run_once(request, comfy_root, models_root, out_dir, app_root, say, False, cpu=True)
    model_path = str(getattr(request, "model_path", "") or "")
    dynamic = wants_dynamic_vram(model_path) and not dynamic_failed(model_path, out_dir)
    answer = _run_once(request, comfy_root, models_root, out_dir, app_root,
                       say, dynamic)
    if dynamic and not answer.get("ok") and re.search(
            r"out[ _]*of[ _]*memory|\bOOM\b", str(answer.get("reason", "")), re.I):

        where = "; ".join(str(x) for x in answer.get("trace", [])[-2:])
        say("динамическая видеопамять не уложилась — повторяю старым "
            "загрузчиком")
        answer = _run_once(request, comfy_root, models_root, out_dir,
                           app_root, say, False)
        if answer.get("ok"):
            remember_dynamic_failure(model_path, out_dir)
        answer.setdefault("trace", []).insert(
            0, f"динамическая видеопамять: нехватка памяти ({where[:300]}), "
               f"повтор старым загрузчиком")
    return answer

def _worker_request(request) -> dict:
    """Keep input files relative to the caller, not the worker's ComfyUI cwd."""
    data = asdict(request)

    def absolute(path):
        return str(Path(path).absolute()) if path else path

    for key in ("model_path", "reference", "mask"):
        if data.get(key):
            data[key] = absolute(data[key])
    for key in ("references", "style_refs"):
        if data.get(key):
            data[key] = [absolute(path) for path in data[key]]
    if data.get("lora_files"):
        data["lora_files"] = {name: absolute(path) for name, path in data["lora_files"].items()}
    return data


def _run_once(request, comfy_root: str, models_root: ModelRoots, out_dir: str,
              app_root: str, say: Callable[[str], None],
              dynamic: bool, *, cpu: bool = False) -> dict:
    """Handle one worker invocation."""
    import ely

    comfy_root = str(Path(comfy_root).absolute())
    interpreter = _venv_interpreter(comfy_root)
    python = interpreter or sys.executable
    with tempfile.TemporaryDirectory(prefix="imagine-") as tmp:
        task_path = Path(tmp) / "task.json"
        out_path = Path(tmp) / "result.json"
        code_path = Path(tmp) / "worker.py"
        code_path.write_text(WORKER_CODE, encoding="utf-8")
        roots = [str(path) for path in library_paths(models_root)]
        task_path.write_text(json.dumps({
            "comfy_root": comfy_root, "models_root": roots[0] if len(roots) == 1 else roots,
            "out_dir": str(Path(out_dir).absolute()),
            "core_root": str(Path(ely.__file__).resolve().parents[1]),
            "plugin_root": str(Path(__file__).resolve().parent),
            "request": _worker_request(request),
            "dynamic_vram": dynamic and not cpu,
            "cpu": cpu,
        }, ensure_ascii=False, default=str), encoding="utf-8")

        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        if interpreter:
            # Keep nested commands in the chosen venv, including when python is a symlink.
            bin_dir = Path(interpreter).parent
            env.pop("PYTHONHOME", None)
            env.pop("__PYVENV_LAUNCHER__", None)
            env["VIRTUAL_ENV"] = str(bin_dir.parent)
            env["PATH"] = os.pathsep.join(filter(None, (str(bin_dir), env.get("PATH", os.defpath))))
        # Keep the log protocol independent of the launching terminal and native libraries.
        env["PYTHONIOENCODING"] = "utf-8:backslashreplace"

        if cpu:
            # CUDA memory probes in dependencies can initialize a context even for a CPU job.
            env["CUDA_VISIBLE_DEVICES"] = ""
        else:
            env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
        say(f"запускаю генерацию отдельным процессом: {python}")
        try:
            done = subprocess.run(
                [python, str(code_path), str(task_path), str(out_path)],
                capture_output=True, encoding="utf-8", errors="replace",
                timeout=WORKER_TIMEOUT,
                env=env, cwd=comfy_root)
        except subprocess.TimeoutExpired:
            return {"ok": False, "reason": f"генерация не уложилась в "
                                           f"{WORKER_TIMEOUT / 60:.0f} минут"}
        for line in (done.stdout or "").splitlines():
            if line.startswith("ЛОГ "):
                say(line[4:])
        if not out_path.exists():

            tail = "; ".join((done.stderr or "").strip().splitlines()[-3:])
            return {"ok": False,
                    "reason": f"рабочий процесс завершился без ответа "
                              f"(код {done.returncode}). {tail[:300]}"}

        try:
            answer = json.loads(out_path.read_text(encoding="utf-8"))
        except (ValueError, RecursionError, OSError) as error:
            return {"ok": False,
                    "reason": f"ответ рабочего процесса не читается ({error}). "
                              f"Похоже, его убили посреди записи."}
        if not isinstance(answer, dict) or not isinstance(answer.get("ok"), bool):
            return {"ok": False, "reason": "в ответе рабочего процесса нет признака успеха"}
        for key in ("reason", "path"):
            if not isinstance(answer.get(key, ""), str):
                return {"ok": False, "reason": f"неверное поле {key} в ответе рабочего процесса"}
        if not isinstance(answer.get("trace", []), list):
            return {"ok": False, "reason": "неверный журнал рабочего процесса"}
        for key in ("seconds", "peak_vram"):
            value = answer.get(key, 0)
            if type(value) not in (float, int) or not 0 <= value <= sys.float_info.max:
                return {"ok": False, "reason": f"неверное поле {key} в ответе рабочего процесса"}
        return answer
