"""Recognize explicit orders and corroborated outcomes in a played scene."""

import re

_STOP = frozenset(
    {
        "чтобы",
        "этого",
        "этому",
        "самой",
        "самому",
        "сначала",
        "потом",
        "после",
        "перед",
        "когда",
    }
)
_DIMINUTIVE = {
    "дима": "дмитр",
    "лёша": "алекс",
    "леша": "алекс",
    "саша": "алекс",
    "миша": "михаи",
    "коля": "никол",
    "ваня": "иван",
    "женя": "евген",
    "серёжа": "серге",
    "сережа": "серге",
    "вова": "влади",
    "паша": "павел",
    "петя": "пётр",
    "катя": "екате",
    "маша": "марий",
    "наташа": "натал",
    "оля": "ольга",
    "таня": "татья",
}


def _stems(text: str) -> set[str]:
    words = re.findall(r"[а-яё]{4,}", (text or "").lower().replace("ё", "е"))
    return {w[:5] for w in words if w not in _STOP}


_RUSSIAN_PAST = {
    "найти": r"наш(?:ел|ла|ли|ло)",
    "принести": r"принес(?:ла|ли|ло)?",
    "взять": r"взял[аои]?",
    "узнать": r"узнал[аои]?|выяснил[аои]?",
    "выяснить": r"выяснил[аои]?|узнал[аои]?",
}


def _hit(task: str, intent: str, report: str) -> bool:
    words = re.findall(r"[а-я]{4,}", task)
    if not words:
        return False
    verb = words[0]
    objects = _stems(task) - {verb[:5]}
    if not objects or not objects <= _stems(report) or not objects & _stems(intent):
        return False
    stem = re.sub(r"(?:ить|ать|ять|еть|ть|ти)$", "", verb)
    alternate = {
        "найти": "ищ",
        "допросить": "допраш",
        "взять": "бер",
        "принести": "принос",
    }
    if stem not in intent and alternate.get(verb, stem) not in intent:
        return False
    past = _RUSSIAN_PAST.get(verb)
    if not past and verb.endswith("ть"):
        past = re.escape(verb[:-2]) + r"л[аои]?"
    return bool(past and re.search(r"\b(?:" + past + r")\b", report))


def order(stage: str, clause: str) -> bool:
    task = stage.casefold().replace("ё", "е").strip(" .。")
    if not task or not clause or "?" in clause or "？" in clause:
        return False
    if re.search(
        r"\b(?:не|нет|никогда|not|never|don't|don’t)\b|不要|别|ないで", clause
    ):
        return False
    if re.search(r"[а-я]", task):
        words = re.findall(r"[а-я]{4,}", task)
        if not words:
            return False
        verb = words[0]
        stem = re.sub(r"(?:ить|ать|ять|еть|ть|ти)$", "", verb)
        subject = _stems(task) - {verb[:5]}
        return bool(
            stem
            and subject
            and subject <= _stems(clause)
            and re.match(
                r"(?:пожалуйста[, ]+)?"
                + re.escape(stem)
                + r"(?:и|й|ь|ай|ите|йте|айте)\b",
                clause,
            )
        )
    if re.search(r"[ぁ-んァ-ン]", task):
        end = next(
            (s for s in ("する", "く", "む", "う", "る") if task.endswith(s)), ""
        )
        if not end:
            return False
        polite = {"する": "して", "く": "いて", "む": "んで", "う": "って", "る": "て"}
        return clause in {
            task[: -len(end)] + polite[end] + suffix for suffix in ("", "ください")
        }
    if re.search(r"[一-龥]", task):
        return clause in {"请" + task, "请你" + task, "麻烦你" + task}
    return clause in {task, "please " + task}


def orders(listener: str, said: str):
    first = listener.split()[0].casefold().replace("ё", "е")
    names = {listener.casefold().replace("ё", "е"), first}
    names.update(short for short, stem in _DIMINUTIVE.items() if first.startswith(stem))
    for sentence in re.split(r"[.!。！;；\n]", said.casefold().replace("ё", "е")):
        parts = re.split(r"[,，、:：]", sentence, maxsplit=1)
        if len(parts) == 2 and parts[0].strip(' «"「') in names:
            yield parts[1].strip(' »"」')


_UNCERTAIN = re.compile(
    r'[?？«»“”「」"„]|'
    r"\b(?:не|нет|если|может|возможно|будет|надо|нужно|должен|планирует|"
    r"сон|сне|якобы|not|no|never|if|would|could|might|will|should|perhaps|maybe|dream|pretended|almost|failed|\w+n['’]t)\b"
    r"|没有|未能|没|如果|打算|可能|不要|别|なかった|ません|かもしれ|予定|つもり|ふり|ないで"
)


def confirmed(stage: str, said: str, report: str) -> bool:
    task = stage.casefold().replace("ё", "е").strip(" .。")
    if not task or _UNCERTAIN.search(report) or _UNCERTAIN.search(said):
        return False
    if re.search(r"[а-я]", task):
        return _hit(task, said, report)
    if re.search(r"[ぁ-んァ-ン]", task):
        end = next(
            (s for s in ("する", "く", "む", "う", "る") if task.endswith(s)), ""
        )
        if not end:
            return False
        stem = task[: -len(end)]
        past = {"する": "した", "く": "いた", "む": "んだ", "う": "った", "る": "た"}
        return bool(stem and stem in said and report.endswith(stem + past[end]))
    if re.search(r"[一-龥]", task):
        if len(task) < 3 or task not in said:
            return False
        return report.endswith((task + "了", task[:2] + "了" + task[2:]))
    verb, _, obj = task.partition(" ")
    obj = re.sub(r"^(?:the|a|an) ", "", obj)
    if not obj or not re.search(r"\b" + re.escape(obj) + r"\b", said):
        return False
    past = {
        "find": "found",
        "get": "got",
        "meet": "met",
        "buy": "bought",
        "take": "took",
        "bring": "brought",
        "build": "built",
        "read": "read",
        "give": "gave",
    }
    intent = {"find": r"find|look for|search for|seek", "get": r"get|collect|fetch"}
    if not re.search(r"\b(?:" + intent.get(verb, re.escape(verb)) + r")\b", said):
        return False
    done = past.get(verb, verb + ("d" if verb.endswith("e") else "ed"))
    return bool(
        re.search(
            r"\b" + re.escape(done) + r" (?:the |a |an )?" + re.escape(obj) + r"\b",
            report,
        )
    )
