"""Merge short corrections to a portrait without recording a passing pose or outfit."""

import re

_PART = re.compile(r"(?<=[;；。！？!?、，])\s*|(?<=[.,])\s+")
_TRANSIENT = re.compile(
    r"^(?:сейчас\b|(?:стоит|сидит|лежит|улыбается|одет[ао]?|надета?|на н[её]м|на ней)\b"
    r"|(?:в|на) (?:\w+ ){0,3}(?:пальто|куртк|плащ|рубашк|костюм|плать|ботинк|шляп|джинс|сапог|шарф|брюк)"
    r"|(?:(?:she|he|they) (?:is |are )?)?(?:currently|wearing|wears|sitting|standing|smiling|lying down)\b"
    r"|(?:正在|身穿|穿着|坐在|站在)|.*(?:を着ている|に座っている|で立っている)$)",
    re.I,
)
_FEATURES = tuple(
    re.compile(word, re.I)
    for word in (
        r"\b(?:шрам\w*|scar\w*)\b|傷跡|疤痕",
        r"\b(?:тату\w*|tattoos?)\b|刺青|纹身",
        r"\b(?:бров\w*|eyebrows?)\b|眉",
        r"\b(?:глаз\w*|радужк\w*|eyes?|irises)\b|瞳|眼睛",
        r"\b(?:волос\w*|кудри|прич[её]ск\w*|hair|curls)\b|髪|头发|頭髮",
        r"\b(?:лицо|лица|face)\b|顔|脸",
        r"\b(?:рост\w*|высок\w*|невысок\w*|height|tall)\b|長身|身長|个子|身高",
        r"\b(?:кож\w*|skin|complexion)\b|肌|皮肤",
        r"\b(?:нос|носа|nose)\b|鼻",
        r"\b(?:губ\w*|lips?)\b|唇",
        r"\b(?:уши|ушей|ears?)\b|耳",
        r"\b(?:бород\w*|beard)\b|ひげ|胡子",
    )
)
_END = " ,.;!?…。；！？、，"


def _parts(text):
    return [
        s
        for s in _PART.split(text)
        if s.strip(_END) and not _TRANSIENT.search(s.rstrip(_END))
    ]


def _key(part):
    for index, pattern in enumerate(_FEATURES):
        if pattern.search(part):
            return index
    return part.rstrip(_END).casefold().partition(":")[0]


def _join(parts):
    result = ""
    for part in parts:
        if result and result[-1] not in "。；！？、，":
            result += " "
        result += part
    return result


def revise(old, value):
    new = _parts(value)
    if not new:
        if old:
            return old
        raise ValueError("appearance required")
    prior = _parts(old)
    if len(set(prior)) < 4 or 2 * len(new) >= len(prior):
        return (
            value
            if len(new) == len([s for s in _PART.split(value) if s.strip(_END)])
            else _join(new)
        )
    keys = [_key(part) for part in prior]
    for part in new:
        key = _key(part)
        if key in keys:
            at = keys.index(key)
            ending = prior[at][len(prior[at].rstrip(_END)) :]
            prior[at] = part.rstrip(_END) + (ending or part[len(part.rstrip(_END)) :])
        else:
            if prior[-1][-1] not in _END:
                prior[-1] += "。" if re.search("[一-龥ぁ-ん]", prior[-1]) else "."
            prior.append(part)
            keys.append(key)
    return _join(prior)
