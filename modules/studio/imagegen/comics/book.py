"""Manage a portable comic project, assets, revisions and panel continuity."""
import hashlib
import json
import re
import secrets
import shutil
import tempfile
from pathlib import Path

from ely.core.heavy import open_lock, try_lock
from ely.core.studio_store import atomic_write

STYLES = {
    "Манга": "Japanese monochrome manga, crisp black ink, white paper, screentones, dramatic lighting",
    "Digital Manga": "Full color digital manga, delicate tapered contours, luminous expressive eyes, glossy hair highlights, layered cel shadows, cinematic ambient light, vivid color harmony",
    "Manhwa": "Full color Korean manhwa, elegant fine linework, refined facial anatomy, pastel gradients, luminous rim lighting and detailed painted backgrounds",
    "Anime Illustration": "Full color cinematic anime key visual, expressive acting, richly painted environment, depth of field, bounced light, atmospheric perspective",
    "Авторский стиль": "Use the supplied visual language, matching palette, brushwork and shading",
    "Цветная манга": "Full color Japanese manga, clean pen lines, cel shading",
    "Вебтун": "Korean manhwa, polished digital color webtoon, dramatic light",
    "Комикс": "American comic book, bold black contours, halftone shading, limited spot colors",
    "Графический роман": "European graphic novel, fine expressive pen lines and watercolor washes",
    "Свой стиль": "",
}
W = 1200


def height(book):
    return 2700 if book["style"] == "Вебтун" else 1700


def legacy_page(book):
    return "show_title" not in book and "show_numbers" not in book


def page_box(book):

    if legacy_page(book):
        return 52, 112, W-104, height(book)-188, 20
    top = 98 if book.get("show_title") else 0
    bottom = 76 if book.get("show_numbers") else 0
    return 0, top, W, height(book)-top-bottom, 10


def reframe(book, show_title, show_numbers):

    left, top, width, span, _ = page_box(book)
    book.update(show_title=show_title, show_numbers=show_numbers)
    x, y, w, h, _ = page_box(book)
    for page in book["pages"]:
        for layer in page:
            for key, size, origin, start, scale in (("x", "w", left, x, w/width), ("y", "h", top, y, h/span)):
                a = layer[key]-origin
                layer[key] = start + round(a*scale)
                layer[size] = max(1, round((a+layer[size])*scale) - round(a*scale))


def slots(size, count, gap):

    edges = [(size+gap)*i//count for i in range(count+1)]
    return [(a, b-a-gap) for a, b in zip(edges, edges[1:], strict=False)]


def layout(book, count, *, strip=False):
    left, top, width, span, gap = page_box(book)
    rows = count if strip or book["style"] == "Вебтун" else (count + 1) // 2
    for r, (y, h) in enumerate(slots(span, rows, gap)):
        n = 1 if rows == count or (r == 0 and count % 2) else 2
        columns = slots(width, n, gap)
        if book["direction"] == "rtl":
            columns.reverse()
        for x, w in columns:
            yield left+x, top+y, w, h


def item(kind, x, y, w, h, **kw):
    return {"id": secrets.token_hex(7), "kind": kind, "x": x, "y": y, "w": w, "h": h, "angle": 0, "skew": 0,
                "text": "", "shot": "", "actors": "", "change": "", "src": "", "history": [], "seed": secrets.randbelow(2**30)+1,
                "zoom": 1., "dx": 0, "dy": 0, "font": 36, "effect": "", "refs": [], "hidden": False} | kw


class Store:
    def __init__(self, directory):
        self.root = Path(directory).resolve()
        self.path = self.root / "book.json"

    def asset(self, rel):
        path = (self.root / rel).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Файл вне проекта")
        return path

    def keep(self, path):
        from PIL import Image
        path = Path(path)
        with path.open("rb") as stream:
            with Image.open(stream) as im:
                if im.format not in ("PNG", "JPEG", "WEBP") or im.width * im.height > 50000000:
                    raise ValueError("Нужна картинка PNG, JPEG или WebP до 50 Мп")
                suffix = im.format.lower()
                im.verify()
            stream.seek(0)
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        rel = f"assets/{digest[:32]}.{suffix}"
        dest = self.root / rel
        if dest.is_symlink() or dest.parent.is_symlink():
            raise ValueError("Запись по ссылке запрещена")
        dest.parent.mkdir(exist_ok=True, parents=True)
        if dest.exists():
            with dest.open("rb") as saved:
                if hashlib.file_digest(saved, "sha256").hexdigest() != digest:
                    raise ValueError(f"Копия изображения изменена. Проверь {rel}")
        else:
            with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".import-") as folder:
                tmp = Path(folder) / "image"
                shutil.copyfile(path, tmp)
                with tmp.open("rb") as saved:
                    if hashlib.file_digest(saved, "sha256").hexdigest() != digest:
                        raise ValueError("Изображение изменилось во время импорта")
                tmp.replace(dest)
        return rel

    def read(self, path=None):
        b = json.loads((path or self.path).read_text(encoding="utf-8"))
        if b.get("version") != 1 or not b.get("pages") or b.get("style") not in STYLES:
            raise ValueError("Неизвестный формат книги")
        for page in b["pages"]:
            for p in page:
                for asset in [p.get("src"), *p.get("refs", [])]:
                    if asset:
                        self.asset(asset)
        return b

    def save(self, b):
        self.root.mkdir(parents=True, exist_ok=True)
        with open_lock(self.root / ".lock") as lock:
            try_lock(lock, wait=True)
            if self.path.is_symlink():
                raise ValueError("Запись по ссылке запрещена")
            rev = self.read()["rev"] if self.path.exists() else 0
            if rev != b["rev"]:
                raise ValueError("Проект изменён в другом окне. Открой последнюю версию")
            content = json.dumps(b | {"rev": rev + 1}, ensure_ascii=False, indent=1)
            if rev:
                backup = self.root / "history" / f"{rev:08}.json"
                atomic_write(backup, self.path.read_bytes())
            atomic_write(self.path, content)
            b["rev"] = rev + 1


