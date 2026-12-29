"""Remove accidentally exposed model reasoning before displaying an answer."""
from __future__ import annotations

import re

_OPEN = r"(?:<\|channel\>?\s*thought|<\|channel\|>\s*thought|<think>|<\|think\|>|<thinking>)"
_CLOSE = r"(?:<channel\|>|<\|channel\|>(?!\s*thought)|</think>|</thinking>|<\|/think\|>)"
_BLOCK = re.compile(_OPEN + r".*?" + _CLOSE, re.S | re.I)
_TAIL_OPEN = re.compile(_OPEN + r".*\Z", re.S | re.I)
_HEAD_CLOSE = re.compile(r"\A.*?" + _CLOSE, re.S | re.I)
_STRAY_MARK = re.compile(r"<\|?/?(?:channel|think|thought)\|?>", re.I)
_TURN_MARK = re.compile(r"<\|?/?(?:start_of_turn|end_of_turn|turn)\|?>", re.I)


_INKLING_THOUGHT = re.compile(
    r"<\|content_thinking\|>.*?(?:<\|end_message\|>|(?=<\|content_text\|>)|\Z)",
    re.S)
_INKLING_WRAPPER = re.compile(r"<\|(?:message_model|content_text|end_message)\|>")
_PARTIAL_MARK = re.compile(r"(?:<\|channel\|?>\s*[a-z]*|<\|?/?[\w]*\|?)\Z", re.I)

_LAT = re.compile(r"[A-Za-z]")
_CYR = re.compile(r"[А-Яа-яЁё]")
_LAT_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")
_CYR_WORD = re.compile(r"[А-Яа-яЁё][А-Яа-яЁё-]*")

_PLANNING = re.compile(
    r"^\W*(?:wait\b|okay\b|ok,|let'?s\b|let me\b|hmm\b|plan\b|draft\b|"
    r"self-correction|thinking process|thought process|step \d|"
    r"the user\b|the player\b|i need to\b|i should\b|i will\b|now,? i\b|"
    r"constraint|check(?:ing)?\b|note:|goal:|scene:|response:|output:)",
    re.I)


_SEGMENTS = re.compile(r"\s{3,}|(?<=[.!?…])\s+(?=\d+[.)]\s)")
_DIALOGUE = re.compile(r"^\s*[—–-]\s")


_DRAFT_BULLET = re.compile(
    r"^\s*(?:[*•-]+\s*)+\**\s*(?:new|final|constraint|check|note|draft|polish|option|"
    r"plan|wait|okay|idea|update|record|refine|revis|self|step|thought|scene|output|"
    r"response|player|user|rule|context|mood|tone|ending)\w*\b", re.I)
_DRAFT_LABEL = re.compile(
    r"^\s*(?:[-*•]+\s*)?(?:thinking process|thought process|self-correction|"
    r"internal (?:plan|notes|reasoning)|draft(?: response)?|analysis)\s*:",
    re.I,
)
_BARE_STARS = re.compile(r"^\s*[*•]+\s*$")


def _latin_heavy(segment: str) -> bool:

    lat = len(_LAT_WORD.findall(segment))
    cyr = len(_CYR_WORD.findall(segment))
    if _PLANNING.search(segment):
        return lat >= 2 and lat > cyr
    return lat >= 3 and lat >= 2 * max(cyr, 1)


def strip_markers(text: str, *, streaming: bool = False,
                  keep_turns: bool = False) -> tuple[str, str]:

    removed: list[str] = []

    def cut(match: re.Match) -> str:
        removed.append(match.group(0))
        return ""
    if streaming:
        text = _PARTIAL_MARK.sub("", text, count=1)
    text = _INKLING_THOUGHT.sub(cut, text)
    text = _INKLING_WRAPPER.sub("", text)
    text = _BLOCK.sub(cut, text)
    text = _HEAD_CLOSE.sub(cut, text, count=1)
    text = _TAIL_OPEN.sub(cut, text, count=1)
    text = _STRAY_MARK.sub(cut, text)
    if not keep_turns:
        text = _TURN_MARK.sub(cut, text)
    return text, "\n".join(removed)


