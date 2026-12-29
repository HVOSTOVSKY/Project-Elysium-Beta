"""Keep a compact structured journal of significant campaign events."""
from __future__ import annotations

import hashlib
import re

KEY = "хроника"
MAX_EVENTS = 120

def items(party, limit: int = MAX_EVENTS) -> list[dict]:
    return [dict(x) for x in (party.world().get(KEY) or [])[-limit:]
            if isinstance(x, dict)]

def add(party, text: str, *, kind: str = "событие", source: str = "запись",
        visibility: str = "обычная", dedupe: bool = True) -> bool:
    text = " ".join((text or "").split()).strip(" .")
    if len(text) < 4:
        return False
    text = text[:300]
    data = party.world()
    events = [dict(x) for x in data.get(KEY, []) if isinstance(x, dict)]
    sig = hashlib.sha256(f"{kind}|{text.casefold()}".encode()).hexdigest()[:16]
    turn = int(data.get("ходов") or 0)
    if dedupe and any(e.get("sig") == sig and int(e.get("ход", -1)) == turn for e in events[-8:]):
        return False
    now = party.time_now()
    events.append({"id": sig, "sig": sig, "текст": text, "тип": kind,
                   "источник": source, "видимость": visibility,
                   "ход": turn, "день": now.day if now else None,
                   "минута": now.total() if now else None})
    data[KEY] = events[-MAX_EVENTS:]
    party.set_world(data)
    return True

def record(party, text: str) -> bool:
    """Parse explicit public or secret event entries and deletions."""
    raw = (text or "").strip()
    if not raw:
        return False
    if raw[:1] in "-—–":
        target = raw.lstrip("-—– ").casefold()
        data = party.world()
        old = list(data.get(KEY) or [])
        new = [e for e in old if target not in str(e.get("текст", "")).casefold()]
        if len(new) == len(old):
            return False
        data[KEY] = new
        party.set_world(data)
        return True
    visibility = "обычная"
    if raw.lower().startswith("тайно |") or raw.lower().startswith("скрыто |"):
        visibility, raw = "тайно", raw.split("|", 1)[1].strip()
    return add(party, raw, visibility=visibility)

def recent(party, limit: int = 8, *, for_player: bool = False) -> list[str]:
    data = items(party)
    if for_player:
        data = [e for e in data if e.get("видимость") != "тайно"]
    return [f"{e.get('текст')}" for e in data[-limit:]]

def capture_delta(party, delta: list[str]) -> int:

    if not delta:
        return 0
    snapshot = party.snapshot() if hasattr(party, "snapshot") else delta
    sig = hashlib.sha256(repr(snapshot).encode("utf-8")).hexdigest()[:20]
    world = party.world()
    if world.get("хроника_снимок") == sig:
        return 0

    significant = ("утрачено", "получено", "тело изменилось", "облик теперь",
                   "новый знакомый", "новая угроза", "часы «", "теперь в партии")
    ordered = [row for row in delta
               if any(p in row.lower() for p in significant) and not _bare(party, row)]
    count = 0
    for row in ordered[:4]:
        if add(party, row, kind="изменение", source="снимок состояния"):
            count += 1
    world = party.world()
    world["хроника_снимок"] = sig
    party.set_world(world)
    return count

def _bare(party, row: str) -> bool:

    low = row.lower().strip(" .")
    if low.endswith("тело изменилось") or re.search(r"облик теперь\s*[—-]?\s*$", low):
        return True
    if re.search(r"получено (?:презерватив|жвачк|салфетк|сигарет|чек)", low):
        return True
    if low.endswith("теперь в партии"):
        who = row.split(":")[0].split(" теперь")[0].strip().split()
        first = who[0].lower() if who else ""
        return any(h.name.split()[0].lower() == first for h in (party.heroes() or []))
    return False

NOISE = ("на себе —", "на карте новое место", "сменилась сцена", ": отношение ")

def prompt(party, limit: int = 8) -> str:
    events = [e for e in items(party)
              if not any(n in str(e.get("текст") or "") for n in NOISE)
              and not _bare(party, str(e.get("текст") or ""))]
    if not events:
        return ""
    out = ["ХРОНИКА ЗНАЧИМЫХ СОБЫТИЙ (соблюдай порядок и последствия):"]
    for event in events[-limit:]:
        marker = "[тайна ведущей] " if event.get("видимость") == "тайно" else ""
        out.append(f"— ход {event.get('ход', '?')}: {marker}{event.get('текст', '')}")
    out.append("Хроника — история, а не автоматический текущий статус: учитывай последующие изменения и не возвращай утраченное без причины.")
    return "\n".join(out)
