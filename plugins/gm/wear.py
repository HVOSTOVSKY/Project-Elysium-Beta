"""Track visible changes to a party's clothing and cosmetics in game minutes."""

from .proficiencies import level_for

FINISHES = {
    "лак": (5, 10),
    "гель-лак": (14, 21),
    "шеллак": (14, 21),
    "наращённые (гель)": (21, 28),
    "акрил": (21, 28),
}
CREASES = {"верх", "низ", "платье", "top", "bottom", "body", "legs", "dress"}


def reset_face(h, slot=None):
    if slot is None:
        h.pop("face_minutes", None)
        h.pop("smudged", None)
        return
    h.get("face_minutes", {}).pop(slot, None)
    if slot in h.get("smudged", ()):
        h["smudged"].remove(slot)


def reset_polish(h):
    h.pop("polish_minutes", None)
    h.pop("chipped", None)


def _age_face(s, h, elapsed, slept):
    keys = [k for k in h.get("cosmetics", {}) if k not in h.get("cosmetics_locked", ())]
    if h.get("makeup") and not h.get("makeup_locked"):
        keys.append("makeup")
    if not keys:
        return False
    skill = level_for(s.get("skills", {}), h.get("levels", {}), "макияж")
    limit = (12 + 2 * (skill // 10)) * 60
    ages = h.setdefault("face_minutes", {})
    changed = False
    for key in keys:
        if key in h.get("smudged", ()):
            continue
        ages[key] = ages.get(key, 0) + elapsed
        if slept or ages[key] >= limit:
            h.setdefault("smudged", []).append(key)
            changed = True
    return changed


def _age_polish(h, elapsed):
    style = h.get("nail_style", {})
    if h.get("nail_style_locked") or not ("цвет" in style or "покрытие" in style):
        return None
    chip, gone = FINISHES[style.get("покрытие", "лак")]
    h["polish_minutes"] = h.get("polish_minutes", 0) + elapsed
    days = h["polish_minutes"] // 1440
    if days >= gone:
        for key in ("покрытие", "цвет"):
            style.pop(key, None)
        reset_polish(h)
        return "gone"
    if days >= chip and not h.get("chipped"):
        h["chipped"] = True
        return "chipped"
    return None


def _clothes(h, before, start, end, slept, rain):
    from .wardrobe import PROTECTED

    days = end // 1440 - start // 1440
    exposed = {"верхняя", "outer", "coat", "outerwear", "покров", "обувь", "shoes"}
    if not any(
        k.casefold() in {"верхняя", "outer", "coat", "outerwear"}
        for k in before.get("gear", {})
    ):
        exposed.update(CREASES | {"костюм", "suit"})
    damage_by_item = h.get("damage_by_item", {})
    for item, damage in list(damage_by_item.items()):
        if damage.get("wet_until", 0) <= end:
            damage.pop("wet_until", None)
            if not damage:
                del damage_by_item[item]
    creased = []
    for slot, item in before.get("gear", {}).items():
        kind = slot.casefold()
        crease = slept and kind in CREASES
        wet = rain and kind in exposed
        if not item or kind in PROTECTED or not (days or crease or wet):
            continue
        damage = h.setdefault("damage_by_item", {}).setdefault(item, {})
        if wet:
            damage["wet_until"] = end + 180
        if days:
            damage["wear"] = min(100, damage.get("wear", 0) + days * 7)
        if crease and not damage.get("creased"):
            damage["creased"] = True
            creased.append(item)
    return creased


def tick(s, old, start, end, verb, labels, rain):
    if verb == "wash" and (s.get("cosmetics") or s.get("makeup")):
        from .appearance import apply_style

        apply_style(s, "makeup", {"wash": True})
    if end <= start:
        return []
    news = []
    for h in (s, *s.get("heroes", {}).values()):
        if h.get("dead"):
            continue
        slept = h is s and verb == "rest"
        who = h["name"] + " · "
        if _age_face(s, h, end - start, slept):
            news.append(who + labels["smudged"])
        change = _age_polish(h, end - start)
        if change:
            news.append(who + labels[change])
        before = old if h is s else old.get("heroes", {}).get(h["name"], {})
        creased = _clothes(h, before, start, end, slept, rain)
        if creased:
            news.append(who + labels["creased"] + " · " + ", ".join(creased))
    return news


def condition(damage, labels):
    wear = damage.get("wear", 0)
    parts = []
    if wear >= 40:
        parts.append(labels["rags" if wear >= 90 else "worn"])
    for flag in ("creased", "torn", "wet_until"):
        if damage.get(flag):
            parts.append(labels[flag])
    return " · ".join(parts)


def status(h, labels):
    result = [labels[k] for k in ("smudged", "chipped") if h.get(k)]
    for item in h.get("gear", {}).values():
        note = condition(h.get("damage_by_item", {}).get(item, {}), labels)
        if note:
            result.append(item + " · " + note)
    return result


def brief(h):
    details = []
    if h.get("makeup"):
        details.append(h["makeup"][:240])
    for key, value in h.get("cosmetics", {}).items():
        details.append(
            f"{key}: {value}" + (" (smudged)" if key in h.get("smudged", ()) else "")
        )
    if "makeup" in h.get("smudged", ()):
        details.append("smudged makeup")
    if h.get("nail_style"):
        note = "chipped polish, " if h.get("chipped") else ""
        details.append("nails: " + note + ", ".join(h["nail_style"].values()))
    for item in h.get("gear", {}).values():
        damage = h.get("damage_by_item", {}).get(item, {})
        note = condition(damage, ENGLISH)
        if note:
            details.append(f"{item} ({note})")
    return ", ".join(details)


ENGLISH = {
    "worn": "worn",
    "rags": "threadbare",
    "creased": "creased",
    "torn": "torn",
    "wet_until": "wet",
}
