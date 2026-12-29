"""Track the party's home life separately from housing, relatives and personal cash."""

import re

from . import bank, barter, hearsay, scene_reports
from .family_scene import _CARE, _QUARREL
from .knowledge import roster_key

RECORDS = {"дом", "household", "家庭"}
LIMIT = 8
MILESTONES = (5, 15, 30, 60)
_WHEN = tuple(
    re.compile(rx, re.I)
    for rx in (
        r"\b(?:утр|завтрак|morning|breakfast)|朝|早晨|早餐|早上",
        r"\b(?:дневн|обед|noon|lunch|afternoon)|昼|午後|午餐|下午|中午",
        r"\b(?:вечер|ужин|evening|dinner|supper)|夕|晩|晚",
        r"\b(?:ноч|на сон|перед сном|night|bedtime)|夜|寝る前|睡前",
    )
)
_ROLE = re.compile(
    r"\b(?:муж|жена|супруг\w*|мама|папа|мать|отец|сестр\w*|брат\w*|дочь|сын|бабушка|дедушка|родня|опекун\w*|family|spouse|wife|husband|sister|brother|daughter|son|mother|father|guardian)\b|家族|家人|父親|母親|父亲|母亲",
    re.I,
)
_WARM = re.compile(
    r"\b(?:обнима\w*|обнял\w*|готов\w* завтрак|ужин всей семьей|позабот\w*|cooked breakfast together|had dinner together|shared a meal|hugged)\b|一緒に(?:朝ごはんを作った|食事した)|一起(?:做早餐|吃饭)"
)
_COLD = re.compile(
    r"\b(?:ссор\w*|оскорб\w*|хлоп\w* двер\w*|угрожал\w*|quarrelled|quarreled|insulted)\b|ドアを強く閉めた|摔门"
)
_TRADITION = re.compile(
    r"(?:традиция|ритуал|ritual|tradition|習慣|传统)\s*([\-–—−|])\s*(.+)", re.I
)
_SCORE = re.compile(r"(?:(?:тепло|warmth|温かさ|温暖)\s*)?([+−-]?\d{1,3})", re.I)
_PURSE = re.compile(
    r"(?:в кассу|касс[ау]|общак|fund|家計|家庭基金)\s*([+−-]?)\s*(.+)", re.I
)


def enabled(s):
    data = s.get("household", {})
    if data.get("kept") or data.get("rituals") or s.get("family_cash"):
        return True
    if any(h.get("kinship") for h in (s, *s.get("heroes", {}).values())):
        return True
    return any(
        _ROLE.search(f"{n.get('role', '')} {n.get('bond', '')}")
        for n in list(s.get("npcs", {}).values())[:60]
    )


def warmth(party, delta, *, manual=False, why=""):
    data = party.state.setdefault("household", {})
    day = party.day
    moved = data.get("change", 0) if data.get("day") == day else 0
    if not manual:
        delta = max(-LIMIT - moved, min(LIMIT - moved, delta))
    old = data.get("warmth", 40)
    new = min(100, max(0, old + delta))
    if old == new:
        return 0
    data.update(warmth=new, day=day, change=moved if manual else moved + new - old)
    if not manual and new > old:
        data["events"] = data.get("events", 0) + 1
    if why:
        history = data.setdefault("history", [])
        history.append({"day": day, "amount": new - old, "reason": why[:140]})
        del history[:-8]
    return new - old


def tradition(state, raw, remove=False):
    value = " ".join(raw.split())
    if not value or len(value) > 100 or "|" in value:
        raise ValueError("invalid tradition")
    data = state.setdefault("household", {})
    rows = data.setdefault("rituals", [])
    found = next((r for r in rows if roster_key(r) == roster_key(value)), None)
    if bool(found) != remove:
        raise ValueError("duplicate or missing tradition")
    if remove:
        rows.remove(found)
    else:
        rows.append(value)
        del rows[:-12]


def record(party, value, selected=""):
    s = party.state
    if not isinstance(selected, str) or (
        selected and selected != s["name"] and selected not in s.get("heroes", {})
    ):
        raise ValueError("unknown hero")
    if value.casefold() in ("сброс", "сбросить", "reset", "初期化", "重置", "-"):
        s.pop("household", None)
        return
    if match := _TRADITION.fullmatch(value):
        tradition(s, match[2], match[1] != "|")
        return
    op, _, reason = value.partition("|")
    if score := _SCORE.fullmatch(op.strip()):
        if not warmth(party, int(score[1].replace("−", "-")), why=reason.strip()):
            raise ValueError("warmth unchanged")
        s["household"]["kept"] = True
        return
    if (cash := _PURSE.fullmatch(op.strip())) and not barter.active(s):
        if cash[2].lstrip().startswith(("+", "-", "−")):
            raise ValueError("invalid amount")
        amount = hearsay.payment(s.get("economy", {}).get("unit", ""), cash[2])
        if amount:
            delta = -amount if cash[1] in ("-", "−") else amount
            if 0 <= s.get("family_cash", 0) + delta <= 10**9:
                bank.family_entry(
                    party,
                    selected or s["name"],
                    delta,
                    reason.strip()[:140] or op.strip(),
                )
                return
    raise ValueError("invalid household record")


def observe(party, text, labels):
    if not enabled(party.state):
        return []
    effect = 0
    for line in scene_reports.sentences(text):
        line = roster_key(line)
        if (
            scene_reports._UNCERTAIN.search(line)
            or "‹quoted›" in line
            or re.search(r"\b(?:без|ни|didn't|wasn't|without)\b|没|ずに", line)
        ):
            continue
        if _QUARREL.search(line) or _COLD.search(line):
            effect = -3
            break
        if _CARE.search(line) or _WARM.search(line):
            effect = 2
    if not effect or not (change := warmth(party, effect)):
        return []
    data = party.state["household"]
    notes = [f"{labels['title']} · {data['warmth']}/100 ({change:+d})"]
    if change > 0 and data.get("events") in MILESTONES:
        notes.append(labels["milestones"][MILESTONES.index(data["events"])])
    return notes


def reminders(party, old, verb, labels):
    data = party.state.get("household", {})
    now = party.total()
    if (
        not data.get("rituals")
        or verb == "rest"
        or old >= now
        or 0 <= now - data.get("reminded", -60) < 60
    ):
        return []
    hour = (now // 60) % 24
    period = (
        0 if 6 <= hour < 11 else 1 if 11 <= hour < 17 else 2 if 17 <= hour < 23 else 3
    )
    due = []
    for ritual in data["rituals"]:
        matches = [i for i, rx in enumerate(_WHEN) if rx.search(ritual)]
        if not matches or period in matches:
            due.append(ritual)
    if not due:
        return []
    data["reminded"] = now
    return [labels["reminder"] + " · " + ", ".join(due[:3])]


def context(s):
    if not enabled(s):
        return {}
    data = s.get("household", {})
    return {
        "household": {
            "warmth": data.get("warmth", 40),
            "events": data.get("events", 0),
            "rituals": data.get("rituals", []),
        }
    }


def brief(s, labels):
    if not labels or not (data := context(s).get("household")):
        return {}
    parts = [
        f"{labels['title']} · {data['warmth']}/100 · {labels['events']} {data['events']}"
    ]
    if data["rituals"]:
        parts.append(labels["ritual"] + " · " + ", ".join(data["rituals"]))
    for n, msg in reversed(list(zip(MILESTONES, labels["milestones"], strict=True))):
        if data["events"] >= n:
            parts.append(msg)
            break
    return {"household_line": "\n".join(parts)}
