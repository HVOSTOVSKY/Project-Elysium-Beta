"""Read BVH motion and retarget it to a VRM skeleton."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np


def _euler(order: str, angles: np.ndarray) -> np.ndarray:
    """Convert per-frame Euler angles in degrees to ordered rotation matrices."""
    n = angles.shape[0]
    out = np.tile(np.eye(3), (n, 1, 1))
    for k, axis in enumerate(order):
        a = np.radians(angles[:, k])
        c, s = np.cos(a), np.sin(a)
        r = np.zeros((n, 3, 3))
        i, j = {"X": (1, 2), "Y": (2, 0), "Z": (0, 1)}[axis]
        m = "XYZ".index(axis)
        r[:, m, m] = 1
        r[:, i, i] = c
        r[:, j, j] = c
        r[:, i, j] = -s
        r[:, j, i] = s
        out = out @ r
    return out


def read_bvh(
    path: Path, rest: bool = False
) -> tuple[list[str], np.ndarray, np.ndarray, np.ndarray, float]:
    """Return joint names and world positions indexed by frame and joint."""
    text = path.read_text(encoding="utf-8", errors="replace")
    head, motion = text.split("MOTION", 1)
    tokens = re.findall(
        r"ROOT|JOINT|End Site|\{|\}|OFFSET(?:\s+\S+){3}"
        r"|CHANNELS\s+\d+(?:\s+[XYZ](?:position|rotation))+|\S+",
        head,
    )
    names: list[str] = []
    parents: list[int] = []
    offsets: list[np.ndarray] = []
    chans: list[list[str]] = []
    stack: list[int | None] = []
    pending, end_site = "", False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("ROOT", "JOINT"):
            pending = tokens[i + 1]
            i += 2
            continue
        if tok == "End Site":
            end_site = True
        elif tok == "{":
            if end_site:
                stack.append(None)
            else:
                names.append(pending)
                parents.append(next((s for s in reversed(stack) if s is not None), -1))
                offsets.append(np.zeros(3))
                chans.append([])
                stack.append(len(names) - 1)
        elif tok == "}":
            was = stack.pop()
            if was is None:
                end_site = False
        elif tok.startswith("OFFSET") and stack and stack[-1] is not None:
            offsets[stack[-1]] = np.array([float(v) for v in tok.split()[1:]])
        elif tok.startswith("CHANNELS") and stack and stack[-1] is not None:
            chans[stack[-1]] = tok.split()[2:]
        i += 1
    lines = motion.strip().splitlines()
    count = int(lines[0].split()[-1])
    step = float(lines[1].split()[-1])
    data = np.array([[float(v) for v in line.split()] for line in lines[2 : 2 + count]])
    if rest:
        data = np.zeros((1, data.shape[1]))
    n, joints = len(data), len(names)
    pos = np.zeros((n, joints, 3))
    rot = np.zeros((n, joints, 3, 3))
    col = 0
    for j in range(joints):
        ch = chans[j]
        vals = data[:, col : col + len(ch)]
        col += len(ch)
        local_t = np.tile(offsets[j], (n, 1))
        order, angles = "", []
        for k, c in enumerate(ch):
            if c.endswith("position"):
                if not rest:
                    local_t[:, "XYZ".index(c[0])] = vals[:, k]
            else:
                order += c[0]
                angles.append(vals[:, k])
        local_r = (
            _euler(order, np.stack(angles, 1))
            if order
            else np.tile(np.eye(3), (n, 1, 1))
        )
        p = parents[j]
        if p < 0:
            pos[:, j], rot[:, j] = local_t, local_r
        else:
            pos[:, j] = pos[:, p] + np.einsum("fij,fj->fi", rot[:, p], local_t)
            rot[:, j] = rot[:, p] @ local_r
    return names, pos, rot, np.array(parents), step


ROLE_NAMES = {
    "Hips": ("Hips",),
    "Spine": ("Spine",),
    "Chest": ("Spine2", "Spine1", "Chest"),
    "Neck": ("Neck",),
    "Head": ("Head",),
}
for _side, _w in (("L", "Left"), ("R", "Right")):
    ROLE_NAMES.update(
        {
            f"Shoulder_{_side}": (f"{_w}Shoulder",),
            f"UpperArm_{_side}": (f"{_w}Arm",),
            f"LowerArm_{_side}": (f"{_w}ForeArm",),
            f"Hand_{_side}": (f"{_w}Hand",),
            f"UpperLeg_{_side}": (f"{_w}UpLeg",),
            f"LowerLeg_{_side}": (f"{_w}Leg",),
            f"Foot_{_side}": (f"{_w}Foot",),
            f"Toes_{_side}": (f"{_w}ToeBase", f"{_w}Toe"),
        }
    )


def canonical(names: list[str]) -> list[str]:
    """Map joint names to Bandai roles such as UpperArm_L."""
    if "UpperArm_L" in names:
        return names
    out = list(names)
    for role, options in ROLE_NAMES.items():
        for want in options:
            if want in names:
                out[names.index(want)] = role
                break
    return out


def resample(
    pos: np.ndarray, rot: np.ndarray, step: float
) -> tuple[np.ndarray, np.ndarray]:
    """Resample motion to 30 frames per second."""
    every = max(1, int(round((1 / 30) / step)))
    return pos[::every], rot[::every]


REST_FOOT = np.array([0, -0.45, 0.89])
LIMBS = (
    ("UpperArm", "UpperArm", "LowerArm", "arm"),
    ("LowerArm", "LowerArm", "Hand", "arm"),
    ("UpperLeg", "UpperLeg", "LowerLeg", "leg"),
    ("LowerLeg", "LowerLeg", "Foot", "leg"),
)


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _frame(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Build an orthonormal basis for each frame."""
    a = _unit(a)
    b = _unit(b - np.sum(a * b, -1, keepdims=True) * a)
    return np.stack([a, b, np.cross(a, b)], -1)