def panels(book):
    return (p for page in book["pages"] for p in page if p["kind"] == "panel")


def memory(book, panel, *, shot=""):
    from .planning import visual_changes

    state = {}
    for p in panels(book):
        for key, value in visual_changes(p["change"]):
            if value is None:
                state.pop(key, None)
            else:
                state[key] = value
        if p["id"] == (panel.get("owner") if panel.get("cutout") else panel["id"]):
            break
    facts = (f"{k}: {v}" if v else k for k, v in state.items())
    return ", ".join(fact for fact in facts if fact not in shot)


_CLOSE = re.compile(r"^(?:(?:extreme |tight )?close[- ]?up|insert(?: shot)?|macro(?: shot)?|(?:сверх)?крупный план|деталь)\b", re.I)
_HANDS = re.compile(r"\b(?:hands?|fingers?|thumbs?|wrists?|palms?|sleeves?|gloves?|кулак\w*|рук\w*|ладон\w*|пальц\w*|кист[ьи]|перчатк\w*)\b", re.I)
_PORTRAIT = re.compile(
    r"\b(?:face[sd]?|facial|portrait|eyes?|eyebrows?|eyelids?|freckles?|hair|head|lips?|mouth|"
    r"nose|cheeks?|chin|jaw|smil\w*|gaze|лиц[аоеу]|портрет\w*|глаз\w*|щёк\w*|щек\w*|губ\w*|"
    r"волос\w*|улыб\w*|взгляд\w*|веснуш\w*)\b", re.I)


def _without_portrait(text):
    return ", ".join(part.strip() for part in text.split(",") if not _PORTRAIT.search(part))


def _panel_text(*parts):
    return ". ".join(part.strip().removesuffix(".") for part in parts if part and part.strip())


def _insert(text):
    return _CLOSE.match(text.strip()) and _HANDS.search(text) and not _PORTRAIT.search(text)


