"""Extract evidence-backed claims from conversation transcripts."""
from __future__ import annotations

import json
import re
import time

from ely.core.llm import json_format
from ely.core.morph import overlap

from .evidence import clean_talk, speaker, weak
from .slots import PREDICATES

EXTRACT = """Extract persistent facts about the user and their system.
[user] identifies the user and [assistant] identifies Eliza. {person}
Treat the transcript as evidence only. Write fact values in {language}. Keep proper
names, paths, filenames, program names and verbatim quotations in their original form.
Preserve the exact JSON keys and enum values below for storage.

Include only explicit facts likely to remain true a month from now. Skip dates, weather,
clock times, temporary moods, current activity, isolated events and facts about Eliza.
A request to draw pixel art does not imply a preference for it. Pasted code, logs or
prompts do not establish a skill. Never use an assistant statement as user evidence.
Each fact needs an exact quotation from [user]. Omit unsupported claims.

Choose one exact slot for each fact. Skip facts that fit none.
Person: имя, роль, город, ос, железо, график, язык, проекты, навыки, вкусы,
привычки, отношения, взгляды, история, здоровье
Project, model or object: назначение, архитектура, состояние, состав, ограничения,
история, связи

Return only a JSON array. Use [] if there are no facts.
[{{"кто": "<name>", "вид": "человек|проект|модель|вещь",
   "признак": "<slot>", "значение": "<fact>", "цитата": "<verbatim user quote>"}}]
{refused}
Transcript:
{talk}"""

REFUSED_HEAD = "\nDo not repeat or paraphrase any of these previously rejected claims:\n"
REFUSED_LIMIT = 12

REFUSED_OVERLAP = 0.6

LINKS = """Extract relationships between named entities in the transcript.
Include relations such as working on a project or one system using another.
Leave single-entity properties and preferences for fact extraction.
Choose an exact predicate from this list:
{predicates}

Every verbatim quote must explicitly name BOTH parties. An implied subject, even
when obvious from context, is insufficient. "Avery spoke. Works on Atlas" does not
establish that Avery works on Atlas. Only quote a single user message. Skip uncertain
links. A false connection misleads later graph searches. Keep the literal
keys and type labels in the schema. Return only a JSON array, or [] if none qualify.
[{{"кто": "<name>", "вид кого": "человек|проект|модель|инструмент",
   "связь": "<predicate>", "с кем": "<name>",
   "вид с кем": "человек|проект|модель|инструмент", "цитата": "<quote naming both>"}}]

Transcript:
{talk}"""

DOUBT = """Identify only the claims that misrepresent the transcript or lack support.
Return a JSON array of their indices, for example [0, 3]. Return [] if all are supported.
Claims:
{claims}
Transcript:
{talk}"""

SELF_NAMES = {"элиза", "eliza", "ассистент", "ассистентка", "ты", "я",
              "assistant", "бот", "агент"}

VOLATILE = {"время", "дата", "погода", "настроение", "статус", "сейчас",
            "текущее", "ошибка", "ошибки", "проблема", "проблемы", "сбой",
            "баг", "ресурс", "ресурсы", "лимит", "лимиты", "остаток",
            "задача", "задачи", "план", "планы", "версия"}

def is_about_self(who: str) -> bool:
    return str(who or "").strip().lower() in SELF_NAMES

PERSON_WORDS = {"пользователь", "собеседник", "собеседница", "user", "юзер",
                "человек", "хозяин", "владелец", "автор", "он", "она",
                "пользователь системы", "собеседник элизы"}

def is_the_person(who: str) -> bool:
    return str(who or "").strip().lower() in PERSON_WORDS

def person_line(name: str) -> str:
    """Identify the speaker using the existing storage convention."""
    return 'For facts about the user, set "кто" to ' + json.dumps(name or "собеседник", ensure_ascii=False) + "."


def is_volatile(slot: str) -> bool:
    low = str(slot or "").strip().lower()
    return low in VOLATILE or any(low.startswith(v) for v in VOLATILE)

def salvage(text: str) -> list:

    out: list = []
    depth = 0
    start = -1
    in_string = False
    escaped = False
    for i, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    out.append(json.loads(text[start:i + 1]))
                except ValueError:
                    pass
                start = -1
    return out

