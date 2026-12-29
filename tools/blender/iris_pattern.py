"""Describe the Iris pattern in source skeleton world coordinates and its expression palette."""

from math import cos, floor, pi, sin, tau

EXPRESSIONS = {
    "v_close": {"MTH_Close": 1.0},
    "v_small": {"MTH_Small": 1.0},
    "v_fv": {"MTH_I": 0.27, "MTH_Close": 0.46},
    "v_sz": {"MTH_I": 0.43, "MTH_Small": 0.31},
    "v_l": {"MTH_E": 0.43, "MTH_Up": 0.21},
    "focus": {"BRW_Angry": 0.42, "EYE_Natural": 0.33, "MTH_Close": 0.41},
    "thoughtful": {"BRW_Sorrow": 0.37, "EYE_Natural": 0.5, "MTH_U": 0.17},
    "inspired": {"BRW_Surprised": 0.64, "EYE_Surprised": 0.54, "MTH_Fun": 0.49},
    "tired": {"EYE_Close": 0.52, "BRW_Sorrow": 0.54, "MTH_Down": 0.34},
    "delight": {"BRW_Joy": 0.7, "EYE_Joy": 0.68, "MTH_Joy": 0.78},
    "excited": {"EYE_Surprised": 0.68, "BRW_Fun": 0.8, "MTH_Joy": 0.9},
    "shy": {"EYE_Fun": 0.32, "BRW_Sorrow": 0.66, "MTH_Up": 0.51},
    "smirk": {"EYE_Joy_L": 0.27, "BRW_Fun": 0.36, "MTH_Up": 0.74},
}


def skirt_skin(u, height):
    angle = (u % 1) * 16
    a = floor(angle)
    t = angle - a
    h = max(0.0, min(3.0, (0.89 - height) / 0.077))
    b = floor(h)
    v = h - b
    mix = max(0.0, min(1.0, (height - 0.89) / 0.104))
    waist = max(0.0, min(1.0, (height - 0.97) / 0.086))
    weights = {"J_Bip_C_Hips": mix * (1 - waist), "J_Bip_C_Spine": mix * waist}
    for i, x in ((a, 1 - t), ((a + 1) % 16, t)):
        for j, y in ((b, 1 - v), (b + 1, v)):
            weights[f"J_Sec_EliSkirt{i:02d}_{j}"] = x * y * (1 - mix)
    return {k: w for k, w in weights.items() if w > 0}


def skirt(u, t, offset=0.0, scallop=0.0):
    a = tau * u
    h = 1.105 - 0.486 * t + scallop * (0.5 + 0.5 * cos(32 * a))
    h += (0.008 * sin(4 * a) - 0.015 * (1 - cos(a))) * t**3
    flute = (0.012 * cos(16 * a + t * 0.34) + 0.003 * cos(32 * a + t * 0.68)) * t
    radius = 0.097 + 0.194 * sin(t * pi * 0.47) ** 1.3 + offset + flute
    return (radius * sin(a), -0.012 - 0.858 * radius * cos(a), h)


def restore_colliders(doc, secondary):
    """Recover missing left-side rig references without assuming fixed export indices."""
    anchors = ("UpperLeg", "LowerLeg", "Hips", "Hand", "LowerArm")
    ids = {
        i
        for i, g in enumerate(secondary["colliderGroups"])
        if doc["nodes"][g["node"]]["name"].endswith(anchors)
    }
    for g in secondary["boneGroups"]:
        if g.get("comment") == "EliSkirt":
            g["colliderGroups"] = sorted(ids.union(g["colliderGroups"]))
