"""Organize evidence, hypotheses, connections and contradictions."""
from __future__ import annotations

KEY = "доска_расследования"

def items(party) -> list[dict]:
    return [dict(x) for x in (party.world().get(KEY) or []) if isinstance(x, dict)]

def _save(party, rows: list[dict]) -> None:
    world = party.world()
    world[KEY] = rows[-80:]
    if "связи_улик" in world:
        ids = {r.get("id") for r in world[KEY]}
        world["связи_улик"] = [pair for pair in world["связи_улик"] if all(i in ids for i in pair)]
    party.set_world(world)


def links(party):
    titles = {x.get("id"): x.get("название") for x in items(party)}
    return [[titles[a], titles[b]] for pair in party.world().get("связи_улик") or []
            if isinstance(pair, (list, tuple)) and len(pair) == 2
            for a, b in [pair] if a in titles and b in titles]


def _find(rows, text):
    target = text.strip().casefold()
    if not target:
        return None
    matches = [r for r in rows if target in str(r.get("название", "")).casefold()]
    if len(matches) == 1:
        return matches[0]
    return next((r for r in matches if r["название"].casefold() == target), None)


def record(party, raw: str) -> bool:
    text = (raw or "").strip()
    if not text:
        return False
    rows = items(party)
    op = text[:1]
    if op in "+!-":
        row = _find(rows, text[1:])
        if row is None:
            return False
        if op == "-":
            rows.remove(row)
        else:
            row["статус"] = "подтверждена" if op == "+" else "опровергнута"
        _save(party, rows)
        return True
    if text.lower().startswith("связать "):
        bits = [x.strip() for x in text[8:].split("|")]
        if len(bits) != 2 or not all(bits):
            return False
        a, b = (_find(rows, title) for title in bits)
        if not a or not b or a is b:
            return False
        pair = sorted([a["id"], b["id"]])
        if pair not in (party.world().get("связи_улик") or []):
            world = party.world()
            world["связи_улик"] = (list(world.get("связи_улик") or []) + [pair])[-100:]
            party.set_world(world)
        return True
    bits = [x.strip() for x in text.split("|")]
    return record_item(party, bits[0], bits[1] if len(bits)>1 else "", bits[2] if len(bits)>2 else "неизвестен")


def record_item(party, title, description, source, *, strength=None):
    rows = items(party)
    title = title[:100]
    if len(title) < 3 or any(x.get("название", "").casefold() == title.casefold() for x in rows):
        return False
    now = party.time_now()
    minute = now.total() if now else 0
    ids = {row.get("id") for row in rows}
    seq = len(rows) + 1
    while f"clue-{seq}-{minute}" in ids:
        seq += 1
    rows.append({"id": f"clue-{seq}-{minute}",
                 "название": title, "описание": description[:300],
                 "источник": source[:120],
                 **({"сила": strength} if strength is not None else {}),
                 "статус": "непроверена", "день": now.day if now else None})
    _save(party, rows)
    return True

def prompt(party, limit: int = 12) -> str:
    rows = items(party)
    if not rows:
        return ""
    out = ["ДОСКА РАССЛЕДОВАНИЯ (улика не равна доказанной версии; сохраняй неопределённость):"]
    for x in rows[-limit:]:
        out.append(f"— {x.get('название')} [{x.get('статус')}], источник: {x.get('источник')}; {x.get('описание')}")
    for first, second in links(party)[-12:]:
        out.append(f"  связь: {first} ↔ {second} (связь не доказывает причинность)")
    return "\n".join(out)