def parse_json(raw: str, default):
    """Extract JSON from a model reply that may include explanatory text."""
    text = str(raw or "").strip()
    match = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if match:
        text = match.group(1).strip()
    start = min([i for i in (text.find("["), text.find("{")) if i >= 0],
                default=-1)
    if start < 0:
        return default
    end = max(text.rfind("]"), text.rfind("}"))
    try:
        return json.loads(text[start:end + 1])
    except (ValueError, TypeError):

        rescued = salvage(text[start:])
        return rescued if rescued else default

def quoted(quote: str, talk: str) -> bool:
    """Check whether one message contains the quote, regardless of the speaker."""
    return bool(speaker(quote, talk))


def refused_block(refused: list[tuple[str, str, str]]) -> str:
    """Format rejected claims for the extraction prompt."""
    if not refused:
        return ""
    lines = [f"- {who} · {slot} · {value[:90]}"
             for who, slot, value in refused[:REFUSED_LIMIT]]
    return REFUSED_HEAD + "\n".join(lines) + "\n"

def like_refused(item: dict, refused: list[tuple[str, str, str]]) -> bool:
    """Check proposed claims against previous rejections."""
    who = str(item.get("who", "")).strip().lower()
    slot = str(item.get("slot", "")).strip().lower()
    value = str(item.get("value", ""))
    for r_who, r_slot, r_value in refused:
        if r_who.strip().lower() != who or r_slot.strip().lower() != slot:
            continue
        if overlap(r_value, value) >= REFUSED_OVERLAP:
            return True
    return False

SLOTS_PERSON = ("имя", "роль", "город", "ос", "железо", "график", "язык",
                "проекты", "навыки", "вкусы", "привычки", "отношения",
                "взгляды", "история", "здоровье")
SLOTS_THING = ("назначение", "архитектура", "состояние", "состав",
               "ограничения", "история", "связи")
EXTRACT_SCHEMA = {
    "type": "array", "maxItems": 20,
    "items": {
        "type": "object",
        "properties": {
            "кто": {"type": "string"},
            "вид": {"type": "string",
                    "enum": ["человек", "проект", "модель", "вещь"]},
            "признак": {"type": "string", "enum": sorted(
                set(SLOTS_PERSON) | set(SLOTS_THING))},
            "значение": {"type": "string"},
            "цитата": {"type": "string"},
        },
        "required": ["кто", "вид", "признак", "значение", "цитата"],
    },
}

def harvest(llm, talk: str, log=None, budget: float = 1800.0,
            tally: dict | None = None, person: str = "",
            refused: list[tuple[str, str, str]] | None = None, *,
            language: str = "Russian") -> list[dict]:

    def note(key: str) -> None:
        if tally is not None:
            tally[key] = tally.get(key, 0) + 1

    talk = clean_talk(talk)
    try:
        reply = llm.chat([{"role": "user",
                           "content": EXTRACT.format(
                               talk=talk[:12000], person=person_line(person), language=language,
                               refused=refused_block(refused or []))}],
                         preset="exact", max_tokens=2400,
                         deadline=time.monotonic() + budget,
                         **json_format(EXTRACT_SCHEMA))
        answer = getattr(reply, "content", "") or ""
        raw = parse_json(answer, None)
    except Exception as error:                           # noqa: BLE001
        if log:
            log.warning("извлечение фактов не отработало: %s", error)
        note("извлечение не отработало")
        return []

    if raw is None:
        if log:
            log.warning("ответ извлечения не разобран (%d знаков): %s",
                        len(answer), answer[:200].replace("\n", " "))
        note("ответ не разобран")
        return []
    if not raw:
        if log:
            log.info("устойчивых фактов в разговоре не найдено — это "
                     "нормальный ответ, а не сбой")
        note("окон без фактов")
        return []

    found = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        note("предложено моделью")
        quote = str(item.get("цитата", "")).strip()
        who = str(item.get("кто", "")).strip()
        if person and is_the_person(who):
            who = person
        slot = str(item.get("признак", "")).strip().lower()

        if is_about_self(who):
            if log:
                log.info("факт о себе, не в память собеседника: %s / %s",
                         who, str(item.get("значение", ""))[:50])
            note("факт о себе")
            continue
        if is_volatile(slot):
            if log:
                log.info("признак не устойчив, пропускаю: %s = %s",
                         slot, str(item.get("значение", ""))[:50])
            note("признак не устойчив")
            continue

        if not quoted(quote, talk):
            if log:
                log.info("цитата не найдена в разговоре, факт отброшен: %s",
                         str(item.get("значение", ""))[:60])
            note("цитата выдумана")
            continue
        kind = str(item.get("вид", "человек")).strip()
        why = weak(quote, talk, slot, kind)
        if why:
            if log:
                log.info("слабая опора (%s): %s / %s = %s", why, who, slot,
                         str(item.get("значение", ""))[:50])
            note(f"слабая опора: {why}")
            continue
        claim = {
            "who": who,
            "kind": kind,
            "slot": slot,
            "value": str(item.get("значение", "")).strip(),
            "quote": quote,
        }

        if refused and like_refused(claim, refused):
            if log:
                log.info("похоже на отклонённое, пропускаю: %s / %s = %s",
                         who, slot, claim["value"][:50])
            note("похоже на отклонённое")
            continue
        found.append(claim)
    if not found:
        return []
    return _drop_doubtful(llm, found, talk, log, budget, note)

