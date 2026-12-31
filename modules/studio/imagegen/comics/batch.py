"""Schedule a sequence of panels under a single studio reservation."""
import logging
import re
import secrets
import time
from contextlib import nullcontext
from contextvars import ContextVar
from pathlib import Path
from threading import Event

from ely.core.creative import creative, local_art
from ely.core.heavy import heavy_job
from ely.core.refusal import CHILD_ART, minor_in_art
from ely.core.scope import current_role
from ely.core.vram import VramLoan

IN_BATCH = ContextVar("comic_batch", default=False)
PARAMS = {"scene_refs", "from_frames", "prompt", "model", "loras", "negative", "width", "height", "steps", "seed", "reference",
          "references", "edit", "mask", "hold", "hold_strength", "denoise", "sampler"}


SCENE = ContextVar("comic_scene", default=None)


def scene_limit(base):
    from ..qwen21 import BASE
    from ..style_ref import family

    return 10 if base == BASE else 6 if family(base) == "moss" else 0


def condition(request):
    """Use visual conditioning for a new panel, never a source-image edit."""
    scene = SCENE.get()
    if scene is None:
        return ""
    from ..style_ref import style_strength

    limit = scene_limit(request.base)
    if not limit or len(scene[0]) > limit:
        return "Для новой сцены проверьте модель и число образцов MOSS или Qwen Image 2.1"
    if request.edit or request.reference:
        return "Новая сцена несовместима с правкой исходника"
    request.style_refs, strength = scene
    request.style_strength = style_strength(strength)
    request.denoise = 1.
    return ""


def draw_frame(studio, scope, frame, completed):
    from ..prompting import panel_prompt

    opts = dict(frame)
    if opts.get("model") and not opts.get("edit") and not opts.get("scene_refs") and not opts.get("from_frames"):
        opts["prompt"] = panel_prompt(opts["prompt"], studio._entry_of(opts["model"]))
    earlier = [completed[i] for i in opts.pop("from_frames", [])]
    scene = None
    if "scene_refs" in opts:
        refs = list(dict.fromkeys(earlier + opts.pop("scene_refs")))
        if any(not Path(p).is_file() for p in refs):
            raise ValueError("Отсутствует один из образцов сцены")
        scene = refs, opts.pop("hold_strength", .74)
    elif earlier:
        refs = earlier + opts.get("references", [])
        opts.update(reference=refs[0], references=refs, edit=True)
    token = SCENE.set(scene)
    try:
        return studio._draw_in(scope, "admin", **opts)
    finally:
        SCENE.reset(token)


def submit(studio, data, *, on_frame=None):
    from ..studio import STUDIO_SCOPE

    if current_role() != "admin" or data.get("_scope"):
        raise ValueError("Доступно только в личной студии")
    if data["action"] == "comic_stop":
        with studio._jobs_lock:
            job = str(data.get("job"))
            flag = studio._comic_stops.get(job)
            if flag:
                flag.set()
        if flag:
            creative.cancel(job, {""})
        return {"stopping": bool(flag)}
    frames = data.get("frames")
    training = data.get("action") == "comic_train"
    if not training:
        if not isinstance(frames, list) or not 1 <= len(frames) <= 120:
            raise ValueError("Нужно от 1 до 120 кадров в серии")
        for i, p in enumerate(frames):
            if not isinstance(p, dict) or not isinstance(p.get("prompt"), str) or not p["prompt"].strip() or p.keys() - PARAMS:
                raise ValueError("Проверь описание кадра")
            indices = p.get("from_frames", [])
            if not isinstance(indices, list) or len(indices) > 10 or any(
                    type(x) is not int or not 0 <= x < i for x in indices):
                raise ValueError("Образец должен быть из предыдущего кадра")
            if "scene_refs" in p:
                refs = p["scene_refs"]
                entry = studio._entry_of(p.get("model", ""))
                limit = scene_limit(entry.base) if entry else 0
                if not limit:
                    raise ValueError("Для новой сцены выбери модель MOSS или Qwen Image 2.1")
                if (not isinstance(refs, list) or len(refs) + len(indices) > limit
                        or any(not isinstance(r, str) or not Path(r).is_file() for r in refs)
                        or any(p.get(k) for k in ("mask", "edit", "references", "reference", "hold", "denoise"))):
                    raise ValueError(f"Проверь образцы новой сцены. Лимит для этой модели — {limit}")
    if problem := studio._runtime_problem():
        raise ValueError(problem)
    job, stop = "comic-" + secrets.token_hex(12), Event()

    def finish(state, text):
        with studio._jobs_lock:
            studio._jobs[job].update(state=state, text=text, finished=time.time())
            studio._comic_stops.pop(job, None)

    def run():
        try:
            if stop.is_set():
                return finish("остановлено", "")

            tasks = [data] if training else [dict(p) for p in frames]
            if not training:
                for frame in tasks:
                    if stop.is_set():
                        return finish("остановлено", "")
                    prompt = frame["prompt"]
                    if child := minor_in_art(prompt):
                        raise ValueError(CHILD_ART.format(child))
                    if re.search(r"[а-яА-ЯёЁ\u3040-\u30ff\u3400-\u9fff]", prompt):
                        frame["prompt"] = studio._translate(prompt)
            if stop.is_set():
                return finish("остановлено", "")


            # The engine may be on a drive disconnected while the job waited.
            if problem := studio._runtime_problem():
                raise ValueError(problem)
            models = studio._models_service(training=True) if training else studio._models_service()
            loan = VramLoan(models, required=True)

            home = getattr(getattr(studio, "ctx", None), "home", None)
            reserve = heavy_job(home, "Imagine Comics") if home and not training else nullcontext()
            with reserve, loan:
                token = IN_BATCH.set(True)
                art = local_art.set(True)
                try:
                    completed = []
                    for p in tasks:
                        if stop.is_set():
                            break
                        if training:
                            from .training import train
                            path, note = train(studio, p)
                        else:
                            path, note = draw_frame(studio, STUDIO_SCOPE, p, completed)
                        if not path:
                            raise ValueError(note)
                        if on_frame is not None:
                            on_frame(len(completed), path)
                        completed.append(path)
                        with studio._jobs_lock:
                            row = studio._jobs[job]
                            row["paths"] = [*row["paths"], path]
                            last = training or len(row["paths"]) == len(frames) or stop.is_set()
                            row["text"] = "Возвращаю языковую модель" if last and loan.taken else ""
                finally:
                    IN_BATCH.reset(token)
                    local_art.reset(art)
            # The editor already has the files. Report chat restoration errors
            # separately so the user can keep the completed chapter.
            if restore_error := getattr(loan, "restore_error", ""):
                return finish("ошибка", f"Кадры сохранены. Не вернулась языковая модель — {restore_error}")
            finish("остановлено" if stop.is_set() else "готово", "")
        except Exception as exc:
            logging.getLogger(__name__).error("Не завершена серия %s", job, exc_info=True)
            finish("ошибка", str(exc)[:800])

    with studio._jobs_lock:
        if studio._studio_closed:
            raise ValueError("Студия Imagine закрыта")
        studio._comic_stops[job] = stop
        studio._jobs[job] = {"at": time.time(), "state": "идёт", "paths": [], "text": "", "scope": ""}
        try:
            creative.submit(job, "imagine", "", run, lambda: finish("остановлено", ""))
        except (RuntimeError, ValueError) as exc:
            studio._comic_stops.pop(job, None)
            studio._jobs.pop(job, None)
            raise ValueError(str(exc)) from exc
    return {"job": job}
