"""Check the prompt before submitting it to the image model."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ely.i18n import pack, profile_locale

from . import glossary
from .prompting import PONY_RX, QUALITY, SCORE_RX, TAG_STYLES, style_of, to_tags

TEXT_CAPABLE = {"Krea 2", "Qwen", "Flux.2 Klein 9B", "Flux.1 D"}

NUDITY_PRONE = {"Illustrious", "Anima", "Pony", "SDXL 1.0"}
NO_NUDITY = "nsfw, nude, nipples, explicit"

@dataclass
class Checked:
    """Return the corrected prompt and notes explaining changes."""

    prompt: str
    negative: str
    notes: list[str] = field(default_factory=list)

    needs_translation: bool = False
    coverage: float = 1.0
    lost: list[str] = field(default_factory=list)

_QUOTED = glossary.QUOTED


def _outside_quotes(prompt: str) -> str:
    return _QUOTED.sub(lambda m: " " if glossary.is_lettering(prompt, m) else m[0], prompt)


def _fix_text(prompt: str, wanted: list[str], style: str, sign: bool) -> str:
    """Restore literal lettering by replacing a corrupted phrase or adding a missing one."""
    from .prompting import text_clause

    prompt = _QUOTED.sub(
        lambda m: f'"{m.group(1)}"' if m.group(1) in wanted else m.group(0), prompt)
    for text in wanted:
        if f'"{text}"' in prompt:
            continue

        spoiled = [m for m in _QUOTED.finditer(prompt)
                   if glossary.TRANSLATE_RX.search(m.group(1))

                   and m.group(1) not in wanted]
        if spoiled:
            m = spoiled[0]
            prompt = prompt[:m.start()] + f'"{text}"' + prompt[m.end():]
            continue
        clause = text_clause(style, [text], sign)
        prompt = f"{prompt.rstrip(' .')}, {clause}" if prompt.strip() else clause
    return prompt

def _is_prose(text: str) -> bool:

    if style_of(text) == "natural":
        return True
    pieces = [p for p in text.split(",") if p.strip()]
    if not pieces:
        return False
    long_ones = sum(1 for p in pieces if len(p.split()) > 4)
    return long_ones / len(pieces) >= 0.3

def _retag(prompt: str, style: str, base: str = "") -> str:
    """Use the score prefix expected by the selected model family."""
    body = prompt
    if style == "pony":
        if not PONY_RX.search(body):
            body = f"{QUALITY['pony']}, {body}"
        return body

    anima_scores = base == "Anima" and not re.search(r"\bscore_\d_up\b", body, re.I)
    if anima_scores and style not in TAG_STYLES:
        return body.strip(" ,")

    if not anima_scores:
        body = re.sub(r"\bscore_\d_up\b\s*,?\s*|\bscore_[89]\b\s*,?\s*", "", body)
    if style not in ("anima", "danbooru"):
        return re.sub(r"\bscore_\d\b\s*,?\s*", "", body).strip(" ,")

    missing = [q for q in QUALITY[style].split(", ")
               if q.lower() not in body.lower()
               and not (anima_scores and q.startswith("score_") and SCORE_RX.search(body))]
    if missing:
        body = ", ".join([*missing, body])
    return body.strip(" ,")

def check_prompt(prompt: str, negative: str = "", *, style: str = "unknown",
                 base: str = "", cfg: float | None = None, asked: str = "",
                 described: str = "", adult: bool | None = None,
                 locale: str = "") -> Checked:
    labels = pack(locale or profile_locale(None))["imagine_report"]

    notes: list[str] = []
    text = " ".join(str(prompt or "").split())
    neg = " ".join(str(negative or "").split())
    source = "\n".join(t for t in (asked, described) if t)
    wants_adult = glossary.is_adult(source) if adult is None else adult

    literals = {}

    def protect(match):
        key = f"__literal_{match.start()}__"
        while key in text.lower():
            key += "_"
        literals[key] = match[0]
        return key

    protected = _QUOTED.sub(protect, text)
    cleaned = glossary.strip_meta(protected)
    if cleaned != protected:
        notes.append(labels["meta"])
    text = cleaned
    if style in TAG_STYLES and _is_prose(text):
        text = ", ".join(to_tags(text))
        notes.append(labels["tags"].format(style=style))
    if style in TAG_STYLES or SCORE_RX.search(text):
        retagged = _retag(text, style, base)
        if retagged != text:
            text = retagged
            notes.append(labels["quality"].format(style=style))

    concepts = glossary.find(source, adult=wants_adult)
    score, lost = glossary.coverage(text, concepts)
    if lost:
        text = glossary.ensure(text, concepts, style)
        notes.append(labels["missing"] + " · " + ", ".join(c.key for c in lost))

    wanted = glossary.quoted_text(asked) or glossary.quoted_text(described)
    if style in TAG_STYLES:
        tags = [t.strip() for t in text.split(",") if t.strip()]
        if len(tags) > 75:
            keep = [i for i, tag in enumerate(tags) if any(key in tag for key in literals)]
            limit = max(0, 75 - len(keep) - len(wanted))
            chosen = set(keep)
            chosen.update([i for i in range(len(tags)) if i not in chosen][:limit])
            text = ", ".join(tags[i] for i in sorted(chosen)[:75])
            notes.append(labels["trimmed"])
    for key, literal in literals.items():
        text = text.replace(key, literal)

    if wanted:
        sign = any(c.key == "sign" for c in concepts)
        fixed = _fix_text(text, wanted, style, sign)
        if fixed != text:
            notes.append(labels["restored"])
            text = fixed
        if (base and base not in TEXT_CAPABLE
                and any(glossary.TRANSLATE_RX.search(t) for t in wanted)):
            key = "cyrillic" if any(glossary.CYRILLIC_RX.search(t) for t in wanted) else "check"
            notes.append(labels[key].format(base=base))

    needs_translation = bool(glossary.TRANSLATE_RX.search(_outside_quotes(text)))
    if cfg is not None and cfg <= 1.0:
        if neg:
            notes.append(labels["omitted"])
        neg = ""
    elif base in NUDITY_PRONE and not wants_adult and "nude" not in neg.lower():
        neg = f"{neg}, {NO_NUDITY}" if neg else NO_NUDITY

    return Checked(prompt=text, negative=neg, notes=notes,
                   needs_translation=needs_translation, coverage=score,
                   lost=[c.key for c in lost])
