"""Build wavetables for the custom instruments in instruments/*.dsp."""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

N = 2048
FRAMES = 8
MIPS = 8
BASE_HZ = 27.5
TOP_HZ = 18000.0
OVER = 8192

BANKS = {
    "basic": "синус → треугольник → пила → квадрат",
    "pwm": "квадрат, импульс сужается",
    "sync": "жёсткая синхронизация: пила всё выше внутри периода (резкий «синк»)",
    "fm": "частотная модуляция: синус обрастает обертонами (бас, «рык»)",
    "fold": "складывание волны: мягкий синус → колючий (вобл, рык)",
    "harmonic": "гармоники прибавляются по одной (орган → яркий)",
    "formant": "гласные а → э → и → о → у (вокальный)",
    "metal": "негармоничные обертоны (колокол, металл)",
}
VERSION = 1

def _harmonics_for(mip: int) -> int:
    top = BASE_HZ * 2 ** (mip + 1)
    return max(1, min(N // 2 - 1, int(TOP_HZ / top)))

def _time_frame(bank: str, t: float) -> np.ndarray | None:
    """Return OVER time-domain samples for t in [0, 1] or None for a spectral definition."""
    x = np.arange(OVER) / OVER
    if bank == "basic":
        sine = np.sin(2 * np.pi * x)
        tri = 1 - 4 * np.abs(((x + 0.25) % 1) - 0.5)
        saw = 2 * ((x + 0.5) % 1) - 1
        sq = np.where(x < 0.5, 1.0, -1.0)
        shapes = [sine, tri, saw, sq]
        pos = t * 3
        i = min(2, int(pos))
        u = pos - i
        return shapes[i] * (1 - u) + shapes[i + 1] * u
    if bank == "pwm":
        width = 0.5 - 0.46 * t
        return np.where(x < width, 1.0, -1.0)
    if bank == "sync":
        ratio = 1 + 5 * t
        return 2 * ((x * ratio) % 1) - 1
    if bank == "fm":
        index = 6 * t ** 1.3
        return np.sin(2 * np.pi * x + index * np.sin(2 * np.pi * x))
    if bank == "fold":
        g = 1 + 7 * t
        s = g * np.sin(2 * np.pi * x)
        return np.abs(((s - 1) % 4) - 2) - 1
    return None

def _spectrum(bank: str, t: float, count: int) -> np.ndarray:
    k = np.arange(1, count + 1, dtype=np.float64)
    if bank == "harmonic":
        n = 1 + t * 40
        return (1.0 / k ** 0.7) * np.clip(n - k + 1, 0, 1)
    if bank == "formant":
        vowels = [(800, 1150), (500, 1700), (300, 2300), (450, 800), (325, 700)]
        pos = t * (len(vowels) - 1)
        i = min(len(vowels) - 2, int(pos))
        u = pos - i
        f1 = vowels[i][0] * (1 - u) + vowels[i + 1][0] * u
        f2 = vowels[i][1] * (1 - u) + vowels[i + 1][1] * u
        hz = 110.0 * k
        return (np.exp(-((hz - f1) / 130) ** 2) + 0.6 * np.exp(-((hz - f2) / 190) ** 2)
                + 0.04 / k)
    if bank == "metal":
        strong = np.isin(k, (1, 3, 5, 9, 13, 21, 34, 55, 89))
        a = (1.0 / k) * np.where(strong, 1.0, 0.15 * t)
        return a * (1 + t * np.isin(k, (9, 13, 21, 34, 55, 89)))
    return np.where(k == 1, 1.0, 0.0)

def _frame(bank: str, t: float) -> list[np.ndarray]:
    """Generate MIPS levels of N samples each for a single frame."""
    wave = _time_frame(bank, t)
    if wave is not None:
        spec = np.fft.rfft(wave - wave.mean())
    else:
        top = _harmonics_for(0)
        amps = _spectrum(bank, t, top)
        spec = np.zeros(OVER // 2 + 1, dtype=complex)

        spec[1:top + 1] = -1j * amps * OVER / 2
    out = []
    for mip in range(MIPS):
        keep = _harmonics_for(mip)
        cut = np.zeros(N // 2 + 1, dtype=complex)
        cut[1:keep + 1] = spec[1:keep + 1] * (N / OVER)
        out.append(np.fft.irfft(cut, N))

    peak = max(float(np.abs(out[0]).max()), 1e-9)
    return [(w / peak).astype(np.float32) for w in out]

def build() -> np.ndarray:
    tables = []
    for bank in BANKS:
        for f in range(FRAMES):
            tables.extend(_frame(bank, f / (FRAMES - 1)))
    return np.concatenate(tables).astype(np.float32)

def file(cache: Path) -> Path:
    """Cache float32 wavetable files by version and bank composition."""
    key = hashlib.sha1(f"{VERSION}{list(BANKS)}{N}{FRAMES}{MIPS}".encode()).hexdigest()[:10]
    path = Path(cache) / f"wt-{key}.f32"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        build().tofile(tmp)
        tmp.replace(path)
    return path
