"""Player interventions in word of mouth and the personal reputation sheet."""

import re

from . import bank, daily, knowledge, rumors

RECORDS = {"молва", "hearsay", "噂", "传闻"}
_COMMANDS = {
    "seed": (
        "пустить слух",
        "пусти слух",
        "распустить слух",
        "start a rumour",
        "start a rumor",
        "噂を流す",
        "散布传闻",
    ),
    "hush": (
        "замять слух",
        "quiet a rumour",
        "quiet a rumor",
        "噂を鎮める",
        "平息传闻",
    ),
    "deny": (
        "опровергнуть слух",
        "deny a rumour",
        "deny a rumor",
        "噂を否定する",
        "澄清传闻",
    ),
}
_JOURNAL = {
    "seed": ("пустить", "распустить", "пусти", "start", "流す", "散布"),
    "hush": (
        "замять",
        "замолчать",
        "подкупить",
        "заглушить",
        "quiet",
        "鎮める",
        "平息",
    ),
    "deny": ("опровергнуть", "опроверг", "отрицать", "нет", "deny", "否定", "澄清"),
}


def spoken(message):
    title, sep, detail = re.sub("[:：]", ":", message, count=1).partition(":")
    if sep:
        for verb, names in _COMMANDS.items():
            if knowledge.roster_key(title) in names:
                return verb + " " + detail.strip()
    return ""