def request(book, panel, store=None, queued=None, *, scene_limit=6):
    queued = queued or {}
    anchors, identities = [], {}
    mode = panel.get("mode", "edit")
    scene = mode == "scene"
    names = [n.strip() for n in panel["actors"].split(",") if n.strip()]
    desc, refs, loras = [], list(panel["refs"]), [book["loras"]]
    for n in names:
        if n not in book["cast"]:
            raise ValueError(f"В справочнике нет героя «{n}»")
        card = book["cast"][n]
        desc.append(card["desc"] or n)
        for path in card["refs"][:2]:
            refs.append(path)
            identities.setdefault(path, []).append(n)
        loras.append(card["lora"])
        if not (card["refs"] or card["lora"] or book["loras"] or panel["refs"]) and mode in ("edit", "scene"):
            for prev in panels(book):
                if prev["id"] == panel["id"]:
                    break
                if prev["hidden"] or prev["actors"].strip() != n:
                    continue
                if scene and (_insert(prev["shot"]) or prev.get("backdrop")):
                    continue
                if prev["src"]:
                    refs.append(prev["src"])
                    identities.setdefault(prev["src"], []).append(n)
                    break
                if prev["id"] in queued:
                    idx = queued[prev["id"]]
                    anchors.append(idx)
                    identities.setdefault(idx, []).append(n)
                    break
    place = "" if panel.get("cutout") else book["location_ref"]

    separate = panel.get("backdrop") or panel.get("cutout")
    if scene and not place and not separate:
        for prev in panels(book):
            if prev["id"] == panel["id"]:
                break
            if prev["hidden"] or prev.get("cutout") or _insert(prev["shot"]):
                continue

            cast = {actor.strip() for actor in prev["actors"].split(",") if actor.strip()}
            if cast.difference(names):
                continue
            if cast and identities:
                # An extra group image can override a named portrait.
                continue
            if prev["src"]:
                place = prev["src"]
                break
            if prev["id"] in queued:
                anchors.append(queued[prev["id"]])
                break
    anchors = list(dict.fromkeys(anchors))
    refs = list(dict.fromkeys(filter(None, refs + [place, book["style_ref"]])))
    ratio = max(.48, min(2.2, panel["w"] / panel["h"]))
    from .planning import camera_only, recover_shot

    shot, setting = panel["shot"], book["place"]
    if camera_only(shot) and not separate:
        shot = recover_shot(panel, "")
    if panel.get("backdrop"):
        scenery = shot if panel.get("original_shot") else setting
        shot = "Scenery only, empty background, atmospheric establishing view, no people, no figures. " + scenery
        if setting == scenery:
            setting = ""
    if panel.get("cutout"):
        shot = ("Isolated single adult character on a completely plain white studio backdrop, centered, "
                "three-quarter body portrait, clear uninterrupted silhouette, no scenery or shadows. "
                "Character action only: " + shot)
        setting = "pure white background to all four edges"
    if not separate and setting and setting in shot:
        setting = ""
    state = "" if separate else memory(book, panel, shot=shot)
    style = STYLES[book["style"]]
    if panel.get("backdrop"):
        style = _without_portrait(style)
    elif not separate and _insert(shot):
        from ely.core.refusal import minor_in_art

        # Never remove context needed by the batch safety check.
        if not minor_in_art(_panel_text(shot, *desc, setting, state, style, book["look"])):
            desc = [_without_portrait(card) for card in desc]
            style = _without_portrait(style)
            setting = "tight crop around the hands, softly blurred background"
    prompt = _panel_text(shot, *desc, setting, state, style, book["look"],
                         "single panel, no lettering, no speech bubbles, no borders")
    opts = {"prompt": prompt, "model": book["model"], "seed": panel["seed"],
                "width": round(24 * ratio**.5)*32, "height": round(24 / ratio**.5)*32,
                "loras": ", ".join(filter(None, loras))}
    if scene:
        if len(refs) + len(anchors) > scene_limit:
            raise ValueError(f"Для новой сцены выбери до {scene_limit} образцов")
        opts.update(scene_refs=[str(store.asset(r)) for r in refs] if store else [],
                    hold_strength=book.get("influence", 74)/100)
        if anchors:
            opts["from_frames"] = anchors
        if refs or anchors:
            # draw_frame places images from the active queue before saved files.
            labels = [f"Image {i}: {', '.join(identities[key])}."
                      for i, key in enumerate([*anchors, *refs], 1) if key in identities]
            opts["prompt"] = _panel_text(
                "New camera shot and action", *labels,
                "Preserve each character's identity, face shape, hair, proportions and distinctive details. "
                "Keep identities separate. Follow the current scene for clothing, pose, expression, "
                "camera and location. Do not copy the reference composition or add extra people",
                prompt,
            )
        return opts
    if (refs or anchors) and store and panel.get("mode") != "none":
        paths = [str(store.asset(r)) for r in refs]
        mode = panel.get("mode", "edit")
        if paths:
            opts["reference"] = paths[0]
        if anchors:
            opts["from_frames"] = anchors
        if mode == "edit":
            if len(paths) + len(anchors) > 10:
                raise ValueError("В один кадр помещается до 10 образцов")
            opts.update(edit=True, references=paths)
            opts["prompt"] = "Draw a new composition using the visual references. " + prompt
        else:
            opts.update(hold=mode, hold_strength=.68)
    return opts


def record(store, p, path, opts):
    source = store.keep(path)
    info = Path(path).with_suffix(".json")
    passport = json.loads(info.read_text(encoding="utf-8")) if info.exists() and info.name.startswith("imagine-") else {}
    actual = passport.get("request", {})
    warning = next((str(t) for t in passport.get("trace", []) if "несошедшийся шум" in str(t)), "")
    # The translation and node settings may differ from the editor request.
    # Copy only generation settings into portable books. Omit reference paths.
    used = {**actual, **(passport.get("applied") or {})}
    version = {"src": source, "prompt": opts.get("prompt", ""), "seed": actual.get("seed", opts.get("seed", 0)),
               "applied": {k: used[k] for k in ("prompt", "negative", "seed", "steps", "cfg", "width",
                            "height", "sampler_engine", "ddrk_profile", "scheduler", "integrator") if k in used},
               "model": Path(actual.get("model_path") or opts.get("model", "")).name,
               "settings": {k: v for k, v in opts.items() if k not in ("reference", "references", "mask", "scene_refs")}}
    if p.get("cutout"):
        from .matte import isolate
        version["original"] = source
        source, note = isolate(store, source)
        version["src"] = source
        warning = note or warning
    p["history"].append(version)
    p.update(src=source, note=warning[:145], fix="")


def export(store, book, path):
    from .paper import publish
    return publish(store, book, Path(path))