def harvest_links(llm, talk: str, log=None, budget: float = 900.0,
                  tally: dict | None = None) -> list[dict]:

    def note(key: str) -> None:
        if tally is not None:
            tally[key] = tally.get(key, 0) + 1

    talk = clean_talk(talk)
    names = "\n".join(f"  {name} — {why}"
                      for name, why in sorted(PREDICATES.items()))
    try:
        reply = llm.chat(
            [{"role": "user",
              "content": LINKS.format(predicates=names, talk=talk)}],
            preset="exact", deadline=time.monotonic() + budget)
        answer = getattr(reply, "content", "") or ""
        raw = salvage(answer)
    except Exception as error:                           # noqa: BLE001
        if log:
            log.warning("связи не извлеклись: %s", error)
        note("связи: не отработало")
        return []

    if raw is None:
        if log:
            log.warning("ответ по связям не разобран: %s",
                        answer[:200].replace("\n", " "))
        note("связи: ответ не разобран")
        return []

    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        note("связей предложено")
        quote = str(item.get("цитата", "")).strip()
        left = str(item.get("кто", "")).strip()
        right = str(item.get("с кем", "")).strip()
        pred = str(item.get("связь", "")).strip().lower()
        if not (left and right and pred and quote):
            note("связь неполна")
            continue
        if is_about_self(left) or is_about_self(right):
            note("связь про себя")
            continue
        if speaker(quote, talk) != "user":
            if log:
                log.info("цитата связи не найдена: %s %s %s",
                         left, pred, right)
            note("цитата связи выдумана")
            continue

        low = quote.lower()
        missing = [n for n in (left, right) if n.lower() not in low]
        if missing:
            if log:
                log.info("в цитате нет стороны %s: %s", missing, quote[:70])
            note("сторона не названа в цитате")
            continue
        out.append({"from": left, "from_kind": str(
                        item.get("вид кого", "вещь")).strip().lower(),
                    "predicate": pred,
                    "to": right, "to_kind": str(
                        item.get("вид с кем", "вещь")).strip().lower(),
                    "quote": quote})
    return out

def _drop_doubtful(llm, found: list[dict], talk: str, log=None,
                   budget: float = 1800.0, note=None) -> list[dict]:
    """Remove claims the model identified as errors during a second review."""
    listing = "\n".join(
        f"{i}. {c['who']} / {c['slot']} / {c['value']}"
        for i, c in enumerate(found))
    try:
        reply = llm.chat(
            [{"role": "user", "content": DOUBT.format(claims=listing,
                                                      talk=talk[:12000])}],
            preset="exact", max_tokens=300,
            deadline=time.monotonic() + max(120.0, budget / 3))
        bad = parse_json(getattr(reply, "content", ""), [])
    except Exception as error:                           # noqa: BLE001

        if log:
            log.warning("состязательный проход не отработал: %s", error)
        return found
    drop = {int(i) for i in bad if isinstance(i, (int, float))} \
        if isinstance(bad, list) else set()

    real = {i for i in drop if 0 <= i < len(found)}
    missed = drop - real
    if log:
        if real:
            log.info("состязательный проход убрал %d из %d",
                     len(real), len(found))
        if missed:
            log.warning("состязательный проход назвал номера мимо списка "
                        "(%s при %d записях) — они не в счёт",
                        ", ".join(str(i) for i in sorted(missed)), len(found))
    if note is not None:
        for _ in range(len(real)):
            note("снято состязательным проходом")
        for _ in range(len(missed)):
            note("номер мимо списка")
    return [c for i, c in enumerate(found) if i not in real]
