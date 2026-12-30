"""Shared storyboard projects. Clients address books and shots, never server paths."""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import secrets
import threading
import time
from pathlib import Path

from ely.core.creative import creative

from . import batch, story
from .book import STYLES, Store, W, height, item, panels, record, request
from .planning import DirectionError, series, validate

_KEY = re.compile("[a-f0-9]{14}")
_LOG = logging.getLogger("ely.comics")


def _root(studio):
    root = Path(studio.ctx.cfg.paths.home) / "comics"
    if root.is_symlink():
        raise ValueError("Проверьте каталог комиксов")
    return root


def _store(root, key):
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ValueError("Неизвестная книга")
    directory = root / key
    if any(p.is_symlink() for p in (directory, directory / "book.json", directory / "assets",
                                     directory / "history", directory / ".lock")):
        raise ValueError("В каталоге книги обнаружена ссылка")
    return Store(directory)


def _read(store):
    try:
        book = store.read()
        if book.get("space", {}).get("version") != 1:
            raise ValueError
        return book
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
        raise ValueError("Не удалось открыть раскадровку") from error


def _models(studio):
    return [{"name": m.name, "title": m.title or m.name, "base": m.base,
             "scene": bool(batch.scene_limit(m.base))} for m in studio.registry.models()]


def _selected_model(studio, name):
    matches = [row for row in _models(studio) if row["name"] == name]
    if not isinstance(name, str) or len(matches) != 1:
        raise ValueError("Выбранной модели больше нет. Обновите список моделей.")
    return matches[0]


def _choose(studio, name):
    return "" if name == "" else _selected_model(studio, name)["name"]


def _shelf(studio, root):
    books = []
    if root.is_dir():
        for path in root.iterdir():
            if not _KEY.fullmatch(path.name):
                continue
            try:
                store = _store(root, path.name)
                b = _read(store)
                books.append({"key": path.name, "title": str(b["title"])[:120],
                              "count": _count(b), "updated": store.path.stat().st_mtime})
            except (OSError, ValueError, KeyError, TypeError):
                continue
    books.sort(key=lambda row: row["updated"], reverse=True)
    return {"books": books, "models": _models(studio), "styles": list(STYLES)[:8]}


def _number(value, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"Выберите число от {lo} до {hi}")
    return value


def _count(book):
    # Only a draft still being planned has a fixed target. Layers can change finished pages.
    if "plan" in book["space"]:
        return book["space"]["count"]
    return sum(1 for panel in panels(book) if not panel["hidden"])


def _shots(book):
    for page_idx, page in enumerate(book["pages"], 1):
        for p in page:
            if p["kind"] == "panel" and not p["hidden"]:
                text = next((d for d in page if not d.get("hidden") and d.get("owner") == p["id"] and d["kind"] in
                             ("bubble", "caption", "thought", "sfx")), None)
                yield page_idx, page, p, text


def _present(store, path):
    if not isinstance(path, str) or not re.fullmatch(r"assets/[0-9a-f]{32}\.(?:png|jpeg|webp)", path):
        return False
    file = store.root / path
    try:
        return not file.is_symlink() and file.is_file() and file.stat().st_size > 0
    except OSError:
        return False


def _chapter(store, book, data):
    meta = book["space"]
    if "plan" in meta:
        raise ValueError("Сначала завершите раскадровку текущей главы")
    idea = data.get("idea")
    validate(idea)
    count = _number(data.get("count", 6), 1, 24)
    per = _number(data.get("per", meta["per"]), 1, 8)
    shots = list(_shots(book))
    if not shots:
        raise ValueError("Покажите хотя бы один кадр предыдущей главы")
    tail = [{"shot": p["shot"][:350], "line": text["text"][:200] if text else ""}
            for _, _, p, text in shots[-3:]]
    context = {"title": book["title"][:120], "place": book["place"][:400], "previous": tail,
               "cast": {n[:64]: str(card.get("desc", ""))[:200] for n, card in list(book["cast"].items())[:12]}}
    chapters = meta.setdefault("chapters", [{"title": book["title"]}])
    chapters.append({"title": idea.strip().splitlines()[0][:80], "idea": idea.strip()})
    meta.update(count=len(shots)+count, per=per, script=data.get("script") is True,
                plan={"panels": []}, pending={"start": len(book["pages"]), "size": count,
                                              "context": json.dumps(context, ensure_ascii=False)})
    store.save(book)


