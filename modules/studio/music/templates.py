"""Provide Euterpe starter sessions with pattern timing in sixteenth notes."""

import json
from pathlib import Path

from .piece import Track

CATALOG = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
_SCALE = (0, 2, 3, 5, 7, 8, 10)
_KEYS = {28: "Em", 29: "Fm", 30: "F#m", 31: "Gm", 32: "G#m", 33: "Am"}
_ROLES = ("Ритм", "Бас", "Гармония", "Тема")
_COLORS = ("#ea906e", "#ac98f7", "#53c9ad", "#e9bb5d")

def _interval(degree):
    octave, index = divmod(degree, 7)
    return 12 * octave + _SCALE[index]

def _part(spec, lane, alternate):
    steps = spec["steps"]
    result = []
    for bar, degree in enumerate(spec["changes"]):

        def add(pos, pitch, length, velocity, bar=bar):
            result.append(
                {
                    "track": lane,
                    "start": (bar * steps + pos) / 4,
                    "pitch": pitch,
                    "dur": min(steps - pos, length) / 4,
                    "vel": velocity,
                }
            )

        base = spec["root"]
        if lane == 0:
            for pos in spec["kick"]:
                add(pos, 36, 0.7, 112 if pos == 0 else 99)
            for pos in spec["snare"]:
                add(pos, 38, 0.8, 99 if pos % 2 == 0 else 72)
            for i, pos in enumerate(spec["hats"]):
                opened = (alternate or bar == 3) and pos == spec["hats"][-1]
                add(
                    pos,
                    46 if opened else 42,
                    0.8 if opened else 0.4,
                    73 if i % 2 == 0 else 52,
                )
            if alternate and bar == 3 and spec["snare"]:
                add(steps - 2, 40, 0.5, 70)
                add(steps - 1, 38, 0.5, 88)
        elif lane == 1:
            note = base + _interval(degree)
            if note > 39:
                note -= 12
            for pos, offset, hold in spec["bass"]:
                add(pos, note + offset, hold * 0.94, 105 if pos == 0 else 91)
        elif lane == 2:
            hits = spec["stabs"]
            for i, pos in enumerate(hits):
                length = (hits + [steps])[i + 1] - pos
                for voice in (0, 2, 4):
                    pitch = base + 24 + _interval(degree + voice)
                    if pitch > 67:
                        pitch -= 12
                    add(
                        pos,
                        pitch,
                        length * (0.95 if len(hits) == 1 else 0.57),
                        78 - voice * 3,
                    )
        else:
            line = spec["lead"]
            for i, (pos, degree_offset) in enumerate(line):
                end = line[i + 1][0] if i + 1 < len(line) else steps
                note = degree + degree_offset
                if alternate and bar == 3:
                    note = (note + 2) if i + 1 < len(line) else 7
                add(
                    pos,
                    base + 24 + _interval(note),
                    (end - pos) * 0.78,
                    95 if i == 0 else 81,
                )
    return sorted(result, key=lambda n: (n["start"], n["pitch"]))

def _tone(template, lane, meta, preset):
    params = dict(meta["presets"][preset])
    if not any(p["id"] == "fx_color_mix" for p in meta.get("params", ())):
        return params
    heavy = template in {"dnb", "dubstep", "techno", "prog", "tearout", "riddim", "neurofunk", "deathstep"}
    soft = template in {"ambient", "waltz", "lofi", "soul"}
    attack, body, mid, high, mix = (
        (-2 if soft else 4, -1, 7, 3, 0.42),
        (1.5, 0.5, 18 if heavy else 8, 4, 0.48 if heavy else 0.24),
        (-3, 0.4, 6, 3, 0.25),
        (1, 0, 12 if heavy else 7, 3, 0.35),
    )[lane]
    params.update(
        fx_color_attack=attack,
        fx_color_body=body,
        fx_color_mid=mid,
        fx_color_high=high,
        fx_color_mix=mix,
    )
    return params

def arrange(piece, template, bank, parts_only):
    spec = CATALOG.get(template)
    if not spec:
        raise ValueError("Неизвестный шаблон студии")
    piece.tempo = spec["tempo"]
    piece.key = _KEYS[spec["root"]]
    piece.meter = tuple(map(int, spec["meter"].split("/")))
    piece.rack = {"swing": spec["swing"]}
    piece.playlist = {"tracks": []}
    piece.mixer = {"inserts": []}
    for i, (device, preset) in enumerate(spec["sounds"]):
        meta = bank.meta(device)
        if preset not in meta["presets"]:
            raise ValueError(f"В сборке нет пресета {preset}. Обнови банк Forge.")
        name = _ROLES[i]
        color = _COLORS[i]
        piece.tracks.append(
            Track(
                name=name,
                color=color,
                instrument="элизиум",
                insert=i + 1,
                group=name,
                volume=(0.68, 0.31 if template == "trap" else 0.52, 0.32, 0.43)[i],
                ely={
                    "id": device,
                    "preset": preset,
                    "params": _tone(template, i, meta, preset),
                },
            )
        )
        piece.mixer["inserts"].append({"name": name, "vol": 0.8, "fx": []})
        piece.playlist["tracks"].append({"name": name, "color": color})
        if parts_only:
            continue
        for section in range(2):
            notes = _part(spec, i, section)
            if section and notes == piece.patterns[-1]["notes"]:
                pid = piece.patterns[-1]["id"]
            else:
                pid = len(piece.patterns) + 1
                piece.patterns.append(
                    {
                        "id": pid,
                        "name": name + (" B" if section else " A"),
                        "color": color,
                        "beats": 4 * piece.bar_len,
                        "notes": notes,
                    }
                )
            if i != 3 or section:
                piece.clips.append(
                    {"lane": i, "pattern": pid, "start": section * 4 * piece.bar_len}
                )
    if parts_only:
        piece.patterns.append(
            {"id": 1, "name": "Паттерн 1", "beats": piece.bar_len, "notes": []}
        )