def strip(text: str, strict: bool = False, *, russian: bool = True) -> tuple[str, str]:

    if not text:
        return text, ""
    text, removed = strip_markers(text)
    cut: list[str] = [removed] if removed else []
    if strict and _LAT.search(text):
        kept_lines: list[str] = []
        for line in text.split("\n"):
            if _DRAFT_LABEL.match(line) or (russian and _DRAFT_BULLET.match(line)):
                cut.append(line.strip())
                continue
            if not russian or not _LAT.search(line) or _DIALOGUE.match(line):
                kept_lines.append(line)
                continue
            parts = [p.strip() for p in _SEGMENTS.split(line) if p.strip()]
            dropped = [p for p in parts if _latin_heavy(p)]
            if dropped:
                cut.extend(dropped)
                line = " ".join(p for p in parts if p not in dropped)
                if not line:
                    continue
            kept_lines.append(line)
        text = "\n".join(kept_lines)
    if not cut:
        return text, ""

    text = "\n".join(line for line in text.split("\n") if not _BARE_STARS.match(line))

    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, "\n".join(c for c in cut if c)


def prose_left(text: str) -> int:

    body = _PROSE_END.split(text, maxsplit=1)[0]
    return len(_CYR.findall(body))


def game_preview(text: str, *, russian: bool = True) -> str:

    complete, _, _ = text.rpartition("\n")
    return strip(complete, strict=True, russian=russian)[0].rstrip()


_PROSE_END = re.compile(r"\[ЗАПИСИ\]|^\s*\**варианты", re.I | re.M)


_RU_PLAN = re.compile(
    r"(?<![а-яё])(?:(?:можно|стоит|нужно|надо|хочется|лучше)\s+(?:\w+\s+)?ответить|"
    r"отвечаю\s+(?:собеседнику|ему|ей|живо|коротко|тепло)|ответ\s+(?:живой|короткий|тёплый)|"
    r"(?:без|не\s+нужн[оы](?:\s+ни)?)\s+инструмент|навык\w*\s+(?:\S+\s+){0,4}не\s+нужен|"
    r"разберём:|думаю,\s+лучший\s+путь|по\s+правилам:|просто\s+разговор,)", re.I)


_ABOUT_OWNER = re.compile(
    r"(?:^|[.!?:]\s+|[—,]\s*)(?:(?:а|и|но)\s+)?(?:[А-ЯЁ][а-яё]+|он|хозяин)\s+(?:\w+\s+){0,2}?"
    r"(?:говорит|пишет|спрашивает|просит|предлагает|хвалит|шутит|благодарит|прислал|"
    r"показывает|видел|поймал|вернулся|цитирует|сказал|заметил|притащил|дразнит|хочет|ждёт)"
    r"(?![а-яё])", re.I)

_TO_YOU = re.compile(r"(?<![а-яё])(?:ты|тебе|тебя|тобой|твой|твоя|твоё|твои|твоего|твоей|"
                     r"выбери|скажи|глянь)(?![а-яё])", re.I)
_QUOTED = re.compile(r"«[^»]*»|\"[^\"\n]*\"|“[^”]*”|^>.*$", re.M)
_PARAS = re.compile(r"\n\s*\n")
_RULE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")


_BEFORE_WRITING = re.compile(r"^\s*Прежде чем (?:писать|ответить)\b.*"
                             r"\b(?:ему|ей|хозяину)\b", re.I | re.S)


def _is_plan(para: str) -> bool:
    bare = _QUOTED.sub(" ", para)
    if _TO_YOU.search(bare):
        return False
    return bool(_RU_PLAN.search(bare) or _BEFORE_WRITING.search(bare)) or len(_ABOUT_OWNER.findall(bare)) >= 2


def chat_preview(text: str) -> str:


    text = strip_markers(text, streaming=True)[0]
    paras = _PARAS.split(text)
    for index, para in enumerate(paras[:-1]):
        if not _is_plan(para) and not _RULE.match(para):
            return "\n\n".join(paras[index:]).rstrip()
    return ""


def planning(text: str) -> tuple[str, str]:

    if not text:
        return text, ""
    paras = _PARAS.split(text.strip())
    cut: list[str] = []
    while paras and (_RULE.match(paras[0]) and cut or _is_plan(paras[0])):
        cut.append(paras.pop(0))
    if not cut:
        return text, ""
    while paras and _RULE.match(paras[0]):
        paras.pop(0)
    return "\n\n".join(paras), "\n\n".join(c for c in cut if not _RULE.match(c))