def _quat(m: np.ndarray) -> np.ndarray:
    """Convert rotation matrices to quaternions in x, y, z, w order."""
    tr = np.trace(m, axis1=-2, axis2=-1)
    q = np.zeros(m.shape[:-2] + (4,))
    w = np.sqrt(np.maximum(0, 1 + tr)) / 2
    x = np.sqrt(np.maximum(0, 1 + m[..., 0, 0] - m[..., 1, 1] - m[..., 2, 2])) / 2
    y = np.sqrt(np.maximum(0, 1 - m[..., 0, 0] + m[..., 1, 1] - m[..., 2, 2])) / 2
    z = np.sqrt(np.maximum(0, 1 - m[..., 0, 0] - m[..., 1, 1] + m[..., 2, 2])) / 2
    q[..., 0] = np.copysign(x, m[..., 2, 1] - m[..., 1, 2])
    q[..., 1] = np.copysign(y, m[..., 0, 2] - m[..., 2, 0])
    q[..., 2] = np.copysign(z, m[..., 1, 0] - m[..., 0, 1])
    q[..., 3] = w
    q = _unit(q)
    for k in range(1, len(q)):
        if np.dot(q[k], q[k - 1]) < 0:
            q[k] = -q[k]
    return q


JOINT_OF = {
    "hips": "Hips",
    "spine": "Spine",
    "chest": "Chest",
    "neck": "Neck",
    "head": "Head",
}
for _side, _s in (("left", "L"), ("right", "R")):
    for _b in (
        "Shoulder",
        "UpperArm",
        "LowerArm",
        "Hand",
        "UpperLeg",
        "LowerLeg",
        "Foot",
        "Toes",
    ):
        JOINT_OF[_side + _b] = f"{_b}_{_s}"
TORSO = ("hips", "spine", "chest", "neck", "head")
PARENT = {
    "spine": "hips",
    "chest": "spine",
    "upperChest": "chest",
    "neck": "upperChest",
    "head": "neck",
    "leftShoulder": "upperChest",
    "rightShoulder": "upperChest",
    "leftUpperArm": "leftShoulder",
    "rightUpperArm": "rightShoulder",
    "leftLowerArm": "leftUpperArm",
    "rightLowerArm": "rightUpperArm",
    "leftHand": "leftLowerArm",
    "rightHand": "rightLowerArm",
    "leftUpperLeg": "hips",
    "rightUpperLeg": "hips",
    "leftLowerLeg": "leftUpperLeg",
    "rightLowerLeg": "rightUpperLeg",
    "leftFoot": "leftLowerLeg",
    "rightFoot": "rightLowerLeg",
    "leftToes": "leftFoot",
    "rightToes": "rightFoot",
}


