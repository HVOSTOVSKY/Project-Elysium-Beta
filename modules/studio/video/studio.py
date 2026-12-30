"""Atomically replace the project snapshot for one local desktop edit session."""

import copy
import json
import logging
import math
import re
import stat
import threading
import uuid
from collections.abc import Callable
from pathlib import Path, PurePosixPath, PureWindowsPath

from ely.core.creative import creative
from ely.core.music_root import music_root
from ely.core.studio_store import atomic_write, write_guard

from . import enhance, storyboard, timing, tracks
from .render import MEDIA, file_stamp, probe, render, thumbnail


def number(value, low, high):
    n = float(str(value).strip().replace(",", "."))
    if not math.isfinite(n) or not low <= n <= high:
        raise ValueError(f"Укажи значение от {low:g} до {high:g}")
    return round(n, 6)

def fresh():
    return {
        "id": uuid.uuid4().hex,
        "title": "Новый монтаж",
        "format": 0,
        "fade": False,
        "clips": [],
        "selected": -1,
    }

def _project(doc, key):
    if not isinstance(doc, dict) or doc.get("id") != key or not isinstance(doc.get("clips"), list):
        raise ValueError("Повреждён проект")
    doc = {**fresh(), **doc}
    if (not isinstance(doc["title"], str) or type(doc["selected"]) is not int
            or type(doc["format"]) is not int or doc["format"] not in (0, 1, 2)
            or not isinstance(doc.get("muted", []), list)):
        raise ValueError("Повреждены настройки монтажа")
    for clip in doc["clips"]:
        if (not isinstance(clip, dict) or clip.get("kind") not in ("image", "video", "audio")
                or not isinstance(clip.get("path"), str) or not clip["path"]):
            raise ValueError("Повреждён клип")
        for field in ("start", "offset", "duration"):
            value = clip.setdefault(field, 0)
            if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
                raise ValueError("Некорректная метка времени")
        if not clip["duration"]:
            raise ValueError("Пустой клип")
    if doc.get("story"):
        story = doc["story"]
        if not isinstance(story, dict) or not isinstance(story.get("shots"), list):
            raise ValueError("Повреждена раскадровка")
        try:
            storyboard.summary(story)
        except (TypeError, KeyError, AttributeError, OverflowError) as error:
            raise ValueError("Повреждена раскадровка") from error
    if not -1 <= doc["selected"] < len(doc["clips"]):
        doc["selected"] = -1
    return doc

def _studio_file(value: str) -> tuple[str, str, str] | None:
    """Match studio filenames lexically. Never probe a previous profile."""
    source = PurePosixPath(value) if value.startswith("/") else PureWindowsPath(value)
    if not source.is_absolute():
        return None
    folder, name = source.parent.name, source.name
    score = re.fullmatch(r"sketch-([a-f0-9]{32})\.wav", name)
    if folder == "renders" and score:
        return folder, name, score[1]
    if (
        source.parent.parent.name == "sketches"
        and source.parent.parent.parent.name == "studios"
        and re.fullmatch("[a-f0-9]{32}", folder)
        and re.fullmatch(r"(?:[a-f0-9]{32}|shot[12])\.png|speech\.ogg", name)
    ):
        return "sketches", name, folder
    if source.parent.parent.name != "video":
        return None
    if (
        (folder == "generated" and re.fullmatch(r"[a-f0-9]{32}\.mp4", name))
        or (folder == "enhanced" and re.fullmatch(r"[a-f0-9]{64}\.mp4", name))
        or (folder == "assets" and re.fullmatch(r"[a-f0-9]{32}", source.stem) and source.suffix in MEDIA)
        or (folder == "exports" and re.fullmatch(r"(vid[a-f0-9]{12}|sketch-[a-f0-9]{32})\.mp4", name))
        or (folder == "import" and source.suffix.lower() in MEDIA and PureWindowsPath(name).name == name)
    ):
        return folder, name, ""
    return None


def _media_fields(doc):
    if not isinstance(doc, dict):
        return
    story = doc.get("story")
    records = list(doc["clips"]) if isinstance(doc.get("clips"), list) else []
    if isinstance(story, dict):
        records.append(story.get("track"))
        if isinstance(story.get("shots"), list):
            records.extend(story["shots"])
    for record in records:
        if isinstance(record, dict):
            for field in ("path", "original"):
                value = record.get(field)
                if isinstance(value, str) and (parts := _studio_file(value)):
                    yield record, field, parts


