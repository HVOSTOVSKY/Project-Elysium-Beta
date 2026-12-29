"""Handle pitches, intervals, chords, scale degrees, keys and voice leading."""
from __future__ import annotations

import math
import re

from .piece import DRUMS, Note, Piece

PC_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
PC_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
RU_NAMES = ["до", "до♯", "ре", "ре♯", "ми", "фа", "фа♯", "соль", "соль♯", "ля",
            "ля♯", "си"]
_LETTER = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11, "H": 11}
FLAT_KEYS = {"F", "Bb", "Eb", "Ab", "Db", "Gb", "Cb", "Dm", "Gm", "Cm", "Fm",
             "Bbm", "Ebm", "Abm"}

INTERVALS = ["чистая прима", "малая секунда", "большая секунда", "малая терция",
             "большая терция", "чистая кварта", "тритон", "чистая квинта",
             "малая секста", "большая секста", "малая септима",
             "большая септима"]

CHORDS: list[tuple[frozenset[int], str, str]] = [
    (frozenset({0, 4, 7}), "", "мажор"),
    (frozenset({0, 3, 7}), "m", "минор"),
    (frozenset({0, 3, 6}), "dim", "уменьшённый"),
    (frozenset({0, 4, 8}), "aug", "увеличенный"),
    (frozenset({0, 2, 7}), "sus2", "задержание секунды"),
    (frozenset({0, 5, 7}), "sus4", "задержание кварты"),
    (frozenset({0, 4, 7, 10}), "7", "доминантсептаккорд"),
    (frozenset({0, 4, 7, 11}), "maj7", "большой мажорный септаккорд"),
    (frozenset({0, 3, 7, 10}), "m7", "малый минорный септаккорд"),
    (frozenset({0, 3, 6, 10}), "m7b5", "полууменьшённый"),
    (frozenset({0, 3, 6, 9}), "dim7", "уменьшённый септаккорд"),
    (frozenset({0, 3, 7, 11}), "mMaj7", "минорный с большой септимой"),
    (frozenset({0, 4, 7, 9}), "6", "мажорный секстаккорд с секстой"),
    (frozenset({0, 3, 7, 9}), "m6", "минорный с секстой"),
    (frozenset({0, 2, 4, 7}), "add9", "мажор с ноной"),
    (frozenset({0, 2, 3, 7}), "madd9", "минор с ноной"),
    (frozenset({0, 2, 4, 7, 10}), "9", "доминантнонаккорд"),
    (frozenset({0, 2, 4, 7, 11}), "maj9", "большой нонаккорд"),
    (frozenset({0, 2, 3, 7, 10}), "m9", "минорный нонаккорд"),
    (frozenset({0, 7}), "5", "пустая квинта"),
    (frozenset({0, 4}), "(no5)", "мажорная терция без квинты"),
    (frozenset({0, 3}), "m(no5)", "минорная терция без квинты"),
    (frozenset({0, 4, 10}), "7(no5)", "септаккорд без квинты"),
    (frozenset({0, 3, 10}), "m7(no5)", "минорный септаккорд без квинты"),
    (frozenset({0, 4, 11}), "maj7(no5)", "большой септаккорд без квинты"),
]

MAJOR = [0, 2, 4, 5, 7, 9, 11]
MINOR = [0, 2, 3, 5, 7, 8, 10]
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII"]

KK_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
KK_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]

def parse_key(key: str) -> tuple[int, bool]:

    text = (key or "C").strip()
    low = text.lower()
    for i, name in enumerate(RU_NAMES):
        for word in (name, name.replace("♯", "-диез"), name.replace("♯", " диез")):
            if low.startswith(word + " ") or low == word:
                return i, "минор" in low
    flat_ru = re.match(r"^(до|ре|ми|фа|соль|ля|си)[- ]бемоль", low)
    if flat_ru:
        base = RU_NAMES.index(flat_ru.group(1))
        return (base - 1) % 12, "минор" in low
    m = re.match(r"^([A-Ha-h])([#♯b♭]?)(.*)$", text)
    if not m:
        raise ValueError(f"не понимаю тональность: {key}")
    pc = _LETTER[m.group(1).upper()]
    if m.group(2) in ("#", "♯"):
        pc += 1
    elif m.group(2) in ("b", "♭"):
        pc -= 1
    rest = m.group(3).strip().lower()
    minor = rest in ("m", "min", "minor", "moll") or rest.startswith(("m ", "min"))
    return pc % 12, minor

