"""Short-lived feelings, separate from permanent personality and relationships."""

import re

from . import knowledge, npc_projects
from .timetable import DAY

RECORDS = {"эмоция", "эмоции", "emotion", "emotions", "感情", "情绪", "情緒"}
NEARBY = {"эмоции рядом", "nearby emotions", "周囲の感情", "在场情绪"}
CLEAR = {"-", "—", "–"}
MAX_LIVE = 3
MAX_TTL = 30 * DAY


def live(npc, now):
    return [row for row in npc.get("emotions", ()) if row["until"] > now][-MAX_LIVE:]


def save(npc, rows):
    if rows:
        npc["emotions"] = rows[-MAX_LIVE:]
    else:
        npc.pop("emotions", None)


def add(npc, now, text, ttl, *, refresh=False):
    text = text.strip()[:120]
    if not text or ttl <= 0 or npc.get("dead"):
        raise ValueError("invalid emotion")
    rows = live(npc, now)
    until = now + min(ttl, MAX_TTL)
    for old in rows:
        if text.casefold() == old["text"].casefold():
            if not refresh:
                return False
            until = max(until, old["until"])
            rows.remove(old)
            break
    save(npc, [*rows, {"text": text, "until": until}])
    return True


def record(party, header, value):
    s = party.state
    if header.strip().casefold() in NEARBY:
        if value not in CLEAR:
            raise ValueError("expected a reset")
        for person in party.near_npcs():
            save(s["npcs"][person.name], [])
        return
    who = knowledge.roster(s["npcs"]).get(
        knowledge.roster_key(header.strip().partition(" ")[2])
    )
    if not who:
        raise ValueError("unknown or ambiguous contact")
    npc = s["npcs"][who]
    if value in CLEAR:
        save(npc, [])
        return
    parts = re.split(r"[|;；｜]", value)
    if len(parts) > 2:
        raise ValueError("invalid duration")
    ttl = npc_projects.minutes(parts[1]) if len(parts) == 2 else DAY
    text = parts[0].strip(" .;-")
    if len(text) < 3 and not re.search(r"[ぁ-ヿ一-鿿]", text):
        raise ValueError("missing feeling")
    add(npc, party.total(), text, ttl, refresh=True)


def tick(party, labels):
    notes = []
    for who, npc in party.state["npcs"].items():
        if "emotions" not in npc:
            continue
        current = live(npc, party.total())
        if current != npc["emotions"]:
            save(npc, current)
            notes.append(labels["emotion_eased"].format(who=who))
    return notes


def nearby(party):
    now = party.total()
    return {
        person.name: [
            {"text": row["text"], "remaining_minutes": row["until"] - now}
            for row in items
        ]
        for person in party.near_npcs()
        if (items := live(party.state["npcs"][person.name], now))
    }


def describe(npc, now, labels):
    for row in live(npc, now):
        left = row["until"] - now
        parts = []
        for unit, factor in (("days", DAY), ("hours", 60), ("minutes", 1)):
            count, left = divmod(left, factor)
            if count:
                parts.append(f"{count} {labels['emotion_' + unit]}")
        line = labels["emotion_left"].format(text=row["text"], time=" ".join(parts))
        yield labels["emotions"] + " · " + line


_EVENTS = (
    (
        "emotion_tense",
        2 * DAY,
        re.compile(
            r"\b(?:бьет|ударил[аи]?|пинает|толкает|швыряет|грозит|угрожает|замахивает\w*|"
            r"threaten(?:s|ed)?|punche[ds]|shove[ds])\b|脅した|突き飛ばした|殴った|威胁了|推倒了"
        ),
    ),
    (
        "emotion_hurt",
        DAY,
        re.compile(
            r"\b(?:отказываешь|отказал[аи]?|упрек|turned down|refuse[ds]|reject(?:ed|s))\b|"
            r"断った|拒否した|拒绝了"
        ),
    ),
    (
        "emotion_warm",
        DAY,
        re.compile(
            r"\b(?:обнимает|обнимаешь|обнял[аи]?|комплимент|признается в любви|"
            r"hugs|hugged|embrace[ds]|compliment(?:ed|s))\b|抱きしめた|褒めた|拥抱了|夸奖了"
        ),
    ),
)
_HYPOTHETICAL = re.compile(
    r"\b(?:может|будто|хочет|собирается|сказал[аи]?|will|may|dreamt|said|says|"
    r"(?:did|does|was|is)n['’]t)\b|つもり|はず|并未|将要|打算|声称"
)


def observe(party, prose, labels):
    from . import family_language, rumors, scene_runtime

    cast = party.state["npcs"]
    if not cast:
        return []
    aliases = family_language.aliases(cast)
    notes = []
    for line in family_language.confirmed(prose):
        if _HYPOTHETICAL.search(line):
            continue
        event = next(
            ((kind, ttl) for kind, ttl, rx in _EVENTS if rx.search(line)), None
        )
        if not event:
            continue
        named = {who for alias, who in aliases.items() if rumors.named(line, alias)}
        if len(named) != 1 or None in named:
            continue
        who = named.pop()
        if not scene_runtime.present(party.state, who):
            continue
        kind, ttl = event
        if add(cast[who], party.total(), labels[kind], ttl):
            notes.append(who + " · " + labels[kind])
    return notes[:3]
