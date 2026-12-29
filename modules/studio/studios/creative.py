"""Create owner projects independently of open documents and the active edit."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from ely.core.avatar import reaction
from ely.core.studio_store import atomic_write, write_guard

from .catalog import checked_picture, describe

LOG = logging.getLogger(__name__)
THEMES = {"dusk": (100, "lilac"), "pulse": (134, "ice"), "fracture": (150, "rose")}

def validate(title, style, bpm, seed, subject, feedback, narration):
    for value, limit in (
        (title, 44),
        (subject, 500),
        (feedback, 300),
        (narration, 460),
    ):
        if (
            not isinstance(value, str)
            or len(value) > limit
            or any(ord(c) < 32 for c in value)
        ):
            raise ValueError(f"Нужен однострочный текст до {limit} знаков")
    if not title.strip() or not isinstance(style, str) or style not in THEMES:
        raise ValueError("Нужны название и характер dusk, pulse или fracture")
    if (
        type(bpm) is not int
        or (bpm != 0 and not 65 <= bpm <= 190)
        or type(seed) is not int
        or not 1 <= seed < 2**31
    ):
        raise ValueError("Темп 65–190, seed 1–2147483647")
    if feedback and not subject.strip():
        raise ValueError("Для уточнения рисунка повтори сюжет")

def paint(binary, doc, png, *, home: Path):
    subprocess.run(
        [str(binary), "--dz-render", str(doc), str(png), "1"],
        env=dict(os.environ, ELY_HOME=str(home)),
        capture_output=True,
        check=True,
        timeout=100,
    )
    if checked_picture(png) != (1080, 1080):
        raise ValueError("Размер обложки изменился")

def check_score(path, bpm):
    import wave

    with wave.open(str(path), "rb") as stream:
        frames = stream.getnframes()
        if frames < (32 * 60 / bpm - 0.1) * stream.getframerate():
            raise ValueError("Неполная звуковая дорожка")
        stride = stream.getnchannels() * stream.getsampwidth()

        first = stream.readframes(1)
        changing = False
        if len(first) != stride:
            raise ValueError("Нет первого кадра WAV")
        remaining = frames - 1
        while remaining:
            size = min(remaining, 16384)
            chunk = stream.readframes(size)
            if len(chunk) != size * stride:
                raise ValueError("Звуковая дорожка оборвана")
            if not changing and chunk != first * size:
                changing = True
            remaining -= size
        if not changing:
            raise ValueError("В рендере нет звука")

def session_status(path):
    """Handle stale working states left by a crashed service."""
    raw = path.read_text("utf-8")
    state = json.loads(raw)
    if not isinstance(state, dict):
        raise ValueError("Повреждено состояние студии")
    guard = path.parent / ".worker"
    if state.get("status") not in ("working", "queued"):
        return raw
    try:
        with write_guard(guard, wait=False):
            raw = path.read_text("utf-8")
            state = json.loads(raw)
            if state.get("status") in ("working", "queued"):
                state.update(status="failed", error="Выпуск прерван. Проверь сохранённые этапы.")
                return json.dumps(state, ensure_ascii=False)
    except BlockingIOError:
        return raw
    return raw

class Session:
    def __init__(self, studios, job, config, asset):
        self.s = studios
        self.folder = studios._folder("studios/sketches") / job
        self.folder.mkdir(parents=True, exist_ok=False)
        self.worker = ExitStack()
        self.config = config
        self.asset = asset
        self.info = {
            "id": job,
            "status": "queued",
            "validated": [],
            "stage": "music",
            "title": config["title"],
            "style": config["style"],
            "seed": config["seed"],
            "bpm": config["bpm"],
        }

    def write(self, **changes):
        self.info.update(changes)
        atomic_write(
            self.folder / "status.json", json.dumps(self.info, ensure_ascii=False)
        )

    def stage(self, domain, action):
        self.write(stage=domain, status="working")
        for layer, name in (
            ("scene", action),
            ("gaze", "studio"),
            ("aura", THEMES[self.info["style"]][1]),
        ):
            self.s.ctx.bus.emit(
                "avatar.act", by="studio", **reaction(layer, name, 24, 0.75)
            )

    def outcome(self, success):
        domain = self.info["stage"]
        if domain in self.info["validated"]:
            return
        if success:
            self.write(validated=[*self.info["validated"], domain])
        self.s.ctx.bus.emit(
            "creative.finished",
            hook_timeout=5.0,
            scope="will",
            id=self.info["id"],
            domain=self.info["stage"],
            status="validated" if success else "failed",
            title=self.info["title"],
        )

    def enqueue(self, queue, scope):

        self.worker.enter_context(write_guard(self.folder / ".worker"))
        try:
            self.write()
            queue.submit(self.info["id"], "studio_sketch", scope, self.run)
        except Exception as error:
            try:
                self.write(status="failed", error=str(error)[:300])
            finally:
                self.worker.close()
            raise

    def run(self):
        try:
            self.build()
        except Exception as error:
            LOG.exception("Сессия студий %s", self.info["id"])
            self.write(status="failed", error=str(error)[:300])
            self.outcome(False)
        finally:
            self.worker.close()

    def build(self):
        cfg = self.config
        title, style, bpm, seed = (cfg[k] for k in ("title", "style", "bpm", "seed"))
        job = self.info["id"]
        self.stage("music", "compose")
        music = self.s._plugin("music")
        native, arrangement = music.sketch_api()
        binary = native.executable(self.s.home)
        if not binary or not binary.is_file():
            raise ValueError("Не найден рендер Эвтерпы")
        self.s._folder("music")
        piece = arrangement(
            "sketch-" + job, title, style, bpm, seed, native.forge_catalog(binary, home=self.s.home)
        )
        folder = self.s._folder("music/renders")
        folder.mkdir(parents=True, exist_ok=True)
        wav = folder / f"{piece.id}.wav"
        with TemporaryDirectory(dir=folder, prefix=".score-") as temp:
            draft = Path(temp) / "score.wav"
            native.render(binary, piece, self.s.home, draft)
            check_score(draft, bpm)
            if folder != self.s._folder("music/renders") or wav.exists() or wav.is_symlink():
                raise ValueError("Music render destination changed")
            music.shelf.save(piece, expect=0.0)
            draft.replace(wav)
        self.write(piece=piece.id, audio=describe("music", wav).id)
        self.outcome(True)

        drawing = bool(cfg["subject"].strip())
        if drawing:
            self.stage("art", "paint")
        else:
            self.stage("design", "edit")
        assets = self.folder / "assets"
        image = self.asset.copy(assets) if self.asset else None
        if image:
            checked_picture(image)
        if drawing:
            generator = self.s._plugin("imagegen")
            direction, generate = generator.sketch_api()
            plan = direction(title, style, cfg["subject"], seed, cfg["feedback"])
            image = generate(
                generator,
                None if image else self.s._plugin("comfyui"),
                plan,
                image,
            )
            generated = describe("imagine", image)
            if not generated or generated.kind != "image":
                raise ValueError("Студия не сохранила изображение")
            image = generated.copy(assets)
            checked_picture(image)
            self.write(art_direction=plan)
            self.outcome(True)
            self.stage("design", "edit")

        self.s._folder("design/docs")
        design = self.s._plugin("design")
        docs = design.docs
        cover, layout = design.sketch_api()
        doc = cover(docs, title, style, bpm, seed, image)
        root = docs.root / doc["id"]
        preview = root / "preview.png"
        self.write(document=doc["id"])
        paint(binary, root / "doc.json", preview, home=self.s.home)
        approved = describe("design", preview)
        self.write(cover=approved.id)
        self.outcome(True)
        if cfg["video"]:
            self.stage("video", "edit")
            timeline, validate_project, probe, render = self.s._plugin(
                "video"
            ).sketch_api()
            score = probe(wav)
            frames = [approved.copy(self.folder)]
            for i in (1, 2):
                variant = docs.draft(title, "custom", 1080, 1080)
                frame = variant["pages"][0]["frames"][0]
                frame["fills"] = doc["pages"][0]["frames"][0]["fills"]
                layout(title, style, bpm, seed, frame, image=image, phase=i * 2)
                frame["children"] = [
                    n
                    for n in frame["children"]
                    if n["id"] not in ("title", "artist", "mark", "rule")
                ]
                for node in frame["children"]:
                    if not image:
                        node["y"] += 140
                raw = self.folder / f"shot{i}.json"
                atomic_write(raw, json.dumps(variant, ensure_ascii=False))
                png = raw.with_suffix(".png")
                paint(binary, raw, png, home=self.s.home)
                frames.append(png)
            voice = None
            if cfg["narration"].strip():
                speech = self.s._plugin("tts").speak(cfg["narration"])
                path = self.folder / "speech.ogg"
                shutil.copyfile(speech, path)
                voice = probe(path)
            project = timeline(title, style, score, voice, frames, bpm)
            ident = project["id"]
            validate_project(project, ident)
            projects = self.s._folder("video/projects")
            exports = self.s._folder("video/exports")
            for directory in (projects, exports):
                directory.mkdir(parents=True, exist_ok=True)
            atomic_write(
                projects / (ident + ".json"), json.dumps(project, ensure_ascii=False)
            )
            self.write(project=ident)
            movie = self.folder / "film.mp4"
            render(project, movie, False, threading.Event())
            result = probe(movie)
            expected = sum(x["frames"] for x in project["story"]["shots"]) / 24
            if (
                result["kind"] != "video"
                or not result["sound"]
                or abs(result["length"] - expected) > 0.09
            ):
                raise ValueError("Звук или длительность монтажа не прошли проверку")
            final = exports / f"sketch-{ident}.mp4"
            movie.replace(final)
            self.write(movie=describe("video", final).id, seconds=result["length"])
            self.outcome(True)
        self.write(status="complete")
