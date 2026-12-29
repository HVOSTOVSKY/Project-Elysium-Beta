"""Represent temporary hypotheses about a conversation partner's state."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ely.core.personal import affirmative_match, personal_text

TTL_HOURS = {"устал": 12, "торопится": 2, "расстроен": 8, "рад": 4,
             "сомневается": 4, "занят": 3, "тяжёлая тема": 12}


GROUPS = {"рад": "настроение", "расстроен": "настроение"}


PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("устал", re.compile(
        r"\bя\s+устал(?:а|и)?\b|вымотан|не\s+спал|не\s+выспал|валюсь\s+с\s+ног|"
        r"кончились\s+силы|мне\s+тяжело\s+сегодня|сонный\s+хожу", re.I)),
    ("торопится", re.compile(
        r"тороплюсь|опаздыва\w+|мне\s+пора|некогда|короче,|"
        r"в\s+двух\s+словах|нет\s+времени", re.I)),
    ("расстроен", re.compile(
        r"расстрои\w+|плохое\s+настроение|вс[её]\s+бесит|достало|"
        r"тяж[её]лый\s+день|не\s+получается|меня\s+огорчил|обидно", re.I)),
    ("рад", re.compile(
        r"\b(?:ура|получилось|отлично|круто|здорово|я\s+рад(?:а|ы)?)\b|"
        r"\b(?:супер|получшало|повеселел[аи]?)\b", re.I)),
    ("сомневается", re.compile(
        r"не\s+уверен|стоит\s+ли|может\s+не\s+надо|сомневаюсь|"
        r"а\s+вдруг\s+не|не\s+пойму,?\s+(стоит|надо)", re.I)),
    ("занят", re.compile(
        r"я\s+на\s+работе|работаю\s+сейчас|занят\s+сейчас|занята\s+сейчас|"
        r"потом\s+отвечу|позже\s+созвонимся|мне\s+нужно\s+сосредоточить", re.I)),
    ("тяжёлая тема", re.compile(
        r"умерла|умер\b|болеет|диагноз|в\s+больнице|сильно\s+болит|"
        r"похорон\w+|уволили", re.I)),
)


SIGNALS = {
    "устал": "tired", "торопится": "rush", "расстроен": "upset",
    "рад": "happy", "сомневается": "doubt", "занят": "busy", "тяжёлая тема": "difficult",
}

EXTRA = (
    ("устал", r"\bi(?: am|['’]m) (?:so |very )?(?:tired|exhausted)\b|疲れた|疲れました|我(?:好|很|太)累"),
    ("торопится", r"\bi(?: am|['’]m) in a hurry\b|急いでいま|急いでる|我赶时间"),
    ("расстроен", r"\bi(?: am|['’]m) (?:sad|upset)\b|落ち込んでいま|我很难过"),
    ("рад", r"\bi(?: am|['’]m) (?:so )?(?:happy|glad)\b|嬉しいです|我很开心"),
    ("сомневается", r"\bi(?: am|['’]m) (?:unsure|not sure)\b|迷っています|我不确定"),
    ("занят", r"\bi(?: am|['’]m) busy\b|今忙しい|我在忙"),
    ("тяжёлая тема", r"\bi(?: am|['’]m) grieving\b|つらい話です|我失去了亲人"),
)
PATTERNS += tuple((kind, re.compile(rx, re.I)) for kind, rx in EXTRA)

MAX_ACTIVE = 4

WORDING = {
    "устал": "он устал",
    "торопится": "он торопится",
    "расстроен": "он расстроен",
    "рад": "он в хорошем настроении",
    "сомневается": "он сомневается, стоит ли продолжать",
    "занят": "он занят делом",
    "тяжёлая тема": "у него тяжёлая тема",
}


@dataclass
class Belief:
    kind: str
    born: float = 0.0
    seen: float = 0.0
    hits: int = 1
    note: str = ""

    def ttl_left(self, now: float) -> float:

        hours = TTL_HOURS.get(self.kind, 4)
        return (self.seen + hours * 3600.0) - now

    def wording(self) -> str:
        return WORDING.get(self.kind, self.kind)


def observe(beliefs: dict[str, Belief], text: str, *,
            now: float = 0.0, limit: int = 80) -> dict[str, Belief]:

    out = {k: replace(v) for k, v in beliefs.items()
           if v.ttl_left(now) > 0}
    kinds = _kinds_of(text)
    for kind, fragment in kinds:
        group = GROUPS.get(kind)
        if group:
            for other in [k for k, v in out.items()
                          if GROUPS.get(k) == group and k != kind]:
                del out[other]
        old = out.get(kind)
        if old is not None:
            out[kind] = replace(old, seen=now or old.seen,
                                hits=old.hits + 1)
        else:
            out[kind] = Belief(kind=kind, born=now, seen=now,
                               note=fragment[:limit])

    if len(out) > MAX_ACTIVE:
        keep = sorted(out.values(), key=lambda b: -b.seen)[:MAX_ACTIVE]
        out = {b.kind: b for b in keep}
    return out


def _kinds_of(text: str) -> list[tuple[str, str]]:

    low = personal_text(str(text or ""))
    found: list[tuple[str, str]] = []
    for kind, rx in PATTERNS:
        match = affirmative_match(rx, low) if kind == "рад" else rx.search(low)
        if match and not any(k == kind for k, _ in found):
            start = max(0, match.start() - 20)
            fragment = low[start:match.end() + 20].strip()
            found.append((kind, fragment))
    return found


def describe(beliefs: dict[str, Belief], *, now: float = 0.0) -> str:

    alive = sorted((b for b in beliefs.values() if b.ttl_left(now) > 0),
                   key=lambda b: -b.seen)
    if not alive:
        return ""
    parts = []
    for b in alive[:MAX_ACTIVE]:
        often = f", говорил об этом {b.hits} раз" if b.hits >= 3 else ""
        parts.append(b.wording() + often)
    return ("Сейчас, судя по его словам: " + "; ".join(parts)
            + ". Это наблюдения, а не факты — сверяйся с тем, что он "
              "скажет дальше.")


def snapshot(beliefs: dict[str, Belief], *, now: float = 0.0) -> list[dict]:

    return [{"kind": b.kind, "wording": b.wording(), "hits": b.hits,
             "note": b.note, "born": b.born, "seen": b.seen,
             "ttl_left": round(b.ttl_left(now))}
            for b in sorted(beliefs.values(), key=lambda b: -b.seen)
            if b.ttl_left(now) > 0]


def empty() -> dict[str, Belief]:

    return {}