def _view(store, key, book, job):
    meta = book["space"]
    shots = list(_shots(book))
    frames = [{"page": page, "chapter": p.get("chapter", 1), "shot": p["shot"], "line": text["text"] if text else "",
               "ready": _present(store, p["src"]), "id": p["id"], "model": (p["history"] or [{}])[-1].get("model", "")}
              for page, _, p, text in shots]
    starts = {}
    for index, frame in enumerate(frames):
        starts.setdefault(frame["chapter"], index)
    chapters = [{"title": row["title"], "slot": starts[n], "number": n}
                for n, row in enumerate(meta.get("chapters", [{"title": book["title"]}]), 1) if n in starts]
    busy = bool(job and "finished" not in job)
    note = job.get("text", "") if job else ""
    if job and job.get("state") == "ошибка" and job.get("phase") != "plan":
        note = "Не удалось нарисовать кадр. Проверьте модель и журнал Imagine. Готовые кадры сохранены."
    if job and job.get("state") == "остановлено":
        note = "Остановлено. Можно продолжить с сохранённого кадра."
    if not busy and not note and any(p["src"] and not f["ready"] for (_, _, p, _), f in zip(shots, frames, strict=True)):
        note = "Часть рисунков недоступна. Верните файлы в книгу или дорисуйте недостающие кадры."
    if not frames and "plan" not in meta:
        note = "В книге нет видимых кадров. Откройте слои в Desktop и покажите или добавьте кадр."
    if not busy and not note and "plan" not in meta and sum(not f["ready"] for f in frames) > 120:
        note = "За один запуск рисую до 120 кадров. Для следующей серии нажмите «Нарисовать остальные» ещё раз."
    return {"key": key, "rev": book["rev"], "title": book["title"], "style": book["style"],
            "model": book["model"], "count": _count(book), "per": meta["per"], "planned": len(frames),
            "busy": busy, "phase": job.get("phase", "render") if busy else "", "note": note,
            "chapters": chapters, "frames": frames, "done": sum(1 for f in frames if f["ready"])}


def _picture(store, path, size):
    from PIL import Image
    if not _present(store, path):
        raise ValueError("Нет изображения кадра")
    with Image.open(store.asset(path), formats=["PNG", "JPEG", "WEBP"]) as image:
        if image.width * image.height > 50_000_000:
            raise ValueError("Слишком большое изображение")
        image.thumbnail(size)
        return image.convert("RGB")


