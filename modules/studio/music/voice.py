"""Render the server-side synth and sampler voices heard by Eliza."""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from .patch import FRAMES, HARMONICS, clamp, frame_harmonics, lfo_rate

RATE = 44100
BLOCK = 256
TABLE = 2048

@lru_cache(maxsize=512)
def _table(name: str, frame: int, top: int) -> np.ndarray:
    """Build a TABLE+1 sample wavetable frame with harmonics up to and including top."""
    amps = frame_harmonics(name, frame)[:max(1, top)]
    x = np.arange(TABLE + 1) / TABLE * 2 * np.pi
    wave = np.zeros(TABLE + 1)
    for k, a in enumerate(amps, start=1):
        if a:
            wave += a * np.sin(k * x)
    peak = np.max(np.abs(wave)) or 1.0
    return (wave / peak).astype(np.float32)

def _osc_block(name: str, pos: float, freq: np.ndarray, phase: np.ndarray,
               n: int) -> tuple[np.ndarray, np.ndarray]:
    """Render one table's unison voices using one phase and frequency per voice."""
    top = max(1, min(HARMONICS, int(RATE * 0.45 / max(freq.max(), 1.0))))
    where = pos * (FRAMES - 1)
    f0 = int(min(FRAMES - 2, where))
    mix = where - f0
    t0, t1 = _table(name, f0, top), _table(name, f0 + 1, top)
    inc = freq[:, None] / RATE
    ph = (phase[:, None] + inc * np.arange(1, n + 1)[None, :]) % 1.0
    idx = ph * TABLE
    i = idx.astype(np.int32)
    frac = idx - i
    a = t0[i] * (1 - frac) + t0[i + 1] * frac
    b = t1[i] * (1 - frac) + t1[i + 1] * frac
    return a * (1 - mix) + b * mix, ph[:, -1]

def _adsr(env: dict, hold: int, length: int) -> np.ndarray:
    a, d = max(1, int(env["a"] * RATE)), max(1, int(env["d"] * RATE))
    s, r = env["s"], max(1, int(env["r"] * RATE))
    out = np.empty(length, dtype=np.float32)
    t = np.arange(length)
    att = np.clip(t / a, 0, 1)
    dec = np.clip((t - a) / d, 0, 1)
    body = np.where(t < a, att, 1 - (1 - s) * dec)
    out[:] = body
    if hold < length:
        level = out[hold - 1] if hold > 0 else 0.0
        out[hold:] = level * np.exp(-np.arange(length - hold) / (r / 5))
    return out

def _biquad(kind: str, cutoff: float, q: float) -> tuple[np.ndarray, np.ndarray]:
    w = 2 * math.pi * min(cutoff, RATE * 0.45) / RATE
    cw, sw = math.cos(w), math.sin(w)
    alpha = sw / (2 * q)
    if kind == "hp":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
    elif kind == "bp":
        b = [alpha, 0.0, -alpha]
    elif kind == "notch":
        b = [1.0, -2 * cw, 1.0]
    else:
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]
    a = [1 + alpha, -2 * cw, 1 - alpha]
    return np.array(b) / a[0], np.array(a) / a[0]

def _lfo(shape: str, phase: float, rng: np.random.Generator, held: list) -> float:
    if shape == "sine":
        return math.sin(2 * math.pi * phase)
    if shape == "triangle":
        return 1 - 4 * abs((phase % 1) - 0.5)
    if shape == "saw":
        return 2 * (phase % 1) - 1
    if shape == "square":
        return 1.0 if (phase % 1) < 0.5 else -1.0
    if not held or int(phase) != held[0]:
        held[:] = [int(phase), float(rng.uniform(-1, 1))]
    return held[1]