def key_name(tonic: int, minor: bool) -> str:
    names = PC_FLAT if (PC_FLAT[tonic] + ("m" if minor else "")) in FLAT_KEYS else PC_SHARP
    return names[tonic] + ("m" if minor else "")

def key_ru(key: str) -> str:
    tonic, minor = parse_key(key)
    return f"{RU_NAMES[tonic]} {'минор' if minor else 'мажор'}"

def pitch_name(pitch: int, flats: bool = False) -> str:
    """60 → «C4»."""
    names = PC_FLAT if flats else PC_SHARP
    return f"{names[pitch % 12]}{pitch // 12 - 1}"

def parse_pitch(text: str) -> int:
    """«C4», «F#3», «Bb5», «c'» → MIDI."""
    m = re.fullmatch(r"\s*([A-Ga-g])([#♯b♭]?)(-?\d)\s*", text or "")
    if not m:
        raise ValueError(f"не понимаю ноту: {text}")
    pc = _LETTER[m.group(1).upper()] + {"#": 1, "♯": 1, "b": -1, "♭": -1}.get(m.group(2), 0)
    return (int(m.group(3)) + 1) * 12 + pc

def interval_name(a: int, b: int) -> str:
    span = abs(b - a)
    octaves, rest = divmod(span, 12)
    if span and not rest:
        return "октава" if octaves == 1 else f"{octaves} октавы"
    name = INTERVALS[rest]
    return name + (f" через {octaves} окт." if octaves else "")

def scale_of(key: str) -> list[int]:
    tonic, minor = parse_key(key)
    return [(tonic + s) % 12 for s in (MINOR if minor else MAJOR)]

def name_chord(pitches: list[int], flats: bool = False) -> dict | None:

    pcs = sorted({p % 12 for p in pitches})
    if not pcs:
        return None
    bass = min(pitches) % 12
    names = PC_FLAT if flats else PC_SHARP
    best = None
    for root in pcs:
        rel = frozenset((pc - root) % 12 for pc in pcs)
        for shape, symbol, title in CHORDS:
            if rel == shape:
                score = (3, -len(shape), root == bass)
            elif shape <= rel and len(shape) >= 3:
                score = (2, len(shape) - len(rel), root == bass)
            else:
                continue
            if best is None or score > best[0]:
                extra = sorted(rel - shape)
                best = (score, root, symbol, title, extra)
    if best is None:
        if len(pcs) == 1:
            return {"symbol": names[pcs[0]] + "(унисон)", "root": pcs[0],
                    "quality": "?", "title": "один звук", "bass": bass, "pcs": pcs}
        return {"symbol": "–".join(names[p] for p in pcs), "root": bass, "quality": "?",
                "title": "кластер " + "-".join(names[p] for p in pcs),
                "bass": bass, "pcs": pcs}
    _score, root, symbol, title, extra = best
    text = names[root] + symbol
    if extra:
        text += "(+" + ",".join(INTERVALS[e].split()[-1][:3] for e in extra) + ")"
    if bass != root:
        text += "/" + names[bass]
    return {"symbol": text, "root": root, "quality": symbol, "title": title,
            "bass": bass, "pcs": pcs}

def roman(chord: dict, key: str) -> str:
    """Find a chord's degree in the key, excluding secondary dominants such as V/V."""
    tonic, minor = parse_key(key)
    degree_pc = (chord["root"] - tonic) % 12
    steps = MINOR if minor else MAJOR
    q = chord["quality"]
    lower = q.startswith("m") and not q.startswith("maj") or q.startswith("dim")
    if degree_pc in steps:
        numeral = ROMAN[steps.index(degree_pc)]
        prefix = ""
    elif minor and degree_pc == 11:
        numeral, prefix = "VII", "♯"
    else:

        for i, s in enumerate(steps):
            if (s - 1) % 12 == degree_pc:
                numeral, prefix = ROMAN[i], "♭"
                break
            if (s + 1) % 12 == degree_pc:
                numeral, prefix = ROMAN[i], "♯"
                break
        else:
            numeral, prefix = "?", ""
    if lower:
        numeral = numeral.lower()
    suffix = {"dim": "°", "aug": "+", "m7b5": "ø7", "dim7": "°7"}.get(q)
    if suffix is None:
        suffix = re.sub(r"^m(?!aj)", "", q)
    return prefix + numeral + suffix

