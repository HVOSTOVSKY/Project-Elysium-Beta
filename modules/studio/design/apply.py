'Elysium'
from __future__ import annotations

import copy

SHAPES = {
    "triangle": ("Треугольник", "M50 4 L96 92 L4 92 Z", False),
    "right": ("Прямоугольный треугольник", "M4 4 L96 96 L4 96 Z", False),
    "diamond": ("Ромб", "M50 2 L98 50 L50 98 L2 50 Z", False),
    "pentagon": ("Пятиугольник", "M50 3 L97 37 L79 95 L21 95 L3 37 Z", False),
    "hexagon": ("Шестиугольник", "M25 5 L75 5 L98 50 L75 95 L25 95 L2 50 Z", False),
    "arrow": ("Стрелка", "M2 35 L58 35 L58 12 L98 50 L58 88 L58 65 L2 65 Z", False),
    "arrow2": ("Двойная стрелка", "M2 50 L28 18 L28 36 L72 36 L72 18 L98 50 L72 82 L72 64 L28 64 L28 82 Z", False),
    "chevron": ("Шеврон", "M4 8 L60 8 L96 50 L60 92 L4 92 L40 50 Z", False),
    "plus": ("Крест", "M36 4 L64 4 L64 36 L96 36 L96 64 L64 64 L64 96 L36 96 L36 64 L4 64 L4 36 L36 36 Z", False),
    "heart": ("Сердце", "M50 92 C20 70 2 52 2 30 C2 14 14 4 28 4 C38 4 46 10 50 18 C54 10 62 4 72 4 C86 4 98 14 98 30 C98 52 80 70 50 92 Z", False),
    "bubble": ("Облачко речи", "M14 6 L86 6 C93 6 98 11 98 18 L98 62 C98 69 93 74 86 74 L42 74 L20 96 L24 74 L14 74 C7 74 2 69 2 62 L2 18 C2 11 7 6 14 6 Z", False),
    "ring": ("Кольцо", "M50 2 A48 48 0 1 1 49.99 2 Z M50 26 A24 24 0 1 0 50.01 26 Z", True),
    "drop": ("Капля", "M50 2 C50 2 86 44 86 64 C86 84 70 98 50 98 C30 98 14 84 14 64 C14 44 50 2 50 2 Z", False),
    "moon": ("Полумесяц", "M62 2 A48 48 0 1 0 98 70 A38 38 0 1 1 62 2 Z", False),
    "cloud": ("Облако", "M26 86 C12 86 2 76 2 63 C2 51 11 42 23 41 C24 24 37 12 53 12 C67 12 78 21 82 34 C92 36 98 45 98 56 C98 73 86 86 70 86 Z", False),
    "burst": ("Вспышка", "M50 0 L59 30 L85 15 L70 41 L100 50 L70 59 L85 85 L59 70 L50 100 L41 70 L15 85 L30 59 L0 50 L30 41 L15 15 L41 30 Z", False),
    "frame": ("Рамка", "M2 2 L98 2 L98 98 L2 98 Z M16 16 L16 84 L84 84 L84 16 Z", True),
    "tag": ("Ярлык", "M2 20 L66 20 L98 50 L66 80 L2 80 Z M70 44 A6 6 0 1 0 70.01 44 Z", True),
}

def _hex(doc: dict, paints: list) -> str:
    if not paints:
        return ""
    p = paints[0]
    c = p.get("color", "") if p.get("kind", "solid") == "solid" else (p.get("stops") or [[0, ""]])[0][1]
    return dict(doc.get("colors") or []).get(c, c)

def _kind(n: dict) -> str:
    k = n.get("kind", "frame")
    if k == "rect":
        return "rounded" if float(n.get("radius") or 0) > 0 else "rect"
    if k == "polygon":
        return "star" if 0 < float(n.get("star") or 0) < 1 else "polygon"
    if k in ("path", "image"):
        return "pixels" if n.get("raster") else k
    return k

def context(doc: dict, frame: dict, fonts: list[str]) -> dict:
    """Format the frame and its layers as lines, matching desktop design::assist::context."""
    layers = [[n.get("id", ""), _kind(n), n.get("name", ""), round(n.get("x", 0)), round(n.get("y", 0)),
               round(n.get("w", 0)), round(n.get("h", 0)), _hex(doc, n.get("fills") or []), str(n.get("text", ""))[:120]]
              for n in (frame.get("children") or [])[:120]]
    return {"frame": {"w": round(frame.get("w", 0)), "h": round(frame.get("h", 0)), "name": frame.get("name", ""),
                      "bg": _hex(doc, frame.get("fills") or [])},
            "layers": layers, "selected": [], "fonts": fonts}

def _solid(color: str) -> dict:
    return {"kind": "solid", "color": color, "stops": [], "angle": 0, "opacity": 1}

