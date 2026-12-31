"""Паспорта Imagine. Исходный запрос нужен для повтора, результат — для статистики."""
import dataclasses
import json
import time
from pathlib import Path


def recipe_text(recipe, applied: dict) -> str:
    from .choose import Recipe

    if not isinstance(recipe, Recipe) or not applied:
        return recipe.summary() if hasattr(recipe, "summary") else ""
    method = applied.get("sampler", recipe.sampler)
    if applied.get("sampler_engine") == "ddrk":
        method = f"DDRK {applied.get('quality', '')} {applied.get('integrator', '')}".strip()
    size = applied.get("width", recipe.size[0]), applied.get("height", recipe.size[1])
    description = dataclasses.replace(
        recipe, steps=applied.get("steps", recipe.steps), cfg=applied.get("cfg", recipe.cfg),
        size=size, sampler=method, scheduler=applied.get("scheduler", recipe.scheduler)).summary()
    if applied.get("fallback"):
        description += f" · откат с DDRK ({applied['fallback']})"
    if applied.get("refine_scale", 1) > 1:
        description += f" · второй проход ×{applied['refine_scale']}"
    return description


def record(context, log, scope, request, recipe, answer):

    path = str(answer.get("path") or "")
    if not path:
        return
    req = {f.name: getattr(request, f.name)
           for f in dataclasses.fields(request)} \
        if dataclasses.is_dataclass(request) \
        else dict(getattr(request, "__dict__", {}))
    req.pop("edit_latent", None)
    applied = dict(answer.get("applied") or {})
    data = {"applied": applied, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "path": path,
            "scope": scope,
            "recipe": recipe_text(recipe, applied),
            "request": req, "seconds": float(answer.get("seconds") or 0),
            "peak_vram": float(answer.get("peak_vram") or 0),
            "trace": list(answer.get("trace") or [])[-60:]}
    if answer.get("local_only"):
        data["local_only"] = True
    try:
        payload = json.dumps(data, ensure_ascii=False, indent=1, default=str)
        with Path(path).with_suffix(".json").open("x", encoding="utf-8") as stream:
            stream.write(payload)
    except OSError as error:
        log.warning("паспорт картинки не записан: %s", error)
    if context is None:
        return
    req = {**req, **applied}
    try:
        db = context.store.db
        db.execute(
            "CREATE TABLE IF NOT EXISTS imagine_runs (id INTEGER PRIMARY "
            "KEY, at REAL, path TEXT, model TEXT, engine TEXT, quality "
            "TEXT, character TEXT, steps INTEGER, cfg REAL, width "
            "INTEGER, height INTEGER, seed INTEGER, seconds REAL, "
            "peak_vram REAL, prompt TEXT, data TEXT)")
        db.execute(
            "INSERT INTO imagine_runs(at, path, model, engine, quality, "
            "character, steps, cfg, width, height, seed, seconds, "
            "peak_vram, prompt, data) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), path, str(req.get("model_path", "")),
             str(req.get("sampler_engine", "")), str(req.get("quality", "")),
             str(req.get("character", "")), int(req.get("steps") or 0),
             float(req.get("cfg") or 0), int(req.get("width") or 0),
             int(req.get("height") or 0), int(req.get("seed") or 0),
             data["seconds"], data["peak_vram"], str(req.get("prompt", "")),
             json.dumps(data, ensure_ascii=False, default=str)))
        db.commit()
    except Exception as error:                       # noqa: BLE001
        log.warning("паспорт картинки не лёг в базу: %s", error)


def embed_png(request: dict, answer: dict) -> None:
    """31.12: после правки холст меняется. Метаданные пишем без повторного сжатия."""
    import shutil
    from tempfile import NamedTemporaryFile

    from PIL import Image, PngImagePlugin

    path = Path(answer["path"])
    applied = answer.get("applied") or {}
    used = {**request, **applied}
    sampler = applied.get("integrator") or used.get("sampler") or used.get("sampler_engine")
    if applied.get("sampler_engine") == "ddrk":
        sampler = f"DDRK {sampler}"
    line = (f"{request.get('prompt', '')}\nNegative prompt: {request.get('negative', '')}\n"
            f"Steps: {used.get('steps')}, Sampler: {sampler}, Schedule type: {used.get('scheduler', '')}, "
            f"CFG scale: {used.get('cfg')}, Seed: {request.get('seed')}, "
            f"Size: {used.get('width')}x{used.get('height')}, Model: "
            f"{Path(request.get('model_path', '')).name}")
    card = {"request": request, "applied": applied, "seconds": answer["seconds"],
            "peak_vram": answer.get("peak_vram", 0.0), "trace": answer["trace"][-40:]}
    info = PngImagePlugin.PngInfo()
    info.add_text("parameters", line)
    info.add_text("elysium", json.dumps(card, ensure_ascii=False))
    # Декодер только что записал обычный PNG. После 8 байт сигнатуры и
    # 25 байт IHDR можно добавить текст, не меняя ни одного блока IDAT.
    with path.open("rb") as source, NamedTemporaryFile(dir=path.parent, delete=False) as target:
        temp = Path(target.name)
        try:
            header = source.read(33)
            if len(header) != 33 or not header.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
                raise ValueError("повреждён заголовок PNG")
            target.write(header)
            for kind, data, *_ in info.chunks:
                PngImagePlugin.putchunk(target, kind, data)
            shutil.copyfileobj(source, target)
            target.close()
            with Image.open(temp) as saved:
                saved.verify()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
