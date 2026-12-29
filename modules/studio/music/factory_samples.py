"""Synthesize Elysium factory collections from scratch with fixed seeds."""
from __future__ import annotations

import math
import tempfile
import threading
from pathlib import Path

import numpy as np

RATE = 44100
PACK = "Элизиум — жанры"
_LOCK = threading.Lock()
_STYLES = (
    ("Чиптюн", 150, "chip"),
    ("Бростеп и риддим", 150, "step"),
    ("Металлстеп", 145, "metal"),
    ("Нейрофанк", 174, "neuro"),
    ("Хаус и техно", 128, "club"),
)

def _time(seconds: float) -> np.ndarray:
    return np.arange(round(seconds * RATE), dtype=np.float64) / RATE

def _sin(hz, t):
    return np.sin(math.tau * hz * t)

def _drums(style: str, rng) -> dict[str, np.ndarray]:
    t = _time(.52)
    phase = math.tau * ({"club": 46, "neuro": 58}.get(style, 51) * t
                        + 4.6 * (1 - np.exp(-t * 42)))
    kick = np.tanh(np.sin(phase) * np.exp(-t * 9) * 2.1)
    kick += .14 * rng.uniform(-1, 1, len(t)) * np.exp(-t * 165)
    t = _time(.42)
    noise = rng.uniform(-1, 1, len(t))
    bright = noise - np.r_[0.0, noise[:-1]] * .76
    snare = (bright * np.exp(-t * (18 if style == "neuro" else 11)) * .42
             + _sin(185 if style == "metal" else 211, t) * np.exp(-t * 22) * .48)
    clap = np.zeros_like(t)
    for shift, weight in ((0, 1.0), (.011, .7), (.019, .48)):
        i = round(shift * RATE)
        clap[i:] += weight * bright[:len(clap) - i] * np.exp(-t[:len(clap) - i] * (34 if i else 24))
    t = _time(.58)
    raw = rng.uniform(-1, 1, len(t))
    metal = sum(np.sign(_sin(f, t)) for f in (3111, 4207, 5121, 6917, 9581))
    hi = (raw - np.r_[0.0, raw[:-1]]) * .42 + .08 * metal
    if style == "chip":
        snare = np.round(snare * 9) / 9
        hi = np.repeat(hi[::7], 7)[:len(t)]
    return {
        "Бочка": kick,
        "Малый": snare,
        "Хлопок": clap,
        "Закрытый хэт": (hi * np.exp(-t * 66))[:round(.16 * RATE)],
        "Открытый хэт": hi * np.exp(-t * 11),
    }

def _tone(style: str, variant: int, seconds: float = .85) -> np.ndarray:
    t = _time(seconds)
    hz = 65.4064 * (1 if variant < 2 else 2)
    osc = math.tau * hz * t
    sub = np.sin(osc)
    if style == "chip":
        duty = (.125, .25, .50)[variant]
        y = np.where(np.mod(hz * t, 1) < duty, 1 - duty, -duty)
        y += .25 * (1 - 4 * np.abs(np.mod(hz / 2 * t, 1) - .5))
        y = np.round(y * 14) / 14
    else:
        ratio, depth, drift = {
            "step": (2.69, 4.4, 5.2), "metal": (1.51, 5.1, 1.4),
            "neuro": (2.27, 3.5, 2.7), "club": (1.0, 1.6, 1.8),
        }[style]
        fm = np.sin(osc * (ratio + .26 * variant))
        sweep = .5 + .5 * _sin(drift + variant * .74, t)
        core = np.sin(osc + fm * (depth + 1.7 * sweep))
        form = np.sin(osc * (4 + variant) + fm * 1.5)
        y = np.tanh(core * (1.1 + sweep) + form * .25) * .72 + sub * .28
        if style in ("metal", "neuro"):
            delay = 137 + variant * 19
            y[delay:] += y[:-delay].copy() * (.29 if style == "metal" else -.21)
    return y * (1 - np.exp(-t * 175)) * np.exp(-t * (.9 + .7 * variant))

def _put(dest, source, beat: float, bpm: int, level: float) -> None:
    i = round(beat * 60 * RATE / bpm)
    clip = source[:len(dest) - i]
    dest[i:i + len(clip)] += clip * level

def _loops(drums: dict[str, np.ndarray], bpm: int, style: str):
    positions = {
        "chip": ((0, 1.5, 2.75), (1, 3)),
        "step": ((0, .75, 3.25), (2,)),
        "metal": ((0, .5, 1.75, 2.5, 3.25), (2,)),
        "neuro": ((0, 1.75, 2.75), (1, 3)),
        "club": ((0, 1, 2, 3), (1, 3)),
    }[style]
    drum = np.zeros(round(8 * 60 * RATE / bpm))
    bass = np.zeros_like(drum)
    for bar in (0, 4):
        for at in positions[0]:
            _put(drum, drums["Бочка"], bar + at, bpm, .72)
        for at in positions[1]:
            _put(drum, drums["Малый"], bar + at, bpm, .62)
        for at in (0.5, 1.5, 2.5, 3.5, 3.75):
            _put(drum, drums["Закрытый хэт"], bar + at, bpm, .24 if at != 3.75 else .13)
        for i, at in enumerate((0.0, 1.25, 2.5, 3.25)):
            duration = .38 if i in (0, 2) else .24
            _put(bass, _tone(style, (i + bar) % 3, duration), bar + at, bpm, .66)
    return drum, bass

def _write(path: Path, mono: np.ndarray) -> None:
    from .synth import write_wav

    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    y = mono.copy()
    edge = min(len(y) // 2, round(.003 * RATE))
    y[:edge] *= np.linspace(0, 1, edge)
    y[-edge:] *= np.linspace(1, 0, edge)
    y *= .84 / max(.001, float(np.max(np.abs(y))))
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staging = Path(temp.name)
    try:
        write_wav(staging, np.column_stack((y, y)))
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)

def ensure_factory(root: Path) -> None:
    pack = root / PACK
    marker = pack / ".v1"
    with _LOCK:
        if marker.is_file():
            return
        for i, (name, bpm, style) in enumerate(_STYLES):
            folder = pack / name
            drums = _drums(style, np.random.default_rng(3103 + i))
            for stem, audio in drums.items():
                _write(folder / "Ударные" / f"{stem}.wav", audio)
            for j, label in enumerate(("Саб", "Средний слой", "Акцент")):
                _write(folder / "Тональные C" / f"{label} C.wav", _tone(style, j))
            drum, bass = _loops(drums, bpm, style)
            _write(folder / "Лупы" / f"Ударные {bpm} BPM.wav", drum)
            _write(folder / "Лупы" / f"Бас C {bpm} BPM.wav", bass)
        marker.touch()
