"""Transfer GLB and BVH motion into a VRM clip library."""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

import numpy as np

if __package__:
    from . import eliza_vrm, gltf_data
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import eliza_vrm
    import gltf_data

FPS = 30
PACKED_FPS = 26


SIDES = {"L": "left", "R": "right", "l": "left", "r": "right"}
CORE = {
    "DEF-hips": "hips",
    "DEF-spine.001": "spine",
    "DEF-spine.002": "chest",
    "DEF-spine.003": "upperChest",
    "DEF-neck": "neck",
    "DEF-head": "head",
    "pelvis": "hips",
    "spine_01": "spine",
    "spine_02": "chest",
    "spine_03": "upperChest",
    "neck_01": "neck",
    "Head": "head",
}
LIMB = {
    "DEF-shoulder": "Shoulder",
    "DEF-upper_arm": "UpperArm",
    "DEF-forearm": "LowerArm",
    "DEF-hand": "Hand",
    "DEF-thigh": "UpperLeg",
    "DEF-shin": "LowerLeg",
    "DEF-foot": "Foot",
    "DEF-toe": "Toes",
    "clavicle": "Shoulder",
    "upperarm": "UpperArm",
    "lowerarm": "LowerArm",
    "hand": "Hand",
    "thigh": "UpperLeg",
    "calf": "LowerLeg",
    "foot": "Foot",
    "ball": "Toes",
}
FINGERS = {
    "index": "Index",
    "middle": "Middle",
    "ring": "Ring",
    "pinky": "Little",
    "thumb": "Thumb",
}
JOINTS = {"01": "Proximal", "02": "Intermediate", "03": "Distal"}
THUMB = {"01": "Metacarpal", "02": "Proximal", "03": "Distal"}


CLIPS = {
    "Idle_Loop": "idle",
    "Idle_Talking_Loop": "talk",
    "Walk_Loop": "walk",
    "Walk_Formal_Loop": "walk_formal",
    "Jog_Fwd_Loop": "jog",
    "Dance_Loop": "dance",
    "Sitting_Enter": "sit_in",
    "Sitting_Idle_Loop": "sit",
    "Sitting_Talking_Loop": "sit_talk",
    "Sitting_Exit": "sit_out",
    "Jump_Start": "jump_in",
    "Jump_Loop": "air",
    "Jump_Land": "land",
    "Interact": "interact",
    "Spell_Simple_Enter": "spell_in",
    "Spell_Simple_Idle_Loop": "spell",
    "Spell_Simple_Shoot": "spell_cast",
    "Spell_Simple_Exit": "spell_out",
    "Hit_Head": "hit",
    "Crouch_Idle_Loop": "crouch",
    "PickUp_Table": "pickup",
    "Swim_Idle_Loop": "dangle",
    "Fixing_Kneeling": "tinker",
    "Idle_FoldArms_Loop": "fold_arms",
    "Idle_No_Loop": "no",
    "Yes": "yes",
    "Idle_TalkingPhone_Loop": "phone",
    "LayToIdle": "wake",
    "Idle_Rail_Loop": "lean",
    "Idle_Rail_Call": "call",
    "Consume": "sip",
    "Zombie_Walk_Fwd_Loop": "zombie",
    "Hit_Knockback": "knock",
}


def vrm_bone(name: str) -> str | None:
    if name in CORE:
        return CORE[name]

    if name.startswith("DEF-") and name[-2:] in (".L", ".R"):
        side, stem = SIDES[name[-1]], name[:-2]
        if stem in LIMB:
            return side + LIMB[stem]
        parts = stem[4:].replace("f_", "").split(".")
        if len(parts) == 2 and parts[0] in FINGERS:
            table = THUMB if parts[0] == "thumb" else JOINTS
            return side + FINGERS[parts[0]] + table.get(parts[1], "")
        return None

    if name[-2:] in ("_l", "_r") and "leaf" not in name:
        side, stem = SIDES[name[-1]], name[:-2]
        if stem in LIMB:
            return side + LIMB[stem]
        parts = stem.split("_")
        if len(parts) == 2 and parts[0] in FINGERS and parts[1] in JOINTS:
            table = THUMB if parts[0] == "thumb" else JOINTS
            return side + FINGERS[parts[0]] + table[parts[1]]
    return None


