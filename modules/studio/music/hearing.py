"""Analyze the audio Eliza hears in the rendered composition."""
from __future__ import annotations

import numpy as np

from .piece import Piece
from .synth import RATE, notes_of
from .theory import FLAT_KEYS, PC_FLAT, PC_SHARP, key_name, parse_key


def _chroma(frame: np.ndarray, rate: int) -> np.ndarray:
    spec = np.abs(np.fft.rfft(frame * np.hanning(len(frame))))
    freqs = np.fft.rfftfreq(len(frame), 1 / rate)
    keep = (freqs > 55) & (freqs < 4200)
    pitches = 69 + 12 * np.log2(freqs[keep] / 440.0)
    pcs = np.mod(np.round(pitches), 12).astype(int)
    chroma = np.bincount(pcs, weights=spec[keep] ** 2, minlength=12)
    total = chroma.sum()
    return chroma / total if total else chroma

def listen(piece: Piece, audio: np.ndarray, rate: int = RATE) -> dict:
    """Compare recorded audio with the score one bar at a time."""
    mono = audio.mean(axis=1) if audio.ndim == 2 else audio
    bar_seconds = piece.seconds(piece.bar_len)
    flats = key_name(*parse_key(piece.key)) in FLAT_KEYS
    names = PC_FLAT if flats else PC_SHARP
    bars = []
    notes = notes_of(piece)
    for bar in range(piece.bars()):
        a, b = int(bar * bar_seconds * rate), int((bar + 1) * bar_seconds * rate)
        frame = mono[a:b]
        if len(frame) < 512:
            break
        rms = float(np.sqrt(np.mean(frame ** 2)))
        spec = np.abs(np.fft.rfft(frame))
        freqs = np.fft.rfftfreq(len(frame), 1 / rate)
        centroid = float((spec * freqs).sum() / spec.sum()) if spec.sum() else 0.0
        heard = _chroma(frame, rate)
        written = np.zeros(12)
        lo, hi = bar * piece.bar_len, (bar + 1) * piece.bar_len
        for n in notes:
            overlap = min(n.end, hi) - max(n.start, lo)
            if overlap > 0:
                written[n.pitch % 12] += overlap * n.vel
        match = 0.0
        if written.sum():
            written /= written.sum()
            match = float(np.dot(heard, written) / (np.linalg.norm(heard) * np.linalg.norm(written) or 1))
        top = [names[i] for i in np.argsort(heard)[::-1][:3] if heard[i] > 0.08]
        bars.append({"bar": bar + 1, "db": round(20 * np.log10(rms + 1e-9), 1),
                     "bright": round(centroid), "heard": top, "match": round(match, 2)})
    return {"bars": bars, "seconds": round(len(mono) / rate, 1)}

def words(heard: dict) -> str:
    """Summarize the audio analysis for the tool response."""
    bars = heard["bars"]
    if not bars:
        return "звука нет"
    loud = max(bars, key=lambda b: b["db"])
    quiet = min(bars, key=lambda b: b["db"])
    lines = [f"длится {heard['seconds']} с; громче всего такт {loud['bar']} "
             f"({loud['db']} дБ), тише всего — {quiet['bar']} ({quiet['db']} дБ), "
             f"размах {loud['db'] - quiet['db']:.1f} дБ"]
    lines.append("слышно по тактам (ведущие ступени · совпадение с нотами · яркость Гц): "
                 + " | ".join(f"{b['bar']}: {'/'.join(b['heard']) or '—'} · {b['match']:.2f} · {b['bright']}"
                              for b in bars))
    off = [b for b in bars if b["match"] and b["match"] < 0.6]
    if off:
        lines.append("звучит не то, что записано (обертоны, перекрытие голосов, гул баса) "
                     "в тактах: " + ", ".join(str(b["bar"]) for b in off))
    return "\n".join(lines)
