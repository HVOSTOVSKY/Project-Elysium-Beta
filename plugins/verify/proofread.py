"""Run a second proofreading pass with acceptance checks."""

from __future__ import annotations

import re

from ely.i18n import pack

NUMBERS = re.compile(r"\d+")
LINKS = re.compile(r"https?://\S+")
KEEP_TAGS = re.compile(r"<(pre|code)\b[^>]*>.*?</\1>|```.*?```|`[^`\n]+`", re.S | re.I)


def _fingerprint(text: str) -> tuple[list[str], list[str], int]:
    """Record numbers, links and line counts that proofreading must preserve."""
    return (NUMBERS.findall(text), LINKS.findall(text),
            len([line for line in text.splitlines() if line.strip()]))

def accept(before: str, after: str) -> tuple[bool, str]:

    after = after.strip()
    if not after:
        return False, "вернула пустоту"
    if after == before.strip():
        return False, "без изменений"

    was_numbers, was_links, was_lines = _fingerprint(before)
    now_numbers, now_links, now_lines = _fingerprint(after)
    if was_numbers != now_numbers:
        return False, (f"числа изменились: было {was_numbers[:6]}, "
                       f"стало {now_numbers[:6]}")
    if was_links != now_links:
        return False, "ссылки изменились"
    if now_lines != was_lines:
        return False, f"строк было {was_lines}, стало {now_lines}"

    if abs(len(after) - len(before)) > max(24, len(before) * 0.12):
        return False, (f"объём изменился на "
                       f"{abs(len(after) - len(before))} знаков")

    def snippets(source):
        return [match.group() for match in KEEP_TAGS.finditer(source)]

    if snippets(before) != snippets(after):
        return False, "куски кода изменились"
    return True, ""

def prepare(text: str, locale="ru") -> list[dict]:
    return [
        {"role": "system", "content": pack(locale)["verify"]["proofread"]},
        {"role": "user", "content": text},
    ]
