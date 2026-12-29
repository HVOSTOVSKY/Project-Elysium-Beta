"""Review campaign evidence before restoring missing meters and inactive routines."""

import re

from . import chronicle, family_language, kinship
from .campaigns import Party, public
from .hero_habits import LIMIT, TIMES, matches
from .table import require

_SCALE = re.compile(
    r"^(?:шкала|scale|meter|メーター|量表)\s*([^:：;]{1,80})[:：]\s*(.+)$", re.I
)
_VALUE = re.compile(r"([^+=:：;\-]{1,80}?)(?:\s+|\s*[:：=]\s*)(\d{1,3})%?")
_DOUBT = re.compile(
    r"[?？]|\b(?:не|нет|если|бы|без|хочет|планирует|намерен|наверное|возможно|"
    r"if|no|not|never|would|could|might|may|wants?|plans?|will|perhaps|maybe)\b|n['’]t\b"
    r"|未|没|不|如果|也许|ない|なかった|なら|かもしれ|予定|ません",
    re.I,
)
_LEARNED = re.compile(
    r"\b(?:обучил|научил|учил|наставлял|тренировал|изучил|освоил|занимал)\w*\b"
    r"|\b(?:learne?d|learnt|studied|trained|taught|mastered)\b|学会了?|掌握了|を学んだ|を習った|を習得した",
    re.I,
)
_ROUTINES = {
    "etiquette": (4, r"этикет|манер|поклон|придворн|etiquette|manners|礼仪|礼儀|作法"),
    "combat": (
        3,
        r"меч\b|фехтован|оружи|боев\w* приём|sword|fencing|martial arts|剣術|剑术",
    ),
    "language": (
        0,
        r"язык|лексик|слова\b|language|vocabulary|語彙|単語|外語|词汇|外语",
    ),
    "cooking": (3, r"готовить|кулинари|рецепт|cook|recipe|料理|烹饪|食谱"),
}
_VAGUE = re.compile(
    r"(?:привычк|каждое утро|перед сном|при встрече|every morning|before bed|習慣|习惯|毎朝|每天早上)"
    r".{0,100}(?:чистит зубы|умывается|благодарит|кланяется|проверяет снаряжение|brushes|checks|歯磨き|刷牙)",
    re.I,
)


