"""Adjust the request body just before sending it to llama-server."""

from __future__ import annotations

import re

from .scripts import FOREIGN

_FOREIGN_RE = re.compile("[" + "".join(
    f"{chr(lo)}-{chr(hi)}" for lo, hi in FOREIGN) + "]")

WHOLE_CONTEXT = ("dry_penalty_last_n",)

def fix_quirks(body: dict, ctx: int) -> list[str]:
    """Normalize server options and report changes."""
    fixed = []
    for name in WHOLE_CONTEXT:
        value = body.get(name)
        if isinstance(value, int | float) and value < 0:
            body[name] = int(ctx) if ctx > 0 else 0
            fixed.append(f"{name}: {value} → {body[name]}")
    return fixed

def _texts(message: dict):
    content = message.get("content")
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                yield str(part.get("text") or "")

_ASKS_FOREIGN = re.compile(
    r"китайск|японск|корейск|иероглиф|кандзи|канджи|хирагана|катакана|"
    r"хангыль|chinese|japanese|korean|kanji|hanzi|hiragana|katakana|hangul",
    re.I)

def wants_foreign(messages: list[dict]) -> bool:

    last_user = ""
    for message in messages or []:
        if message.get("role") == "assistant":
            continue
        for text in _texts(message):
            if _FOREIGN_RE.search(text):
                return True
            if message.get("role") == "user":
                last_user = text
    return bool(_ASKS_FOREIGN.search(last_user))

def guard_scripts(body: dict, banned: list[int]) -> bool:

    if not banned or wants_foreign(body.get("messages") or []):
        return False
    own = body.get("logit_bias")
    pairs: list[list] = [[token, False] for token in banned]
    if isinstance(own, dict):
        keep = {str(k) for k in own}
        pairs = [p for p in pairs if str(p[0]) not in keep]
        pairs += [[int(k) if str(k).isdigit() else k, v]
                  for k, v in own.items()]
    elif isinstance(own, list):
        keep = {str(p[0]) for p in own if isinstance(p, list | tuple) and p}
        pairs = [p for p in pairs if str(p[0]) not in keep] + list(own)
    body["logit_bias"] = pairs
    return True
