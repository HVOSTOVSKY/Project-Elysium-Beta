"""Timed effects from confirmed first-person game actions on the shared clock."""

import re

from . import addiction, daily, hospital

PERIOD = {"alcohol": 120, "substance": 90}
HANGOVER = 360

_COUNTS = {
    word: count
    for count, words in enumerate(
        ("a one один одну 1 一", "two два две пару 2 二 两", "three три 3 三"), 1
    )
    for word in words.split()
}
_DRINK = tuple(
    map(
        re.compile,
        (
            r"i (?:drink|drank|finish|down) (?:(a|one|two|three|[123]) )?"
            r"(?:(?:glass(?:es)?|mugs?|pints?|shots?|bottles?) of )?"
            r"(?:wine|beer|beers|vodka|whisk(?:e)?y|rum|gin|sake|champagne)",
            r"(?:я )?(?:пью|выпиваю|выпила?|осушаю|осушила?) "
            r"(?:(один|одну|два|две|три|пару|[123]) )?"
            r"(?:(?:бокал(?:а|ов)?|стакан(?:а|ов)?|кружк[уи]|рюмк[уи]|пинт[уы]|бутылк[уи]) )?"
            r"(?:вин[оа]|пив[оа]|водк[уи]|виски|рома?|джин[а]?|саке|шампанско(?:е|го))",
            r"(?:私は)?(?:ワイン|ビール|ウイスキー|日本酒|お酒|シャンパン|焼酎)を"
            r"(?:([一二三123])杯)?(?:飲む|飲んだ|飲みます|飲みました)",
            r"我(?:喝|喝了|喝下|喝下了)(?:([一二三两123])(?:杯|瓶|罐))?"
            r"(?:葡萄酒|红酒|啤酒|白酒|威士忌|香槟|清酒)",
        ),
    )
)


def spoken(message):
    text = " ".join(message.casefold().split()).rstrip(".!。！")
    if text in {
        "принимаю искру",
        "я принимаю искру",
        "я принял искру",
        "я приняла искру",
        "i take ember",
        "i took ember",
        "エンバーを飲む",
        "エンバーを飲んだ",
        "我服用火花",
        "我服用了火花",
    }:
        return "substance", 1
    for pattern in _DRINK:
        if match := pattern.fullmatch(text):
            return "alcohol", _COUNTS.get(match[1], 1)
    return None


def advance(hero, now):
    effects = hero.get("intoxication")
    if not effects:
        return
    for kind, period in PERIOD.items():
        row = effects.get(kind)
        if not row:
            continue
        elapsed = max(0, now - row["since"]) // period
        if elapsed >= row["level"]:
            if kind == "alcohol" and row["peak"] == 3:
                effects["hangover_until"] = (
                    row["since"] + row["level"] * period + HANGOVER
                )
            del effects[kind]
        elif elapsed:
            row["level"] -= elapsed
            row["since"] += elapsed * period
    if effects.get("hangover_until", 0) <= now:
        effects.pop("hangover_until", None)
    if not effects:
        hero.pop("intoxication", None)


def apply(party, event, labels):
    actor = party.state
    now = party.total()
    kind, count = event
    advance(actor, now)
    effects = actor.get("intoxication") or {}
    if kind == "substance":
        addiction.use(party, party.actor, "ember")
    row = effects.get(kind, {})
    if kind == "substance" and row.get("level") == 3:
        injuries = actor.setdefault("injuries", [])
        if not any(hurt.get("cause") == "overdose" for hurt in injuries):
            injuries.append(
                {
                    **hospital.injury(labels["overdose"], 2, now),
                    "cause": "overdose",
                }
            )
            if daily.enabled(actor, "needs"):
                daily.set_need(actor, "боль", min(100, daily.needs(actor)["боль"] + 8))
        return labels["overdose"]
    level = min(3, row.get("level", 0) + count)
    effects[kind] = {
        "level": level,
        "since": now,
        "peak": max(level, row.get("peak", 0)),
    }
    actor["intoxication"] = effects
    return labels[kind][level - 1]


def penalty(actor, trait):
    effects = actor.get("intoxication") or {}
    total = 0
    if trait in ("ум", "ловкость"):
        total -= max(0, effects.get("alcohol", {}).get("level", 0) - 1)
    if trait == "ум" and "hangover_until" in effects:
        total -= 1
    strength = effects.get("substance", {}).get("level", 0)
    if trait in ("ум", "дух"):
        total -= min(strength, 2)
    if trait == "тело" and strength >= 2:
        total -= 1
    return total


def lines(hero, now, labels):
    def clock(at):
        hours, minutes = divmod(max(0, at - now), 60)
        return f"{hours:02}:{minutes:02}"

    effects = hero.get("intoxication") or {}
    for kind, period in PERIOD.items():
        if row := effects.get(kind):
            level = row["level"]
            yield " · ".join(
                (
                    labels[kind][level - 1],
                    f"{level}/3",
                    labels["next"],
                    clock(row["since"] + period),
                )
            )
    if end := effects.get("hangover_until"):
        yield " · ".join((labels["hangover"], labels["remaining"], clock(end)))


def brief(hero):
    state = hero.get("intoxication") or {}
    levels = {kind: state[kind]["level"] for kind in PERIOD if kind in state}
    if "hangover_until" in state:
        levels["hangover"] = True
    return {"effects": levels} if levels else {}
