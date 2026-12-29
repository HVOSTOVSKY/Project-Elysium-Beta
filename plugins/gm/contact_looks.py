"""Keep the last visible appearance for each hero and nearby contact."""

from . import meetings, scene_runtime

FIELDS = {
    "волосы": "hair",
    "наряд": "outfit",
    "ногти": "nails",
    "макияж": "makeup",
    "тату": "tattoo",
    "проколы": "piercings",
}


def snapshot(hero):
    marks = hero.get("marks", [])
    values = {
        "hair": [hero.get("features", {}).get("волосы")],
        "outfit": list(hero.get("gear", {}).values())[:4],
        "nails": hero.get("nail_style", {}).values(),
        "makeup": [hero.get("makeup"), *hero.get("cosmetics", {}).values()],
        "tattoo": [m["value"] for m in marks if m["part"] == "татуировка"],
        "piercings": [
            m["part"] + " " + m["value"] for m in marks if m["part"] != "татуировка"
        ],
    }
    return {
        key: text[:120]
        for key, entries in values.items()
        if (text := ", ".join(filter(None, entries)))
    }


def nearby(s):
    return [who for who in s["npcs"] if scene_runtime.present(s, who)]


def context(s):
    seen = s.get("_seen_looks", {})
    return {
        "current_look": snapshot(s),
        "remembered_looks": {who: seen[who] for who in nearby(s)[:3] if seen.get(who)},
    }


def observe(s, last, labels):
    actor = last.get("actor") or s["name"]
    hero = s if actor == s["name"] else s["heroes"][actor]
    look = snapshot(hero)
    notes = []
    for who in nearby(s)[:4]:
        seen = hero.setdefault("_seen_looks", {})
        prev = seen.get(who)
        seen[who] = look
        if prev is None or prev == look:
            continue
        changes = []
        for key in FIELDS.values():
            if prev.get(key) != look.get(key):
                changes.append(
                    f"{labels['attributes'][key]} · {prev.get(key, '—')} → {look.get(key, '—')}"
                )
        npc = s["npcs"][who]
        name = (
            who
            if npc.get("meeting", {}).get("hero_knows", True)
            else meetings.alias(npc) or labels["stranger"]
        )
        if changes:
            notes.append(
                labels["noticed"].format(name=name, changes=", ".join(changes[:3]))
            )
    return notes
