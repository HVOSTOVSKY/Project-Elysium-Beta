"""Run H3 generation separately while sharing weights with ComfyUI."""

import json
import logging
import os
import re
import secrets
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

from ely.core.heavy import heavy_job
from ely.core.refusal import CHILD_ART, minor_in_art
from ely.core.vram import managed_models
from ely.studio.runtime import stop_worker

from . import timing
from .render import _execute, probe

_log = logging.getLogger(__name__)

FILES = {
    "--diffusion-model": "diffusion_models/minimax_h3_fl2va_hyperflow_flash_14b-Q4_K_S.gguf",
    "--llm": "text_encoders/Sakura-MiniMax-H3-TextEncoder-Uncensored-Q4_K_M-14.05GiB.gguf",
    "--vae": "vae/minimax_h3_video_vae_fp16.safetensors",
    "--audio-vae": "vae/minimax_h3_audio_vae_fp32.safetensors",
}

def comfy_root(web):
    """Video can reuse local weights without starting the ComfyUI service."""
    cfg = getattr(getattr(web, "ctx", None), "cfg", None)
    options = getattr(cfg, "comfyui", None) or {}
    images = getattr(cfg, "imagegen", None) or {}
    root = options.get("workdir")
    if not root:
        try:
            root = getattr(web.plugin_of("comfyui"), "workdir", None)
        except RuntimeError:
            root = None
    root = root or images.get("comfy_root")
    if root:
        return Path(root).expanduser()
    return Path(cfg.paths.home) / "engines" / "ComfyUI"


@contextmanager
def worker(args, writer):
    """Stop an owned process group on every exceptional exit before Popen waits."""
    with subprocess.Popen(
        args,
        stdout=writer,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    ) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                stop_worker(proc)
                proc.wait()


def command(web, data, target):
    options = getattr(web.ctx.cfg, "video", None) or {}
    binary = Path(
        options.get("h3_binary") or Path(web.ctx.cfg.paths.home) / "engines/sd-h3/sd-cli"
    ).expanduser()
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError("Движок sd-cli для H3 ещё не установлен")
    models = options.get("h3_models")
    root = Path(models).expanduser() if models else comfy_root(web) / "models"
    args = [str(binary), "-M", "vid_gen"]
    for flag, rel in FILES.items():
        if flag == "--diffusion-model":
            rel = options.get("h3_diffusion", rel)
        path = root / Path(rel).expanduser()
        if not path.is_file() or not path.stat().st_size:
            raise ValueError("Ожидаю файл " + path.name)
        args.extend([flag, str(path)])
    w, h = (864, 480) if data.get("large") else (576, 320)
    if data.get("hd"):
        w, h = 1280, 736
    if data.get("portrait"):
        w, h = h, w
    if data.get("end") and not data.get("image"):
        raise ValueError("Нужен первый кадр")
    for key, flag in (("image", "--init-img"), ("end", "--end-img")):
        if data.get(key):
            args.extend([flag, str(Path(data[key]).resolve(strict=True))])
    return args + [
        "--sampling-method",
        "euler",
        "--cfg-scale",
        "1",
        "--sigmas",
        "hyperflow-h3-flash-6",
        "--fps",
        "24",
        "--video-frames",
        str(timing.native(timing.target(data))),
        "--compression-quality",
        "100",
        "-W",
        str(w),
        "-H",
        str(h),
        "--rng",
        "cpu",
        "--offload-to-cpu",
        "--mmap",
        "--max-ram",
        "16",
        "--backend",
        "te=cpu",
        "--max-vram",
        "5",
        "--vae-tiling",
        "--model-args",
        "minimax_h3_attn_chunk_budget=0.25",
        "-s",
        str(data["seed"]),
        "-p",
        data["prompt"],
        "-o",
        str(target),
    ]

