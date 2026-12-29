"""Track guard attention, charges, sentences and wanted status."""

from __future__ import annotations

import re

from . import bank, barter, economy

DAY = 1440

KEY = "закон"

MAX = 100


def state(party, name: str) -> dict:
    raw = (party.world().get(KEY) or {}).get(name)
    return dict(raw) if isinstance(raw, dict) else {}


def attention(party, name: str) -> int:
    try:
        return max(0, min(MAX, int(state(party, name).get("внимание") or 0)))
    except (TypeError, ValueError):
        return 0


def _day(party) -> int:
    now = party.time_now()
    return int(getattr(now, "day", 1) or 1)


def _store(party, name: str, value: int, *, day: int | None = None) -> None:
    world = party.world()
    every = dict(world.get(KEY) or {})
    keep = {
        k: v
        for k, v in (every.get(name) or {}).items()
        if k in ("дело", "судимость", "срок", "розыск")
    }
    if value > 0 or keep:
        every[name] = {
            **keep,
            "внимание": max(0, min(MAX, value)),
            "день": _day(party) if day is None else day,
        }
    else:
        every.pop(name, None)
    if every:
        world[KEY] = every
    else:
        world.pop(KEY, None)
    party.set_world(world)


def bump(party, name: str, delta: int) -> int:
    value = attention(party, name) + delta
    _store(party, name, value)
    return max(0, min(MAX, value))


COURT = ("fine", "probation", "service", "free")
ARTICLES = {"кража": "theft", "драка": "fight", "нарушение комендантского часа": "curfew"}
FINE_PER = 150


def _patch(party, name: str, **fields) -> None:
    world = party.world()
    every = dict(world.get(KEY) or {})
    row = dict(every.get(name) or {"внимание": 0, "день": _day(party)})
    for k, v in fields.items():
        if v in (None, [], ""):
            row.pop(k, None)
        else:
            row[k] = v
    every[name] = row
    world[KEY] = every
    party.set_world(world)


def case_of(party, name: str) -> list[str]:
    return [str(x) for x in state(party, name).get("дело") or []]


def _charge(party, name: str, article: str) -> None:
    case = case_of(party, name)
    if article not in case:
        _patch(party, name, дело=[*case, article][-6:])


def court(party, hero, verdict):
    case = case_of(party, hero.name)
    if verdict not in COURT or not case:
        raise ValueError("invalid verdict or no open case")
    if verdict == "fine":
        party.bill(economy.price(party.state, FINE_PER * len(case)), "fine")
    if verdict in ("probation", "service"):
        _patch(party, hero.name, срок={
            "вид": verdict, "до": _day(party) + 14, "смен": 7 if verdict == "service" else 0,
        })
    if verdict != "free":
        _patch(party, hero.name, судимость=", ".join(case)[:120])
    _patch(party, hero.name, дело=[], розыск=None)
    _store(party, hero.name, 10 if verdict != "free" else 0)
    party.state.update(custody=False, heat=0)


