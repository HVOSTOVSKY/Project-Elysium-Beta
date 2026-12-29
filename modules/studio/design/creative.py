"""Build a layered Irida cover with independently editable flower paths and typography."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

from .apply import make

PALETTE = {
    "dusk": ("#141126", "#a481ff", "#ffac76", "#fff2d9"),
    "pulse": ("#041e24", "#42efcf", "#d1fa62", "#f4ffe8"),
    "fracture": ("#1d1114", "#ff5737", "#f6bd5d", "#fff2da"),
}

def contour(index, phase, style):
    points = []
    for j in range(241):
        a = math.tau * j / 240
        twist = phase + 0.019 * index
        s = math.cos(6 * a + twist)
        petals = (1 + s) / 2
        if style == "fracture":
            petals = 1 - abs(math.acos(s) / math.pi)
        r = (61 + index * 6.42) * (0.67 + 0.34 * petals) + 9 * math.cos(3 * a - phase)
        points.append(f"{385 + r * math.cos(a):.2f} {385 + r * math.sin(a):.2f}")
    return "M" + " L".join(points) + " Z"

def _flower(layers, style, seed, phase, behind=False):
    _, ink, accent, _ = PALETTE[style]
    size = 1140 if behind else 770
    y = (540 if phase and behind else 399) - size / 2
    for i in range(17 if behind else 0, 46):
        line = make(
            "line",
            f"petal{i}",
            540 - size / 2,
            y,
            size,
            size,
            accent if i > 33 or i < 5 else ink,
        )
        line.update(
            kind="path",
            name=f"Венчик {i + 1}",
            path=contour(i, seed * 0.017 + phase, style),
            vw=770,
            vh=770,
        )
        if behind:
            line["opacity"] = 0.5 if i % 5 == 0 else 0.22
        line["strokes"][0]["width"] = 2.4 if i % 7 else 4.0
        layers.append(line)

def layout(title, style, bpm, seed, frame, image="", phase=0.0):
    bg, _, accent, paper = PALETTE[style]
    layers = frame["children"]
    if image:
        from PIL import Image

        with Image.open(image) as source:
            w, h = source.size
            if max(w, h) > 16384 or w * h > 64000000:
                raise ValueError("Слишком большой референс")
            alpha = "A" in source.getbands() or "transparency" in source.info
            source.verify()
        transparent = False
        if alpha:
            with Image.open(image) as source:
                transparent = (
                    source.convert("RGBA").getchannel("A").getextrema()[0] < 255
                )
        if transparent:
            _flower(layers, style, seed, phase, behind=True)
        height = 1080 if phase else 790
        zoom = 1 + 0.04 * phase
        scale = max(1080 / w, height / h) * zoom
        focus_x = 0.5 + 0.14 * math.sin(phase)
        focus_y = 0.5 if not phase else 0.4 + 0.12 * math.cos(phase)
        if transparent and h >= w:
            focus_y = 0
        layers.append(
            {
                "id": "art",
                "kind": "image",
                "name": "Иллюстрация",
                "image": Path(image).name,
                "x": (1080 - w * scale) * focus_x,
                "y": (height - h * scale) * focus_y,
                "w": w * scale,
                "h": h * scale,
            }
        )
        if phase:
            return
        layers.append(make("rect", "mat", 0, 790, 1080, 290, bg))
    else:
        _flower(layers, style, seed, phase)
        layers.append(make("ellipse", "heart", 528, 387, 24, 24, paper))
    layers.append(make("rect", "rule", 64, 805, 952, 2, accent))

    def text(key, value, x, y, size, color, weight):
        t = make("text", key, x, y, 1080 - x - 40, size * 1.4, color)
        t.update(
            text=value,
            name=value,
            font="DejaVu Sans",
            size=size,
            weight=weight,
            fills=[{"kind": "solid", "color": color}],
        )
        layers.append(t)

    text("title", title, 57, 823, min(116, 845 / max(1, len(title))), paper, 700)
    text("artist", "Э Л И З А", 65, 990, 25, accent, 600)
    text("mark", f"{style.upper()}   /   {bpm} BPM", 690, 990, 24, paper, 500)

def cover(docs, title, style, bpm, seed, image=""):
    doc = docs.draft(title, "custom", 1080, 1080, PALETTE[style][0])

    def prepare(folder):
        if image:
            shutil.copyfile(image, folder / Path(image).name)
        layout(title, style, bpm, seed, doc["pages"][0]["frames"][0], image)

    return docs.publish(doc, prepare)