def _facing(P: dict) -> np.ndarray:
    """Rotate the clip about Y to face positive Z."""
    across = P["UpperLeg_L"] - P["UpperLeg_R"]
    fwd = np.cross(_unit(across), np.array([0, 1, 0.0]))
    mean = _unit(fwd.mean(0))
    yaw = np.arctan2(mean[0], mean[2])
    c, s = np.cos(-yaw), np.sin(-yaw)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _directions(P: dict) -> dict[str, np.ndarray]:
    """Compute VRM bone rotations in world space from joint directions."""
    W: dict[str, np.ndarray] = {}
    up, x_ax = np.array([0, 1, 0.0]), np.array([1, 0, 0.0])

    def put(bone, a_now, b_now, a_rest, b_rest):
        W[bone] = _frame(a_now, b_now) @ np.swapaxes(
            _frame(a_rest[None], b_rest[None]), -1, -2
        )

    hipx = P["UpperLeg_L"] - P["UpperLeg_R"]
    shx = P["UpperArm_L"] - P["UpperArm_R"]

    chest_up = P["Neck"] - P["Chest"]
    flat = np.linalg.norm(chest_up, axis=-1, keepdims=True) < 1e-6
    chest_up = np.where(flat, P["Head"] - P["Chest"], chest_up)
    put("hips", P["Spine"] - P["Hips"], hipx, up, x_ax)
    put("chest", chest_up, shx, up, x_ax)
    for side, sign in (("L", 1), ("R", -1)):
        vside = "left" if side == "L" else "right"
        out = np.array([sign, 0, 0.0])

        chest_fwd = W["chest"] @ np.array([0, 0, 1.0])
        put(
            vside + "Shoulder",
            P["UpperArm_" + side] - P["Shoulder_" + side],
            chest_fwd,
            out,
            np.array([0, 0, 1.0]),
        )
        for vbone, joint, child, kind in LIMBS:
            a, mid = P[f"{joint}_{side}"], P[f"{child}_{side}"]
            if kind == "arm":
                upper, lower = (
                    P["LowerArm_" + side] - P["UpperArm_" + side],
                    P["Hand_" + side] - P["LowerArm_" + side],
                )
                rest_n, ahead = (
                    np.array([0, -sign, 0.0]),
                    W["chest"] @ np.array([0, 0, 1.0]),
                )
            else:
                upper, lower = (
                    P["LowerLeg_" + side] - P["UpperLeg_" + side],
                    P["Foot_" + side] - P["LowerLeg_" + side],
                )
                rest_n, ahead = x_ax, W["hips"] @ np.array([0, 0, -1.0])
            raw = np.cross(_unit(upper), _unit(lower))
            w = np.clip(np.linalg.norm(raw, axis=-1, keepdims=True) / 0.35, 0, 1)
            fallback = _unit(np.cross(_unit(upper), ahead))
            normal = _unit(w * _unit(raw) + (1 - w) * fallback)
            put(vside + vbone, mid - a, normal, out if kind == "arm" else -up, rest_n)
        W[vside + "Hand"] = W[vside + "LowerArm"]
        leg_n = W[vside + "LowerLeg"] @ x_ax
        put(
            vside + "Foot",
            P["Toes_" + side] - P["Foot_" + side],
            leg_n,
            _unit(REST_FOOT),
            x_ax,
        )
        W[vside + "Toes"] = W[vside + "Foot"]
    return W


def calibrate(names: list[str], pos: np.ndarray, rot: np.ndarray, frame: int) -> dict:
    """Calibrate bone orientations against a standing reference frame."""
    ix = {n: i for i, n in enumerate(names)}
    P = {n: pos[frame : frame + 1, i] for n, i in ix.items()}
    turn = _facing(P)
    P = {n: v @ turn.T for n, v in P.items()}
    target = _directions(P)
    for bone in TORSO:
        target[bone] = np.eye(3)[None]
    K = {}
    for bone, joint in JOINT_OF.items():
        if bone in target:
            R = turn @ rot[frame, ix[joint]]
            K[bone] = R.T @ target[bone][0]
    return K


def retarget(names: list[str], pos: np.ndarray, rot: np.ndarray, K: dict) -> dict:
    """Convert corrected BVH joint rotations to local bone rotations."""
    ix = {n: i for i, n in enumerate(names)}
    P = {n: pos[:, i] for n, i in ix.items()}
    turn = _facing(P)
    W = {
        bone: np.einsum("ij,fjk,kl->fil", turn, rot[:, ix[joint]], k)
        for bone, joint in JOINT_OF.items()
        if (k := K.get(bone)) is not None
    }
    W["upperChest"] = W["chest"]
    bones = {}
    for bone, world in W.items():
        p = PARENT.get(bone)
        local = world if p is None else np.swapaxes(W[p], -1, -2) @ world
        bones[bone] = _quat(local)
    hips = P["Hips"] @ turn.T
    height = float(np.median(hips[:, 1]))
    return {
        "bones": bones,
        "hips": hips,
        "height": height,
        "foot_l": (P["Foot_L"] @ turn.T)[:, 1],
        "n": len(hips),
    }