def on_time(
    party, hero, old: int, new: int, slept: bool = False, *, labels=None
) -> list[str]:
    day = new // DAY + 1
    if day <= old // DAY + 1 or hero is None:
        return []
    cur = state(party, hero.name)
    notes: list[str] = []
    if cur:
        idle = day - max(old // DAY + 1, int(cur.get("день") or day))
        if idle > 0:
            _store(party, hero.name, attention(party, hero.name) - 3 * idle, day=day)
        term = cur.get("срок") or {}
        if term and day > int(term.get("до") or 0):
            _patch(party, hero.name, срок=None)
            notes.append(labels["served"] if labels else "Срок наказания истёк")
        elif int(term.get("смен") or 0) > 0:
            _patch(party, hero.name, срок={**term, "смен": int(term["смен"]) - 1})
            message = (
                labels["service"]
                if labels
                else "Исправительные работы · осталось смен — {count}"
            )
            notes.append(message.format(count=int(term["смен"]) - 1))
        if cur.get("розыск") and attention(party, hero.name) < 60:
            _patch(party, hero.name, розыск=None)
    return notes


def witness(party, verb, failed=False, *, actor="", guard=False):
    s = party.state
    who = actor or s["name"]
    hero = s if who == s["name"] else s["heroes"][who]
    if verb == "steal":
        _charge(party, who, "кража")
        bump(party, who, 15)
    elif verb == "fight":
        _charge(party, who, "драка")
        bump(party, who, 12 if guard else 6)
    term = state(party, who).get("срок", {})
    if (
        verb == "travel"
        and term.get("вид") == "probation"
        and party.day <= term["до"]
        and not 6 <= s["hour"] % 24 < 22
    ):
        _charge(party, who, "нарушение комендантского часа")
        bump(party, who, 20)
    current = attention(party, who)
    if current >= 85:
        _patch(party, who, розыск=_day(party))
    if current >= 85 or (current >= 60 and (failed or (verb == "steal" and guard))):
        hero["custody"] = True
        bump(party, who, -40)


def available(party):
    s = party.state
    who = s["name"]
    return bool(case_of(party, who) or (attention(party, who) and not barter.active(s)
                                        and bank.spendable(party, s) > 0))


def _money(state, value):
    return f"{value} {state.get('economy', {}).get('unit') or ''}".strip()


def card(party, labels):
    s = party.state
    who = s["name"]
    row = state(party, who)
    if not row:
        return {}
    value = attention(party, who)
    charges = case_of(party, who)
    term = row.get("срок")
    cash = not barter.active(s)
    balance = bank.spendable(party, s) if cash else 0
    fine = economy.price(s, FINE_PER * len(charges)) if cash else 0
    debt = max(0, fine - balance)
    amount = _money(s, fine)
    details = [labels["attention"].format(value=value)]
    if row.get("розыск"):
        details.append(labels["wanted"])
    for key, titles in (("charges", charges), ("record", row.get("судимость", "").split(", "))):
        if any(titles):
            articles = ", ".join(labels[ARTICLES[t]] if t in ARTICLES else t for t in titles)
            details.append(labels[key].format(articles=articles))
    if term:
        details.append(labels["term"].format(kind=labels[term["вид"]], day=term["до"]))
        if term["вид"] == "service":
            details.append(labels["shifts"].format(count=term["смен"]))
    choices = {}
    for key in COURT:
        if charges and (key != "fine" or cash):
            info = "covered" if key == "fine" and not debt else key + "_info"
            choices[key] = {"label": labels[key], "detail": labels[info].format(
                amount=amount, debt=_money(s, debt))}
    if value and balance:
        choices["bribe"] = {"label": labels["bribe"], "detail": labels["bribe_info"].format(
            amount=_money(s, balance), after=max(0, value - 12))}
    return {"summary": "\n".join(details), "choices": choices, "fine": fine, "fine_label": amount,
            "debt": debt, "balance": balance, "amount": labels["amount"], "confirm": labels["confirm"]}


def sentence(party, arg, labels):
    key, sep, raw = arg.partition("|")
    offer = card(party, labels).get("choices", {}).get(key)
    if not offer:
        raise ValueError("unavailable court decision")
    if key == "bribe":
        if not re.fullmatch(r"[1-9][0-9]{0,8}", raw):
            raise ValueError("invalid amount")
        bank.spend(party, int(raw), key)
        value = bump(party, party.state["name"], -12)
        return labels["paid"].format(amount=_money(party.state, raw), value=value)
    if sep:
        raise ValueError("invalid court decision")
    court(party, party.actor, key)
    return offer["label"] + " · " + offer["detail"]


def spoken(text):
    title, sep, value = text.replace("：", ":").casefold().partition(":")
    if not sep:
        return ""
    title, value = title.strip(), value.strip()
    if title in ("bribe", "взятка", "賄賂", "行贿"):
        return "court bribe|" + value
    if title in ("court", "суд", "裁判", "审判"):
        for key, words in {
            "fine": ("fine", "штраф", "罰金", "罚款"),
            "service": ("service", "работы", "исправительные работы", "社会奉仕", "社区服务"),
            "probation": ("probation", "условный", "условный срок", "執行猶予", "缓刑"),
            "free": ("free", "отпустить", "оправдание", "釈放", "释放"),
        }.items():
            if value in words:
                return "court " + key
    return ""
