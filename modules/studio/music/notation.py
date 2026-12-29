'ABC'
from __future__ import annotations

import re
from fractions import Fraction

from .piece import INSTRUMENTS, Note, Piece, Track
from .theory import FLAT_KEYS, key_name, parse_key

_LETTERS = "CDEFGAB"
_STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_SHARP_ORDER = "FCGDAEB"
_FLAT_ORDER = "BEADGCF"
_MAJOR_SIG = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 5: -1, 10: -2,
              3: -3, 8: -4}
DYNAMICS = {"pppp": 16, "ppp": 24, "pp": 36, "p": 50, "mp": 64, "mf": 80,
            "f": 96, "ff": 112, "fff": 122, "ffff": 127}

class ABCError(ValueError):
    pass

def signature(key: str) -> dict[str, int]:
    """Map key signature letters to sharp or flat offsets."""
    tonic, minor = parse_key(key)
    major = (tonic + 3) % 12 if minor else tonic
    count = _MAJOR_SIG[major]
    if key_name(*parse_key(key)) in FLAT_KEYS and count > 0:
        count -= 12
    if count >= 0:
        return dict.fromkeys(_SHARP_ORDER[:count], 1)
    return dict.fromkeys(_FLAT_ORDER[:-count], -1)

def _abc_key(key: str) -> str:
    tonic, minor = parse_key(key)
    return key_name(tonic, minor)

_TOKEN = re.compile(r"""
    (?P<field>\[[A-Za-z]:[^\]]*\])
  | (?P<deco>![^!\n]*!|\+[^+\n]*\+)
  | (?P<quote>"[^"\n]*")
  | (?P<grace>\{[^}]*\})
  | (?P<tuplet>\((?P<p>\d)(?::(?P<q>\d*))?(?::(?P<r>\d*))?)
  | (?P<chord>\[(?P<inner>[^\]|]*)\](?P<clen>\d*/*\d*)(?P<ctie>-?))
  | (?P<note>(?P<acc>\^\^|\^|__|_|=)?(?P<letter>[A-Ga-g])(?P<oct>[',]*)
             (?P<len>\d*/*\d*)(?P<tie>-?))
  | (?P<rest>(?P<rk>[zxZX])(?P<rlen>\d*/*\d*))
  | (?P<bar>:*\|[\]|:]*\d*|\[\||::)
  | (?P<broken>[<>]+)
  | (?P<skip>(?:\((?!\d)|[)\s~.HLMOPSTuv`'\\])+)
""", re.X)

def _length(text: str, unit: Fraction) -> Fraction:
    """Convert ABC length factors such as 3/2, /, // or 2 into quarter-note units."""
    if not text:
        return unit * 4
    if "/" not in text:
        return unit * 4 * int(text)
    num, _, den = text.partition("/")
    numerator = int(num) if num else 1
    if den == "" or set(den) == {"/"}:
        slashes = text.count("/")
        denominator = 2 ** slashes
    else:
        denominator = int(den.lstrip("/"))
    return unit * 4 * Fraction(numerator, denominator)

def _meter(text: str) -> tuple[int, int]:
    text = text.strip()
    if text in ("C", ""):
        return (4, 4)
    if text == "C|":
        return (2, 2)
    m = re.match(r"(\d+)\s*/\s*(\d+)", text)
    if not m:
        raise ABCError(f"не понимаю размер M:{text}")
    return int(m.group(1)), int(m.group(2))

def _tempo(text: str) -> float:
    """Normalize ABC tempos such as 1/4=96, 96 or 3/8=60 to quarter notes per minute."""
    m = re.search(r"(\d+)/(\d+)\s*=\s*(\d+(?:\.\d+)?)", text)
    if m:
        beat = Fraction(int(m.group(1)), int(m.group(2))) * 4
        return float(float(m.group(3)) * beat)
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    if not m:
        raise ABCError(f"не понимаю темп Q:{text}")
    return float(m.group(1))

def _key_field(text: str) -> str:
    word = text.strip().split()[0] if text.strip() else "C"
    if word.lower() in ("none", "hp"):
        return "C"
    m = re.match(r"([A-Ga-g][#b]?)(m(?:in)?(?:or)?|maj(?:or)?|dor|phr|lyd|mix|aeo|ion|loc)?$",
                 word, re.I)
    if not m:
        raise ABCError(f"не понимаю тональность K:{text}")
    mode = (m.group(2) or "").lower()
    minor = mode.startswith("m") and not mode.startswith("maj") or mode == "aeo"
    return m.group(1)[0].upper() + m.group(1)[1:] + ("m" if minor else "")