def _match(rows, needle):
    query = knowledge.roster_key(needle)
    if re.fullmatch(r"#?[0-9]+", query):
        return [r for r in rows if str(r["id"]) == query.lstrip("#")]
    exact = [r for r in rows if knowledge.roster_key(r["text"]) == query]
    if exact:
        return exact
    if len(query) >= 2:
        found = [r for r in rows if query in knowledge.roster_key(r["text"])]
        if found:
            return found
    words = {w[:4] for w in query.split() if len(w) >= 4}
    if not words:
        return []
    scored = [
        (len(words & {w[:4] for w in knowledge.roster_key(r["text"]).split()}), r)
        for r in rows
    ]
    best = max((score for score, _ in scored), default=0)
    return [
        r for score, r in scored if score == best and score >= max(1, len(words) // 2)
    ]


def _target(party, needle):
    matches = _match(party.state.get("rumors", []), needle)
    if len(matches) != 1 or not rumors.active(matches[0]):
        raise ValueError("unknown or ambiguous rumour")
    return matches[0]


def _seed(party, text):
    claim = " ".join(text.split())
    s = party.state
    rows = s.setdefault("rumors", [])
    if (
        not 6 <= len(claim) <= 200
        or "|" in claim
        or any(
            knowledge.roster_key(r["text"]) == knowledge.roster_key(claim) for r in rows
        )
    ):
        raise ValueError("invalid or duplicate rumour")
    near = [n.name for n in party.near_npcs()]
    people = list(dict.fromkeys([s["name"], *s.get("heroes", {}), *near]))
    subjects = [n for n in people if rumors.named(claim, n)]
    heard = sorted(
        n for n in near if n not in subjects and rumors.speaker(s["npcs"][n])
    )
    s["rumor_id"] = 1 + max([s.get("rumor_id", 0), *(r["id"] for r in rows)])
    rows.append(
        {
            "id": s["rumor_id"],
            "text": claim,
            "kind": "hearsay",
            "day": party.day,
            "subject": subjects[0] if subjects else "",
            "about": subjects,
            "heard": heard,
            "hands": dict.fromkeys(heard, 0),
            "received": dict.fromkeys(heard, party.day),
            "seeded": True,
            "public": False,
            "denied": False,
            "reactions": {},
        }
    )
    del rows[: -rumors.KEEP]
    return f"#{s['rumor_id']} · {claim}"


_COINS = {
    "зол": 10000,
    "gold": 10000,
    "金": 10000,
    "сер": 100,
    "silver": 100,
    "銀": 100,
    "银": 100,
    "мед": 1,
    "copper": 1,
    "銅": 1,
    "铜": 1,
}
_COIN = re.compile(r"([0-9]{1,9})\s*(" + "|".join(_COINS) + r")\.?\s*")
_CASH = re.compile(
    r"([^\d\s]*)\s*([0-9]{1,9}|[0-9]{1,3}(?: [0-9]{3}){1,2})\s*([^\d\s]*)"
)


def payment(unit, raw):
    from . import economy, scene_inventory

    text = " ".join(raw.casefold().split()).removeprefix("+").strip()
    if not text or len(text) > 120:
        return None
    if unit == "Cu" and _COIN.match(text):
        total = end = 0
        while end < len(text):
            coin = _COIN.match(text, end)
            if not coin:
                return None
            total += int(coin[1]) * _COINS[coin[2]]
            end = coin.end()
        return total if total < 10**9 else None
    match = _CASH.fullmatch(text)
    if not match or (match[1] and match[3]):
        return None
    mark = match[1] or match[3]
    if mark:
        symbols = {alias.casefold(): code for alias, code in economy.SYMBOLS.items()}
        mark = symbols.get(mark, mark)
    return scene_inventory.amount(
        {"economy": {"unit": unit}}, {"price": match[2], "unit": mark}
    )


def perform(party, verb, arg, *, sheet=None):
    if not daily.enabled(party.state, "reputation"):
        raise ValueError("reputation disabled")
    if verb == "seed":
        return _seed(party, arg)
    subject, sep, amount = arg.partition("|")
    row = _target(party, subject)
    if verb == "deny" and not sep:
        return rumors.deny(party, str(row["id"]))
    unit = party.state.get("economy", {}).get("unit", "")
    price = payment(unit, amount) if sep else 0
    if verb != "hush" or price is None:
        raise ValueError("invalid payment")
    if price:
        bank.spend(party, price, "hush", sheet=sheet)
    kept = row["heard"][::2]
    for field in ("hands", "received"):
        row[field] = {n: v for n, v in row.get(field, {}).items() if n in kept}
    row.update(heard=kept, public=False, hushed=True, reactions={})
    return f"#{row['id']}" + (f" · −{price}" if price else "")


def record(party, key, value):
    state = party.state
    who = knowledge.roster_key(key.partition(" ")[2]) or knowledge.roster_key(
        state["name"]
    )
    sheets = [
        hero
        for hero in (state, *state.get("heroes", {}).values())
        if knowledge.roster_key(hero["name"]) == who
    ]
    if len(sheets) != 1:
        raise ValueError("unknown payer")
    if value.startswith(("-", "–", "—")):
        return perform(party, "deny", value[1:].strip(), sheet=sheets[0])
    for verb, names in _JOURNAL.items():
        match = re.fullmatch(
            r"(?:" + "|".join(names) + r")(?:\s*[:：]\s*|\s+)(.+)", value, re.I
        )
        if match:
            return perform(party, verb, match[1].strip(), sheet=sheets[0])
    raise ValueError("unknown rumour action")


def brief(state, status, labels):
    if not labels or not daily.enabled(state, "reputation"):
        return {}
    parts = []
    local = status.get("reception")
    if local:
        parts.append(f"{local['place']} {local['score']:+d} · {labels[local['tone']]}")
    scores = status.get("standing", {})
    if scores:
        parts.append(" · ".join(f"{labels[k]} {n:+d}" for k, n in scores.items()))
    count = 0
    for row in reversed(status.get("rumors", [])):
        if (
            row.get("circle")
            or row.get("hushed")
            or not rumors.mentions(row, state["name"])
        ):
            continue
        key = (
            "denied" if row.get("denied") else "stale" if row.get("stale") else "fresh"
        )
        parts.append(f"#{row['id']} · {labels[key]} · {row['text']}")
        count += 1
        if count == 2:
            break
    return {"reputation_line": "\n".join(parts)} if parts else {}
