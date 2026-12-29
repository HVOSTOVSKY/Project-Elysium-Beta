"""Correct unambiguous spelling errors and report uncertain ones."""

from __future__ import annotations

import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

OWN_WORDS = Path(__file__).with_name("словарь.txt")

NOT_PROSE = re.compile(
    r"<(pre|code)\b[^>]*>.*?</\1>|```.*?```|`[^`\n]+`"
    r"|<[^>\n]{1,300}>|https?://\S+", re.S | re.I)
LATIN = re.compile(r"^[A-Za-z0-9_.\-]+$")

@lru_cache(maxsize=1)
def own_words() -> frozenset[str]:
    """Read the local word list once per process."""
    if not OWN_WORDS.exists():
        return frozenset()
    words = set()
    for line in OWN_WORDS.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            words.add(line.lower())
    return frozenset(words)

_READY = False

def dictionary_ready() -> bool:

    global _READY
    if _READY:
        return True
    if not shutil.which("hunspell"):
        return False
    check = subprocess.run(["hunspell", "-d", "ru_RU", "-l"], input="кот",
                           capture_output=True, text=True, timeout=10)
    _READY = check.returncode == 0 and "ru_RU" not in check.stderr
    return _READY

def unknown(text: str) -> list[str]:
    """Identify words missing from both the dictionary and the local list."""
    if not dictionary_ready():
        return []
    prose = NOT_PROSE.sub(" ", text)
    try:
        run = subprocess.run(["hunspell", "-d", "ru_RU", "-l"], input=prose,
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    mine = own_words()
    seen: list[str] = []
    for word in run.stdout.split():
        if LATIN.match(word) or word.lower() in mine or word in seen:
            continue
        seen.append(word)
    return seen

def _suggest_many(words: list[str]) -> dict[str, list[str]]:

    out: dict[str, list[str]] = {}
    if not words:
        return out
    try:
        run = subprocess.run(["hunspell", "-d", "ru_RU", "-a"],
                             input="\n".join(words) + "\n",
                             capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return out

    lines = run.stdout.splitlines()
    if lines and lines[0].startswith("@(#)"):
        lines = lines[1:]
    groups: list[list[str]] = [[]]
    for line in lines:
        if line.strip():
            groups[-1].append(line.strip())
        elif groups[-1]:
            groups.append([])
    groups = [g for g in groups if g]
    for word, group in zip(words, groups, strict=False):
        near = next((g for g in group if g.startswith("&") and ": " in g), "")
        out[word] = ([v.strip() for v in near.split(": ", 1)[1].split(",")]
                     if near else [])
    return out

def suggestions(word: str) -> list[str]:
    """Return dictionary suggestions, possibly an empty list."""
    return _suggest_many([word]).get(word, [])

def _same_case(word: str, fix: str) -> str:

    if word[:1].isupper() and fix[:1].islower():
        return fix[:1].upper() + fix[1:]
    if word.isupper() and fix.islower():
        return fix.upper()
    return fix

def _case_keeper(fix: str):
    """Apply a unique dictionary suggestion while preserving case in re.sub."""
    def keep(match: re.Match) -> str:
        return _same_case(match.group(0), fix)
    return keep

def _one_edit_apart(a: str, b: str) -> bool:

    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=False)) == 1
    short, long = (a, b) if len(a) < len(b) else (b, a)
    return any(long[:index] + long[index + 1:] == short
               for index in range(len(long)))

@lru_cache(maxsize=1)
def _morph():
    """Use pymorphy3 when installed and fall back to Hunspell alone."""
    try:
        import pymorphy3
    except ImportError:
        return None
    return pymorphy3.MorphAnalyzer()

def _known_form(word: str) -> bool:
    morph = _morph()
    return bool(morph is not None and morph.word_is_known(word.lower()))

def fix_spelling(text: str) -> tuple[str, list[str]]:

    if not dictionary_ready():
        return text, []
    words = unknown(text)
    if not words:
        return text, []
    options = _suggest_many(words)

    single = [w for w in words if len([o for o in options.get(w, []) if o]) == 1]
    if single:
        again = _suggest_many(single)
        for word in single:
            confirmed = [o for o in again.get(word, []) if o]
            if not confirmed:
                options[word] = []
            elif confirmed != options[word]:
                options[word] = sorted({*options[word], *confirmed})
    doubtful: list[str] = []
    fixed = text
    for word in words:
        choices = [o for o in options.get(word, []) if o]
        if len(choices) == 1 and _known_form(word):

            choices = []

        if len(choices) == 1 and " " not in choices[0] \
                and _one_edit_apart(word.lower(), choices[0].lower()):

            rx = re.compile(rf"(?<![\w-]){re.escape(word)}(?![\w-])")
            fixed = rx.sub(_case_keeper(choices[0]), fixed)
            continue
        hint = f" → {', '.join(choices[:3])}" if choices else ""
        doubtful.append(f"«{word}»{hint}")
    return fixed, doubtful
