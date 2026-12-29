"""Share enhanced sources across cuts and import only complete files."""

import copy
import hashlib
import json
import tempfile
from pathlib import Path

from ely.studio.runtime import interpreter

from .generator import comfy_root, lease, worker
from .render import file_stamp, probe

MODES = {
    1: ("RealESRGAN_x4", 0.60),
    2: ("4x-UltraSharp", 0.86),
    3: ("4x-AnimeSharp", 0.74),
}

def run(studio, paths, mode):
    name, strength = MODES[mode]
    root = comfy_root(studio.web)
    candidates = (interpreter(root / env) for env in ("venv", ".venv"))
    binary = next((path for path in candidates if path.is_file()), None)
    weights = root / "models/upscale_models" / (name + ".pth")
    if binary is None or not weights.is_file():
        raise ValueError(f"Не найдено окружение ComfyUI или {weights.name}")
    dest = studio.base / "enhanced"
    dest.mkdir(exist_ok=True)
    out = []
    tasks = {}
    sources = {weights: file_stamp(weights)}
    checked = set()
    with tempfile.TemporaryDirectory(dir=dest) as td:
        for value in paths:
            src = Path(value).resolve(strict=True)
            if src not in sources:
                sources[src] = file_stamp(src)
            key = repr(("v2", str(src), sources[src], name, strength, sources[weights]))
            filename = hashlib.sha256(key.encode()).hexdigest() + ".mp4"
            target = dest / filename
            out.append(str(target))
            if studio.cancel.is_set():
                raise ValueError("Остановлено")
            if target in checked:
                continue
            checked.add(target)
            if not target.is_symlink() and target.is_file():
                try:
                    if probe(target)["kind"] == "video":
                        continue
                except ValueError:

                    pass
            tasks[src] = (str(src), str(target), str(Path(td) / filename))
        if tasks:
            jobs = Path(td) / "jobs.json"
            jobs.write_text(json.dumps(list(tasks.values())))
            args = [
                binary,
                Path(__file__).with_name("superres.py"),
                weights,
                jobs,
                str(strength),
            ]

            def progress(msg):
                studio.status = msg

            progress("Подготовка · " + name)
            with lease(studio.web, studio.cancel, progress):
                invoke(args, studio, name, len(tasks), Path(td) / "progress")
        for _, _, pending in tasks.values():
            if Path(pending).is_symlink() or probe(pending)["kind"] != "video":
                raise ValueError("Нет улучшенного видео")
        if studio.cancel.is_set():
            raise ValueError("Улучшение остановлено · исходники сохранены")
        if any(file_stamp(path) != stamp for path, stamp in sources.items()):
            raise ValueError("Исходник или модель изменились во время улучшения")
        for _, target, pending in tasks.values():
            Path(pending).replace(target)
    return out

def invoke(args, studio, name, total, log):
    current = 0
    with (
        log.open("wb") as writer,
        log.open("r", errors="replace") as reader,
        worker(args, writer) as proc,
    ):
        while proc.poll() is None:
            if studio.cancel.wait(0.3):
                raise ValueError("Улучшение остановлено · исходники сохранены")
            for line in reader:
                if line.startswith("clip "):
                    current = int(line.split()[1])
                elif line.strip().isdigit():
                    studio.status = (
                        f"{name} · клип {current}/{total} · кадр {line.strip()}"
                    )
        if proc.returncode:
            tail = log.read_text(errors="replace")[-1200:]
            if "out of memory" in tail.lower():
                raise ValueError("Недостаточно видеопамяти для улучшения")
            raise ValueError(name + " · " + tail[-400:])

def project(studio, d, index=None):
    mode = int(d.get("upscaler", 0))
    if not mode and index is None:
        return studio.p
    if mode not in MODES:
        raise ValueError("Выберите модель улучшения")
    p = copy.deepcopy(studio.p)
    clips = [
        c
        for i, c in enumerate(p["clips"])
        if (index is None or index == i)
        and c["kind"] == "video"
        and c.get("upscaler") != mode
    ]
    if not clips:
        if index is not None:
            raise ValueError("Выберите видео без этого улучшения")
        return p
    sources = [c.get("original", c["path"]) for c in clips]
    paths = studio.upscale(sources, mode)
    if studio.cancel.is_set():
        raise ValueError("Остановлено")
    for c, path, src in zip(clips, paths, sources, strict=True):
        c.update(path=path, original=src, upscaler=mode)
    return p
