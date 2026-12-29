"""Queue film production and allow only one active project to change at a time."""

from ely.core.heavy import heavy_job
from ely.core.vram import managed_models

from .storyboard import plan


def run(studio, act, d):
    from .studio import fresh

    def progress(msg):
        studio.status = msg

    if act in ("story-plan", "story-auto"):
        models = managed_models(studio.web.plugin_of("models"), active_only=False)
        with heavy_job(studio.base.parent, "Сценарий фильма"):
            temporary = models and not models.alive()
            if temporary:
                progress("Запускаю Элизу для раскадровки")
                ok, msg, _ = models.swap_to(models.default_profile())
                if not ok:
                    raise ValueError(msg)
            try:
                title, story = plan(studio.web, d, studio.cancel, progress)
            finally:
                if temporary:
                    models.release_vram("Сценарий готов")
        with studio.lock:
            if studio.cancel.is_set():
                raise ValueError("Остановлено")
            p = fresh()
            p.update(title=title, story=story, format=int(story["portrait"]))
            if story["track"]:
                p["clips"].append(story["track"].copy())
            studio.commit(p, False)
            studio.history.clear()
            studio.status = "Раскадровка готова · " + title
        if act == "story-plan":
            return
    shoot(studio, act, d)

def shoot(studio, act, d):
    import copy
    import secrets
    import subprocess
    import tempfile
    import time
    from pathlib import Path

    from . import enhance, generator, tracks
    from .render import SAFE, probe, render, thumbnail

    def progress(text):
        studio.status = text

    def stopped():
        if studio.cancel.is_set():
            raise ValueError("Остановлено · готовые сцены сохранены")

    story = studio.p["story"]
    shots = story["shots"]
    retake = act == "story-retake"
    pending = (
        [int(d["index"])]
        if retake
        else [
            i
            for i, s in enumerate(shots)
            if not s.get("path") or not Path(s["path"]).is_file()
        ]
    )
    if story["track"] and not Path(story["track"]["path"]).is_file():
        raise ValueError("Не найден саундтрек")
    for i in pending:
        if sum(c.get("shot") == i for c in studio.p["clips"]) > 1:
            raise ValueError("У сцены есть разрезы. Отмените разрез перед пересъёмкой.")
    if pending:
        with (
            generator.lease(studio.web, studio.cancel, progress),
            tempfile.TemporaryDirectory(dir=studio.cache) as tmp,
        ):
            for i in pending:
                stopped()
                shot = shots[i]
                prefix = f"Сцена {i + 1}/{len(shots)} · "
                progress(prefix + shot["title"])
                data = {
                    "prompt": story["style"]
                    + ". "
                    + shot["prompt"]
                    + f". One continuous {shot['frames'] / 24:.2f} second take, consistent subjects and natural motion, no cuts or captions.",
                    "shot_frames": shot["frames"],
                    "large": d.get("large", story["large"]),
                    "hd": d.get("hd", story.get("hd", False)),
                    "portrait": story["portrait"],
                    "seed": secrets.randbits(31) if retake else shot["seed"],
                }
                if i and shot["link"]:
                    prev = studio.p["story"]["shots"][i - 1]
                    if not prev.get("path") or not Path(prev["path"]).is_file():
                        raise ValueError("Сначала создайте предыдущую сцену")
                    frame = Path(tmp) / f"{i}.png"
                    subprocess.run(
                        [
                            "ffmpeg",
                            "-nostdin",
                            "-v",
                            "error",
                            *SAFE,
                            "-i",
                            prev["path"],
                            "-vf",
                            f"select=eq(n\\,{prev['frames'] - 1})",
                            "-frames:v",
                            "1",
                            str(frame),
                        ],
                        check=True,
                        timeout=45,
                    )
                    if not frame.is_file():
                        raise ValueError("Нет последнего кадра предыдущей сцены")
                    data["image"] = str(frame)
                started = time.monotonic()
                path = generator.generate(
                    studio.web,
                    studio.base / "generated",
                    data,
                    studio.cancel,
                    lambda m, prefix=prefix: progress(prefix + m),
                    leased=True,
                )
                clip = probe(path)
                if clip["length"] + 0.001 < shot["frames"] / 24:
                    raise ValueError(prefix + "видео короче плана")
                clip.update(
                    shot=i,
                    duration=shot["frames"] / 24,
                    name=shot["title"],
                    gain=0 if story["track"] else 100,
                )
                thumbnail(clip, studio.cache)
                tracks.waveform(clip, studio.cache)
                with studio.lock:
                    stopped()
                    p = copy.deepcopy(studio.p)
                    p["story"]["shots"][i].update(
                        path=str(path),
                        seed=data["seed"],
                        elapsed=time.monotonic() - started,
                    )
                    clips = p["clips"]
                    old = [j for j, c in enumerate(clips) if c.get("shot") == i]
                    if len(old) > 1:
                        raise ValueError(
                            "У сцены есть разрезы. Отмените разрез перед пересъёмкой."
                        )
                    if old:
                        j = old[0]
                        for key in ("gain", "caption", "offset", "layer"):
                            if key in clips[j]:
                                clip[key] = clips[j][key]
                        if clips[j].get("detached"):
                            clip.update(detached=True, sound=False)
                        clips[j] = clip
                    else:
                        j = next(
                            (j for j, c in enumerate(clips) if c.get("shot", -1) > i),
                            len(clips),
                        )
                        clips.insert(j, clip)
                    p["selected"] = j
                    studio.commit(p, remember=retake)
                    if not retake:
                        studio.history.clear()
    if retake:
        progress("Сцена заменена · предыдущий дубль доступен через отмену")
        return
    stopped()
    progress("Собираю фильм · MP4")
    target = studio.exports / (studio.job + ".mp4")
    render(enhance.project(studio, d), target, False, studio.cancel)
    progress("Готово · " + str(target))