def _preview(store, book, slot, sheet):
    from PIL import Image, ImageOps
    rows = list(_shots(book))
    page, _, panel, _ = rows[_number(slot, 0, len(rows)-1)]
    bubbles = []
    if sheet:
        h = height(book)
        image = Image.new("RGB", (W//2, h//2), "#fffaf4")
        for number, _, p, text in rows:
            if number != page:
                continue
            x, y, w, span = (int(p[k]) for k in ("x", "y", "w", "h"))
            if not (0 <= x < W and 0 <= y < h and 2 <= w <= W and 2 <= span <= h):
                raise ValueError("Проверьте размеры кадра")
            size = (w//2, span//2)
            if _present(store, p["src"]):
                shot = ImageOps.fit(_picture(store, p["src"], image.size), size)
            else:
                shot = Image.new("RGB", size, "#39324d")
            image.paste(shot, (x//2, y//2))
            if text:
                bubbles.append({"x": (x+20)/W, "y": (y+20)/h,
                                "w": max(1, min(w-40, 520))/W, "line": text["text"][:400]})
    else:
        image = _picture(store, panel["src"], (900, 900))
    stream = io.BytesIO()
    image.save(stream, "JPEG", quality=87)
    return {"jpeg": base64.b64encode(stream.getvalue()).decode("ascii"), "bubbles": bubbles}


def _plan(studio, store, book):
    job, stop = "plan-" + secrets.token_hex(12), threading.Event()
    meta = book["space"]
    options = {"action": "comic_plan", "idea": book["idea"], "count": meta["count"],
               "style": book["style"], "per": meta["per"], "script": meta["script"]}

    pending = meta.get("pending")
    if "chapters" in meta or "pending" in meta:
        chapters = meta.get("chapters")
        if (not isinstance(chapters, list) or len(chapters) < 2
                or not isinstance(pending, dict) or type(pending.get("size")) is not int
                or not 1 <= pending["size"] <= 24 or not isinstance(pending.get("context"), str)
                or not isinstance(chapters[-1], dict) or not isinstance(chapters[-1].get("idea"), str)):
            raise ValueError("Не удалось определить начало главы. Проверьте сохранённую книгу.")
        chapter = chapters[-1]
        start = pending.get("start")
        if (type(start) is not int or not 0 < start <= len(book["pages"])
                or any(p.get("chapter") != len(chapters) for page in book["pages"][start:]
                       for p in page if p["kind"] == "panel")
                or any(p.get("chapter") == len(chapters) for page in book["pages"][:start]
                       for p in page if p["kind"] == "panel")
                or len(list(_shots(book))) - len(meta["plan"]["panels"]) != meta["count"] - pending["size"]):
            raise ValueError("Страницы изменились. Проверьте начало главы.")
        options.update(idea=chapter["idea"], count=pending["size"], chapter_context=pending["context"])

    def checkpoint(plan):
        pages = story.board(plan, book["style"], meta["per"], direct=False)
        previous = {"pages": book["pages"][start:] if pending else book["pages"]}
        for old, new in zip(_shots(previous), _shots(pages), strict=False):
            prior, caption = old[2:]
            current, bubble = new[2:]
            if prior["shot"] != current["shot"]:
                raise DirectionError("Изменились сохранённые кадры. Проверьте текущую главу.")
            current.update(id=prior["id"], seed=prior["seed"])
            if bubble:
                bubble["owner"] = prior["id"]
                if caption:
                    bubble["id"] = caption["id"]
        for panel in panels(pages):
            for actor in panel["actors"].split(","):
                if name := actor.strip():
                    pages["cast"].setdefault(name, {"desc": name, "refs": [], "lora": ""})
        if pending:
            for panel in panels(pages):
                panel["chapter"] = len(meta["chapters"])
            book["pages"][start:] = pages["pages"]
            for name, card in pages["cast"].items():
                book["cast"].setdefault(name, card)
            if plan.get("title"):
                chapter["title"] = plan["title"][:120]
        else:
            for field in ("pages", "cast", "title", "place", "direction"):
                book[field] = pages[field]
        if len(plan["panels"]) == options["count"]:
            meta.pop("plan", None)
            meta.pop("pending", None)
        store.save(book)

    def finish(state, note=""):
        with studio._jobs_lock:
            studio._jobs[job].update(state=state, text=note, finished=time.time())
            studio._comic_stops.pop(job, None)

    def run():
        try:
            series(lambda data: story.handle(studio, data), options, plan=meta["plan"],
                   saved=checkpoint, stop=stop)
            finish("остановлено" if stop.is_set() else "готово")
        except Exception as exc:
            _LOG.warning("Storyboard interrupted (%s)", type(exc).__name__)
            if isinstance(exc, DirectionError):
                finish("ошибка", str(exc))
            elif "времени" in str(exc):
                finish("ошибка", "Модели не хватило времени. Черновик сохранён, можно продолжить.")
            else:
                finish("ошибка", "Раскадровка прервана. Проверьте модель Элизы и версию книги.")

    studio._jobs[job] = {"at": time.time(), "state": "идёт", "scope": "", "phase": "plan", "text": ""}
    studio._comic_stops[job] = stop
    try:
        creative.submit(job, "imagine", "", run, lambda: finish("остановлено"))
    except (RuntimeError, ValueError) as error:
        finish("ошибка", "Очередь занята. Попробуйте продолжить позже.")
        _LOG.warning("Storyboard not scheduled (%s)", type(error).__name__)
    return job


def _edit(book, data):
    shots = list(_shots(book))
    _, page, p, text = shots[_number(data.get("slot"), 0, len(shots)-1)]
    if "shot" in data:
        shot = data["shot"]
        validate(shot)
        if len(shot) > 4000:
            raise ValueError("Сократите описание кадра до 4000 знаков")
        p["shot"] = shot.strip()
    if "line" in data:
        line = data["line"]
        if not isinstance(line, str) or len(line) > 400:
            raise ValueError("Сократите реплику до 400 знаков")
        if text and not line.strip():
            page.remove(text)
        elif text:
            text["text"] = line.strip()
        elif line.strip():
            page.append(item("bubble", p["x"]+25, p["y"]+24, min(432, p["w"]-44),
                             min(164, p["h"]-40), text=line.strip(), owner=p["id"]))


def _render(studio, store, book, slot):
    all_shots = [p for _, _, p, _ in _shots(book)]
    missing = {p["id"] for p in all_shots if p["src"] and not _present(store, p["src"])}
    targets = [p for p in all_shots if not p["src"] or p["id"] in missing] if slot is None else [
        all_shots[_number(slot, 0, len(all_shots)-1)]]
    targets = targets[:120]
    if not targets:
        raise ValueError("Все кадры готовы. Выберите один для перерисовки.")
    name = book["model"]
    if not name:
        raise ValueError("Выберите установленную модель для рисунков")
    limit = batch.scene_limit(_selected_model(studio, name)["base"])
    # Omit unavailable automatic references only while planning this batch. A cancelled
    # render must leave the original paths and history intact for manual recovery.
    inputs = book
    if missing:
        inputs = {**book, "pages": [
            [dict(p, src="") if p.get("id") in missing else p for p in page]
            for page in book["pages"]
        ]}
    queued = {p["id"]: idx for idx, p in enumerate(targets)}
    frames = []
    for p in targets:
        if not p["shot"].strip():
            raise ValueError("Заполните описание кадра")
        mode = "scene" if limit else "none"
        opts = request(inputs, dict(p, mode=mode), store, queued, scene_limit=limit)
        if p["src"]:
            opts["seed"] = secrets.randbelow(2**30) + 1
        frames.append(opts)

    def on_frame(index, path):
        p = targets[index]
        record(store, p, path, frames[index])
        p["seed"] = frames[index]["seed"]
        store.save(book)

    return batch.submit(studio, {"action": "comic_batch", "frames": frames}, on_frame=on_frame)["job"]


def handle(studio, data):
    op = data.get("op")
    root = _root(studio)
    if op == "shelf":
        return _shelf(studio, root)
    if op in ("preview", "sheet"):
        store = _store(root, data.get("key"))
        return _preview(store, _read(store), data.get("slot"), op == "sheet")
    with studio._comic_lock:
        if studio._studio_closed:
            raise ValueError("Студия закрыта")
        if op == "create":
            idea = data.get("idea")
            validate(idea)
            count = _number(data.get("count", 6), 1, 24)
            per = _number(data.get("per", 3), 1, 8)
            style = data.get("style", "Digital Manga")
            if not isinstance(style, str) or style not in STYLES:
                raise ValueError("Выберите стиль")
            key = secrets.token_hex(7)
            store = _store(root, key)
            book = story.board({"panels": [{"shot": ""}]}, style, per, direct=False)
            book.update(pages=[[]], title=idea.strip()[:72], idea=idea.strip(),
                        model=_choose(studio, data.get("model", "")),
                        space={"version": 1, "count": count, "per": per,
                               "script": data.get("script") is True, "plan": {"panels": []}})
            store.save(book)
        else:
            key = data.get("key")
            store = _store(root, key)
            book = _read(store)
        with studio._jobs_lock:
            ident = studio._comic_books.get(key)
            job = studio._jobs.get(ident, {})
            busy = bool(job and "finished" not in job)
            if op == "stop" and busy:
                batch.submit(studio, {"action": "comic_stop", "job": ident})
            if op in ("open", "stop"):
                return _view(store, key, _read(store), job)
            if busy:
                raise ValueError("Дождитесь завершения или остановите задачу")
            if op != "create" and (type(data.get("rev")) is not int or data["rev"] != book["rev"]):
                raise ValueError("Книга изменилась. Откройте её снова.")
            if op == "chapter":
                _chapter(store, book, data)
            if op in ("continue", "create", "chapter") and "plan" in book["space"]:
                studio._comic_books[key] = _plan(studio, store, book)
            elif op in ("save", "render") and "plan" not in book["space"]:
                model = data.get("model", book["model"])
                if model != book["model"]:
                    model = _choose(studio, model)
                if op == "save" and ("shot" in data or "line" in data):
                    _edit(book, data)
                if op == "render" and model != book["model"]:
                    raise ValueError("Сначала сохраните выбранную модель")
                if op == "save":
                    book["model"] = model
                    store.save(book)
                if op == "render":
                    studio._comic_books[key] = _render(studio, store, book, data.get("slot"))
                else:
                    studio._comic_books.pop(key, None)
            else:
                raise ValueError("Проверьте этап работы над книгой")
            return _view(store, key, _read(store), studio._jobs.get(studio._comic_books.get(key), {}))
