"""Validate advisory scene options separately from the recorded narrative."""

import re

from ely.core.narration import CHOICE_TITLE, RECORDS

from . import attitudes
from .table import name

_HEADING = re.compile(CHOICE_TITLE + r"[*_\s]*(.*)$", re.I)
_SEPARATOR = re.compile(r"\s*[|;；｜]\s*|\s+/\s+")
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["narration"],
    "properties": {
        "narration": {"type": "string", "maxLength": 1800},
        "attitudes": attitudes.SCHEMA,
        "choices": {
            "type": "array",
            "maxItems": 4,
            "items": {"type": "string", "maxLength": 200},
        },
    },
}


def prose(value):
    return RECORDS.split(value, maxsplit=1)[0].strip()


def _options(items):
    result = []
    if not isinstance(items, list):
        return result
    for raw in items[:16]:
        if not isinstance(raw, str) or RECORDS.search(raw):
            continue
        value = re.sub(r"^(?:\d+[.)]|[-•])\s*", "", raw.strip(" *_"))
        for left, right in (("«", "»"), ("“", "”"), ('"', '"'), ("「", "」")):
            if (
                len(value) > 1
                and value.startswith(left)
                and value.endswith(right)
                and value.count(left) == (2 if left == right else 1)
            ):
                value = value[1:-1].strip()
                break
        try:
            value = name(value, 200)
        except ValueError:
            continue
        if value.startswith(("/", "[", "<")) or value in result:
            continue
        result.append(value)
        if len(result) == 4:
            break
    return result


def split_choices(text):
    text = prose(text)
    lines = text.splitlines()
    for i in reversed(range(len(lines))):
        match = _HEADING.match(lines[i])
        if not match:
            continue
        candidates = _SEPARATOR.split(match[1]) if match[1] else []
        end = i + 1
        while end < len(lines):
            item = lines[end].strip()
            if item and candidates and not re.match(r"^(?:\d+[.)]|[-•])\s+", item):
                break
            if item:
                candidates.extend(_SEPARATOR.split(item))
            end += 1
        options = _options(candidates)
        if not options and not candidates:
            break
        tail = []
        for line in lines[end:]:
            if line.strip(" *_-=—–~•·"):
                tail.append(line)
        return "\n\n".join(
            x for x in ("\n".join(lines[:i]).strip(), "\n".join(tail)) if x
        ), options
    return text, []


def distinct_choices(choices, buttons):
    def normalized(label):
        return " ".join(label.casefold().split()).rstrip(" .!?。！？")

    shown = {normalized(label) for label in buttons}
    return [label for label in choices if normalized(label) not in shown]


def scene(result):
    if not result:
        return None
    raw = result["narration"]
    if not isinstance(raw, str) or len(raw) > 1800:
        return None
    text, legacy = split_choices(raw)
    try:
        clean = name(" ".join(text.splitlines()), 1800)
    except ValueError:
        return None
    choices = _options(result.get("choices")) or legacy
    changes = attitudes.reactions(result.get("attitudes"))
    return {"narration": clean, **({"choices": choices} if choices else {}),
            **({"attitudes": changes} if changes else {})}