def detect_key(notes: list[Note]) -> list[tuple[str, float]]:
    """Rank the top three key matches with Krumhansl profiles."""
    weight = [0.0] * 12
    for n in notes:
        weight[n.pitch % 12] += n.dur * (0.5 + n.vel / 254)
    if not any(weight):
        return []
    out = []
    for tonic in range(12):
        for minor, profile in ((False, KK_MAJOR), (True, KK_MINOR)):
            rotated = [profile[(i - tonic) % 12] for i in range(12)]
            out.append((key_name(tonic, minor), _corr(weight, rotated)))
    return sorted(out, key=lambda x: -x[1])[:3]

def _corr(a: list[float], b: list[float]) -> float:
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b, strict=True))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else 0.0

def _freq(pitch: float) -> float:
    return 440.0 * 2 ** ((pitch - 69) / 12)

def roughness(pitches: list[int], partials: int = 6) -> float:

    tones = []
    for p in pitches:
        f0 = _freq(p)
        tones += [(f0 * k, 0.88 ** (k - 1)) for k in range(1, partials + 1)]
    total = 0.0
    for i in range(len(tones)):
        f1, a1 = tones[i]
        for j in range(i + 1, len(tones)):
            f2, a2 = tones[j]
            lo, hi = min(f1, f2), max(f1, f2)
            s = 0.24 / (0.021 * lo + 19)
            d = hi - lo
            total += min(a1, a2) * (math.exp(-3.5 * s * d) - math.exp(-5.75 * s * d))
    return round(total, 3)

def sounding(piece: Piece, start: float, end: float,
             with_drums: bool = False) -> list[Note]:
    out = []
    for t in piece.tracks:
        if t.mute or (t.instrument == DRUMS and not with_drums):
            continue
        out += [n for n in t.notes if n.start < end and n.end > start]
    return out

def harmony_step(piece: Piece) -> float:

    return piece.bar_len / 2 if piece.bar_len >= 4 else piece.bar_len

def weigh(notes: list[Note], at: float, step: float, bar_len: float) -> dict[int, float]:

    weight: dict[int, float] = {}
    starting = [n for n in notes if n.start <= at + 1e-6]
    bass = min((n.pitch for n in starting), default=None)
    if bass is None and notes:
        bass = min(n.pitch for n in notes)
    for n in notes:
        held = min(n.end, at + step) - max(n.start, at)
        beat = (n.start % bar_len)
        strong = n.start <= at + 1e-6 or abs(beat - round(beat)) < 1e-6 and round(beat) % 2 == 0
        w = held * (1.0 if strong else 0.5)
        if n.pitch == bass:
            w *= 2
        weight[n.pitch % 12] = weight.get(n.pitch % 12, 0.0) + w
    return weight

def fit_chord(weight: dict[int, float], bass_pc: int | None,
              flats: bool = False) -> dict | None:

    if not weight:
        return None
    names = PC_FLAT if flats else PC_SHARP
    total = sum(weight.values())
    top = max(weight.values())
    best = None
    for root in range(12):
        for shape, symbol, title in CHORDS:
            tones = {(root + i) % 12 for i in shape}
            inside = sum(w for pc, w in weight.items() if pc in tones)
            outside = total - inside
            missing = sum(1 for pc in tones if weight.get(pc, 0) < 0.05 * top)
            if (root not in weight) or missing > 1 or (missing and len(shape) <= 2):
                continue

            if len(shape) > 3 and any(weight.get(pc, 0) < 0.35 * top for pc in tones):
                continue
            score = inside - 0.6 * outside - 0.35 * top * missing - 0.02 * len(shape)
            score += 0.05 * top if root == bass_pc else 0.0
            if best is None or score > best[0]:
                best = (score, root, symbol, title)
    if best is None:
        pcs = sorted(weight, key=lambda pc: -weight[pc])[:4]
        return {"symbol": "–".join(names[p] for p in sorted(pcs)), "root": pcs[0],
                "quality": "?", "title": "неясно", "bass": bass_pc, "pcs": pcs}
    _score, root, symbol, title = best
    text = names[root] + symbol
    if bass_pc is not None and bass_pc != root and bass_pc in {
            (root + i) % 12 for shape, sym, _t in CHORDS if sym == symbol for i in shape}:
        text += "/" + names[bass_pc]
    return {"symbol": text, "root": root, "quality": symbol, "title": title,
            "bass": bass_pc, "pcs": sorted(weight)}

