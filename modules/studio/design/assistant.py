'Elysium'
from __future__ import annotations

import json
import re
import threading
import time

from ely.core.llm import LLM, LLMError

_BUSY = threading.Lock()
_HEX = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
_ACTS = ("add", "set", "delete", "front", "back", "bg", "align")

_KINDS = ("rect", "rounded", "ellipse", "text", "line", "star", "polygon", "triangle", "right", "diamond",
          "pentagon", "hexagon", "arrow", "arrow2", "chevron", "plus", "heart", "bubble", "ring", "drop",
          "moon", "cloud", "burst", "frame", "tag")
_ALIGN = ("left", "center", "right", "top", "middle", "bottom")
_COLORS = ("fill", "fill2", "stroke")
_INSTRUCTION = """You are Eliza in Irida. Return proposed layout changes in ops.
Frame coordinates start at the top left, x right and y down. w and h are width and height.
Use do=add with a new ID such as new1 and a required kind. Later operations may refer to that ID.
Use set for changed fields only, delete to remove a layer, front or back to move it in the stack,
bg for frame fill (empty for transparency), align with ids and how relative to the frame.
Text fields are text, font from the list, size, weight 100–900 and wrapping width w.
Use #rrggbb for colors, fill2 for a second gradient color and percentages for opacity.
Restrict edits to the request and honor the selection. Prefer margins of at least 6% of width,
one prominent idea, up to three accents and readable text fully inside the frame."""


def _num(lo: float, hi: float) -> dict:
    return {"type": "integer", "minimum": lo, "maximum": hi}

def _schema(fonts: list[str]) -> dict:
    op = {"type": "object", "additionalProperties": False, "required": ["do"], "properties": {
        "do": {"type": "string", "enum": list(_ACTS)},
        "id": {"type": "string", "maxLength": 24},
        "kind": {"type": "string", "enum": list(_KINDS)},
        "name": {"type": "string", "maxLength": 40},
        "x": _num(-4000, 20000), "y": _num(-4000, 20000), "w": _num(0, 16384), "h": _num(0, 16384),
        "rot": _num(-360, 360), "radius": _num(0, 2000), "opacity": _num(0, 100),
        "fill": {"type": "string", "maxLength": 9}, "fill2": {"type": "string", "maxLength": 9},
        "stroke": {"type": "string", "maxLength": 9}, "stroke_w": _num(0, 200),
        "text": {"type": "string", "maxLength": 600},
        "font": {"type": "string", "enum": fonts or ["Onest"]},
        "size": _num(6, 600), "weight": _num(100, 900),
        "align": {"type": "string", "enum": ["left", "center", "right"]},
        "shadow": {"type": "boolean"},
        "ids": {"type": "array", "maxItems": 20, "items": {"type": "string", "maxLength": 24}},
        "how": {"type": "string", "enum": list(_ALIGN)},
    }}
    return {"type": "object", "additionalProperties": False, "required": ["summary", "ops"], "properties": {
        "summary": {"type": "string", "maxLength": 200},
        "ops": {"type": "array", "maxItems": 40, "items": op}}}

def _request(data: dict) -> tuple[str, dict, set[str], list[str]]:
    prompt, context = data.get("prompt"), data.get("context")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 1200:
        raise ValueError("опиши задачу для Элизы (до 1200 знаков)")
    if not isinstance(context, dict) or not isinstance(context.get("frame"), dict):
        raise ValueError("нет кадра — открой документ")
    layers = context.get("layers") or []
    if not isinstance(layers, list) or len(layers) > 120:
        raise ValueError("слишком много слоёв для Элизы (до 120)")
    ids = {str(row[0]) for row in layers if isinstance(row, list) and row}
    fonts = [f for f in context.get("fonts") or [] if isinstance(f, str)][:40]
    return prompt.strip(), context, ids, fonts

