"""Compose panels and keep cast information consistent across pages."""
from copy import deepcopy

from .book import item, layout, page_box, slots

DIGITAL = "Digital Manga"
MODERN = {DIGITAL, "Manhwa", "Anime Illustration", "Авторский стиль"}
LAYOUTS = {"auto": "Постановка Элизы", "portrait": "Большой портрет", "wide": "Панорама",
           "portrait_right": "Портрет справа", "portrait_left": "Портрет слева",
           "grid": "Сетка", "strip": "Вертикальная лента"}
GUIDE = """
Direct the page. Choose portrait for a lead figure with side panels, portrait_left or portrait_right
for a fixed side, wide for a panorama above details, or grid. Prefer portrait for Digital Manga.
For each group of {per} shots set focus=true exactly once, preferably first or last, on a character scene.
Choose letter from caption, bubble, thought and sfx. Set side to left or right and leave room for lettering.
Vary action and camera angle. For the focus shot supply two independent English descriptions.
In scenery describe only the empty location and lighting. In gesture describe the pose, expression, action
and props without a background. Leave both empty for other shots. Keep names identical in cast and actors.
Transliterate names in shot and change. Preserve the supplied card's name and description."""


def schema_for(schema):
    spec = deepcopy(schema)
    spec["properties"]["composition"] = {"type": "string", "enum": [k for k in LAYOUTS if k not in ("auto", "strip")]}
    spec["required"].append("composition")
    frame = spec["properties"]["panels"]["items"]
    frame["properties"].update(scenery={"type": "string"}, gesture={"type": "string"}, focus={"type": "boolean"},
                               letter={"type": "string", "enum": ["caption", "bubble", "thought", "sfx"]},
                               side={"type": "string", "enum": ["left", "right"]})
    frame["required"].extend(["focus", "letter", "side", "scenery", "gesture"])
    return spec


def rects(book, ps):
    count = len(ps)
    kind = book.get("layout", "auto")
    if book["style"] == "Вебтун":
        kind = "strip"
    if kind == "auto":
        kind = book.get("composition", "grid")
    if count == 1 or kind not in ("portrait", "portrait_left", "portrait_right", "wide"):
        return list(layout(book, count, strip=kind == "strip"))
    left, top, width, span, gap = page_box(book)
    focus = next((i for i, p in enumerate(ps) if p.get("focus")), 0)
    if kind == "wide":
        rows = (count - 2) // 3 + 1
        h = round(span * (.47 if rows == 1 else .37))
        boxes = []
        for row, (y, by) in enumerate(slots(span-h-gap, rows, gap)):
            columns = slots(width, min(3, count-1-row*3), gap)
            if book["direction"] == "rtl":
                columns.reverse()
            boxes.extend((left+x, top+h+gap+y, w, by) for x, w in columns)
        boxes.insert(focus, (left, top, width, h))
        return boxes
    right = book["direction"] == "rtl"
    if focus == count-1:
        right = not right
    if kind in ("portrait_left", "portrait_right"):
        right = kind == "portrait_right"
    small = round(width * (.44 if count < 5 else .475))
    side = left if right else left+width-small
    boxes = [(side, top+y, small, h) for y, h in slots(span, count-1, gap)]
    boxes.insert(focus, (left+small+gap if right else left, top, width-small-gap, span))
    return boxes


def compose(book, rows):
    ps = [p for p in rows if p["kind"] == "panel" and not p.get("cutout")]
    if not 1 <= len(ps) <= 8:
        raise ValueError("Автовёрстка рассчитана на 1–8 сцен")
    margin, _, width, _, _ = page_box(book)
    boxes = rects(book, ps)
    figures = {d["owner"] for d in rows if d.get("cutout") and d.get("owner")}
    for p, rect in zip(ps, boxes, strict=True):
        x, y, w, h = rect
        p.update(x=x, y=y, w=w, h=h)
        for d in rows:
            if d.get("owner") != p["id"]:
                continue
            if d.get("cutout"):
                extra = min(140, w//4, x-margin if x > margin else margin+width-x-w)
                d.update(x=x-extra if x > margin else x, y=y+int(h*.105), w=w+extra, h=h-int(h*.105))
                continue
            caption = d["kind"] == "caption"
            sound = d["kind"] == "sfx"
            tw = min(w-40, 335 if caption else 370, max(178, int(w*.68)))
            th = min(h-32, 120 if caption else 182)
            left = d.get("side") != "right"

            portrait = p["actors"] and h > w*1.25 and h >= 440
            up = bool(portrait and d["kind"] == "bubble")
            top = h-th-24 if sound or (portrait and caption) else round(h*.41) if up else 20
            for main, (mx, my, mw, mh) in zip(ps, boxes, strict=True):
                if main["id"] not in figures or main is p or my >= y+h or my+mh <= y:
                    continue
                left = mx > x
                tw = min(tw, w-36-min(140, mw//4))
            d.update(x=x+18 if left else x+w-18-tw, y=y+top,
                     w=tw, h=th, tail=.8 if left else .2, up=up)


def direct(book, plan, source, floating):
    book.update(layout="auto", composition=plan.get("composition") or "portrait",
                direction="rtl" if book["style"] in (DIGITAL, "Манга", "Цветная манга") else "ltr",
                model="CottonMoss", influence=74)
    offset = 0
    for page in book["pages"]:
        ps = [p for p in page if p["kind"] == "panel"]
        for p, row in zip(ps, source[offset:offset+len(ps)], strict=True):
            p.update(mode="scene", focus=row.get("focus") is True)
            for d in page:
                if d.get("owner") == p["id"]:
                    k = row.get("letter")
                    if k in ("bubble", "thought", "caption", "sfx"):
                        d.update(kind=k, side=row.get("side"), family="Balsamiq Sans",
                                 font=78 if k == "sfx" else 32, angle=-7 if k == "sfx" else 0)
        scenes = source[offset:offset+len(ps)]
        offset += len(ps)
        hero = next((p for p in ps if p["actors"] and p["focus"]), None)
        if not hero:
            hero = next((p for p in ps if p["actors"]), None)
        if hero:
            for p in ps:
                p["focus"] = p is hero
            if floating:
                frame = scenes[ps.index(hero)]
                figure = item("panel", 0, 0, 500, 960, shot=frame.get("gesture") or hero["shot"], actors=hero["actors"],
                              owner=hero["id"], cutout=True, mode="scene")
                hero.update(backdrop=True, actors="", original_shot=hero["shot"],
                            shot=frame.get("scenery") or book["place"] or "empty establishing shot")
                page.insert(len(ps), figure)
        compose(book, page)
    return book


def pin_cast(plan, card):
    """Keep the selected cast card even if the response uses another writing system."""
    name, _, desc = card.partition("|")
    name = name.strip()
    if not name:
        return
    aliases = {name.casefold()}
    if name.casefold() in ("eliza", "элиза"):
        aliases.update(("eliza", "элиза"))

    def canonical(actor):
        return name if actor.strip().casefold() in aliases else actor.strip()

    entries = {}
    for line in plan.get("cast", "").splitlines():
        key, _, value = line.partition("|")
        if key.strip():
            entries[canonical(key)] = value.strip()
    entries[name] = desc.strip() or entries.get(name, "")
    for p in plan["panels"]:
        names = [canonical(n) for n in p.get("actors", "").split(",") if n.strip()]
        p["actors"] = ", ".join(dict.fromkeys(names))
    plan["cast"] = "\n".join(f"{key} | {value}" for key, value in entries.items())