def _media_paths(doc, base: Path):
    fields = list(_media_fields(doc))
    # The original sketch writer saved no ownership flags. Match its
    # storyboard score to a visual or narration from the very same job.
    story = doc.get("story") if isinstance(doc, dict) else None
    track = story.get("track") if isinstance(story, dict) else None
    frames = {job for _, _, (folder, _, job) in fields if folder == "sketches"}
    sketch = next((
        job for item, key, (folder, _, job) in fields
        if item is track and key == "path" and folder == "renders" and job in frames
    ), None)
    for record, field, (folder, name, job) in fields:
        if folder == "renders":
            root = music_root(base.parent.resolve() / "music")
            yield record, field, root, Path(folder, name), job == sketch
        elif folder == "sketches":
            yield record, field, base.parent / "studios", Path(folder, job, name), job == sketch
        else:
            yield record, field, base, Path(folder, name), folder != "import"


def _encode(doc: dict, base: Path) -> bytes:
    # Disambiguate explicit cross-profile imports and arbitrary inbox filenames.
    overrides = {}
    for record, field, root, relative, default in _media_paths(doc, base):
        value = record[field]
        owned = Path(value) == root / relative
        if owned != default:
            overrides[value] = owned
    if overrides:
        doc = {**doc, "_video_owned": overrides}
    return json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def _decode(raw: bytes, key: str, base: Path) -> dict:
    try:
        doc = json.loads(raw.decode("utf-8"))
        ownership = doc.pop("_video_owned", {}) if isinstance(doc, dict) else {}
        if not isinstance(ownership, dict) or not all(isinstance(v, bool) for v in ownership.values()):
            raise ValueError("Повреждён список исходников")
        # The storyboard summary checks file existence during validation.
        for record, field, root, relative, default in _media_paths(doc, base):
            if ownership.get(record[field], default):
                target = root
                for part in relative.parts:
                    if target.is_symlink():
                        raise ValueError("Ссылка вместо файла видеостудии")
                    target = target / part
                if target.is_symlink():
                    raise ValueError("Ссылка вместо файла видеостудии")
                record[field] = str(target)
        return _project(doc, key)
    except (OverflowError, RecursionError) as error:
        raise ValueError("Повреждён проект") from error