def make(kind: str, nid: str, x: float, y: float, w: float, h: float, color: str = "#7c5cff") -> dict:
    """Create a layer as make_shape does in ui.rs."""
    n = {"id": nid, "kind": "rect", "name": "", "x": x, "y": y, "w": w, "h": h, "fills": [], "strokes": []}
    if kind == "rounded":
        n["radius"] = 24
    elif kind == "ellipse":
        n["kind"] = "ellipse"
    elif kind == "line":
        n["kind"] = "line"
        n["strokes"] = [{"paint": _solid(color), "width": 4, "dash": [], "round": True}]
    elif kind == "polygon":
        n.update(kind="polygon", sides=6)
    elif kind == "star":
        n.update(kind="polygon", sides=5, star=0.45)
    elif kind == "text":
        n.update(kind="text", text="Текст", size=48, font="Onest", fills=[_solid("ink")])
    elif kind in SHAPES:
        name, d, evenodd = SHAPES[kind]
        n.update(kind="path", path=d, vw=100, vh=100, evenodd=evenodd, name=name)
    if n["kind"] not in ("line", "text"):
        n["fills"] = [_solid(color)]
    n["name"] = n["name"] or {"rect": "Прямоугольник", "rounded": "Скруглённый прямоугольник", "ellipse": "Эллипс",
                              "line": "Линия", "polygon": "Многоугольник", "star": "Звезда", "text": "Текст"}.get(kind, kind)
    return n

def _set(n: dict, op: dict) -> None:
    for key in ("name", "text", "font"):
        if key in op:
            n[key] = op[key]
    for key in ("x", "y", "rot", "radius"):
        if key in op:
            n[key] = float(op[key])
    if "w" in op:
        n["w"] = max(1.0, float(op["w"]))
        if n.get("kind") == "text":
            n["wrap"] = True
    if "h" in op:
        n["h"] = max(0.0 if n.get("kind") == "line" else 1.0, float(op["h"]))
    if "opacity" in op:
        n["opacity"] = max(0.0, min(1.0, float(op["opacity"]) / 100))
    if "size" in op:
        n["size"] = max(6.0, min(600.0, float(op["size"])))
        if n.get("kind") == "text" and "h" not in op:
            n["h"] = round(n["size"] * 1.35 * max(1, str(n.get("text", "")).count("\n") + 1))
    if "weight" in op:
        n["weight"] = int(max(100, min(900, int(op["weight"]))))
    if "align" in op:
        n["align"] = op["align"] if op["align"] in ("left", "center", "right") else "left"
    fill, fill2 = op.get("fill"), op.get("fill2")
    if fill == "":
        n["fills"] = []
    elif fill and fill2:
        n["fills"] = [{"kind": "linear", "color": "", "stops": [[0, fill], [1, fill2]], "angle": 90, "opacity": 1}]
    elif fill:
        n["fills"] = [_solid(fill)]
    if "stroke" in op:
        w = float(op.get("stroke_w", 2))
        n["strokes"] = [] if not op["stroke"] or w <= 0 else [{"paint": _solid(op["stroke"]), "width": w, "dash": [], "round": False}]
    elif "stroke_w" in op and n.get("strokes"):
        n["strokes"][0]["width"] = float(op["stroke_w"])
    if op.get("shadow") is True and not any(e.get("kind") == "shadow" for e in n.get("effects") or []):
        n.setdefault("effects", []).append({"kind": "shadow", "x": 0, "y": 12, "blur": 32, "color": "#00000055"})
    elif op.get("shadow") is False:
        n["effects"] = [e for e in n.get("effects") or [] if e.get("kind") != "shadow"]

def apply(doc: dict, ops: list[dict], color: str = "#7c5cff") -> dict:
    """Edit the first frame in place and return the done and added fields."""
    frame = doc["pages"][0]["frames"][0]
    kids = frame.setdefault("children", [])
    used = {str(n.get("id")) for n in kids}
    ids: dict[str, str] = {}
    done, added, counter = 0, [], [len(used)]

    def fresh() -> str:
        while True:
            counter[0] += 1
            nid = f"e{counter[0]}"
            if nid not in used:
                used.add(nid)
                return nid

    for op in ops:
        oid = ids.get(str(op.get("id", "")), str(op.get("id", "")))
        at = next((i for i, n in enumerate(kids) if n.get("id") == oid), None)
        act = op.get("do")
        ok = True
        if act == "add":
            n = make(op.get("kind", "rect"), fresh(), float(op.get("x", frame["w"] * .1)), float(op.get("y", frame["h"] * .1)),
                     max(1.0, float(op.get("w", frame["w"] * .3))), max(1.0, float(op.get("h", frame["h"] * .2))), color)
            _set(n, op)
            if op.get("id"):
                ids[str(op["id"])] = n["id"]
            kids.append(n)
            added.append(n["id"])
        elif act == "set" and at is not None:
            _set(kids[at], op)
        elif act == "delete" and at is not None:
            kids.pop(at)
        elif act == "front" and at is not None:
            kids.append(kids.pop(at))
        elif act == "back" and at is not None:
            kids.insert(0, kids.pop(at))
        elif act == "bg":
            frame["fills"] = [] if op.get("fill") == "" else [_solid(op["fill"])] if op.get("fill") else frame.get("fills", [])
        elif act == "align":
            targets = {ids.get(t, t) for t in op.get("ids") or []}
            how = op.get("how")
            for n in kids:
                if n.get("id") not in targets:
                    continue
                if how == "left":
                    n["x"] = 0
                elif how == "center":
                    n["x"] = round((frame["w"] - n["w"]) / 2)
                elif how == "right":
                    n["x"] = frame["w"] - n["w"]
                elif how == "top":
                    n["y"] = 0
                elif how == "middle":
                    n["y"] = round((frame["h"] - n["h"]) / 2)
                elif how == "bottom":
                    n["y"] = frame["h"] - n["h"]
            ok = bool(targets)
        else:
            ok = False
        done += int(ok)
    return {"done": done, "added": added}

def snapshot(doc: dict) -> dict:
    return copy.deepcopy(doc)
