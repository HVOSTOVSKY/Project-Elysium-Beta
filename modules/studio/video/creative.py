"""Time music storyboards in frames with an independent speech track."""

import math
from pathlib import Path

from .studio import fresh


def timeline(title, style, score, voice, images, bpm):
    if (
        not images
        or not 65 <= bpm <= 190
        or score["kind"] != "audio"
        or (voice and voice["kind"] != "audio")
    ):
        raise ValueError("Нужны визуал, темп и звуковые дорожки")
    duration = max(score["length"], voice["length"] + 1 if voice else 0)
    if not 2 <= duration <= 600:
        raise ValueError("Монтаж рассчитан на 2–600 секунд")
    frames = math.ceil(duration * 24)
    span = 8 * 60 * 24 / bpm

    edges = (
        [0]
        + [
            round(i * span)
            for i in range(1, math.ceil(frames / span))
            if round(i * span) < frames - 36
        ]
        + [frames]
    )
    project = fresh()
    shots = []
    for i, (a, b) in enumerate(zip(edges, edges[1:], strict=False)):
        position = 0 if i == len(edges) - 2 else i % len(images)
        image = images[position]
        name = ("Обложка", "Ритм", "Развитие")[position % 3]
        shots.append(
            {
                "title": name,
                "prompt": f"{title}, {style}, {name}",
                "frames": b - a,
                "seed": i,
                "link": False,
            }
        )
        project["clips"].append(
            {
                "kind": "image",
                "name": Path(image).name,
                "path": str(image),
                "start": 0,
                "offset": 0,
                "duration": (b - a) / 24,
                "sound": False,
                "gain": 0,
                "caption": "",
            }
        )
    project["clips"].append(dict(score, duration=score["length"], gain=100))
    if voice:
        end = min(score["length"], voice["length"] + 0.7)
        project["clips"][-1].update(duration=end, gain=30)
        if score["length"] - end >= 0.05:
            project["clips"].append(
                dict(
                    score,
                    start=end,
                    offset=end,
                    duration=score["length"] - end,
                    gain=100,
                )
            )
        project["clips"].append(
            dict(voice, offset=0.5, duration=voice["length"], gain=100)
        )
    project.update(
        title=title,
        format=2,
        story={
            "brief": title,
            "track": score,
            "style": style,
            "arc": "Тема, вариация, возвращение",
            "max_frames": max(s["frames"] for s in shots),
            "shots": shots,
            "portrait": False,
            "hd": True,
            "large": False,
        },
    )
    return project
