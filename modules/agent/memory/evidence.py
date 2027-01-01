"""Attribute each memory quotation to one message before accepting it as evidence."""
from __future__ import annotations

import re

_INJECTED = re.compile(
    r"\[(?:в задаче есть «|похоже, сюда просят|активный план #|[^\]\n]{0,80}по опыту сюда просит"
    r"|[^\]\n]{0,80}по опыту сюда просят)[^\]]*\]",
    re.S)
_HINT_TAIL = re.compile(r"сюда прос(?:ит|ят)ся навык|по слову «")

_MESSAGE = re.compile(r"^\[(user|assistant|tool|system)\] ", re.M)

_LEAD = r"^\s*(?:(?:элиза|эли|слушай|так|ну|давай|а|и|ещё|еще|теперь|только)[,!]?\s+)*"
_ASK = re.compile(
    _LEAD + r"(?:(?:можешь|сможешь|попробуй|надо|нужно|хочу,? чтобы ты)\s+)?"
    r"(?:нарису|сдела|сгенерир|запуст|выполн|загруз|напиш|покаж|глян|посмотри|найди|открой|"
    r"переделай|перепиш|поправ|почин|добав|убер|удали|постав|скача|включи|выключи|"
    r"сыгра|расскаж|объясн|сформир|собер|проверь|прогони|пришли|отправ|попробуй|продолжим)\w*",
    re.I)

_TRAITS = {"навыки", "вкусы", "привычки", "проекты", "взгляды"}

_SHARED_PAST = re.compile(
    r"\bмы\b[^.!?\n]{0,60}\b(?:говорили|общались|переписывались|разговаривали|"
    r"обсуждали|познакомились|встречали|праздновали|отмечали|вспоминали)\b", re.I)
_WHEN = re.compile(
    r"\b(?:\d{1,2}[:.]\d{1,2}|вчера|позавчера|прошл\w+ (?:год\w*|недел\w*|месяц\w*)|"
    r"\w+ (?:утра|вечера|ночи)|\w+ (?:дн\w*|час\w*|недел\w*) назад)\b", re.I)


def recollection_error(store, scope: str, text: str) -> str:
    """Require a human source for a dated claim about a shared conversation."""
    from ely.core.panel_history import visible_text
    from ely.core.panel_session import history_rows
    from ely.core.personal import personal_text
    from ely.core.scope import current_session
    from ely.core.store import is_game_session

    session = current_session()
    if not session or is_game_session(session) or not _SHARED_PAST.search(text):
        return ""
    if re.search(r"\b\d{1,2}:[xх?]{1,2}", text, re.I):
        return "ОТМЕНЕНО: вымышленное время. Оставь только подтверждённый факт."
    claims = [s for s in re.split(r"(?<=[.!?])\s+|\n", text)
              if _SHARED_PAST.search(s) and _WHEN.search(s)]
    if not claims:
        return ""
    rows = history_rows(store, session, "web:local" if session == "web-local" else scope, scope, 80)
    sources = [personal_text(visible_text(role, body, payload)) for role, body, payload, _ in rows
               if role == "user" and "?" not in (body or "")]
    for claim in claims:
        if not any(speaker(claim, "[user] " + body) == "user" for body in sources):
            return ("ОТМЕНЕНО: у даты общей беседы нет подтверждения в словах человека. "
                    "Сохрани только то, что он сообщил, без догадок.")
    return ""

def clean_talk(talk: str) -> str:
    """Strip internal annotations from the conversation before the model can quote them."""
    return _INJECTED.sub("", str(talk or ""))

_LEGACY_MESSAGE = re.compile(r"^(H|A): ", re.M)
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
_FIRST_PERSON = re.compile(r"\b(?:i|my|we|our)\b", re.I)
_NEGATIVE = re.compile(r"\b(?:не|нет|not|never|cannot|no longer|\w+n t)$", re.I)
_REQUEST = re.compile(
    r"^(?:please\s+)?(?:draw|generate|create|write|build|make|show|design)\b"
    r"|^(?:(?:can|could|would) you|i (?:want|need) you to)\b"
    r"|^(?:请|帮我|給我|给我)|(?:ください|お願いします)",
    re.I,
)


def _normalized(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def speaker(quote: str, talk: str) -> str:
    """Match one contiguous passage, without combining words from separate turns."""
    needle = _normalized(str(quote or ""))
    cjk = bool(_CJK.search(needle))
    if cjk:
        if len(needle.replace(" ", "")) < 4:
            return ""
    elif len(needle.split()) < 2 or len(needle.replace(" ", "")) < 6:
        return ""
    transcript = str(talk or "")
    pattern = _MESSAGE if _MESSAGE.search(transcript) else _LEGACY_MESSAGE
    parts = pattern.split(transcript)
    found = ""
    for i in range(1, len(parts) - 1, 2):
        role = {"H": "user", "A": "assistant"}.get(parts[i], parts[i])
        text = _normalized(parts[i + 1])
        if cjk:
            prefix, sep, suffix = text.partition(needle)
            matches = bool(sep) and not prefix.endswith(("不", "没", "没有")) and not suffix.startswith(
                ("しない", "していない", "しません")
            )
        else:
            prefix, sep, _ = (" " + text + " ").partition(" " + needle + " ")
            matches = bool(sep) and not _NEGATIVE.search(prefix)
        if matches:
            if role == "user":
                return role
            found = found or role
    return found


def weak(quote: str, talk: str, slot: str, kind: str) -> str:
    """Return the reason a quote fails to support a claim, or an empty string for valid evidence."""
    quote = str(quote or "")
    if _HINT_TAIL.search(quote) or quote.lstrip().startswith("[активный план"):
        return "служебная вставка, не слова собеседника"
    who = speaker(quote, talk)
    if who != "user":
        return "это сказала Элиза (или инструмент), не собеседник"
    if kind != "человек" or slot not in _TRAITS:
        return ""
    if _ASK.search(quote) or _REQUEST.search(quote.strip()):
        return "разовая просьба, а не черта человека"
    if "```" in quote or (not _FIRST_PERSON.search(quote) and (
        quote.count(",") >= 3 or re.search(r"\b(?:masterpiece|best quality|negative prompt)\b", quote, re.I)
    )):
        return "вставленный текст (промпт, теги), а не слова о себе"
    return ""
