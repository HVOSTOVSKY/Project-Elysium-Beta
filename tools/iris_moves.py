"""Supplement user gestures with a local expressive motion library."""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.bake_moves import FPS, pack
from tools.eliza_contacts import patch_bank
from tools.iris_hands import animate


def studio_moves():
    result = {}
    for name, seconds in (("paint", 6), ("keys", 4), ("beat", 4), ("idea", 5)):
        n = FPS * seconds + 1
        phase = np.linspace(0, 2 * np.pi, n)
        wave = np.sin(phase)
        lift = 0.5 - 0.5 * np.cos(phase)
        bones = {}

        def rotate(joint, x, y, z, phase=phase, bones=bones):
            angles = np.stack(np.broadcast_arrays(x, y, z, phase)[:3], axis=1)
            bones[joint] = Rotation.from_euler("XYZ", angles, degrees=True).as_quat()

        rotate("spine", 2 * wave, 0, 1.3 * wave)
        rotate("upperChest", 1.6 * np.sin(2 * phase), 3 * wave, 0)
        rotate("head", 4 * lift, -5 * wave, 1.5 * wave)
        if name == "beat":
            rotate("head", 6 * np.sin(phase * 8), 3 * wave, 4 * np.sin(phase * 2))
            rotate("chest", 2 * np.cos(phase * 8), 3 * wave, 4 * np.sin(phase * 2))
            for side, sign in (("left", 1), ("right", -1)):
                rotate(side + "Shoulder", 0, 0, sign * 3 * np.sin(phase * 4))
        if name in {"paint", "keys"}:
            rotate("head", 11 + 2 * wave, -5 * wave, 2 * np.cos(phase))
        if name == "idea":
            rotate("head", -11 * lift, 8 * lift, -6 * lift)
        if name in {"keys", "paint", "idea"}:
            animate(name, bones, phase)
        result["iris_" + name] = pack(
            {"n": n, "bones": bones, "hips": np.zeros((n, 3))}
        )
    return result


def extend(text):
    header, raw = patch_bank(text).split("export default ", 1)
    bank = json.loads(raw.strip().removesuffix(";"))
    from tools.eliza_contacts import unpack

    for action in ("wave", "phone"):
        name = "heart_" + action
        source = bank[name]
        clip = unpack(source)
        animate(action, clip["bones"], np.linspace(0, 2 * np.pi, clip["n"]))
        bank[name] = pack(clip)
        bank[name]["fps"] = (bank[name]["n"] - 1) * source["fps"] / (source["n"] - 1)
    bank.update(studio_moves())
    return header + "export default " + json.dumps(bank, separators=(",", ":")) + ";\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    data = extend(args.original.read_text())
    with args.target.open("x", encoding="utf8") as f:
        f.write(data)
