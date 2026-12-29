"""Build eight bars for Forge with voices, voicings and rhythm tailored to the mood."""

from __future__ import annotations

import random

from .piece import ELY, Note, Piece, Track

VOICES = {
    "dusk": (
        ("nyx", "Alt Piano"),
        ("sylph", "Cloud Pad"),
        ("nyx", "FM Sub"),
        ("udar", "Dust"),
    ),
    "pulse": (
        ("sirin", "Glass Pluck"),
        ("sylph", "Garage Chord"),
        ("kislota", "Deep Pulse"),
        ("udar", "Garage"),
    ),
    "fracture": (
        ("sirin", "Colour Stab"),
        ("razlom", "Riddim Block"),
        ("nyx", "FM Sub"),
        ("udar", "Riddim"),
    ),
}
FORMS = {
    "dusk": ((0, 5, 2, 6, 0, 3, 5, 4), (0, 0.75, 1.5, 2.75, 3.5), (0, 2.5)),
    "pulse": (
        (0, 0, 5, 6, 2, 3, 5, 6),
        (0.5, 1.25, 1.75, 2.5, 3.25, 3.75),
        (0, 1.75, 2.5),
    ),
    "fracture": (
        (0, 0, 1, 0, 5, 3, 1, 0),
        (0, 0.75, 1.25, 2.5, 3, 3.75),
        (0, 1.5, 3.25),
    ),
}

def arrangement(ident, title, style, bpm, seed, catalog):
    rng = random.Random(seed)
    if style not in VOICES or not 65 <= bpm <= 190:
        raise ValueError("Проверь стиль и темп")
    names = ("Тема", "Ответ", "Бас", "Ритм")
    tracks = []
    for i, (iid, family) in enumerate(VOICES[style]):
        presets = catalog.get(iid, {}).get("presets", {})
        candidates = sorted(
            k
            for k in presets
            if k.split(" · ")[0] == family and "+ Sub" not in k and presets[k]
        )
        if not candidates:
            raise ValueError(f"В банке Forge нет семейства {family}")
        name = rng.choice(candidates)
        tracks.append(
            Track(
                names[i],
                instrument=ELY,
                volume=(0.8, 0.53, 0.69, 0.84)[i],
                pan=(-0.09, 0.12, 0, 0)[i],
                ely={"id": iid, "preset": name, "params": dict(presets[name])},
            )
        )
    progression, motif, kicks = FORMS[style]
    root, key = rng.choice([(38, "Dm"), (40, "Em"), (41, "Fm"), (43, "Gm")])
    piece = Piece(
        ident,
        title,
        tempo=bpm,
        key=key,
        tracks=tracks,
        notes_text=f"{style} · {seed} · A / A′",
    )
    scale = (0, 1 if style == "fracture" else 2, 3, 5, 7, 8, 10)

    def pitch(degree):
        return root + 12 * (degree // 7) + scale[degree % 7]

    def note(index, at, midi, duration, vel):
        delay = (0.041 if style == "pulse" else 0.017) if at % 1 in (0.25, 0.75) else 0
        t = bar * 4 + at + delay
        tracks[index].notes.append(
            Note(midi, t, min(duration, 32 - t), vel + rng.randint(-4, 4))
        )

    line = rng.choice([(4, 7, 6, 2, 4, 3), (7, 4, 6, 5, 2, 4), (2, 4, 7, 8, 6, 4)])
    for bar, degree in enumerate(progression):
        answer = bar % 2
        for j, beat in enumerate(motif):
            if (bar == 7 and beat >= 2) or (answer and j in (0, 2)):
                continue
            step = line[j] if bar < 4 else line[-1 - j]
            note(
                0,
                beat,
                pitch(7 + degree + step if bar != 7 else 14),
                0.45 if style == "dusk" else 0.2,
                92 - 6 * (j % 3),
            )
        if style == "fracture":
            for beat in (0, 1.25, 2.75) if answer else (0.5, 3.25):
                note(1, beat, pitch(degree + 3), 0.38 if answer else 0.55, 101)
        else:
            for step in (0, 2, 4, 6):
                p = pitch(degree + step + 7)
                while p > 69:
                    p -= 12
                if style == "dusk":
                    note(1, 0.02 * step, p, 3.65, 66)
                else:
                    for beat in (0.75, 2.25, 3.5):
                        note(1, beat, p, 0.26, 73)
        if bar == 0 and style == "dusk":
            continue
        for j, beat in enumerate(kicks):
            note(3, beat, 36, 0.17, 110 if j == 0 else 93)
            note(
                2,
                beat + 0.04,
                pitch(degree) - (12 if degree >= 4 else 0),
                (0.9 if style == "dusk" else 0.52),
                89,
            )
        for beat in (2,) if style == "fracture" else (1, 3):
            note(3, beat, 38, 0.16, 98)
        for j in range(8 if bar != 7 else 6):
            note(3, 0.5 * j, 46 if j == 7 else 42, 0.13, 49 if j % 2 == 0 else 73)
        if bar in (3, 7):
            for j in range(3):
                note(3, 3.25 + 0.25 * j, 38, 0.1, 53 + 15 * j)
    for track in tracks:
        track.notes.sort(key=lambda n: (n.start, n.pitch))
    piece.to_fl()
    return piece