def _normal(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def _evidence(s):
    entries = [
        (e.get("ход", 0), e["текст"], "", "")
        for e in chronicle.items(Party(s))
        if e.get("видимость") != "тайно"
        and e.get("тип") not in ("panel_change", "_join", "gm_hero")
    ]
    entries.extend(
        (h.get("turn", 0), h["text"], "", h.get("actor", ""))
        for h in s["history"]
        if not h["action"].startswith(("gm_", "panel_", "_"))
    )
    entries.extend(
        (n.get("turn", 0), n["note"], n["subject"], "")
        for n in s.get("notes", [])
        if n.get("status", "confirmed") == "confirmed"
    )
    return sorted(entries, key=lambda row: row[0])


def _meters(line, people, reports):
    match = _SCALE.fullmatch(line)
    if not match:
        return False
    who, amounts = match.groups()
    matches = [h for h in people if _normal(h["name"]) == _normal(who)]
    if len(matches) == 1:
        h = matches[0]
        existing = {_normal(k) for k in h.get("scales", {})}
        missing = reports[h["name"]]["recoverable_scales"]
        for part in re.split(r"[，;；·•|]|,(?!\d)", amounts):
            value = _VALUE.fullmatch(part.strip())
            if value:
                key = _normal(value[1])
                if (
                    key
                    and key not in existing
                    and (key in missing or len(missing) < 60)
                ):
                    missing[key] = min(100, int(value[2]))
    return True


def _mentions(text, who):
    alternatives = [who]
    if len(who) > 2 and who[-1] in "ая" and re.fullmatch("[а-яё]+", who, re.I):
        alternatives.append(who[:-1] + ("ю" if who.endswith("я") else "у"))
    names = "|".join(map(re.escape, alternatives))
    return re.search(r"(?<!\w)(?:" + names + r")(?=は|が|学|掌握|[\W]|$)", text, re.I)


def _student(people, line, subject, learned):
    hits = [(h, _mentions(line, h["name"])) for h in people]
    named = [(h, m) for h, m in hits if m]
    if subject:
        return next(
            (
                h
                for h in people
                if h["name"] == subject
                and all(actor["name"] == subject for actor, _ in named)
            ),
            None,
        )
    if len(named) == 1:
        hero, match = named[0]
        if (
            learned
            and match.end() <= learned.start()
            and re.fullmatch(
                r"taught|(?:обучил|научил|тренировал|наставлял)[аи]?", learned[0], re.I
            )
        ):
            return None
        return hero
    if (
        len(people) == 1
        and not named
        and re.match(
            r"(?:я|I)\b|^(?:изучил|научил(?:ся|ась)|освоил|каждое утро|перед сном|私[はが]|我)",
            line,
            re.I,
        )
    ):
        return people[0]
    return None


def _reports(s, labels, evidence):
    people = [s, *s.get("heroes", {}).values()]
    reports = {
        h["name"]: {"hero": h["name"], "recoverable_scales": {}, "habit_candidates": []}
        for h in people
    }
    seen = {h["name"]: {x.get("training") for x in h.get("habits", [])} for h in people}
    for _, entry, subject, _ in evidence:
        for raw in re.split(r"[!。！\n]|(?<!\d)\.|\.(?!\d)|(?<=[?？])", entry):
            line = raw.strip()
            if not line or _DOUBT.search(line) or _meters(line, people, reports):
                continue
            learned = _LEARNED.search(line)
            vague = _VAGUE.search(line)
            if not learned and not vague:
                continue
            hero = _student(people, line, subject, learned)
            if hero is None:
                continue
            who = hero["name"]
            rows = reports[who]["habit_candidates"]
            if vague and not any(not x["safe"] for x in rows):
                rows.append(
                    {
                        "safe": False,
                        "text": "",
                        "reason": labels["uncertain"],
                        "evidence": line[:180],
                    }
                )
            if not learned:
                continue
            for key, (i, pattern) in _ROUTINES.items():
                if key in seen[who] or not re.search(pattern, line, re.I):
                    continue
                if hero.get("declined_training", {}).get(key) == line[:180]:
                    continue
                seen[who].add(key)
                reason, what = labels[key]
                existing = hero.get("habits", [])
                if len(existing) + sum(x["safe"] for x in rows) >= LIMIT:
                    continue
                if matches(existing, TIMES[i], what):
                    continue
                rows.append(
                    {
                        "training": key,
                        "safe": True,
                        "reason": reason,
                        "when": TIMES[i],
                        "what": what,
                        "text": labels["times"][i] + " · " + what,
                        "evidence": line[:180],
                    }
                )
    return reports


def _relatives(s, hero, evidence, labels):
    if not s.get("npcs") or not hero.get("name"):
        return []
    cast = family_language.aliases(s["npcs"])
    name = hero["name"]
    found = {}
    for _, text, subject, actor in evidence:
        if (actor and actor != name) or (
            subject and subject in s.get("heroes", {}) and subject != name
        ):
            continue
        addressed = bool(actor) or subject == name or not s.get("heroes")
        for line in family_language.confirmed(text):
            hit = family_language.match(line, cast, name, addressed=addressed)
            if not hit:
                continue
            who, role, basis = hit
            if (
                not who
                or who == name
                or who in hero.get("kinship", {})
                or who in hero.get("declined_kin", {})
            ):
                continue
            found.setdefault(who, set()).add((role, basis))
    result = []
    i = labels["index"]
    for who, options in found.items():
        safe = len(options) == 1
        role, basis = next(iter(options)) if safe else ("", "")
        titles = [
            kinship.ROLES[k][i] + (" · " + kinship.BASIS[b][i] if b else "")
            for k, b in sorted(options)
        ]
        result.append(
            {
                "hero": name,
                "name": who,
                "role": role,
                "basis": basis,
                "safe": safe,
                "text": " · ".join((name, who, " / ".join(titles))),
            }
        )
    return result


def review(s, achievements, labels, hero=None):
    evidence = _evidence(s)
    reports = _reports(s, labels, evidence)
    relatives = _relatives(s, hero or s, evidence, labels)
    selected = reports[s["name"]]
    affected = [
        r for r in reports.values() if r["recoverable_scales"] or r["habit_candidates"]
    ]
    counts = {
        "achievements": len(achievements),
        "family": sum(item["safe"] for item in relatives),
        "scales": sum(len(r["recoverable_scales"]) for r in affected),
        "habits": sum(x["safe"] for r in affected for x in r["habit_candidates"]),
    }
    steps = []
    for key, count in counts.items():
        what = labels["uncertain"] if key == "family" and relatives else labels["ready"]
        if count:
            what = (
                " · ".join(labels["awards"].get(a, a) for a in achievements)
                if key == "achievements"
                else labels["found"].format(count=count)
            )
        steps.append(
            {
                "key": key,
                "title": labels[key],
                "need": bool(count),
                "safe": True,
                "what": what,
            }
        )
    return {
        **selected,
        "reports": affected,
        "family_candidates": relatives,
        "steps": steps,
        "labels": labels,
        "pending": any(counts.values()),
        "achievements_recoverable": achievements,
    }


def sync(s, analysis, step):
    require(step in ("", "achievements", "scales", "habits", "family"))
    additions = (
        analysis["achievements_recoverable"] if step in ("", "achievements") else []
    )
    if additions:
        s.setdefault("achievements", []).extend(additions)
    meters = habits = family = 0
    if step in ("", "family"):
        for row in analysis["family_candidates"]:
            if row["safe"]:
                hero = s if row["hero"] == s["name"] else s["heroes"][row["hero"]]
                kinship.link(s, hero, row["name"], row["role"], row["basis"])
                family += 1
    for report in analysis["reports"]:
        who = report["hero"]
        hero = s if who == s["name"] else s["heroes"][who]
        if step in ("", "scales") and report["recoverable_scales"]:
            for key, value in report["recoverable_scales"].items():
                hero.setdefault("scales", {})[public(key)] = value
                meters += 1
        if step in ("", "habits"):
            for row in report["habit_candidates"]:
                if row["safe"]:
                    items = hero.setdefault("habits", [])
                    items.append(
                        {k: row[k] for k in ("when", "what", "training")}
                        | {
                            "index": len(items),
                            "on": False,
                            "source": "learned",
                            "canon": public(row["evidence"]),
                        }
                    )
                    habits += 1
    labels = analysis["labels"]
    result = labels["summary"].format(
        achievements=len(additions), scales=meters, habits=habits
    )
    if family:
        result += " · " + labels["family"] + f" +{family}"
    return {
        "result": result,
        "history_sync": {
            "achievements_added": additions,
            "scales_added": meters,
            "habits_added": habits,
            "family_added": family,
        },
    }