def harmony(piece: Piece, step: float | None = None) -> list[dict]:

    step = step or harmony_step(piece)
    flats = key_name(*parse_key(piece.key)) in FLAT_KEYS
    out = []
    total = piece.bars() * piece.bar_len
    at = 0.0
    while at < total - 1e-9:
        notes = sounding(piece, at, at + step)
        weight = weigh(notes, at, step, piece.bar_len)
        starting = [n.pitch for n in notes if n.start <= at + 1e-6] or [n.pitch for n in notes]
        bass_pc = min(starting) % 12 if starting else None
        chord = fit_chord(weight, bass_pc, flats) if weight else None
        tones = sorted({n.pitch for n in notes if chord and n.pitch % 12 in
                        {(chord["root"] + i) % 12 for shape, sym, _t in CHORDS
                         if sym == chord["quality"] for i in shape}}) if chord else []
        out.append({
            "bar": piece.bar_of(at), "beat": round(at % piece.bar_len, 3) + 1,
            "chord": chord["symbol"] if chord else "—",
            "degree": roman(chord, piece.key) if chord and chord["quality"] != "?" else "",
            "rough": roughness(tones[:6]) if len(tones) > 1 else 0.0,
            "pitches": sorted({n.pitch for n in notes}),
        })
        at += step
    return out

def _merged(rows: list[dict]) -> list[dict]:
    """Collapse adjacent duplicate chords for cadence detection."""
    out: list[dict] = []
    for r in rows:
        if not out or out[-1]["chord"] != r["chord"]:
            out.append(r)
    return out

CADENCES = {("V", "I"): "полная (V→I)", ("V7", "I"): "полная (V7→I)",
            ("V", "i"): "полная (V→i)", ("V7", "i"): "полная (V7→i)",
            ("IV", "I"): "плагальная (IV→I)", ("iv", "i"): "плагальная (iv→i)",
            ("V", "vi"): "прерванная (V→vi)", ("V", "VI"): "прерванная (V→VI)",
            ("V7", "vi"): "прерванная (V7→vi)", ("V7", "VI"): "прерванная (V7→VI)"}

def cadences(chords: list[dict]) -> list[str]:
    out = []
    for a, b in zip(chords, chords[1:], strict=False):
        degree_a = a["degree"].split("/")[0]
        degree_b = b["degree"].split("/")[0]
        name = CADENCES.get((degree_a, degree_b))
        if name:
            out.append(f"такт {b['bar']}: {name}")
        elif degree_b.startswith(("V", "v")) and degree_b in ("V", "V7") \
                and b["bar"] % 4 == 0:
            out.append(f"такт {b['bar']}: половинная (на V)")
    return out

RANGES = {"бас": (28, 55), "виолончель": (36, 76), "скрипка": (55, 100),
          "флейта": (60, 96), "кларнет": (50, 91), "гобой": (58, 91),
          "труба": (54, 82), "валторна": (41, 77), "хор": (40, 81)}

def melodic_line(track_notes: list[Note]) -> list[Note]:
    """Trace the highest sounding pitch in a track at each instant."""
    line: list[Note] = []
    for n in sorted(track_notes, key=lambda x: (x.start, -x.pitch)):
        if line and abs(line[-1].start - n.start) < 1e-6:
            continue
        line.append(n)
    return line

def voice_leading(piece: Piece) -> list[str]:

    issues: list[str] = []
    lines = {t.name: melodic_line(t.notes) for t in piece.tracks
             if t.notes and t.instrument != DRUMS and not t.mute}
    for t in piece.tracks:
        line = lines.get(t.name) or []
        for a, b in zip(line, line[1:], strict=False):
            if abs(b.pitch - a.pitch) > 12:
                issues.append(f"{t.name}, такт {piece.bar_of(b.start)}: скачок "
                              f"{interval_name(a.pitch, b.pitch)} "
                              f"({pitch_name(a.pitch)}→{pitch_name(b.pitch)})")
        low, high = RANGES.get(t.instrument, (0, 127))
        out_of = [n for n in t.notes if not low <= n.pitch <= high]
        if out_of:
            n = out_of[0]
            issues.append(f"{t.name}: {pitch_name(n.pitch)} в такте "
                          f"{piece.bar_of(n.start)} вне диапазона "
                          f"{t.instrument} ({pitch_name(low)}–{pitch_name(high)})"
                          + (f" и ещё {len(out_of) - 1}" if len(out_of) > 1 else ""))
    names = list(lines)
    for i, first in enumerate(names):
        for second in names[i + 1:]:
            issues += _parallels(piece, first, lines[first], second, lines[second])
    return issues

