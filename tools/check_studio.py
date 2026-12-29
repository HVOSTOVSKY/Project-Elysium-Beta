"""Exercise both native renderers with disposable projects."""

import json
import os
import struct
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]


def check(home):
    os.environ["ELY_HOME"] = str(home)
    from modules.studio.design.plugin import render_png
    from modules.studio.music import native
    from modules.studio.music.piece import Note, Piece, Track

    binary = native.executable()
    if not binary:
        raise SystemExit("Set ELY_STUDIO to the built binary")
    piece = Piece("test", "Test", tracks=[Track("Lead", instrument="элизиум", ely={"id": "sirin", "params": {}}, notes=[Note(60, 0, 1)])])
    output = home / "test.wav"
    native.render(binary, piece, home, output)
    with wave.open(str(output)) as wav:
        if not wav.getnframes() or not any(wav.readframes(wav.getnframes())):
            raise RuntimeError("Silent audio")
        print(wav.getnframes(), "frames at", wav.getframerate(), "Hz")
    src, out = home / "doc.json", home / "preview.png"
    frame = {"id": "f", "kind": "frame", "name": "Test", "w": 320, "h": 240,
             "fills": [{"kind": "solid", "color": "#7c5cff"}], "children": []}
    doc = {"id": "d", "title": "Test", "pages": [{"name": "1", "frames": [frame]}]}
    src.write_text(json.dumps(doc), encoding="utf-8")
    for _ in range(2):
        if not render_png(str(src), str(out)):
            raise RuntimeError("Preview failed")
        header = out.read_bytes()[:24]
        if header[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", header[16:]) != (320, 240):
            raise RuntimeError("Invalid PNG")
    print("PNG 320 x 240, initial and repeat render")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))
