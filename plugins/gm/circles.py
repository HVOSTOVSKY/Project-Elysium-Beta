"""Keep each social circle's reports and standing separate from witness news."""

import re

ACTIONS = ("rumor_circle", "standing")
KEY = "слухи_кругов"
SCORES = "репутация"
KEEP = 12
CODES = {"дом": "home", "работа": "work", "город": "town"}
NAMES = {code: key for key, code in CODES.items()}
_LABELS = {
    "home": ("home", "дома", "дом", "家庭", "家"),
    "work": ("work", "на работе", "работа", "職場", "职场"),
    "town": ("town", "в городе", "город", "街", "城里"),
}


def spoken(message):
    title, sep, detail = message.replace("：", ":", 1).partition(":")
    if not sep or not detail.strip() or "|" in message:
        return ""
    title = title.casefold().strip()
    for code, (en, ru, noun, ja, zh) in _LABELS.items():
        if title in (en + " rumour", en + " rumor", "слух " + ru, ja + "の噂", zh + "传闻"):
            return f"rumor_circle {code}|{detail.strip()}"
        if title in (en + " reputation", "репутация " + noun, ja + "の評判", zh + "声誉"):
            return f"standing {code}|{detail.strip()}"
    return ""


def snapshot(s):
    world = s["ledger"] if "reputation" not in s.get("disabled", ()) else {}
    scores = world.get(SCORES, {})
    return {
        "circles": [{"text": r["что"], "circle": CODES[r["круг"]], "day": r["день"]}
                    for r in world.get(KEY, [])],
        "standing": {CODES[k]: v for k, v in scores.items() if k in CODES},
        "place_standing": {k: v for k, v in scores.items() if k not in CODES},
        **reception(scores, s["location"]),
    }


def perform(party, verb, arg, labels):
    code, _, value = arg.partition("|")
    if code not in NAMES:
        raise ValueError("unknown circle")
    key = NAMES[code]
    world = party.world()
    scores = world.setdefault(SCORES, {})
    score = scores.get(key, 0)
    parts = [labels[code]]
    if verb == "rumor_circle":
        claim = " ".join(value.split())
        reports = world.setdefault(KEY, [])
        if not 6 <= len(claim) <= 200 or "|" in claim or any(
            r["круг"] == key and r["что"].casefold() == claim.casefold() for r in reports
        ):
            raise ValueError("invalid or duplicate report")
        reports.append({"что": claim, "круг": key, "день": party.day})
        del reports[:-KEEP]
        score -= 5
        parts.append(claim)
    else:
        if not re.fullmatch(r"[+-]?[0-9]{1,5}", value):
            raise ValueError("invalid reputation")
        score = int(value) + (score if value.startswith(("+", "-")) else 0)
    scores[key] = max(-100, min(100, score))
    parts.append(f"{scores[key]:+d}")
    return " · ".join(parts)


def place_key(scores, location):
    if location in scores:
        return location
    key = location.strip().casefold()
    return next((k for k in scores if k not in CODES and k.strip().casefold() == key), location)


def reception(scores, place):
    key = place_key(scores, place)
    if key not in scores or key in CODES:
        return {}
    score = scores[key]
    tone = ("hostile" if score <= -40 else "cold" if score <= -15 else
            "warm" if score >= 40 else "known" if score >= 15 else "neutral")
    return {"reception": {"place": place, "score": score, "tone": tone}}