def invoke(args, cancel, progress):
    start = time.monotonic()
    frames = (
        int(args[args.index("--video-frames") + 1]) if "--video-frames" in args else 90
    )
    timeout = 7200 * max(1, frames / 90)
    offset = 0
    stage = "загрузка"
    with (
        tempfile.TemporaryDirectory() as temp,
        (Path(temp) / "render.log").open("wb") as writer,
        (Path(temp) / "render.log").open("rb") as log,
        worker(args, writer) as proc,
    ):
        while proc.poll() is None:
            seconds = int(time.monotonic() - start)
            if cancel.wait(1) or seconds > timeout:
                raise ValueError(
                    "Остановлено" if cancel.is_set() else "Превышено время генерации H3"
                )
            end = os.fstat(log.fileno()).st_size
            if end > offset:
                pos = max(0, offset - 80, end - 8192)
                log.seek(pos)
                chunk = log.read(end - pos)
                offset = end
                if b"sampling started" in chunk:
                    stage = "шаг 1/6"
                for step in re.findall(rb"\|\s*([1-6])/6 -", chunk):
                    stage = (
                        f"шаг {int(step) + 1}/6" if step != b"6" else "декодирование"
                    )
            progress(f"H3 Flash · {stage} · {seconds} с")
        if proc.returncode:
            log.seek(max(0, os.fstat(log.fileno()).st_size - 400))
            raise ValueError(
                f"sd-cli ({proc.returncode}) " + log.read().decode(errors="replace")
            )

def generate(web, folder, d, cancel, progress, *, leased=False):
    prompt = str(d.get("prompt", "")).strip()
    if not prompt or len(prompt) > 8000:
        raise ValueError("Опиши сцену в пределах 8000 символов")
    child = minor_in_art(prompt)
    if child:
        raise ValueError(CHILD_ART.format(child))
    value = str(d.get("seed", "")).strip()
    if value and (not value.isdecimal() or int(value) > 2147483647):
        raise ValueError("Seed от 0 до 2147483647")
    data = dict(d, prompt=prompt, seed=int(value) if value else secrets.randbits(31))
    target = folder / (uuid.uuid4().hex + ".mp4")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        clip = Path(tmp) / "scene.mp4"
        args = command(web, data, clip)
        with nullcontext() if leased else lease(web, cancel, progress):
            if cancel.is_set():
                raise ValueError("Остановлено")
            invoke(args, cancel, progress)
            if cancel.is_set():
                raise ValueError("Остановлено")
            if probe(clip)["kind"] != "video":
                raise ValueError("H3 не вернул видео")
            if "seconds" in data:
                frames = timing.target(data)
                count = timing.native(frames)
                if count != frames:
                    progress("Подгоняю длительность")
                    out = clip.with_name("exact.mp4")
                    fit = []
                    if data.get("end"):

                        fit = [
                            "-vf",
                            f"select='gt(floor(n*{frames - 1}/{count - 1}),floor((n-1)*{frames - 1}/{count - 1}))',setpts=N/(24*TB)",
                            "-af",
                            f"atempo={count / frames}",
                        ]
                    _execute(
                        [
                            "ffmpeg",
                            "-nostdin",
                            "-v",
                            "error",
                            "-i",
                            str(clip.resolve()),
                            "-map",
                            "0:V:0",
                            "-map",
                            "0:a:0?",
                            *fit,
                            "-t",
                            f"{frames / 24:.9f}",
                            "-c:v",
                            "libx264",
                            "-crf",
                            "14",
                            "-preset",
                            "veryfast",
                            "-threads",
                            "3",
                            "-c:a",
                            "aac",
                            "-b:a",
                            "192k",
                            "-movflags",
                            "+faststart",
                            str(out.resolve()),
                        ],
                        tmp,
                        cancel,
                    )
                    clip = out
                if abs(probe(clip)["length"] - frames / 24) > 0.03:
                    raise ValueError("H3 вернул неполную сцену")
            if cancel.is_set():
                raise ValueError("Остановлено")
            clip.replace(target)
            target.with_suffix(".json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2)
            )
    return target

@contextmanager
def lease(web, cancel, progress):

    models = managed_models(web.plugin_of("models"))
    if cancel.is_set():
        raise ValueError("Остановлено")
    with heavy_job(web.ctx.cfg.paths.home, "Видео H3"):
        profile = (
            (models.current or models.default_profile())
            if models and models.alive()
            else ""
        )
        released = False
        try:
            if profile:
                progress("Освобождаю видеопамять")
                if cancel.is_set():
                    raise ValueError("Остановлено")
                answer = models.release_vram("Видео H3")
                if models.alive():
                    raise ValueError("Не удалось освободить видеопамять")
                released = True
                if str(answer).startswith(("ОШИБКА", "llama-server не умер")):
                    raise ValueError("Не удалось освободить видеопамять: " + str(answer))
            if cancel.is_set():
                raise ValueError("Остановлено")
            yield
        finally:
            if released:
                try:
                    progress("Возвращаю модель Элизы")
                except Exception as error:
                    _log.warning("Недоступно уведомление о возврате модели: %s", error)
                ok, message, _ = models.swap_to(profile)
                if not ok:
                    raise ValueError("Не удалось вернуть модель Элизы: " + message)