def _voice_attrs(text: str) -> tuple[str, dict]:
    parts = text.strip().split(None, 1)
    vid = parts[0] if parts else "1"
    attrs = {}
    for m in re.finditer(r'(\w+)\s*=\s*("([^"]*)"|\S+)', parts[1] if len(parts) > 1 else ""):
        attrs[m.group(1).lower()] = m.group(3) if m.group(3) is not None else m.group(2)
    return vid, attrs

def parse(text: str, piece: Piece | None = None, offset: float = 0.0) -> Piece:

    piece = piece or Piece(id="", title="")
    unit = Fraction(1, 8)
    key = piece.key
    tracks: dict[str, Track] = {}
    order: list[str] = []
    voices: dict[str, dict] = {}
    current = "1"
    state: dict[str, dict] = {}
    body_started = False

    def st() -> dict:
        if current not in state:
            state[current] = {"t": Fraction(offset).limit_denominator(960),
                              "acc": {}, "vel": 80, "tuplet": None,
                              "tie": {}, "broken": None, "last": None}
        return state[current]

    def track_for(vid: str) -> Track:
        attrs = voices.get(vid, {})
        name = attrs.get("name") or attrs.get("nm") or (
            "Голос " + vid if vid != "1" else (piece.tracks[0].name if piece.tracks
                                               else "Мелодия"))
        if name not in tracks:
            existing = piece.track(name)
            instr = attrs.get("instr") or attrs.get("instrument")
            if instr and instr not in INSTRUMENTS:
                raise ABCError(f"нет тембра «{instr}»; есть: {', '.join(INSTRUMENTS)}")
            if existing is None:
                existing = Track(name=name, instrument=instr or "рояль")
                piece.tracks.append(existing)
            elif instr:
                existing.instrument = instr
            if "vol" in attrs:
                existing.volume = max(0.0, min(1.0, float(attrs["vol"])))
            if "pan" in attrs:
                existing.pan = max(-1.0, min(1.0, float(attrs["pan"])))
            tracks[name] = existing
            order.append(name)
        return tracks[name]

    def header(field: str, value: str) -> None:
        nonlocal unit, key, current
        field = field.upper()
        if field == "T" and not piece.title:
            piece.title = value.strip()
        elif field == "M":
            piece.meter = _meter(value)
        elif field == "L":
            num, _, den = value.strip().partition("/")
            unit = Fraction(int(num), int(den or 1))
        elif field == "Q":
            piece.tempo = _tempo(value)
        elif field == "K":
            key = _key_field(value)
            if not body_started:
                piece.key = key
        elif field == "V":
            vid, attrs = _voice_attrs(value)
            voices.setdefault(vid, {}).update(attrs)
            current = vid

    def place(pitches: list[int], length: Fraction, tie: bool) -> None:
        s = st()
        if s["tuplet"]:
            p, q, left = s["tuplet"]
            length = length * q / p
            left -= 1
            s["tuplet"] = (p, q, left) if left > 0 else None
        if s["broken"]:
            length = length * s["broken"]
            s["broken"] = None
        track = track_for(current)
        start = s["t"]
        for pitch in pitches:
            held = s["tie"].pop(pitch, None)
            if held is not None and abs(held.end - float(start)) < 1e-6:
                held.dur += float(length)
                note = held
            else:
                note = Note(pitch=pitch, start=float(start), dur=float(length), vel=s["vel"])
                track.notes.append(note)
            if tie:
                s["tie"][pitch] = note
        s["last"] = (pitches, length)
        s["t"] = start + length

    def pitch_of(acc: str, letter: str, octs: str) -> int:
        s = st()
        base = 60 + _STEP[letter.upper()] + (12 if letter.islower() else 0)
        base += 12 * octs.count("'") - 12 * octs.count(",")
        ident = (letter.upper(), base // 12)
        if acc:
            alter = {"^": 1, "^^": 2, "_": -1, "__": -2, "=": 0}[acc]
            s["acc"][ident] = alter
        else:
            alter = s["acc"].get(ident, signature(key).get(letter.upper(), 0))
        return base + alter

    for raw in text.replace("\r", "").split("\n"):
        line = raw.split("%", 1)[0] if not raw.startswith("%%") else ""
        if not line.strip():
            continue
        m = re.match(r"^([A-Za-z]):(.*)$", line.strip())
        if m and not re.match(r"^[A-Ga-g]:", line.strip()[:2] + "x"):
            header(m.group(1), m.group(2))
            continue
        body_started = True
        pos = 0
        while pos < len(line):
            tok = _TOKEN.match(line, pos)
            if not tok:
                raise ABCError(f"не разобрала «{line[pos:pos + 12]}» в строке «{line.strip()[:60]}»")
            pos = tok.end()
            kind = tok.lastgroup
            if kind in ("tuplet",) or tok.group("tuplet"):
                p = int(tok.group("p"))
                q = int(tok.group("q") or (3 if p in (2, 4, 8) else 2))
                r = int(tok.group("r") or p)
                st()["tuplet"] = (p, q, r)
            elif tok.group("field"):
                inner = tok.group("field")[1:-1]
                header(inner[0], inner[2:])
            elif tok.group("deco"):
                word = tok.group("deco").strip("!+")
                if word in DYNAMICS:
                    st()["vel"] = DYNAMICS[word]
            elif tok.group("chord"):
                inner = tok.group("inner")
                notes = list(re.finditer(r"(\^\^|\^|__|_|=)?([A-Ga-g])([',]*)(\d*/*\d*)(-?)", inner))
                if not notes:
                    continue
                pitches = [pitch_of(n.group(1) or "", n.group(2), n.group(3)) for n in notes]
                inner_len = notes[0].group(4)
                length = _length(tok.group("clen") or inner_len, unit)
                place(pitches, length, bool(tok.group("ctie")) or any(n.group(5) for n in notes))
            elif tok.group("note"):
                pitch = pitch_of(tok.group("acc") or "", tok.group("letter"), tok.group("oct"))
                place([pitch], _length(tok.group("len"), unit), bool(tok.group("tie")))
            elif tok.group("rest"):
                s = st()
                if tok.group("rk") in "ZX":
                    count = int(tok.group("rlen") or 1)
                    s["t"] += Fraction(piece.bar_len).limit_denominator(960) * count
                else:
                    length = _length(tok.group("rlen"), unit)
                    if s["tuplet"]:
                        p, q, left = s["tuplet"]
                        length = length * q / p
                        s["tuplet"] = (p, q, left - 1) if left > 1 else None
                    s["t"] += length
            elif tok.group("bar"):
                st()["acc"] = {}
            elif tok.group("broken"):
                s = st()
                marks = tok.group("broken")
                dot = Fraction(1, 2 ** len(marks))
                if s["last"] and s["last"][1]:
                    prev_pitches, prev_len = s["last"]
                    first = (2 - dot) if marks[0] == ">" else dot
                    second = dot if marks[0] == ">" else (2 - dot)

                    track = track_for(current)
                    delta = prev_len * (first - 1)
                    for n in track.notes:
                        if n.pitch in prev_pitches and abs(n.end - float(s["t"])) < 1e-6:
                            n.dur += float(delta)
                    s["t"] += delta
                    s["broken"] = second
    if not any(t.notes for t in tracks.values()) and not tracks:
        raise ABCError("в тексте нет ни одной ноты")
    return piece

def _frac(beats: float, unit: Fraction) -> str:
    """Express a quarter-note duration as a multiplier of the ABC unit length L."""
    value = Fraction(beats).limit_denominator(96) / (unit * 4)
    if value == 1:
        return ""
    if value.denominator == 1:
        return str(value.numerator)
    if value.numerator == 1:
        return "/" + ("" if value.denominator == 2 else str(value.denominator))
    return f"{value.numerator}/{value.denominator}"

def _spell(pitch: int, flats: bool) -> tuple[str, int, int]:
    """Convert a MIDI pitch to its letter, accidental and written octave."""
    pc = pitch % 12
    octave = pitch // 12 - 1
    if pc in _STEP.values():
        letter = next(k for k, v in _STEP.items() if v == pc)
        return letter, 0, octave
    if flats:
        letter = next(k for k, v in _STEP.items() if v == (pc + 1) % 12)
        return letter, -1, octave + (1 if pc == 11 else 0)
    letter = next(k for k, v in _STEP.items() if v == (pc - 1) % 12)
    return letter, 1, octave

def _abc_pitch(pitch: int, sig: dict, bar_acc: dict, flats: bool) -> str:
    letter, alter, octave = _spell(pitch, flats)
    ident = (letter, octave)
    expected = bar_acc.get(ident, sig.get(letter, 0))
    acc = ""
    if alter != expected:
        acc = {1: "^", -1: "_", 0: "=", 2: "^^", -2: "__"}[alter]
        bar_acc[ident] = alter
    if octave >= 5:
        text = letter.lower() + "'" * (octave - 5)
    else:
        text = letter + "," * (4 - octave)
    return acc + text

def _lanes(notes: list[Note]) -> list[list[list[Note]]]:

    groups: dict[tuple[float, float], list[Note]] = {}
    for n in notes:
        groups.setdefault((round(n.start, 4), round(n.dur, 4)), []).append(n)
    lanes: list[list[list[Note]]] = []
    for (_start, _dur), group in sorted(groups.items(), key=lambda kv: (kv[0][0], -kv[0][1])):
        for lane in lanes:
            if lane[-1][0].end <= group[0].start + 1e-3:
                lane.append(group)
                break
        else:
            lanes.append([group])
    return lanes

def write(piece: Piece, bars: tuple[int, int] | None = None,
          tracks: list[str] | None = None) -> str:
    """Export the score or bars first through last to ABC with one voice per track."""
    unit = Fraction(1, 16)
    sig = signature(piece.key)
    flats = _abc_key(piece.key) in FLAT_KEYS
    bar_len = piece.bar_len
    first, last = bars or (1, piece.bars())
    lo, hi = (first - 1) * bar_len, last * bar_len
    out = ["X:1", f"T:{piece.title}", f"M:{piece.meter[0]}/{piece.meter[1]}",
           "L:1/16", f"Q:1/4={piece.tempo:g}", f"K:{_abc_key(piece.key)}"]
    if bars:
        out.insert(1, f"% такты {first}–{last}")
    body: list[str] = []
    for index, track in enumerate(piece.tracks, start=1):
        if tracks and track.name not in tracks:
            continue
        notes = [n for n in track.notes if n.end > lo + 1e-6 and n.start < hi - 1e-6]
        lanes = _lanes(notes) or [[]]
        for lane_no, lane in enumerate(lanes):
            vid = f"T{index}" + ("" if not lane_no else chr(ord("a") + lane_no))
            attrs = f'name="{track.name}" instr={track.instrument}'
            if abs(track.volume - 0.8) > 1e-3:
                attrs += f" vol={track.volume:g}"
            if abs(track.pan) > 1e-3:
                attrs += f" pan={track.pan:g}"
            out.append(f"V:{vid} {attrs}")
            body.append(f"V:{vid}")
            body += _lane_text(lane, lo, hi, bar_len, unit, sig, flats, first)
    return "\n".join(out + body) + "\n"

def _lane_text(lane: list[list[Note]], lo: float, hi: float, bar_len: float,
               unit: Fraction, sig: dict, flats: bool, first_bar: int) -> list[str]:
    lines: list[str] = []
    bar_tokens: list[str] = []
    bars_done: list[str] = []
    at = lo
    bar_acc: dict = {}
    vel = None
    bar_no = first_bar

    def flush_bar() -> None:
        nonlocal bar_tokens, bar_acc, bar_no
        bars_done.append(" ".join(bar_tokens) if bar_tokens else "z" + _frac(bar_len, unit))
        bar_tokens, bar_acc = [], {}
        bar_no += 1
        if len(bars_done) == 4:
            lines.append(" | ".join(bars_done) + f" |  % {bar_no - 4}")
            bars_done.clear()

    def emit(length: float, make) -> None:
        """Split the segment of the given length at bar lines from the current position."""
        nonlocal at
        while length > 1e-6:
            bar_end = lo + (int((at - lo) // bar_len + 1e-9) + 1) * bar_len
            piece_len = min(length, bar_end - at)
            tied = length - piece_len > 1e-6
            bar_tokens.append(make(piece_len, tied))
            at += piece_len
            length -= piece_len
            if abs(at - bar_end) < 1e-6:
                flush_bar()

    for group in lane:
        start = max(group[0].start, lo)
        end = min(group[0].end, hi)
        if start - at > 1e-6:
            emit(start - at, lambda d, _t: "z" + _frac(d, unit))
        loud = round(sum(n.vel for n in group) / len(group))
        dyn = min(DYNAMICS, key=lambda k: abs(DYNAMICS[k] - loud))
        if vel is None or abs(DYNAMICS[dyn] - DYNAMICS.get(vel, 0)) > 6:
            bar_tokens.append(f"!{dyn}!")
            vel = dyn
        pitches = sorted(n.pitch for n in group)

        def make(d: float, tied: bool, pitches=pitches) -> str:
            names = [_abc_pitch(p, sig, bar_acc, flats) for p in pitches]
            core = names[0] if len(names) == 1 else "[" + "".join(names) + "]"
            return core + _frac(d, unit) + ("-" if tied else "")
        emit(end - start, make)
    if hi - at > 1e-6:
        emit(hi - at, lambda d, _t: "z" + _frac(d, unit))
    if bar_tokens:
        flush_bar()
    if bars_done:
        lines.append(" | ".join(bars_done) + f" |  % {bar_no - len(bars_done)}")
    return lines