def cut(clip: dict, a: int, b: int, *, loop: bool, still: bool = False) -> dict:
    """Extract a half-open frame interval as a clip with hip translation removed."""
    bones = {k: v[a:b].copy() for k, v in clip["bones"].items()}
    hips = clip["hips"][a:b].copy()
    n = b - a
    t = np.linspace(0, 1, n)[:, None]

    drift = hips[0] + (hips[-1] - hips[0]) * t
    speed = float(
        np.linalg.norm((hips[-1] - hips[0])[[0, 2]])
        / max(n - 1, 1)
        * 30
        / clip["height"]
    )
    hips[:, [0, 2]] -= drift[:, [0, 2]]
    if still:
        hips[:, [0, 2]] -= hips[:, [0, 2]].mean(0)
    rel = hips.copy()
    rel[:, 1] -= clip["height"]
    rel /= clip["height"]
    if loop:
        k = min(6, n // 4)
        for i in range(k):
            w = (i + 1) / (k + 1)
            j = n - k + i
            for q in bones.values():
                a0 = q[0] if np.dot(q[0], q[j]) >= 0 else -q[0]
                q[j] = _unit((1 - w) * q[j] + w * a0)
            rel[j] = (1 - w) * rel[j] + w * rel[0]
    return {"n": n, "bones": bones, "hips": rel, "v": 0.0 if still else speed}


def gait(clip: dict) -> tuple[int, int]:
    """Find a walking cycle between consecutive left heel strikes."""
    y = clip["foot_l"]
    n = len(y)
    low = np.percentile(y, 30)
    hits = [
        i
        for i in range(2, n - 2)
        if y[i] <= y[i - 1]
        and y[i] <= y[i + 1]
        and y[i] < low
        and n * 0.2 < i < n * 0.85
    ]
    keep: list[int] = []
    for h in hits:
        if not keep or h - keep[-1] > 22:
            keep.append(h)
    if len(keep) < 2:
        return int(n * 0.3), int(n * 0.7)
    mid = len(keep) // 2 - 1 if len(keep) > 2 else 0
    return keep[mid], keep[mid + 1] + 1


def calmest(clip: dict, length: int) -> tuple[int, int]:
    """Find the quietest interval of the requested length for an idle stance."""
    q = np.concatenate([v.reshape(len(v), -1) for v in clip["bones"].values()], 1)
    speed = np.r_[0, np.linalg.norm(np.diff(q, axis=0), axis=1)]
    cum = np.cumsum(speed)
    best, at = 1e9, 0
    for i in range(0, len(speed) - length):
        s = cum[i + length] - cum[i]
        if s < best:
            best, at = s, i
    return at, at + length


def best_loop(clip: dict, seconds: float) -> tuple[int, int]:
    """Choose an interval near the requested duration with matching endpoints."""
    q = np.concatenate([v.reshape(len(v), -1) for v in clip["bones"].values()], 1)
    n, span = len(q), int(seconds * 30)
    speed = np.r_[0, np.linalg.norm(np.diff(q, axis=0), axis=1)]
    best = (1e9, 0, min(n, span))
    for a in range(0, max(1, n - span - 20), 6):
        for b in range(a + span - 20, min(n, a + span + 20), 3):
            d = float(np.linalg.norm(q[a] - q[b]) + 0.5 * (speed[a] + speed[b]))
            if d < best[0]:
                best = (d, a, b)
    return best[1], best[2] + 1


def busiest(clip: dict, seconds: float) -> tuple[int, int]:
    """Find the most active interval for a one-shot gesture."""
    q = np.concatenate([v.reshape(len(v), -1) for v in clip["bones"].values()], 1)
    span = int(seconds * 30)
    speed = np.r_[0, np.linalg.norm(np.diff(q, axis=0), axis=1)]
    cum = np.cumsum(speed)
    at = int(np.argmax(cum[span:] - cum[:-span])) if len(cum) > span else 0
    return at, min(len(q), at + span)


def pingpong(clip: dict) -> dict:
    """Loop a quiet standing sequence by playing it forward and backward."""
    bones = {k: np.concatenate([v, v[-2:0:-1]]) for k, v in clip["bones"].items()}
    hips = np.concatenate([clip["hips"], clip["hips"][-2:0:-1]])
    return {"n": len(hips), "bones": bones, "hips": hips, "v": 0.0}