class Studio:
    def __init__(self, home, web=None):
        self.web = web
        self.base = Path(home) / "video"
        self.projects = self.base / "projects"
        self.cache = self.base / "cache"
        self.exports = self.base / "exports"
        for d in (self.projects, self.cache, self.exports, self.base / "generated"):
            d.mkdir(exist_ok=True, parents=True)
        self.lock = threading.RLock()
        self.history = []
        self.status = "Изменения сохраняются автоматически"
        self.job = ""
        self.closed = False
        self._finished = threading.Event()
        self._finished.set()
        self._worker = None
        self.preview_key = None
        self.play = ""
        self.cursor = None
        self.cancel = threading.Event()
        self.p = fresh()
        self._saved: bytes | None = None
        self._marker_failed = False
        try:
            last = self._active_key()
            if last is not None:
                self.p, self._saved = self._read(last)
        except (ValueError, OSError):
            self.status = "Последний проект недоступен. Открой другой."

    def _active_key(self):
        path = self.base / "active"
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Недоступен указатель последнего проекта")
        return path.read_bytes().decode("ascii", errors="replace") if info.st_size == 32 else ""

    def _read(self, key):
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("Выбери проект из папки video/projects")
        path = self.projects / (key + ".json")
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("Ссылка вместо проекта")
        if not path.is_file():
            raise ValueError("Файл проекта недоступен")
        raw = path.read_bytes()
        return _decode(raw, key, self.base), raw

    def load(self, key):
        return self._read(key)[0]

    def _activate(self, key):
        try:
            if self._active_key() != key:
                atomic_write(self.base / "active", key)
        except (OSError, ValueError):
            # The project itself is already durable. Retry the marker on the next edit.
            self._marker_failed = True
        else:
            self._marker_failed = False

    def commit(self, p, remember=True):
        key = p.get("id") if isinstance(p, dict) else None
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("Некорректный идентификатор монтажа")
        path = self.projects / (key + ".json")
        raw = _encode(p, self.base)
        with write_guard(self.base):
            if path.is_symlink() or path.parent.is_symlink():
                raise ValueError("Запись по ссылке запрещена")
            if path.exists() and not path.is_file():
                raise ValueError("Файл проекта недоступен")
            try:
                current = path.read_bytes()
            except FileNotFoundError:
                current = None
            if key == self.p["id"]:
                conflict = current != self._saved
            else:
                # A sketch created outside this session can be adopted via commit(load(id)).
                conflict = current is not None and _decode(current, key, self.base) != p
            if conflict:
                raise ValueError("Монтаж изменился на диске. Открой проект заново.")
            atomic_write(path, raw)
            self._activate(key)
        self._saved = raw
        if remember:
            self.history = (self.history + [self.p])[-40:]
        self.p = p

    def snapshot(self):
        state = {"status": self.status, "busy": bool(self.job), "job": self.job}
        if self.job:
            return state
        p = copy.deepcopy(self.p)
        pos = tracks.arrange(p["clips"])
        for c in p["clips"]:
            c["thumb"] = thumbnail(c, self.cache)
            c["wave"] = tracks.waveform(c, self.cache)
        p.setdefault("muted", [])
        scale = max([1, pos] + [c["pos"] + c["duration"] for c in p["clips"]])
        state["scale"] = scale
        if p.get("story"):
            state["summary"] = storyboard.summary(p["story"])
        if 0 <= p["selected"] < len(p["clips"]):
            selected = p["clips"][p["selected"]]
            at = self.cursor if self.cursor is not None else 0
            state.update(
                head=selected["pos"] + at,
                cut=at if self.cursor is not None else selected["duration"] / 2,
            )
            visible = tracks.top(p["clips"], state["head"], p["muted"])
            if visible:
                state["monitor"] = thumbnail(
                    dict(
                        visible,
                        start=visible["start"]
                        + (
                            state["head"] - visible["pos"]
                            if visible["kind"] == "video"
                            else 0
                        ),
                    ),
                    self.cache,
                )
            else:
                state["monitor"] = ""
        for c in p["clips"]:
            c["pos"] /= scale
            c["span"] = c["duration"] / scale
        entries = []
        for f in self.projects.glob("*.json"):
            try:
                entry = self.load(f.stem)
                stamp = f.stat().st_mtime_ns
            except (ValueError, KeyError, OSError):
                continue
            title = f"{entry['title']}  ·  {len(entry['clips'])} клип(ов)  ·  {f.stem[:6]}"
            entries.append((stamp, {"id": f.stem, "title": title}))
        entries.sort(key=lambda row: row[0], reverse=True)
        projects = [item for _, item in entries]
        state.update(p, total=pos, play=self.play or None, projects=projects)
        if self._marker_failed:
            state["status"] += " · Автооткрытие проекта недоступно. Выбери его из списка."
        self.play = ""
        return state

    def _require_open(self):
        if self.closed:
            raise ValueError("Видеостудия закрыта")

    def _cancel(self):
        self.cancel.set()
        self.status = "Останавливаю…"
        creative.cancel(self.job, {"desktop"})

    def close(self):
        with self.lock:
            self.closed = True
            if not self.job:
                return
            self._cancel()
            if self._worker is threading.current_thread():
                return
        self._finished.wait(timeout=8)

    def _reserve(self):
        self._require_open()
        if self.job:
            raise ValueError("Сначала дождись окончания работы")
        self.job = "vid" + uuid.uuid4().hex[:12]
        self.cancel = threading.Event()
        self._finished.clear()

    def _finish(self):
        with self.lock:
            if self.cancel.is_set():
                self.status = "Остановлено"
            self.job = ""
            self._worker = None
            self._finished.set()

    def render_file(self, preview):
        """Expose synchronous agent exports to the panel's cancellation controls."""
        with self.lock:
            if not self.p["clips"]:
                raise ValueError("empty timeline")
            self._reserve()
            self._worker = threading.current_thread()
            self.status = "Собираю предпросмотр…" if preview else "Экспорт MP4"
        try:
            out = self.exports / (self.job + ".mp4")
            render(self.p, out, preview, self.cancel)
            if self.cancel.is_set():
                raise ValueError("Остановлено")
            self.status = "Готово · " + str(out)
            return str(out)
        except Exception as exc:
            self.status = str(exc)[:500] or type(exc).__name__
            raise
        finally:
            self._finish()

    def import_asset(self, copy_media: Callable[[], Path]) -> dict:
        """Import without building the monitor and keep copying and ffprobe outside the edit lock."""
        with self.lock:
            self._require_open()
            if self.job:
                raise ValueError("Сначала дождись окончания работы")
            if len(self.p["clips"]) >= 300:
                raise ValueError("Проект вмещает до 300 клипов")
            previous = self.p
            draft = copy.deepcopy(previous)
        self.change(draft, "import", {"paths": [copy_media()]})
        with self.lock:
            self._require_open()
            if self.job or self.p is not previous:
                raise ValueError("Монтаж изменился во время импорта. Проверь проект и повтори.")
            self.commit(draft)
            self.cursor = None
            self.play = ""
            self.status = "Добавлен клип · " + draft["title"]
            return {"project": draft["id"], "clips": len(draft["clips"])}

    def call(self, d):
        with self.lock:
            act = d["action"]
            if act != "state":
                self._require_open()
            if act not in ("state", "frame", "cancel"):
                self.cursor = None
            if act == "cancel" and self.job:
                self._cancel()
            elif act == "state":
                pass
            elif self.job:
                raise ValueError("Сначала дождись окончания работы")
            elif act == "seek":
                self.seek(d)
            elif act == "story-edit":
                self.edit_shot(d)
            elif act in (
                "generate",
                "enhance",
                "preview",
                "export",
                "story-plan",
                "story-auto",
                "story-resume",
                "story-retake",
            ):
                self.begin(act, d)
            elif act == "frame":
                i = int(d["index"])
                if not 0 <= i < len(self.p["clips"]):
                    raise ValueError("Выбери сцену")
                c = self.p["clips"][i].copy()
                if c["kind"] == "video":
                    c["start"] += number(d["at"], 0, c["duration"] - 0.04)
                return {"frame": thumbnail(c, self.cache)}
            elif act == "undo":
                if not self.history:
                    raise ValueError("Пока нечего отменять")
                self.commit(self.history[-1], False)
                self.history.pop()
                self.status = "Последняя правка отменена"
            elif act in ("new", "open"):
                if act == "new":
                    self.commit(fresh(), False)
                else:
                    with write_guard(self.base):
                        project, raw = self._read(d["id"])
                        self._activate(project["id"])
                        self.p, self._saved = project, raw
                self.history.clear()
                self.status = "Проект открыт"
            else:
                p = copy.deepcopy(self.p)
                self.change(p, act, d)
                self.commit(p, act != "select")
                self.status = "Сохранено · " + p["title"]
            return self.snapshot()

    def seek(self, d):
        t = number(d["time"], 0, 172800)
        index = int(d.get("index", -1))
        items = [c.copy() for c in self.p["clips"]]
        tracks.arrange(items)
        if index < 0:
            visible = tracks.top(items, t, self.p.get("muted", [])) or tracks.top(
                items, t, []
            )
            index = next((j for j, c in enumerate(items) if c is visible), -1)
            if index < 0 and items:
                index = min(
                    range(len(items)),
                    key=lambda j: abs(items[j]["pos"] + items[j]["duration"] - t),
                )
        if not 0 <= index < len(items):
            raise ValueError("Выберите сцену")
        c = items[index]
        self.p["selected"] = index
        self.cursor = round(max(0, min(c["duration"] - 0.04, t - c["pos"])), 6)
        self.status = f"Курсор · {t:.2f} с"

    def edit_shot(self, d):
        p = copy.deepcopy(self.p)
        i = int(d["index"])
        shots = p.get("story", {}).get("shots", [])
        if not 0 <= i < len(shots):
            raise ValueError("Выберите сцену")
        shot = shots[i]
        prompt = storyboard.check_text(d.get("prompt"))
        link = i > 0 and bool(d.get("link"))
        if (prompt, link) != (shot["prompt"], shot["link"]):
            shot.update(prompt=prompt, link=link)
            shot.pop("path", None)
            self.commit(p)
        self.status = "Сцена сохранена"

    def change(self, p, act, d):
        clips = p["clips"]
        i = int(d.get("index", -1))
        for item in clips:
            if item["kind"] == "audio" and "audio_lane" not in item:
                resolved = [x.copy() for x in clips]
                tracks.arrange(resolved)
                for x, y in zip(clips, resolved, strict=True):
                    if x["kind"] == "audio":
                        x["audio_lane"] = y["lane"]
                break
        if act == "cut-head":
            items = [x.copy() for x in clips]
            tracks.arrange(items)
            t = number(d["time"], 0, 172800)
            source = tracks.top(items, t, p.get("muted", []))
            if (
                0 <= i < len(items)
                and items[i]["lane"] >= 4
                and items[i]["pos"] <= t < items[i]["pos"] + items[i]["duration"]
            ):
                source = items[i]
            if source is None:
                raise ValueError("Под курсором нет клипа")
            i = next(j for j, x in enumerate(items) if x is source)
            act = "split"
            d = {"at": t - source["pos"]}
        if act == "mute":
            if not 0 <= i <= 304:
                raise ValueError("Нет дорожки")
            p["muted"] = sorted(set(p.get("muted", [])) ^ {i})
        elif act == "rename":
            p["title"] = str(d["title"]).strip()[:90] or "Новый монтаж"
        elif act == "format":
            p["format"] = int(number(i, 0, 2))
        elif act == "fade":
            p["fade"] = not p["fade"]
        elif act == "import":
            if not d["paths"] or len(d["paths"]) + len(clips) > 300:
                raise ValueError("Проект вмещает до 300 клипов")
            clips.extend(probe(path) for path in d["paths"])
            p["selected"] = len(clips) - 1
        else:
            if not 0 <= i < len(clips):
                raise ValueError("Выбери клип на шкале")
            c = clips[i]
            items = [x.copy() for x in clips]
            tracks.arrange(items)
            if act == "detach":
                if c["kind"] != "video" or not c["sound"] or len(clips) >= 300:
                    raise ValueError("Нельзя отделить звук")
                track = dict(c, kind="audio", offset=items[i]["pos"], caption="")
                track.pop("layer", None)
                track.pop("shot", None)
                c.update(sound=False, detached=True)
                i = len(clips)
                clips.append(track)
            elif act == "layer":
                if c["kind"] == "audio":
                    raise ValueError("Выберите видео или фото")
                c["layer"] = int(number(d["layer"], 0, 1))
                c["offset"] = number(d.get("time", items[i]["pos"]), 0, 86400)
            elif act == "select":
                pass
            elif act == "move":
                t = number(d["time"], 0, 172800)
                if c["kind"] == "audio" or c.get("layer"):
                    c["offset"] = t
                    if c["kind"] == "audio" and "lane" in d:
                        c["audio_lane"] = int(number(d["lane"], 4, 304))
                else:
                    clips.pop(i)
                    pos = 0
                    i = len(clips)
                    for j, other in enumerate(clips):
                        if other["kind"] != "audio" and not other.get("layer"):
                            if t < pos + other["duration"] / 2:
                                i = j
                                break
                            pos += other["duration"]
                    clips.insert(i, c)
            elif act == "edit":
                image = c["kind"] == "image"
                c["start"] = (
                    0
                    if image
                    else number(d.get("start", c["start"]), 0, c["length"] - 0.04)
                )
                length = 3600 if image else c["length"] - c["start"]
                c["duration"] = number(d["duration"], 0.04, length + 1e-6)
                c["gain"] = number(d.get("gain", c["gain"]), 0, 300)
                c["offset"] = number(d.get("offset", c["offset"]), 0, 86400)
                c["caption"] = str(d.get("caption", c["caption"]))[:300]
            elif act == "remove":
                clips.pop(i)
                i = min(i, len(clips) - 1)
            elif act in ("left", "right"):
                step = 1 if act == "right" else -1
                audio = c["kind"] == "audio"
                if audio or c.get("layer"):
                    c["offset"] = max(0, c["offset"] + step)
                else:
                    for j in range(i + step, len(clips) if step > 0 else -1, step):
                        if clips[j]["kind"] != "audio" and not clips[j].get("layer"):
                            clips[i], clips[j] = clips[j], clips[i]
                            i = j
                            break
            elif act in ("split", "duplicate"):
                if len(clips) >= 300:
                    raise ValueError("Достигнут предел в 300 клипов")
                second = c.copy()
                if act == "split":
                    at = number(d["at"], 0.04, c["duration"] - 0.04)
                    second["duration"] = round(c["duration"] - at, 6)
                    if c["kind"] != "image":
                        second["start"] += at
                    c["duration"] = at
                if c["kind"] == "audio" or c.get("layer"):
                    second["offset"] += c["duration"]
                i += 1
                clips.insert(i, second)
            else:
                raise ValueError("Неизвестная операция")
            p["selected"] = i

    def begin(self, act, d):
        if act.startswith("story-"):
            if act in ("story-plan", "story-auto"):
                timing.limit(d)
                storyboard.check_text(d.get("brief"))
                if d.get("music"):
                    if not d.get("track") or probe(d["track"])["kind"] != "audio":
                        raise ValueError("Выберите песню")
                else:
                    number(d.get("seconds", ""), 2, 600)
            if act == "story-retake":
                self.edit_shot(d)
            if act in ("story-resume", "story-retake") and not self.p.get("story"):
                raise ValueError("Сначала создайте раскадровку")
        elif act == "generate":
            timing.target(d)
            if not str(d.get("prompt", "")).strip():
                raise ValueError("Опиши сцену и движение")
            for key in ("image", "end"):
                if d.get(key) and probe(d[key])["kind"] != "image":
                    raise ValueError("Нужно фото")
        elif not any(c["kind"] != "audio" for c in self.p["clips"]):
            raise ValueError("Добавь видео или фото")
        self._reserve()
        self.status = "В очереди студии"

        def stopped():
            with self.lock:
                self.cancel.set()
                self._finish()

        try:
            if (
                act in ("generate", "enhance")
                or act.startswith("story-")
                or (act == "export" and d.get("upscaler"))
            ):
                creative.submit(
                    self.job, "video", "desktop", lambda: self.run(act, d), stopped
                )
            else:
                threading.Thread(target=self.run, args=(act, d), daemon=True).start()
        except Exception:
            stopped()
            raise

    def upscale(self, paths, mode):
        return enhance.run(self, paths, mode)

    def run(self, act, d):
        try:
            with self.lock:
                if self.cancel.is_set() or self.closed:
                    return
                self._worker = threading.current_thread()
            if act.startswith("story-"):
                from .director import run

                run(self, act, d)
            elif act == "enhance":
                p = enhance.project(self, d, int(d["index"]))
                with self.lock:
                    if self.cancel.is_set():
                        return
                    self.commit(p)
                    self.status = "Детализация улучшена · отмена вернёт исходник"
            elif act == "generate":
                from .generator import generate

                path = generate(
                    self.web,
                    self.base / "generated",
                    d,
                    self.cancel,
                    lambda msg: setattr(self, "status", msg),
                )
                if self.cancel.is_set():
                    return
                p = copy.deepcopy(self.p)
                self.change(p, "import", {"paths": [path]})
                with self.lock:
                    if self.cancel.is_set():
                        return
                    self.commit(p)
                    self.status = "H3 Flash · сцена добавлена в монтаж"
            else:
                preview = act == "preview"
                self.status = (
                    "Собираю предпросмотр…"
                    if preview
                    else "Экспорт MP4 · H.264 · 24 кадра/с"
                )
                path = (
                    self.cache / "preview.mp4"
                    if preview
                    else self.exports / (self.job + ".mp4")
                )
                if preview:
                    key = (
                        self.p["format"],
                        self.p["fade"],
                        self.p.get("muted", []),
                        self.p["clips"],
                        [file_stamp(Path(c["path"])) for c in self.p["clips"]],
                    )
                    try:
                        cached = file_stamp(path)
                    except FileNotFoundError:
                        cached = None
                    if cached is None or self.preview_key != (key, cached):
                        render(self.p, path, True, self.cancel)
                        if self.cancel.is_set():
                            return
                        cached = file_stamp(path)
                else:
                    render(enhance.project(self, d), path, False, self.cancel)
                with self.lock:
                    if self.cancel.is_set():
                        return
                    if preview:
                        self.preview_key = (copy.deepcopy(key), cached)
                        self.play = str(path)
                    self.status = "Готово · " + str(path)
        except Exception as exc:
            if not self.cancel.is_set():
                logging.getLogger("ely.video").error("Видеостудия · %s: %s", act, exc, exc_info=True)
                self.status = str(exc)[:500] or type(exc).__name__
        finally:
            self._finish()

def current(web) -> Studio:
    """Use a shared edit for the panel, studio imports and Eliza's tools."""
    studio = web.plugin_of("video").studio
    with studio.lock:
        studio.web = web
        web._video_studio = studio
    return studio

def handle(web, data):
    return current(web).call(data)
