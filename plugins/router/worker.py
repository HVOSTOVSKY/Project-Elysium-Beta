"""Keep primary chat history off the separate coding endpoint."""

import http.client
import json
import logging
import secrets
import socket
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from pathlib import Path

from ely.core.heavy import heavy_job
from ely.core.work import cancelled

STR = {"type": "string"}
EDIT = {
    "type": "object",
    "properties": dict.fromkeys(("path", "old", "new"), STR),
    "required": ["path", "old", "new"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {"summary": STR, "edits": {"type": "array", "items": EDIT}},
    "required": ["summary", "edits"],
    "additionalProperties": False,
}

def request(port, key, path, data=None, timeout=30):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request(
            "POST" if data is not None else "GET",
            path,
            json.dumps(data, ensure_ascii=False).encode() if data is not None else None,
            {"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        r = c.getresponse()
        if r.status != 200:
            raise ValueError(f"Кодер {path}: HTTP {r.status}")
        return json.loads(r.read(2000000))
    finally:
        c.close()

def ask(port, key, ctx, messages):
    prompt = request(
        port,
        key,
        "/apply-template",
        {"messages": messages, "chat_template_kwargs": {"reasoning_effort": "medium"}},
    )["prompt"]
    if not prompt.endswith("<|start|>assistant"):
        raise ValueError("Неизвестный шаблон Кодер")
    prompt += " to=user<|message|>"
    length = len(
        request(port, key, "/tokenize", {"content": prompt, "parse_special": True})[
            "tokens"
        ]
    )
    budget = min(8192, ctx - length - 128)
    if budget < 1024:
        raise ValueError("ТЗ не помещается в контекст Кодер. Раздели задание.")
    output = request(
        port,
        key,
        "/completion",
        {
            "prompt": prompt,
            "temperature": 0.2,
            "n_predict": budget,
            "json_schema": SCHEMA,
            "cache_prompt": True,
            "stop": ["<|eot|>"],
        },
        timeout=14400,
    )
    if output.get("truncated") or output.get("stopped_limit"):
        raise ValueError("Ответ Кодер обрезан. Раздели задание.")
    return json.loads(output["content"])

@contextmanager
def server(models, profile, progress):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(32)
    cmd = models._command(profile)
    cmd[cmd.index("--port") + 1] = str(port)
    with tempfile.TemporaryDirectory() as tmp:
        auth = Path(tmp) / "key"
        auth.write_text(key + "\n")
        proc = subprocess.Popen(
            [*cmd, "--api-key-file", str(auth)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                if cancelled():
                    raise ValueError("Поручение остановлено")
                if proc.poll() is not None:
                    raise ValueError(
                        f"Кодер завершилась при запуске ({proc.returncode})"
                    )
                try:
                    if request(port, key, "/health", timeout=2).get("status") == "ok":
                        break
                except (OSError, ValueError, http.client.HTTPException) as exc:
                    logging.getLogger(__name__).debug("Кодер загружается: %s", exc)
                time.sleep(1)
            else:
                raise ValueError("Кодер не загрузилась за 10 минут")

            def generate(messages):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pending = pool.submit(ask, port, key, profile.ctx, messages)
                    try:
                        while not wait([pending], timeout=2).done:
                            progress("")
                        return pending.result()
                    except BaseException:
                        if not pending.done():
                            proc.kill()
                        raise

            yield generate
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

def run(models, name, packet, progress):
    from .coder import solve

    with heavy_job(models.cfg.paths.home, "Кодер · разработка"), models._lifecycle_lock:
        previous = models.current
        profile = models.profiles[name]
        if (
            not previous
            or previous == name
            or not models.alive()
            or not Path(profile.gguf).is_file()
        ):
            raise ValueError("Проверь активную основную модель и файл Кодер")
        progress("Загружаю Кодер для работы над кодом")
        try:
            models.release_vram("Кодер", resume=previous)
            if models.alive():
                raise ValueError("Основная модель не освободила память")
            with server(models, profile, progress) as generate:
                return solve(packet, generate, progress)
        finally:
            if not models.alive():
                ok, msg, _ = models.swap_to(previous)
                if not ok or not models.alive():
                    models.lost = previous
                    raise RuntimeError(
                        f"Проверь diff. Не удалось вернуть {previous}: {msg}"
                    )
            progress("Основная модель вернулась. Проверяю результат.")