def _at(line: list[Note], beat: float) -> int | None:
    for n in line:
        if n.start <= beat < n.end:
            return n.pitch
    return None

def _parallels(piece: Piece, name_a: str, a: list[Note], name_b: str,
               b: list[Note]) -> list[str]:
    starts = sorted({n.start for n in a} | {n.start for n in b})
    out = []
    prev = None
    for beat in starts:
        pa, pb = _at(a, beat), _at(b, beat)
        if pa is None or pb is None:
            prev = None
            continue
        if prev:
            qa, qb = prev
            moved = pa != qa and pb != qb and (pa - qa) * (pb - qb) > 0
            for size, label in ((7, "квинты"), (0, "октавы")):
                if moved and abs(qa - qb) % 12 == size and abs(pa - pb) % 12 == size \
                        and abs(qa - qb) and abs(pa - pb):
                    out.append(f"{name_a} и {name_b}, такт {piece.bar_of(beat)}: "
                               f"параллельные {label}")
        prev = (pa, pb)
    return out

def tension(piece: Piece) -> list[dict]:

    rows = harmony(piece, piece.bar_len)
    tonic, _minor = parse_key(piece.key)
    out = []
    peak_rough = max((r["rough"] for r in rows), default=0) or 1.0
    for r in rows:
        start = (r["bar"] - 1) * piece.bar_len
        notes = sounding(piece, start, start + piece.bar_len, with_drums=True)
        density = min(1.0, len(notes) / (piece.bar_len * 4))
        loud = sum(n.vel for n in notes) / (127 * len(notes)) if notes else 0.0
        far = 0.0
        if r["pitches"]:
            root = name_chord(r["pitches"])
            if root:

                steps = (root["root"] - tonic) * 7 % 12
                far = min(steps, 12 - steps) / 6
        value = (density + loud + r["rough"] / peak_rough + far) / 4
        out.append({"bar": r["bar"], "value": round(value, 2),
                    "density": round(density, 2), "loud": round(loud, 2),
                    "rough": round(r["rough"] / peak_rough, 2), "far": round(far, 2)})
    return out

def report(piece: Piece) -> str:
    """Summarize the composition for Eliza after an edit."""
    all_notes = [n for t in piece.tracks if t.instrument != DRUMS for n in t.notes]
    lines = [f"«{piece.title}»: {piece.bars()} такт., {piece.meter[0]}/{piece.meter[1]}, "
             f"♩={piece.tempo:g}, тональность по записи {piece.key} ({key_ru(piece.key)})"]
    guess = detect_key(all_notes)
    if guess:
        lines.append("по звучанию: " + ", ".join(f"{k} {v:.2f}" for k, v in guess))
    rows = harmony(piece)
    if rows:
        shown, prev = [], None
        for r in rows:
            if r["chord"] == prev:
                continue
            prev = r["chord"]
            where = f"{r['bar']}" + (f".{r['beat']:g}" if r["beat"] != 1 else "")
            shown.append(f"{where}: {r['chord']}"
                         + (f" ({r['degree']})" if r["degree"] else ""))
        lines.append("гармония (такт.доля): " + " | ".join(shown))
    cad = cadences(_merged(rows))
    if cad:
        lines.append("каденции: " + "; ".join(cad))
    curve = tension(piece)
    if curve:
        top = max(curve, key=lambda c: c["value"])
        lines.append("напряжение по тактам: " + " ".join(f"{c['value']:.2f}" for c in curve)
                     + f" (пик — такт {top['bar']})")
    issues = voice_leading(piece)
    lines.append("голосоведение: " + ("; ".join(issues[:12]) if issues else "замечаний нет"))
    return "\n".join(lines)
