"""Synthesize a composition to stereo WAV with NumPy alone."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from .piece import DRUMS, Note, Piece, Track

RATE = 44100
MAX_SECONDS = 600

def _freq(pitch: float) -> float:
    return 440.0 * 2 ** ((pitch - 69) / 12)

def _env(n: int, attack: float, decay: float, sustain: float, release: float,
         hold: int) -> np.ndarray:
    """Build an ADSR envelope in samples, with hold measured before note release."""
    a = max(1, int(attack * RATE))
    d = max(1, int(decay * RATE))
    r = max(1, int(release * RATE))
    env = np.full(n, sustain, dtype=np.float32)
    env[:min(a, n)] = np.linspace(0, 1, a, dtype=np.float32)[:min(a, n)]
    if a < n:
        seg = env[a:a + d]
        env[a:a + d] = np.linspace(1, sustain, d, dtype=np.float32)[:len(seg)]
    if hold < n:
        level = env[hold - 1] if hold > 0 else sustain
        tail = env[hold:]
        env[hold:] = level * np.exp(-np.arange(len(tail)) / (r / 5)).astype(np.float32)
    return env

def _saw(phase: np.ndarray, partials: int) -> np.ndarray:
    out = np.zeros_like(phase)
    for k in range(1, partials + 1):
        out += np.sin(phase * k) / k
    return out * 0.6

def _lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    alpha = 1 - np.exp(-2 * np.pi * cutoff / RATE)
    y = np.empty_like(x)
    acc = 0.0

    try:
        from scipy.signal import lfilter
        return lfilter([alpha], [1, alpha - 1], x).astype(np.float32)
    except ImportError:
        for i, v in enumerate(x):
            acc += alpha * (v - acc)
            y[i] = acc
        return y

def _voice(instrument: str, pitch: int, seconds: float, vel: int,
           rng: np.random.Generator) -> np.ndarray:
    f = _freq(pitch)
    amp = (vel / 127) ** 1.6
    hold = int(seconds * RATE)
    if instrument in ("рояль", "челеста", "арфа", "гитара", "щипок"):
        ring = {"рояль": 2.6, "челеста": 1.4, "арфа": 2.0, "гитара": 1.8, "щипок": 0.9}[instrument]
        length = hold + int(min(ring, 0.6 + 1.5 * ring * (60 / max(pitch, 30))) * RATE)
    else:
        length = hold + int(0.35 * RATE)
    t = np.arange(length, dtype=np.float32) / RATE
    if instrument in ("рояль", "челеста"):
        b = 0.0004 if instrument == "рояль" else 0.0
        sig = np.zeros(length, dtype=np.float32)
        for k in range(1, 9):
            fk = f * k * np.sqrt(1 + b * k * k)
            if fk > RATE / 2.2:
                break
            decay = np.exp(-t * (0.8 + 0.45 * k) * (f / 261) ** 0.5)
            sig += (0.9 ** k / k ** 0.7) * np.sin(2 * np.pi * fk * t) * decay
        hammer = rng.standard_normal(length).astype(np.float32) * np.exp(-t * 120) * 0.15
        sig += hammer
        env = _env(length, 0.002, 0.05, 1.0, 0.25, hold)
        damp = np.ones(length, dtype=np.float32)
        damp[hold:] = np.exp(-np.arange(length - hold) / (0.12 * RATE))
        return sig * damp * env * amp * 0.5
    if instrument in ("арфа", "гитара", "щипок"):
        period = max(2, int(RATE / f))
        stretch = 0.996 if instrument == "щипок" else 0.999

        from scipy.signal import lfilter
        burst = np.zeros(length, dtype=np.float32)
        burst[:period] = rng.uniform(-1, 1, period)
        a = np.zeros(period + 2)
        a[0], a[period], a[period + 1] = 1.0, -stretch / 2, -stretch / 2
        out = lfilter([1.0], a, burst).astype(np.float32)
        damp = np.ones(length, dtype=np.float32)
        damp[hold:] = np.exp(-np.arange(length - hold) / (0.2 * RATE))
        return _lowpass(out, 5000) * damp * amp * 0.7
    vib = 1 + 0.004 * np.sin(2 * np.pi * 5.2 * t) * np.clip(t / 0.4, 0, 1)
    phase = 2 * np.pi * f * np.cumsum(vib) / RATE
    if instrument in ("струнные", "скрипка", "виолончель", "пэд", "хор"):
        partials = max(4, min(24, int(9000 / f)))
        sig = _saw(phase, partials)
        if instrument in ("струнные", "пэд", "хор"):
            phase2 = 2 * np.pi * f * 1.004 * np.cumsum(vib) / RATE
            sig = (sig + _saw(phase2, partials)) * 0.55
        cutoff = {"пэд": 1800, "хор": 2200}.get(instrument, 3200 + 6 * vel)
        sig = _lowpass(sig.astype(np.float32), cutoff)
        attack = {"пэд": 0.5, "хор": 0.25, "струнные": 0.18}.get(instrument, 0.08)
        env = _env(length, attack, 0.2, 0.85, 0.3, hold)
        return sig * env * amp * 0.45
    if instrument in ("флейта", "кларнет", "гобой"):
        shape = {"флейта": [1, 0.2, 0.08, 0.03], "кларнет": [1, 0.05, 0.45, 0.04, 0.25],
                 "гобой": [1, 0.8, 0.6, 0.45, 0.3, 0.2]}[instrument]
        wind = np.sum([a * np.sin(phase * (k + 1)) for k, a in enumerate(shape)], axis=0)
        breath = _lowpass(rng.standard_normal(length).astype(np.float32), 3000) * 0.04
        env = _env(length, 0.05, 0.1, 0.9, 0.12, hold)
        return (wind * 0.5 + breath) * env * amp * 0.5
    if instrument in ("труба", "валторна"):
        sig = _saw(phase, max(4, min(16, int(7000 / f))))
        sig = _lowpass(sig.astype(np.float32), 1400 + 18 * vel if instrument == "труба" else 900)
        env = _env(length, 0.04, 0.1, 0.8, 0.15, hold)
        return sig * env * amp * 0.5
    if instrument == "орган":
        organ = np.sum([np.sin(phase * k) * a for k, a in ((1, 1), (2, 0.6), (3, 0.3), (4, 0.25), (8, 0.1))], axis=0)
        env = _env(length, 0.01, 0.01, 1.0, 0.05, hold)
        return organ * env * amp * 0.3
    if instrument == "бас":
        bass = np.sin(phase) + 0.35 * np.sin(2 * phase) + 0.15 * _saw(phase, 6)
        env = _env(length, 0.005, 0.25, 0.7, 0.08, hold)
        return bass * env * amp * 0.6

    env = _env(length, 0.01, 0.2, 0.7, 0.2, hold)
    return np.sin(phase) * env * amp * 0.5

def _drum(pitch: int, vel: int, rng: np.random.Generator) -> np.ndarray:

    amp = (vel / 127) ** 1.4
    if pitch in (35, 36):
        n = int(0.45 * RATE)
        t = np.arange(n) / RATE
        f = 50 + 90 * np.exp(-t * 35)
        sig = np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.exp(-t * 7)
        return (sig * amp).astype(np.float32)
    if pitch in (38, 40, 39):
        n = int(0.3 * RATE)
        t = np.arange(n) / RATE
        noise = rng.standard_normal(n) * np.exp(-t * (18 if pitch != 39 else 30))
        tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 25)
        return ((noise * 0.6 + tone * 0.5) * amp * 0.7).astype(np.float32)
    if pitch in (42, 44, 46):
        n = int((0.5 if pitch == 46 else 0.08) * RATE)
        t = np.arange(n) / RATE
        noise = rng.standard_normal(n)
        hp = noise - _lowpass(noise.astype(np.float32), 6000)
        return (hp * np.exp(-t * (6 if pitch == 46 else 45)) * amp * 0.35).astype(np.float32)
    if pitch in (49, 57, 51, 59):
        n = int(1.6 * RATE)
        t = np.arange(n) / RATE
        noise = rng.standard_normal(n)
        hp = noise - _lowpass(noise.astype(np.float32), 4000)
        return (hp * np.exp(-t * 2.2) * amp * 0.3).astype(np.float32)
    n = int(0.4 * RATE)
    t = np.arange(n) / RATE
    tom_hz = 80 + (pitch - 41) * 18
    sig = np.sin(2 * np.pi * tom_hz * t * (1 + 0.5 * np.exp(-t * 20))) * np.exp(-t * 9)
    return (sig * amp * 0.8).astype(np.float32)

def _comb(x: np.ndarray, delay: int, gain: float) -> np.ndarray:
    """Evaluate y[n] = x[n] + g*y[n-D] in blocks of D samples."""
    y = x.astype(np.float32).copy()
    for i in range(delay, len(y), delay):
        block = y[i:i + delay]
        block += gain * y[i - delay:i - delay + len(block)]
    return y

def _allpass(x: np.ndarray, delay: int, gain: float) -> np.ndarray:
    """y[n] = −g·x[n] + x[n−D] + g·y[n−D]."""
    y = -gain * x
    y = y.astype(np.float32)
    y[delay:] += x[:-delay]
    for i in range(delay, len(y), delay):
        block = y[i:i + delay]
        block += gain * y[i - delay:i - delay + len(block)]
    return y

def _reverb(x: np.ndarray, wet: float = 0.18) -> np.ndarray:
    """Simulate a room with four combs and two all-pass filters using Schroeder reverb."""
    if wet <= 0:
        return x
    out = np.zeros_like(x)
    for delay, gain in ((1557, 0.84), (1617, 0.83), (1491, 0.85), (1422, 0.86)):
        out += _comb(x, delay, gain)
    out *= 0.25
    for delay, gain in ((225, 0.5), (556, 0.5)):
        out = _allpass(out, delay, gain)
    return (x * (1 - wet) + out * wet).astype(np.float32)

def render_track(piece: Piece, track: Track, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    total = piece.seconds(piece.bars() * piece.bar_len) + 3.0
    if total > MAX_SECONDS:
        raise ValueError(f"пьеса длиннее {MAX_SECONDS // 60} минут — рендер не берусь")
    mono = np.zeros(int(total * RATE), dtype=np.float32)
    cache: dict[tuple, np.ndarray] = {}
    for n in track.sorted():
        at = int(piece.seconds(n.start) * RATE)
        if track.instrument == DRUMS:
            key = ("d", n.pitch, n.vel // 8)
            sig = cache.get(key)
            if sig is None:
                sig = cache[key] = _drum(n.pitch, n.vel, rng)
        else:
            sig = _voice(track.instrument, n.pitch, piece.seconds(n.dur), n.vel, rng)
        end = min(len(mono), at + len(sig))
        mono[at:end] += sig[:end - at]
    return mono

def _stereo_track(piece: Piece, track: Track, library, length: int,
                  vst=None) -> np.ndarray:
    """Render a synth or sampler track to stereo with its pan and effects."""
    from .piece import ELY, SAMPLER, SYNTH, VST
    from .voice import patch_voice, sampler_voice, track_fx
    out = np.zeros((length, 2), dtype=np.float32)
    rng = np.random.default_rng(7)
    if track.instrument == SYNTH:
        from .patch import DEFAULT
        patch = track.patch or DEFAULT
        cache: dict[tuple, np.ndarray] = {}
        for n in track.sorted():
            key = (n.pitch, round(n.dur, 3), n.vel)
            sig = cache.get(key)
            if sig is None:
                sig = cache[key] = patch_voice(patch, n.pitch, piece.seconds(n.dur),
                                               n.vel, piece.tempo, rng)
            at = int(piece.seconds(n.start) * RATE)
            end = min(length, at + len(sig))
            if end > at:
                out[at:end] += sig[:end - at]
        out = track_fx(out, (patch.get("fx") or {}), piece.tempo)
    elif track.instrument in (VST, ELY):

        engine = getattr(vst, "ely", None) if track.instrument == ELY else vst
        if engine is None:
            return out
        audio, _rate = read_wav(engine.render(piece, track, piece.seconds), stereo=True)
        end = min(length, len(audio))
        out[:end] = audio[:end]
    elif track.instrument == SAMPLER:
        if not track.sample:
            raise ValueError(f"{track.name} · выбери файл сэмплера")
        if library is None:
            raise ValueError(f"{track.name} · библиотека сэмплов недоступна ({track.sample})")
        audio, rate = library.load(track.sample)
        for n in track.sorted():
            sig = sampler_voice(audio, rate, n.pitch, track.root, piece.seconds(n.dur), n.vel)
            at = int(piece.seconds(n.start) * RATE)
            end = min(length, at + len(sig))
            if end > at:
                out[at:end] += sig[:end - at]
    if track.fx and track.instrument != SYNTH:
        out = track_fx(out, track.fx, piece.tempo)
    left = np.cos((track.pan + 1) * np.pi / 4) * np.sqrt(2)
    right = np.sin((track.pan + 1) * np.pi / 4) * np.sqrt(2)
    return out * track.volume * np.array([left, right], dtype=np.float32)

def _clips(piece: Piece, library, length: int) -> np.ndarray:
    """Place playlist samples and loops at their scheduled positions."""
    out = np.zeros((length, 2), dtype=np.float32)
    if library is None:
        return out
    lanes = (piece.playlist or {}).get("tracks") or []
    muted = {i for i, t in enumerate(lanes) if isinstance(t, dict) and t.get("mute")}
    for clip in piece.clips:
        if clip.get("mute") or int(clip.get("lane", 0)) in muted:
            continue
        try:
            audio, rate = library.load(str(clip.get("path") or ""))
        except (ValueError, OSError):
            continue
        if rate != RATE:
            idx = np.arange(int(len(audio) * RATE / rate)) * rate / RATE
            audio = np.stack([np.interp(idx, np.arange(len(audio)), audio[:, c])
                              for c in (0, 1)], axis=1).astype(np.float32)
        offset = int(piece.seconds(max(0.0, float(clip.get("offset") or 0))) * RATE)
        audio = audio[offset:]
        beats = float(clip.get("beats") or 0)
        if beats > 0:
            audio = audio[:int(piece.seconds(beats) * RATE)]
        at = int(piece.seconds(float(clip.get("start") or 0)) * RATE)
        end = min(length, at + len(audio))
        if end > at:
            pan = np.clip(float(clip.get("pan", 0.0)), -1, 1)
            angle = (pan + 1) * np.pi / 4
            gain = float(clip.get("gain", 1.0)) * np.sqrt(2)
            out[at:end] += audio[:end - at] * np.array([np.cos(angle), np.sin(angle)]) * gain
    return out

def render(piece: Piece, reverb: float = 0.18, library=None, normalize: bool = True,
           skip_gm: bool = False, vst=None) -> np.ndarray:

    from .piece import OWN
    tracks = [t for t in piece.tracks if not t.mute and t.notes
              and not (skip_gm and t.instrument not in OWN)]
    clips = [c for c in piece.clips if not c.get("mute") and c.get("path")]
    if not tracks and not clips:
        raise ValueError("в пьесе нет звучащих нот")
    length = int((piece.seconds(piece.bars() * piece.bar_len) + 4.0) * RATE)
    if length > MAX_SECONDS * RATE:
        raise ValueError(f"пьеса длиннее {MAX_SECONDS // 60} минут — рендер не берусь")
    mix = np.zeros((length, 2), dtype=np.float32)
    for track in tracks:
        if track.instrument in OWN:
            mix += _stereo_track(piece, track, library, length, vst)
            continue
        mono = render_track(piece, track)[:length]
        left = np.cos((track.pan + 1) * np.pi / 4)
        right = np.sin((track.pan + 1) * np.pi / 4)
        stereo = np.stack([mono * left, mono * right], axis=1) * track.volume
        if track.fx:
            from .voice import track_fx
            stereo = track_fx(stereo, track.fx, piece.tempo)
        mix[:len(stereo)] += stereo
    mix += _clips(piece, library, length)
    mix[:, 0] = _reverb(mix[:, 0], reverb)
    mix[:, 1] = _reverb(mix[:, 1], reverb)
    if not normalize:
        return mix
    return finish(mix)

def finish(mix: np.ndarray) -> np.ndarray:
    """Normalize with headroom and trim trailing silence."""
    peak = float(np.max(np.abs(mix))) or 1.0
    mix = mix * (0.89 / peak)

    loud = np.nonzero(np.max(np.abs(mix), axis=1) > 1e-4)[0]
    if len(loud):
        mix = mix[:min(len(mix), loud[-1] + RATE // 4)]
    return mix

def write_wav(path: Path, stereo: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (np.clip(stereo, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data.tobytes())
    return path

def read_wav(path: Path, stereo: bool = False) -> tuple[np.ndarray, int]:
    """Read a 16-bit WAV as float32 mono or (N, 2) stereo plus its sample rate."""
    with wave.open(str(path), "rb") as w:
        rate, channels = w.getframerate(), w.getnchannels()
        raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32)
    raw = raw.reshape(-1, channels) / 32768.0
    if stereo:
        return (raw if channels > 1 else np.repeat(raw, 2, axis=1))[:, :2], rate
    return raw.mean(axis=1), rate

def notes_of(piece: Piece) -> list[Note]:
    return [n for t in piece.tracks if not t.mute and t.instrument != DRUMS for n in t.notes]