def _clean(op: object, ids: set[str], fonts: list[str]) -> dict | None:
    """Return an executable operation or None to discard it."""
    if not isinstance(op, dict) or op.get("do") not in _ACTS:
        return None
    out = {}
    for key, value in op.items():
        if key in _COLORS:
            if not isinstance(value, str) or not (value == "" or _HEX.match(value)):
                return None
            value = value.lower()
        out[key] = value
    act, oid = out["do"], str(out.get("id", ""))
    if act == "add":
        if not oid or oid in ids or out.get("kind") not in _KINDS:
            return None
        if out["kind"] != "line" and (int(out.get("w") or 0) < 1 or int(out.get("h") or 0) < 1):
            return None
        if out["kind"] == "text" and not str(out.get("text", "")).strip():
            return None
        ids.add(oid)
    elif act in ("set", "delete", "front", "back"):
        if oid not in ids:
            return None
        if act == "delete":
            ids.discard(oid)
    elif act == "bg":
        if "fill" not in out:
            return None
    elif act == "align":
        targets = out.get("ids") or []
        if out.get("how") not in _ALIGN or not targets or any(t not in ids for t in targets):
            return None
    if "font" in out and fonts and out["font"] not in fonts:
        return None
    return out

def propose(llm: LLM, data: dict, *, language: str = "English") -> dict:
    prompt, context, ids, fonts = _request(data)
    payload = json.dumps(context, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(payload) > 16000:
        raise ValueError("слишком большой макет для Элизы")
    messages = [
        {"role": "system", "content": _INSTRUCTION +
         f" Explain the proposed change in summary in one short sentence in {language}. Return JSON only."},
        {"role": "user", "content": f"Request: {prompt}\n"
         "Layers from bottom to top: [id, kind, name, x, y, w, h, fill, text].\n"
         f"Layout: {payload}"},
    ]
    if not _BUSY.acquire(blocking=False):
        raise ValueError("Элиза уже работает над макетом")
    try:
        result = llm.chat_json(messages, _schema(fonts), max_tokens=2400, deadline=time.monotonic() + 180)
    except LLMError as error:
        raise ValueError(f"Модель Элизы недоступна: {error}") from error
    finally:
        _BUSY.release()
    if not isinstance(result, dict) or not isinstance(result.get("summary"), str) or not isinstance(result.get("ops"), list):
        raise ValueError("Элиза не вернула правки в формате студии")
    ops, dropped = [], 0
    for op in result["ops"][:40]:
        good = _clean(op, ids, fonts)
        if good is None:
            dropped += 1
        else:
            ops.append(good)
    return {"summary": result["summary"].strip()[:320], "ops": ops, "dropped": dropped}

def look(llm: LLM, data: dict, vision: bool, *, language: str = "English") -> dict:
    """Review a layout using the base64 JPEG when vision is available, otherwise use its layers."""
    question = str(data.get("prompt") or "").strip()[:600]
    context = data.get("context") if isinstance(data.get("context"), dict) else {}
    image = str(data.get("image") or "")
    ask = ("Review this layout as an art director. Check focus, hierarchy, alignment, margins, "
           f"contrast, readability, color and density. Give three priority edits in {language}. " + question)
    saw = bool(vision and image)
    if saw:
        content: object = [{"type": "text", "text": ask},
                           {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image}}]
    else:
        content = ask + "\nNo image available. Layers [id, kind, name, x, y, w, h, fill, text]: " + json.dumps(
            context, ensure_ascii=False, separators=(",", ":"))[:12000]
    if not _BUSY.acquire(blocking=False):
        raise ValueError("Элиза уже работает над макетом")
    try:
        reply = llm.chat([{"role": "user", "content": content}], preset="exact", max_tokens=600,
                         deadline=time.monotonic() + 180)
    except LLMError as error:
        raise ValueError(f"Модель Элизы недоступна: {error}") from error
    finally:
        _BUSY.release()
    return {"text": " ".join(str(reply.content or "").split())[:1500], "saw": saw}