def read_glb(path: Path) -> tuple[dict, bytes]:
    return eliza_vrm.read_glb(path.read_bytes())


COMPONENT = {
    5126: (np.float32, 1.0),
    5122: (np.int16, 32767.0),
    5123: (np.uint16, 65535.0),
    5120: (np.int8, 127.0),
    5121: (np.uint8, 255.0),
}
WIDTH = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}


def accessor(js: dict, binary: bytes, index: int) -> np.ndarray:
    acc = js["accessors"][index]
    view = js["bufferViews"][acc["bufferView"]]
    kind, scale = COMPONENT[acc["componentType"]]
    width = WIDTH[acc["type"]]
    out = gltf_data.rows(binary, view, acc, kind, width, sliced=False).astype(
        np.float64
    )
    if kind != np.float32:
        out = np.maximum(out / scale, -1.0)
    return out


def qmul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    x1, y1, z1, w1 = np.moveaxis(a, -1, 0)
    x2, y2, z2, w2 = np.moveaxis(b, -1, 0)
    return np.stack(
        [
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        ],
        -1,
    )


def qinv(q: np.ndarray) -> np.ndarray:
    return q * np.array([-1, -1, -1, 1.0])


def qrot(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    u, w = q[..., :3], q[..., 3:4]
    return (
        2 * np.sum(u * v, -1, keepdims=True) * u
        + (w * w - np.sum(u * u, -1, keepdims=True)) * v
        + 2 * w * np.cross(u, v)
    )


def slerp(a: np.ndarray, b: np.ndarray, t: np.ndarray) -> np.ndarray:
    dot = np.sum(a * b, -1, keepdims=True)
    b = np.where(dot < 0, -b, b)
    dot = np.abs(dot)
    lin = dot > 0.9995
    th = np.arccos(np.clip(dot, -1, 1))
    s = np.sin(th)
    s = np.where(lin, 1, s)
    wa = np.where(lin, 1 - t, np.sin((1 - t) * th) / s)
    wb = np.where(lin, t, np.sin(t * th) / s)
    out = wa * a + wb * b
    return out / np.linalg.norm(out, axis=-1, keepdims=True)


def sample(
    times: np.ndarray, values: np.ndarray, at: np.ndarray, how: str, rot: bool
) -> np.ndarray:
    if (
        not len(times)
        or not np.isfinite(times).all()
        or np.any(np.diff(times) <= 0)
        or not np.isfinite(values).all()
        or not np.isfinite(at).all()
    ):
        raise ValueError("Некорректные ключи анимации")
    if how not in {"LINEAR", "STEP", "CUBICSPLINE"}:
        raise ValueError(f"Неизвестная интерполяция {how}")
    if len(values) != len(times) * (3 if how == "CUBICSPLINE" else 1):
        raise ValueError("Число значений не соответствует ключам")
    i = np.clip(np.searchsorted(times, at, side="right") - 1, 0, len(times) - 1)
    j = np.minimum(i + 1, len(times) - 1)
    span = (times[j] - times[i])[:, None]
    t = np.clip(
        (at - times[i])[:, None] / np.where(i[:, None] == j[:, None], 1.0, span), 0, 1
    )
    if how == "CUBICSPLINE":
        incoming, key, outgoing = values[0::3], values[1::3], values[2::3]
        blend = t * t * (3 - 2 * t)
        result = (
            key[i] * (1 - blend)
            + key[j] * blend
            + span * t * (1 - t) * ((1 - t) * outgoing[i] - t * incoming[j])
        )
        if rot:
            length = np.linalg.norm(result, axis=-1, keepdims=True)
            if np.any(length < 1e-12):
                raise ValueError("Нулевой кватернион анимации")
            result /= length
        return result
    if how == "STEP":
        t = t * 0
    if rot:
        return slerp(values[i], values[j], t)
    return values[i] + (values[j] - values[i]) * t


class Rig:
    def __init__(self, js: dict, binary: bytes) -> None:
        self.js, self.bin = js, binary
        self.nodes = js["nodes"]
        self.parent, self.order, self._depths = gltf_data.hierarchy(self.nodes)
        self.rest_t = np.array(
            [n.get("translation", [0, 0, 0]) for n in self.nodes], float
        )
        self.rest_r = np.array(
            [n.get("rotation", [0, 0, 0, 1]) for n in self.nodes], float
        )
        self.rest_s = np.array([n.get("scale", [1, 1, 1]) for n in self.nodes], float)
        self.bones = {i: vrm_bone(n.get("name", "")) for i, n in enumerate(self.nodes)}
        self.bones = {i: b for i, b in self.bones.items() if b}
        rest = self.world(self.rest_t[None], self.rest_r[None])
        self.rest_world_r = rest[1][0]
        self.rest_world_t = rest[0][0]
        hips = next(i for i, b in self.bones.items() if b == "hips")
        self.hips, self.hips_h = hips, self.rest_world_t[hips][1]

    def depth(self, i: int) -> int:
        return self._depths[i]

    def world(self, t: np.ndarray, r: np.ndarray):
        """Convert local translations and rotations to world space using rest scale."""
        wt, wr = np.zeros_like(t), np.zeros_like(r)
        ws = np.ones((t.shape[1], 3))
        for i in self.order:
            if i in self.parent:
                p = self.parent[i]
                wt[:, i] = wt[:, p] + qrot(wr[:, p], ws[p] * t[:, i])
                wr[:, i] = qmul(wr[:, p], r[:, i])
                ws[i] = ws[p] * self.rest_s[i]
            else:
                wt[:, i], wr[:, i], ws[i] = t[:, i], r[:, i], self.rest_s[i]
        return wt, wr

    def bake(self, anim: dict) -> dict:
        chans = []
        end = 0.0
        for ch in anim["channels"]:
            node, path = ch["target"].get("node"), ch["target"]["path"]
            if node is None or path not in ("rotation", "translation"):
                continue
            smp = anim["samplers"][ch["sampler"]]
            times = accessor(self.js, self.bin, smp["input"])[:, 0]
            values = accessor(self.js, self.bin, smp["output"])
            end = max(end, float(times[-1]))
            chans.append(
                (node, path, times, values, smp.get("interpolation", "LINEAR"))
            )
        n = max(2, int(round(end * FPS)) + 1)
        at = np.linspace(0, end, n)
        t = np.repeat(self.rest_t[None], n, 0)
        r = np.repeat(self.rest_r[None], n, 0)
        for node, path, times, values, how in chans:
            if path == "rotation":
                r[:, node] = sample(times, values, at, how, True)
            else:
                t[:, node] = sample(times, values, at, how, False)
        wt, wr = self.world(t, r)

        delta = {i: qmul(wr[:, i], qinv(self.rest_world_r[i])) for i in self.bones}
        out = {}
        for i, bone in self.bones.items():
            p = self.parent.get(i)
            while p is not None and p not in self.bones:
                p = self.parent.get(p)
            local = delta[i] if p is None else qmul(qinv(delta[p]), delta[i])
            local = local / np.linalg.norm(local, axis=-1, keepdims=True)

            for k in range(1, n):
                if np.dot(local[k], local[k - 1]) < 0:
                    local[k] = -local[k]
            out[bone] = local
        hips = (wt[:, self.hips] - self.rest_world_t[self.hips]) / self.hips_h
        return {"n": n, "end": end, "bones": out, "hips": hips}


def pack(clip: dict) -> dict:
    bones, parts = [], []
    for bone, q in clip["bones"].items():
        moves = np.abs(q - q[0]).max() >= 2e-3
        if not moves:
            q = q[:1]
            if np.abs(q[0] - [0, 0, 0, 1]).max() < 2e-3:
                continue
        bones.append([bone, int(moves)])
        parts.append(np.round(q.reshape(-1) * 32767))
    parts.append(np.round(np.clip(clip["hips"], -2, 2).reshape(-1) * 16383))
    data = np.concatenate(parts).astype("<i2").tobytes()
    out = {
        "fps": FPS,
        "n": clip["n"],
        "bones": bones,
        "data": base64.b64encode(data).decode(),
    }
    if clip.get("v"):
        out["v"] = round(float(clip["v"]), 4)
    return thin_packed(out)


def thin_packed(clip: dict) -> dict:
    """Reduce the packed frame rate without changing playback duration."""
    old_n = int(clip["n"])
    old_fps = float(clip["fps"])
    if old_n < 30 or old_fps <= PACKED_FPS:
        return clip
    new_n = max(2, round((old_n - 1) * PACKED_FPS / old_fps) + 1)
    picks = np.rint(np.linspace(0, old_n - 1, new_n)).astype(int)
    values = np.frombuffer(base64.b64decode(clip["data"]), dtype="<i2")
    parts = []
    at = 0
    for _name, moves in clip["bones"]:
        count = old_n * 4 if moves else 4
        part = values[at : at + count]
        parts.append(part.reshape(old_n, 4)[picks].ravel() if moves else part)
        at += count
    parts.append(values[at : at + old_n * 3].reshape(old_n, 3)[picks].ravel())
    if at + old_n * 3 != len(values):
        raise ValueError("упакованный клип: неверная длина данных")
    return {
        **clip,
        "n": new_n,
        "fps": old_fps * (new_n - 1) / (old_n - 1),
        "data": base64.b64encode(
            np.concatenate(parts).astype("<i2").tobytes()
        ).decode(),
    }


BVH_CLIPS = {
    "054_Still_0_x_1_0": (("z_idle", "loop@8"),),
    "016_Relaxed_0_x_1_0": (("z_talk", "loop@7"),),
    "048_Sarcastic_0_x_1_0": (("z_talk_sarcastic", "loop@7"),),
    "011_Happy_0_x_1_0": (("z_talk_happy", "loop@7"),),
    "036_Flirty_0_x_1_0": (("z_talk_flirty", "loop@7"),),
    "039_Pensive_0_x_1_0": (("z_think", "loop@7"),),
    "030_Agreement_0_x_1_0": (("z_agree", "loop@6"),),
    "031_Disagreement_0_x_1_0": (("z_disagree", "loop@6"),),
    "057_Laughing_0_x_1_0": (("z_laugh", "burst@3"),),
    "062_Tired_0_x_1_0": (("z_tired", "loop@7"),),
    "045_Distracted_0_x_1_0": (("z_distracted", "loop@6"),),
    "dataset-1_walk_feminine_001": (("f_walk", "gait"),),
    "dataset-2_walk_feminine_001": (("f_walk2", "gait"),),
    "dataset-1_run_feminine_001": (("f_run", "gait"),),
    "dataset-1_bye_feminine_001": (("f_bye", "once"),),
    "dataset-1_bow_feminine_001": (("f_bow", "once"),),
    "dataset-1_byebye_feminine_001": (("f_byebye", "once"),),
    "dataset-1_guide_feminine_001": (("f_guide", "once"),),
    "dataset-2_wave-right-hand_feminine_001": (
        ("f_wave", "once"),
        ("f_idle", "idle@0:9"),
    ),
}


CALIBRATE = {
    "dataset-1": ("dataset-1_bye_feminine_001", None),
    "dataset-2": ("dataset-2_wave-right-hand_feminine_001", 6),
}
_CALIB: dict[str, dict] = {}


def bake_bvh(path: Path) -> dict[str, dict]:
    if __package__:
        from . import bvh_moves as bv
    else:
        import bvh_moves as bv

    family = path.stem.split("_")[0]
    if family not in CALIBRATE or CALIBRATE[family][0] is None:
        names, pos, rot, _parents, step = bv.read_bvh(path, rest=True)
        names = bv.canonical(names)
        K = bv.calibrate(names, pos, rot, 0)
        names, pos, rot, _parents, step = bv.read_bvh(path)
        names = bv.canonical(names)
        pos, rot = bv.resample(pos, rot, step)
        return _cut_all(path, bv, bv.retarget(names, pos, rot, K))
    if family not in _CALIB:
        stem, frame = CALIBRATE[family]
        names, pos, rot, _parents, step = bv.read_bvh(path.with_name(stem + ".bvh"))
        names = bv.canonical(names)
        pos, rot = bv.resample(pos, rot, step)
        if frame is None:
            probe = bv.retarget(names, pos, rot, bv.calibrate(names, pos, rot, 0))
            a, _b = bv.calmest(probe, 30)
            frame = a + 15
        _CALIB[family] = bv.calibrate(names, pos, rot, frame)
    names, pos, rot, _parents, step = bv.read_bvh(path)
    names = bv.canonical(names)
    pos, rot = bv.resample(pos, rot, step)
    return _cut_all(path, bv, bv.retarget(names, pos, rot, _CALIB[family]))


def _cut_all(path: Path, bv, whole: dict) -> dict[str, dict]:
    out = {}
    for name, mode in BVH_CLIPS.get(path.stem, ()):
        if mode == "gait":
            a, b = bv.gait(whole)
            clip = bv.cut(whole, a, b, loop=True)
        elif mode.startswith("loop@"):
            a, b = bv.best_loop(whole, float(mode.split("@")[1]))
            clip = bv.cut(whole, a, b, loop=True, still=True)
        elif mode.startswith("burst@"):
            a, b = bv.busiest(whole, float(mode.split("@")[1]))
            clip = bv.cut(whole, a, b, loop=False, still=True)
        elif mode.startswith("idle"):
            if "@" in mode:
                at, _, span = mode.split("@")[1].partition(":")
                a = int(at)
                b = min(whole["n"], a + int(span or 45))
            else:
                a, b = bv.calmest(whole, 75)
            clip = bv.pingpong(bv.cut(whole, a, b, loop=False, still=True))
        else:
            q = np.concatenate(
                [v.reshape(len(v), -1) for v in whole["bones"].values()], 1
            )
            speed = np.r_[0, np.linalg.norm(np.diff(q, axis=0), axis=1)]
            busy = np.nonzero(speed > np.percentile(speed, 60) * 0.6)[0]
            a = max(0, int(busy[0]) - 8) if len(busy) else 0
            b = min(whole["n"], int(busy[-1]) + 9) if len(busy) else whole["n"]
            clip = bv.cut(whole, a, b, loop=False, still=True)
        out[name] = pack(clip)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sources", nargs="+", type=Path)

    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    clips: dict[str, dict] = {}

    for src in args.sources:
        if src.suffix.lower() == ".bvh":
            clips.update(bake_bvh(src))
            continue
        js, binary = read_glb(src)
        rig = Rig(js, binary)
        for anim in js.get("animations", []):
            name = CLIPS.get(anim.get("name", ""))
            if name and name not in clips:
                clips[name] = pack(rig.bake(anim))
    missing = (
        sorted(set(CLIPS.values()) - set(clips))
        if any(src.suffix.lower() == ".glb" for src in args.sources)
        else []
    )
    body = json.dumps(clips, separators=(",", ":"))
    if not clips:
        parser.error("В источниках не найдено поддерживаемых движений")
    with args.out.open("x", encoding="utf-8") as output:
        output.write(f"export default {body};\n")
    print(f"{len(clips)} клипов → {args.out} ({args.out.stat().st_size / 1024:.0f} КБ)")
    if missing:
        print("не нашлось:", ", ".join(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
