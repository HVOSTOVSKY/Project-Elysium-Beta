"""Read and write Standard MIDI Files for the music studio."""
from __future__ import annotations

import math
import struct
from collections import defaultdict, deque
from pathlib import Path
from typing import TypedDict

from .piece import DRUMS, ELY, INSTRUMENTS, Note, Piece, Track
from .theory import key_name, parse_key

PPQ = 480
_GM_TO_OURS = {v: k for k, v in INSTRUMENTS.items() if v >= 0}

def _vlq(value: int) -> bytes:
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(out))

def _chunk(kind: bytes, data: bytes) -> bytes:
    return kind + struct.pack(">I", len(data)) + data

def _events_to_track(events: list[tuple[int, bytes]]) -> bytes:
    events.sort(key=lambda e: (e[0], e[1][0] & 0xF0 == 0x90))
    data, last = bytearray(), 0
    for tick, raw in events:
        data += _vlq(tick - last) + raw
        last = tick
    data += b"\x00\xff\x2f\x00"
    return _chunk(b"MTrk", bytes(data))

class _ClockChange(TypedDict, total=False):
    tempo: float
    meter: tuple[int, int] | list[int]

def _clock(piece: Piece):
    changes: dict[int, _ClockChange] = {0: {"tempo": piece.tempo, "meter": piece.meter}}
    for marker in (piece.playlist or {}).get("markers") or []:
        if not isinstance(marker, dict) or not ("tempo" in marker or "meter" in marker):
            continue
        tick = round(float(marker.get("beat", 0)) * PPQ)
        if not 0 <= tick <= 0x0FFFFFFF:
            raise ValueError("Метка вне диапазона MIDI")
        change = changes.setdefault(tick, {})
        if "tempo" in marker:
            change["tempo"] = float(marker["tempo"])
        if "meter" in marker:
            change["meter"] = marker["meter"]
    for tick, mark in sorted(changes.items()):
        if "tempo" in mark:
            bpm = float(mark["tempo"])
            if not math.isfinite(bpm) or bpm <= 0:
                raise ValueError("Неверный темп MIDI")
            micros = round(60_000_000 / bpm)
            if not 1 <= micros <= 0xFFFFFF:
                raise ValueError("Темп вне диапазона MIDI")
            yield tick, bytes([255, 81, 3]) + micros.to_bytes(3, "big")
        if "meter" in mark:
            num, den = map(int, mark["meter"])
            if not 1 <= num <= 255 or den not in (1, 2, 4, 8, 16, 32, 64):
                raise ValueError("Неверный размер MIDI")
            yield tick, bytes([255, 88, 4, num, den.bit_length() - 1, 24, 8])

def write(piece: Piece, path: Path) -> Path:
    tonic, minor = parse_key(piece.key)
    sharps = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 5: -1, 10: -2,
              3: -3, 8: -4}[(tonic + 3) % 12 if minor else tonic]
    meta = [*_clock(piece),
            (0, bytes([0xFF, 0x59, 2, sharps & 0xFF, int(minor)])),
            (0, b"\xff\x03" + _vlq(len(piece.title.encode())) + piece.title.encode())]
    chunks = [_events_to_track(meta)]
    channel = 0
    for track in piece.tracks:
        if track.instrument == DRUMS or (track.instrument == ELY and (track.ely or {}).get("id") == "udar"):
            ch = 9
        else:
            ch = channel
            channel = (channel + 1) % 16
            if channel == 9:
                channel = 10
        name = track.name.encode()
        events = [(0, b"\xff\x03" + _vlq(len(name)) + name),
                  (0, bytes([0xB0 | ch, 7, int(track.volume * 127)])),
                  (0, bytes([0xB0 | ch, 10, int((track.pan + 1) * 63.5)]))]
        if ch != 9:
            events.append((0, bytes([0xC0 | ch, INSTRUMENTS.get(track.instrument, 0)])))
        for n in track.notes:
            on, off = int(round(n.start * PPQ)), int(round(n.end * PPQ))
            events.append((on, bytes([0x90 | ch, n.pitch & 0x7F, max(1, min(127, n.vel))])))
            events.append((max(on + 1, off), bytes([0x80 | ch, n.pitch & 0x7F, 0])))
        chunks.append(_events_to_track(events))
    header = _chunk(b"MThd", struct.pack(">HHH", 1, len(chunks), PPQ))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + b"".join(chunks))
    return path