def patch_voice(patch: dict, pitch: int, seconds: float, vel: int,
                tempo: float = 120.0, rng: np.random.Generator | None = None) -> np.ndarray:
    """Render a note through a patch to (N, 2) float32 stereo."""
    from scipy.signal import lfilter

    rng = rng or np.random.default_rng(7)
    p = clamp(patch)
    hold = max(1, int(seconds * RATE))
    length = hold + int(min(10.0, p["amp"]["r"] * 1.2 + 0.05) * RATE)
    amp_env = _adsr(p["amp"], hold, length)
    f_env = _adsr(p["fenv"], hold, length)
    vel_gain = (vel / 127) ** 1.4
    base = 440.0 * 2 ** ((pitch - 69) / 12)
    out = np.zeros((length, 2), dtype=np.float32)

    oscs = []
    for key in ("osc1", "osc2"):
        o = p[key]
        if not o["on"] or o["level"] <= 0:
            continue
        voices = int(o["unison"])
        spread = np.linspace(-1, 1, voices) if voices > 1 else np.zeros(1)
        detune = spread * o["detune"] * 0.5
        pans = spread * o["spread"]
        oscs.append({"o": o, "detune": detune, "pans": pans, "voices": voices,
                     "phase": rng.uniform(0, 1, voices)})
    sub_phase, rates = 0.0, [lfo_rate(p[k], tempo) for k in ("lfo1", "lfo2")]
    lfo_phase = [float(rng.uniform(0, 1)) * (p[k]["shape"] != "sine") for k in ("lfo1", "lfo2")]
    held: list[list[float]] = [[], []]
    flt = p["filter"]
    zi = [np.zeros(2), np.zeros(2)]
    for start in range(0, length, BLOCK):
        n = min(BLOCK, length - start)
        mods = dict.fromkeys(("cutoff", "pitch", "wt1", "wt2", "amp", "pan", "res"), 0.0)
        for i, key in enumerate(("lfo1", "lfo2")):
            lf = p[key]
            if lf["depth"] > 0:
                mods[lf["target"]] += lf["depth"] * _lfo(lf["shape"], lfo_phase[i], rng, held[i])
            lfo_phase[i] += rates[i] * n / RATE
        block = np.zeros((n, 2), dtype=np.float32)
        for j, osc in enumerate(oscs):
            o = osc["o"]
            semis = o["oct"] * 12 + o["semi"] + o["fine"] + osc["detune"] + mods["pitch"] * 2
            freq = base * 2 ** (semis / 12)
            pos = float(np.clip(o["pos"] + mods["wt1" if j == 0 else "wt2"] * 0.5, 0, 1))
            wave, osc["phase"] = _osc_block(o["table"], pos, freq, osc["phase"], n)
            gain = o["level"] / math.sqrt(osc["voices"])
            left = np.cos((osc["pans"] + 1) * np.pi / 4)[:, None]
            right = np.sin((osc["pans"] + 1) * np.pi / 4)[:, None]
            block[:, 0] += (wave * left).sum(axis=0) * gain
            block[:, 1] += (wave * right).sum(axis=0) * gain
        if p["sub"]["on"]:
            f = base / 2 * 2 ** (mods["pitch"] * 2 / 12)
            ph = sub_phase + f / RATE * np.arange(1, n + 1)
            wave = np.sin(2 * np.pi * ph) if p["sub"]["shape"] == "sine" else np.sign(np.sin(2 * np.pi * ph)) * 0.7
            sub_phase = float(ph[-1] % 1)
            block += (wave * p["sub"]["level"] * 0.7)[:, None]
        if p["noise"]["level"]:
            block += rng.standard_normal((n, 2)).astype(np.float32) * p["noise"]["level"] * 0.35
        if flt["on"]:
            env_now = float(f_env[start])
            octaves = flt["env"] * env_now * 6 + mods["cutoff"] * 3 \
                + flt["key"] * (pitch - 60) / 12
            cutoff = float(np.clip(flt["cutoff"] * 2 ** octaves, 20, RATE * 0.45))
            q = 0.707 + (min(0.95, flt["res"] + mods["res"] * 0.3)) * 14
            if flt["drive"]:
                block = np.tanh(block * (1 + flt["drive"] * 6)) / (1 + flt["drive"])
            b, a = _biquad(flt["type"], cutoff, q)
            for ch in (0, 1):
                block[:, ch], zi[ch] = lfilter(b, a, block[:, ch], zi=zi[ch])
        gain = amp_env[start:start + n] * (1 + mods["amp"] * 0.8)
        if mods["pan"]:
            pan = max(-1.0, min(1.0, mods["pan"]))
            block[:, 0] *= 1 - max(0.0, pan)
            block[:, 1] *= 1 + min(0.0, pan)
        out[start:start + n] = block * gain[:, None]
    return out * vel_gain * p["volume"] * 0.5

def sampler_voice(audio: np.ndarray, rate: int, pitch: int, root: int, seconds: float,
                  vel: int, one_shot: bool = False) -> np.ndarray:
    """Resample a sample to the requested pitch in (N, 2) stereo."""
    ratio = 2 ** ((pitch - root) / 12) * rate / RATE
    if audio.ndim == 1:
        audio = np.stack([audio, audio], axis=1)
    src_len = audio.shape[0]
    hold = int(seconds * RATE)
    length = int(src_len / ratio) if one_shot else min(int(src_len / ratio), hold + int(0.15 * RATE))
    if length <= 0:
        return np.zeros((1, 2), dtype=np.float32)
    idx = np.arange(length) * ratio
    left = np.interp(idx, np.arange(src_len), audio[:, 0])
    right = np.interp(idx, np.arange(src_len), audio[:, 1])
    out = np.stack([left, right], axis=1).astype(np.float32)
    if not one_shot and length > hold:
        out[hold:] *= np.exp(-np.arange(length - hold) / (0.03 * RATE))[:, None]
    return out * (vel / 127) ** 1.2

def track_fx(stereo: np.ndarray, fx: dict, tempo: float = 120.0) -> np.ndarray:
    """Apply drive, chorus, delay and reverb to an (N, 2) stereo track."""
    from .synth import _comb, _reverb
    x = stereo
    if fx.get("drive"):
        x = np.tanh(x * (1 + fx["drive"] * 5)) / (1 + fx["drive"] * 0.8)
    if fx.get("chorus"):
        n = x.shape[0]
        t = np.arange(n) / RATE
        out = x.copy()
        for ch, phase in ((0, 0.0), (1, math.pi / 2)):
            delay = (0.012 + 0.004 * np.sin(2 * np.pi * 0.8 * t + phase)) * RATE
            src = np.arange(n) - delay
            out[:, ch] += fx["chorus"] * 0.6 * np.interp(src, np.arange(n), x[:, ch], left=0)
        x = out / (1 + fx["chorus"] * 0.4)
    if fx.get("delay"):
        d = max(1, int(float(fx.get("delay_time") or 0.375) * RATE))
        fb = float(fx.get("delay_fb") or 0.35)
        wet = np.zeros_like(x)
        wet[d:] = x[:-d] if d < len(x) else 0
        for ch in (0, 1):
            wet[:, ch] = _comb(wet[:, ch], d, fb)
        x = x + wet * fx["delay"] * 0.6
    if fx.get("reverb"):
        x = np.stack([_reverb(x[:, 0], fx["reverb"] * 0.5),
                      _reverb(x[:, 1], fx["reverb"] * 0.5)], axis=1)
    return x.astype(np.float32)
