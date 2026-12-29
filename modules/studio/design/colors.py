"""Derive a palette from a single hue."""

from __future__ import annotations

import math

RGB = tuple[float, float, float]

def _oklch_to_linear(lightness: float, chroma: float, hue: float) -> RGB:
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l_ = lightness + 0.3963377774 * a + 0.2158037573 * b
    m_ = lightness - 0.1055613458 * a - 0.0638541728 * b
    s_ = lightness - 0.0894841775 * a - 1.2914855480 * b
    lc, mc, sc = l_ ** 3, m_ ** 3, s_ ** 3
    return (4.0767416621 * lc - 3.3077115913 * mc + 0.2309699292 * sc,
            -1.2684380046 * lc + 2.6097574011 * mc - 0.3413193965 * sc,
            -0.0041960863 * lc - 0.7034186147 * mc + 1.7076147010 * sc)

def _in_gamut(rgb: RGB) -> bool:
    return all(-1e-4 <= v <= 1 + 1e-4 for v in rgb)

def oklch(lightness: float, chroma: float, hue: float) -> RGB:

    while chroma > 0 and not _in_gamut(_oklch_to_linear(lightness, chroma, hue)):
        chroma -= 0.005
    r, g, b = _oklch_to_linear(lightness, max(chroma, 0.0), hue)
    return (min(max(r, 0.0), 1.0), min(max(g, 0.0), 1.0),
            min(max(b, 0.0), 1.0))

def to_hex(linear: RGB) -> str:
    def enc(v: float) -> int:
        v = 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055
        return round(min(max(v, 0.0), 1.0) * 255)
    return "#" + "".join(f"{enc(v):02x}" for v in linear)

def from_hex(code: str) -> RGB:
    vals = [int(code[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    out = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
           for v in vals]
    return out[0], out[1], out[2]

def luminance(linear: RGB) -> float:
    r, g, b = linear
    return 0.2126 * r + 0.7152 * g + 0.0722 * b

def contrast(a: RGB, b: RGB) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)

SCHEMES: dict[str, int | None] = {
    "моно": None,
    "соседние": 35,
    "дополнительные": 180,
    "расщеплённые": 150,
}

def palette(hue: float, dark: bool, scheme: str = "моно",
            chroma: float = 0.16) -> dict[str, str]:

    if dark:
        bg, surface = oklch(0.17, 0.02, hue), oklch(0.22, 0.025, hue)
        ink, dim = oklch(0.96, 0.01, hue), oklch(0.74, 0.02, hue)
        steps = [0.78, 0.82, 0.86, 0.9]
    else:
        bg, surface = oklch(0.975, 0.012, hue), oklch(0.995, 0.005, hue)
        ink, dim = oklch(0.22, 0.02, hue), oklch(0.46, 0.02, hue)
        steps = [0.58, 0.52, 0.46, 0.4]
    accent = oklch(steps[-1], chroma, hue)
    for lightness in steps:
        accent = oklch(lightness, chroma, hue)
        if contrast(accent, bg) >= 3.0:
            break
    tokens = {"--bg": to_hex(bg), "--surface": to_hex(surface),
              "--ink": to_hex(ink), "--dim": to_hex(dim),
              "--line": to_hex(ink), "--accent": to_hex(accent)}
    shift = SCHEMES.get(scheme)
    if shift is not None:
        tokens["--accent-2"] = to_hex(
            oklch(steps[0], chroma * 0.9, (hue + shift) % 360))
    return tokens

def contrasts(tokens: dict[str, str]) -> dict[str, float]:
    """Calculate contrast for key pairs of final hex colors for reports and tests."""
    bg = from_hex(tokens["--bg"])
    return {"текст": contrast(from_hex(tokens["--ink"]), bg),
            "приглушённый": contrast(from_hex(tokens["--dim"]), bg),
            "акцент": contrast(from_hex(tokens["--accent"]), bg)}
