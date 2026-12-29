"""Assemble a design brief and use recent choices to avoid repetition."""

from __future__ import annotations

import random
from dataclasses import dataclass

from .catalog import (
    ATMOSPHERE,
    BANS,
    DIRECTIONS,
    EFFECTS,
    FONTS,
    HEAVY_EFFECTS,
    MOTION,
    MOVES,
    SKELETONS,
    USE_WORDS,
    Direction,
    Fonts,
    Skeleton,
)
from .colors import SCHEMES, contrasts, palette

AVOID_LAST = 5
HUE_GAP = 60

BOLDNESS = {"тихо": 0.1, "средне": 0.16, "смело": 0.22}

@dataclass
class Brief:
    skeleton: Skeleton
    direction: Direction
    fonts: Fonts
    hue: int
    scheme: str
    tokens: dict[str, str]
    motion: tuple[str, str]
    atmosphere: str
    move: str
    bans: list[str]
    seed: int

    effect: tuple[str, str, tuple[str, ...], str] | None = None

    def text(self) -> str:
        body = self.direction.css
        css = "; ".join(f"{k}:{v}" for k, v in self.tokens.items())
        fonts = (f"--display:'{self.fonts.display}',{self.fonts.display_fallback}; "
                 f"--body:'{self.fonts.body}',{self.fonts.body_fallback}")
        ratio = contrasts(self.tokens)
        scheme = {"моно": "monochromatic", "соседние": "analogous",
                  "дополнительные": "complementary", "расщеплённые": "split complementary"}
        return "\n".join([
            f"Design brief #{self.seed}",
            f"1. Start from templates/{self.skeleton.file} ({self.skeleton.about}).",
            f'2. Use {self.direction.name} with <body class="{body}"> from lib/{self.direction.sheet}.',
            f"3. Use {self.fonts.display} for headings and {self.fonts.body} for body text. "
            "Check glyph coverage in the document language.",
            f"   Add to <head> {self.fonts.link()}",
            f"4. Use a {'dark' if self.direction.dark else 'light'} {scheme[self.scheme]} palette "
            f"at {self.hue}°. Insert the following after {self.direction.sheet}.",
            f"   <style>body.{body}{{{css}; {fonts}}}</style>",
            f"   Contrast ratios for text {ratio['текст']:.1f}:1, "
            f"muted text {ratio['приглушённый']:.1f}:1 and accents {ratio['акцент']:.1f}:1.",
            f"5. {self.motion[0]} · {self.motion[1]}.",
            f"6. Background · {self.atmosphere}.",
            f"7. {self.move}.",
            (f"8. {self.effect[0]} · {self.effect[1]}. Include lib/{self.effect[3]}.js"
             + (" and lib/effects-extra.css" if self.effect[3] == "effects-extra" else "")
             + ". Use one effect per page."
             if self.effect else "8. Keep the page free of effects."),
            f"9. Avoid {', '.join(self.bans)}.",
            "Adapt the structure to the content. Keep the chosen typography and palette.",
            "Verify the rendered page in a browser. Check missing glyphs, overflow, "
            "console errors and the layout at 390 px.",
        ])


def uses_of(purpose: str) -> set[str]:
    low = purpose.lower().replace("ё", "е")
    return {use for use, roots in USE_WORDS.items()
            if any(r.replace("ё", "е") in low for r in roots)}

def _pick(rng: random.Random, items: list, weights: list[float]):
    return rng.choices(items, weights=weights, k=1)[0]

def _hue(rng: random.Random, recent: list[int]) -> int:
    for _ in range(40):
        hue = rng.randrange(0, 360)
        if all(min(abs(hue - h), 360 - abs(hue - h)) >= HUE_GAP
               for h in recent[-3:]):
            return hue
    return rng.randrange(0, 360)

def make(purpose: str, boldness: str = "средне",
         history: list[dict] | None = None,
         rng: random.Random | None = None) -> Brief:
    """Build a brief from this chat's history, ordered oldest to newest."""
    seed = (rng or random.Random()).randrange(10_000, 99_999)
    rng = random.Random(seed)
    history = history or []
    last = history[-AVOID_LAST:]
    used = {key: {h.get(key) for h in last}
            for key in ("skeleton", "direction", "fonts")}
    low = purpose.lower().replace("ё", "е")
    uses = uses_of(purpose)

    skeletons = [s for s in SKELETONS if s.file not in used["skeleton"]] \
        or list(SKELETONS)
    skeleton = _pick(rng, skeletons, [
        3.0 if uses & set(s.uses) else (1.0 if not uses else 0.25)
        for s in skeletons])

    directions = [d for d in DIRECTIONS if d.css not in used["direction"]] \
        or list(DIRECTIONS)
    direction = _pick(rng, directions, [
        4.0 if any(w in low for w in d.words) else 1.0 for d in directions])

    fonts_all = [f for f in FONTS if f.display not in used["fonts"]] \
        or list(FONTS)
    fitting = [f for f in fonts_all if f.kind in direction.fonts]
    fonts = rng.choice(fitting or fonts_all)

    hue = _hue(rng, [int(h["hue"]) for h in last if h.get("hue") is not None])
    scheme = rng.choice(list(SCHEMES))

    boldness = {"quiet": "тихо", "控えめ": "тихо", "低调": "тихо",
                "bold": "смело", "大胆": "смело"}.get(boldness.strip().lower(), boldness)
    level = BOLDNESS.get(boldness, BOLDNESS["средне"])
    chroma = (min(direction.chroma, level) if boldness == "тихо"
              else max(direction.chroma, level) if boldness == "смело"
              else direction.chroma)
    tokens = palette(hue, direction.dark, scheme, chroma)

    motions = list(MOTION[:1]) if boldness == "тихо" else list(MOTION)
    effect = None
    if boldness != "тихо":

        pool = [e for e in EFFECTS
                if boldness == "смело" or e[0] not in HEAVY_EFFECTS]
        effect = _pick(rng, pool, [
            5.0 if any(w in low for w in e[2]) else 1.0 for e in pool])
    return Brief(skeleton=skeleton, direction=direction, fonts=fonts,
                 hue=hue, scheme=scheme, tokens=tokens,
                 motion=rng.choice(motions),
                 atmosphere=rng.choice(ATMOSPHERE), move=rng.choice(MOVES),
                 bans=rng.sample(BANS, 3), seed=seed, effect=effect)
