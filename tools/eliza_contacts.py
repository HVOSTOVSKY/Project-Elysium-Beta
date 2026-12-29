"""Correct phone and wave contacts in the existing motion bank."""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

import numpy as np

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.bake_moves import pack
from tools.heart_contacts import fit_hands


def unpack(clip):
    n = clip["n"]
    rest = memoryview(base64.b64decode(clip["data"]))
    bones = {}
    for name, moving in clip["bones"]:
        count = 1 if moving == 0 else n
        values = np.frombuffer(rest, dtype="<i2", count=count * 4).astype(np.float64)
        rest = rest[count * 8 :]
        q = values.reshape(count, 4) / 32767.0
        bones[name] = np.repeat(q, n, axis=0) if count == 1 else q
    hips = (
        np.frombuffer(rest, dtype="<i2", count=n * 3).astype(np.float64).reshape(n, 3)
        / 16383.0
    )
    return {"n": n, "bones": bones, "hips": hips}


def patch_bank(text):
    header, body = text.split("export default ", 1)
    bank = json.loads(body.strip().removesuffix(";"))
    for clip_name, gesture in (("heart_phone", "Phone"), ("heart_wave", "Wave")):
        clip = unpack(bank[clip_name])
        fit_hands(clip["bones"], gesture)
        original = bank[clip_name]
        duration = (original["n"] - 1) / original["fps"]
        packed = pack(clip)
        packed["fps"] = (packed["n"] - 1) / duration
        bank[clip_name] = packed
    return header + "export default " + json.dumps(bank, separators=(",", ":")) + ";\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("исходник не перезаписываем: укажи другой output")
    if args.output.exists():
        parser.error(f"не перезаписываю {args.output}")
    result = patch_bank(args.input.read_text(encoding="utf-8"))
    with args.output.open("x", encoding="utf-8") as output:
        output.write(result)
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
