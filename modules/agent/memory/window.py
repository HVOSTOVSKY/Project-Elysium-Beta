"""Select the messages to process."""
from __future__ import annotations

import re

from ely.core.language import NAMED_TOOL

SELF_MARKS = re.compile(
    r"\b(я|мне|меня|мной|мой|моя|моё|мои|моих|моим|у меня|со мной|"
    r"работаю|живу|люблю|учусь|занимаюсь|предпочитаю|привык|обычно)\b",
    re.IGNORECASE)

WINDOW = 40
BLOB_LIMIT = 12000

def self_score(row: dict) -> float:
    """Score how much a message reveals about the speaker, starting at zero."""
    if row.get("role") != "user":

        return 0.0
    text = str(row.get("content") or "")
    if len(text) < 20:
        return 0.0
    hits = len(SELF_MARKS.findall(text))
    if not hits:
        return 0.0

    return hits / max(1.0, len(text) / 200.0)

def _fresh(rows: list[dict], after_id: int) -> list[dict]:
    return [r for r in rows
            if int(r.get("id") or 0) > after_id
            and r.get("role") in ("user", "assistant") and r.get("content")
            and not str(r.get("content")).startswith("[Служебно")
            and not str(r.get("content")).endswith("ответа не было]")

            and not (r.get("role") == "user" and NAMED_TOOL.search(str(r.get("content"))))]

def choose(rows: list[dict], after_id: int = 0,
           window: int = WINDOW) -> list[dict]:
    fresh = _fresh(rows, after_id)
    if not fresh:
        return []
    if len(fresh) <= window:
        return fresh

    scored = sorted(fresh, key=self_score, reverse=True)
    keep = {id(r) for r in scored[:window // 2]}
    picked = []
    for i, row in enumerate(fresh):
        if id(row) in keep:
            picked += fresh[max(0, i - 1):i + 2]
    seen, out = set(), []
    for row in picked:
        if id(row) not in seen:
            seen.add(id(row))
            out.append(row)
    return (out or fresh[-window:])[:window]

def _line(row: dict) -> str:
    content = str(row["content"])[:800].replace("\n", "\n ")
    return f"[{row['role']}] {content}"


def episode_window(rows: list[dict], after_id: int, minimum: int) -> list[dict]:
    """Take a contiguous batch so the checkpoint never skips unsummarized turns."""
    fresh = _fresh(rows, after_id)
    size = count = 0
    for row in fresh[:WINDOW]:
        size += len(_line(row)) + int(count > 0)
        if size > BLOB_LIMIT:
            break
        count += 1
    # Leave enough messages to process a short final batch on its own.
    if 0 < len(fresh) - count < minimum:
        count = max(minimum, len(fresh) - minimum)
    return fresh[:count]


def blob(rows: list[dict]) -> str:
    """Build a text window for the model."""
    text = "\n".join(_line(r) for r in rows)
    return text[:BLOB_LIMIT]

def last_id(rows: list[dict]) -> int:
    """Use the highest message ID in the window as the next checkpoint."""
    return max((int(r.get("id") or 0) for r in rows), default=0)