def text_of(raw: bytes) -> str:

    try:
        return fix_name(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return raw.decode("cp1251", "replace")

def fix_name(text: str) -> str:
    """Recover Cyrillic track names misread as Latin-1 instead of Windows-1251."""
    if text and all(ord(c) < 256 for c in text) and sum(0xC0 <= ord(c) <= 0xFF for c in text) >= 3:
        try:
            return text.encode("latin-1").decode("cp1251")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return text
    return text

def _read_vlq(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    while True:
        byte = data[pos]
        pos += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, pos

def read(path: Path, piece_id: str = "", title: str = "") -> Piece:
    data = Path(path).read_bytes()
    if data[:4] != b"MThd":
        raise ValueError("это не MIDI-файл")
    _fmt, count, division = struct.unpack(">HHH", data[8:14])
    if division == 0:
        raise ValueError("Нулевое разрешение MIDI")
    if division & 0x8000:
        raise ValueError("SMPTE-время в MIDI не поддерживаю")
    pos = 14
    piece = Piece(id=piece_id, title=title or Path(path).stem)
    by_channel: dict[tuple[int, int], Track] = {}
    names: dict[int, str] = {}
    programs: dict[int, int] = {}
    clock: dict[int, _ClockChange] = {}
    for index in range(count):
        if data[pos:pos + 4] != b"MTrk":
            break
        length = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        end = pos + 8 + length
        pos += 8
        tick, status = 0, 0
        held: dict[tuple[int, int], deque[tuple[int, int]]] = defaultdict(deque)
        while pos < end:
            delta, pos = _read_vlq(data, pos)
            tick += delta
            byte = data[pos]
            if byte & 0x80:
                status = byte
                pos += 1
            if status == 0xFF:
                kind = data[pos]
                size, pos = _read_vlq(data, pos + 1)
                body = data[pos:pos + size]
                pos += size
                if kind == 0x51 and size == 3:
                    micros = int.from_bytes(body, "big")
                    if not micros:
                        raise ValueError("Нулевой период MIDI")
                    clock.setdefault(tick, {})["tempo"] = round(60_000_000 / micros, 2)
                elif kind == 0x58 and size >= 2:
                    if not body[0] or body[1] > 6:
                        raise ValueError("Неверный размер MIDI")
                    clock.setdefault(tick, {})["meter"] = [body[0], 2 ** body[1]]
                elif kind == 0x59 and size == 2:
                    sf = body[0] - 256 if body[0] > 127 else body[0]
                    major = (sf * 7) % 12
                    piece.key = key_name((major - 3) % 12, True) if body[1] else key_name(major, False)
                elif kind == 0x03:
                    names[index] = text_of(body)
                continue
            if status in (0xF0, 0xF7):
                size, pos = _read_vlq(data, pos)
                pos += size
                continue
            kind, ch = status & 0xF0, status & 0x0F
            if kind in (0xC0, 0xD0):
                if kind == 0xC0:
                    programs[ch] = data[pos]
                pos += 1
                continue
            a, b = data[pos], data[pos + 1]
            pos += 2
            if kind == 0x90 and b:
                held[ch, a].append((tick, b))
            elif kind in (0x80, 0x90):
                pending = held.get((ch, a))
                if pending:
                    started = pending.popleft()
                    key = (index, ch)
                    if key not in by_channel:
                        instr = DRUMS if ch == 9 else _GM_TO_OURS.get(
                            programs.get(ch, 0), _nearest(programs.get(ch, 0)))
                        by_channel[key] = Track(
                            name=names.get(index) or f"Дорожка {len(by_channel) + 1}",
                            instrument=instr)
                    by_channel[key].notes.append(Note(
                        pitch=a, start=started[0] / division,
                        dur=max(1, tick - started[0]) / division, vel=started[1]))
        pos = end
    initial: _ClockChange = clock.pop(0, {})
    piece.tempo = initial.get("tempo", 120)
    num, den = initial.get("meter", (4, 4))
    piece.meter = (num, den)
    if clock:
        piece.playlist["markers"] = [
            {"beat": tick / division, "name": "MIDI", **mark}
            for tick, mark in sorted(clock.items())
        ]
    piece.tracks = [t for t in by_channel.values() if t.notes]
    if not title and names.get(0) and not any(k[0] == 0 for k in by_channel):
        piece.title = names[0]
    if not piece.tracks:
        raise ValueError("в MIDI нет нот")
    return piece

def _nearest(program: int) -> str:
    """Find the closest instrument family for an unmapped General MIDI program."""
    families = [(0, "рояль"), (8, "челеста"), (16, "орган"), (24, "гитара"),
                (32, "бас"), (40, "струнные"), (48, "струнные"), (56, "труба"),
                (64, "гобой"), (72, "флейта"), (80, "пэд"), (88, "пэд"),
                (96, "пэд"), (104, "щипок"), (112, "ударные"), (120, "пэд")]
    name = "рояль"
    for start, family in families:
        if program >= start:
            name = family
    return name if name != DRUMS else "щипок"
