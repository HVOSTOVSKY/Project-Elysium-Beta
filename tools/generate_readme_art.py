"""Build the diagram, navigation badges and ornaments for the four READMEs."""

import argparse
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1] / "docs/assets"
SCENES = {
    "banner-elysium": "A desk by a window over a viaduct, a red train and a fountain pen. The lettering reads PROJECT Elysium with a pink eight-petal outline asphodel replacing the O between R and J.",
    "eliza-code": "A star map on a CRT echoes the stars outside a midnight workshop.",
    "setup": "Checking a desktop computer with copper cooling pipes in morning light.",
    "euterpe": "Playing an analogue keyboard above a sunset railway line.",
    "irida": "Painting a coastal train in gouache beside a rainy window.",
    "video-voice": "Recording a line by a microphone while a projector shows a train.",
    "gamesmith": "Playing on a sofa next to a sleeping white cat.",
    "salt-ward": "A hooded game master behind a map with a ghostly sailing ship.",
    "sticker-hello": "Offering a white flower.",
    "sticker-oops": "Startled by smoke above a lilac laptop.",
    "sticker-delight": "Laughing with closed eyes.",
    "sticker-smug": "Chin resting in one hand, knowing smile.",
    "sticker-sleep": "Resting her cheek on both stacked hands on a book. Both bent elbows visible with continuous sleeves from shoulders to cuffs.",
}


def prompt(name):
    style = (
        "Transparent square die-cut sticker."
        if name.startswith("sticker")
        else "3:1 cinematic anime panorama."
    )
    return f"{style} Violet eyes, lavender bob, bun, braid, white flower clip, lilac jacket, burgundy bow and gold clasp. {SCENES[name]}"


def make_assets(dest):
    dest.mkdir(parents=True, exist_ok=True)
    petals = "".join(
        f'<path transform="rotate({a})" d="M0 0Q-6 -10 0 -21Q6 -10 0 0Z"/>'
        for a in range(0, 360, 45)
    )

    def write(name, title, width, height, body):
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img">
<title>{escape(title)}</title>
<defs>
<linearGradient id="night" x2="1" y2=".4"><stop stop-color="#111330"/><stop offset="1" stop-color="#392042"/></linearGradient>
<g id="a" fill="none" stroke="#ff9fc0" stroke-width="1.65">{petals}<circle r="2.5" fill="#ffe5ac" stroke="none"/></g>
</defs>
<g font-family="DejaVu Sans,sans-serif" text-anchor="middle" fill="#fff0d4">{body}</g>
</svg>
"""
        (dest / f"{name}.svg").write_text(svg, encoding="utf-8")

    def flower(x, y, scale=1):
        return f'<use href="#a" transform="translate({x} {y}) scale({scale})"/>'

    def panel(w, h):
        return f'<rect width="{w}" height="{h}" rx="14" fill="url(#night)"/>'

    def label(x, y, txt, size):
        return f'<text x="{x}" y="{y}" font-size="{size}">{escape(txt)}</text>'

    for key, title in zip(
        ("eliza", "euterpe", "irida", "video", "gamesmith", "gm"),
        ("Eliza", "Euterpe", "Irida", "Video", "GameSmith", "GM"),
        strict=True,
    ):
        body = panel(184, 54) + flower(28, 27, 0.8) + label(111, 34, title, 20)
        write("badge-" + key, title, 184, 54, body)

    lines = '<path stroke="#ca809b" stroke-width="2" fill="none" d="M80 32Q296 12 466 32M534 32Q704 52 920 32"/>'
    write("divider", "Asphodel", 1000, 64, lines + flower(500, 32))
    for key, title in (
        ("studio-banner", "EUTERPE    ·    IRIDA    ·    VIDEO"),
        ("footer", "PROJECT    ELYSIUM"),
    ):
        body = panel(1000, 86) + flower(162, 43) + flower(838, 43)
        body += '<g letter-spacing="5">' + label(500, 52, title, 26) + "</g>"
        write(key, title, 1000, 86, body)

    body = panel(1000, 360)
    body += '<path fill="none" stroke="#b283a4" stroke-width="2" d="M170 78Q170 180 440 180M500 78V282M830 78Q830 180 560 180M170 282Q170 180 440 180M830 282Q830 180 560 180"/>'
    for x, top, bottom in [
        (170, "Web · Slint", "LLM · API"),
        (500, "Telegram · Mini App", "SQLite"),
        (830, "Discord · Matrix", "Forge · FFmpeg"),
    ]:
        for y, value in [(44, top), (316, bottom)]:
            body += f'<rect x="{x - 148}" y="{y - 30}" width="296" height="60" rx="30" fill="#422e53"/>'
            body += label(x, y + 8, value, 24)
    body += '<rect x="360" y="134" width="280" height="92" rx="46" fill="#632f53"/>'
    body += flower(427, 180, 1.45) + label(540, 194, "Eliza", 40)
    write("architecture", "Eliza", 1000, 360, body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT)
    parser.add_argument("--prompt", choices=SCENES)
    args = parser.parse_args()
    if args.prompt:
        print(prompt(args.prompt))
    else:
        make_assets(args.output)
