"""Measure WAV timbre, spectral movement and stereo balance against references."""

import sys
import wave
from pathlib import Path

import numpy as np

BANDS = [0, 90, 250, 800, 2500, 6000, 12000, 24000]
NAMES = ["<90", "90-250", "250-800", ".8-2.5k", "2.5-6k", "6-12k", ">12k"]


def read(path):
    with wave.open(str(path), "rb") as w:
        sr, ch, sw, n = (
            w.getframerate(),
            w.getnchannels(),
            w.getsampwidth(),
            w.getnframes(),
        )
        if sr < 1000 or sr > 768000:
            raise ValueError("Недопустимая частота дискретизации WAV")
        raw = w.readframes(n)
        if len(raw) != n * ch * sw:
            raise ValueError("Неполные данные WAV")
    if sw == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    elif sw == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        v = (
            b[:, 0].astype(np.int32)
            | (b[:, 1].astype(np.int32) << 8)
            | (b[:, 2].astype(np.int32) << 16)
        )
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        x = v.astype(np.float64) / (1 << 23)
    elif sw == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
    else:
        raise ValueError(f"разрядность {sw * 8}")
    x = x.reshape(-1, ch)
    if ch == 1:
        x = np.repeat(x, 2, axis=1)
    return sr, x[:, 0], x[:, 1]


def profile(path):
    sr, left, right = read(path)
    mid, side = 0.5 * (left + right), 0.5 * (left - right)
    n = 4096
    hop = 1024
    win = np.hanning(n)
    freqs = np.fft.rfftfreq(n, 1 / sr)
    frames = []
    for s in range(0, len(mid) - n + 1, hop):
        M = np.abs(np.fft.rfft(mid[s : s + n] * win)) ** 2
        S = np.abs(np.fft.rfft(side[s : s + n] * win)) ** 2
        frames.append((M, S))
    if not frames:
        return None
    Ms = np.array([f[0] for f in frames])
    Ss = np.array([f[1] for f in frames])
    tot = Ms + Ss
    energy = tot.sum(axis=1)
    live = energy > energy.max() * 1e-4
    if not live.any():
        return None
    spec = tot[live].sum(axis=0)
    out = {}
    allE = spec.sum()
    for i in range(7):
        m = (freqs >= BANDS[i]) & (freqs < BANDS[i + 1])
        out[NAMES[i]] = 10 * np.log10(max(spec[m].sum() / allE, 1e-12))

    band = (freqs >= 200) & (freqs <= 16000)
    cen = (tot[:, band] * freqs[band]).sum(axis=1) / np.maximum(
        tot[:, band].sum(axis=1), 1e-20
    )
    cl = cen[live]
    out["ярк"] = float(np.median(cl))
    out["ярк10"] = float(np.percentile(cl, 10))
    out["ярк90"] = float(np.percentile(cl, 90))

    lc = np.log2(np.maximum(cen, 50))
    med = np.median(lc[live])
    state, flips = 0, 0
    for v, ok in zip(lc, live, strict=True):
        if not ok:
            continue
        if v > med + 0.25 and state <= 0:
            flips += 1
            state = 1
        elif v < med - 0.25 and state >= 0:
            flips += 1
            state = -1
    dur = len(mid) / sr
    out["дв/с"] = flips / 2 / dur

    fb = (freqs >= 300) & (freqs <= 5000)
    P = tot[live][:, fb] + 1e-20
    flat = np.exp(np.mean(np.log(P), axis=1)) / np.mean(P, axis=1)
    out["плоск"] = float(np.median(flat))

    hb = (freqs >= 200) & (freqs <= 5000)
    cnt = []
    for f in tot[live][:, hb]:
        db = 10 * np.log10(f + 1e-20)
        top = db.max()
        pk = (db[1:-1] > db[:-2]) & (db[1:-1] > db[2:]) & (db[1:-1] > top - 30)
        cnt.append(pk.sum())
    out["гарм"] = float(np.median(cnt))

    lb = (freqs >= 30) & (freqs <= 250)
    f0 = freqs[lb][np.argmax(Ms[live][:, lb], axis=1)]
    out["f0"] = float(np.median(f0))

    def side_db(lo, hi):
        m = (freqs >= lo) & (freqs < hi)
        return 10 * np.log10(
            max(Ss[live][:, m].sum() / max(Ms[live][:, m].sum(), 1e-20), 1e-12)
        )

    out["бока<120"] = side_db(20, 120)
    out["бока.8-6к"] = side_db(800, 6000)
    rms = np.sqrt(np.mean(np.concatenate([left, right]) ** 2))
    out["пик-ф"] = 20 * np.log10(
        np.max(np.abs(np.concatenate([left, right]))) / max(rms, 1e-12)
    )
    out["RMS"] = 20 * np.log10(max(rms, 1e-12))
    return out


def compare(ref_dir, files):
    refs = [profile(f) for f in sorted(Path(ref_dir).glob("*.wav"))]
    refs = [r for r in refs if r]
    if not refs:
        raise ValueError("В папке нет звучащих WAV достаточной длины")
    keys = NAMES + ["ярк", "плоск", "гарм", "бока.8-6к", "пик-ф"]
    med = {k: float(np.median([r[k] for r in refs])) for k in keys}
    print(
        "ЭТАЛОН (медиана "
        + str(len(refs))
        + ")\t"
        + "\t".join(
            f"{k}={med[k]:.1f}" if k not in ("ярк", "гарм") else f"{k}={med[k]:.0f}"
            for k in keys
        )
    )
    print("файл\tдалеко\t" + "\t".join("Δ" + k for k in keys))
    for f in files:
        p = profile(f)
        if p is None:
            continue
        d = {k: p[k] - med[k] for k in keys}
        d["ярк"] = np.log2(max(p["ярк"], 1) / max(med["ярк"], 1))

        far = (
            np.mean([abs(d[k]) for k in NAMES[2:]])
            + 6 * abs(d["ярк"])
            + 20 * abs(d["плоск"])
            + abs(d["гарм"]) / 10
            + abs(d["бока.8-6к"]) / 3
        )
        name = Path(f).name[:40]
        print(
            f"{name}\t{far:.1f}\t"
            + "\t".join(
                f"{d[k]:+.2f}" if k in ("ярк", "плоск") else f"{d[k]:+.0f}"
                for k in keys
            )
        )


def main():
    if "--ref" in sys.argv:
        i = sys.argv.index("--ref")
        compare(
            sys.argv[i + 1],
            [a for a in sys.argv[1:i] + sys.argv[i + 2 :] if not a.startswith("--")],
        )
        return
    files = [a for a in sys.argv[1:] if not a.startswith("--")]
    keys = NAMES + [
        "ярк",
        "ярк10",
        "ярк90",
        "дв/с",
        "плоск",
        "гарм",
        "f0",
        "бока<120",
        "бока.8-6к",
        "пик-ф",
        "RMS",
    ]
    print("файл\t" + "\t".join(keys))
    for f in files:
        p = profile(f)
        if p is None:
            continue
        name = Path(f).name.replace("looperman-l-", "")[:44]
        print(
            name
            + "\t"
            + "\t".join(
                f"{p[k]:.0f}"
                if k.startswith("ярк") or k == "f0"
                else f"{p[k]:.2f}"
                if k in ("плоск", "дв/с")
                else f"{p[k]:.1f}"
                for k in keys
            )
        )


if __name__ == "__main__":
    main()
