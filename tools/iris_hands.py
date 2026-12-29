"""Derive T-pose keys from shoulder, elbow and wrist centers."""

import numpy as np
from scipy.spatial.transform import Rotation

from tools.heart_contacts import unit

lengths = (0.20730, 0.20380)


def basis(direction, up):
    x = unit(direction)
    z = unit(np.cross(x, up))
    if np.any(np.linalg.norm(z, axis=1) < 0.999):
        raise ValueError("Потеря плоскости сгиба")
    return Rotation.from_matrix(np.stack((x, np.cross(z, x), z), axis=-1))


def solve(point, sign, fingers, palm, size):
    a, b = size
    d = np.clip(
        np.linalg.norm(point, axis=1, keepdims=True), abs(a - b) + 1e-4, a + b - 0.002
    )
    along = unit(point)
    pole = np.broadcast_to([sign * 0.64, -0.96, -0.5], point.shape)
    tangent = unit(pole - along * (pole * along).sum(axis=1, keepdims=True))
    c = (a * a - b * b + d * d) / (2 * d)
    elbow = along * c + tangent * np.sqrt(np.maximum(a * a - c * c, 0))
    fore = along * d - elbow

    up = sign * unit(np.cross(fore, elbow))
    upper = basis(sign * elbow, up)
    lower = basis(sign * fore, up)
    wrist = basis(sign * fingers, -palm)
    rel = lower.inv() * wrist
    q = rel.as_quat()
    q[:, 1:3] = 0
    twist = Rotation.from_quat(q).as_rotvec()
    lower = lower * Rotation.from_rotvec(0.8 * twist)
    return upper, upper.inv() * lower, lower.inv() * wrist


def animate(name, bones, phase, size=lengths):
    def vec(x, y, z):
        return np.stack(np.broadcast_arrays(x, y, z, phase)[:3], axis=1)

    for side, s in (("left", 1), ("right", -1)):
        p = phase + s * 0.45
        sway = np.sin(p)
        t = np.sin(phase * 3)
        if name == "wave" and s == -1:
            target = vec(-0.161 + 0.026 * t, 0.098 + 0.009 * np.sin(6 * phase), 0.188)
            direction = vec(0.43 * t, 1, 0.06)
            normal = vec(0, -0.06, 1)
        elif name == "keys":
            target = vec(
                s * (0.023 - 0.023 * sway),
                -0.181 + 0.008 * np.sin(phase * 8 + s),
                0.27 + 0.014 * np.cos(p * 2),
            )
            direction = vec(-s * 0.17, -0.13, 1)
            normal = vec(0, -1, -0.13)
        elif name == "paint" and s == -1:
            target = vec(
                0.068 * sway, -0.058 + 0.048 * t, 0.318 + 0.013 * np.cos(p * 3)
            )
            direction = vec(0.48, 0.29, 1)
            normal = vec(0.8, -0.55, -0.24)
        elif name == "idea" and s == -1:
            target = vec(0.018 + 0.019 * sway, -0.038 + 0.02 * t, 0.19)
            direction = vec(0.21, 1, -0.15)
            normal = vec(1, -0.21, 0.05)
        elif name == "phone" and s == -1:
            target = vec(-0.058, 0.048 + 0.008 * sway, 0.107)
            direction = vec(0, 1, -0.23)
            normal = vec(1, 0, 0.03)
        else:
            target = vec(s * (0.118 + 0.009 * sway), -0.362, 0.122 + 0.012 * t)
            direction = vec(-s * 0.05, -1, 0.45)
            normal = vec(-s, 0.04, -0.16)

        def write(joint, r, side=side):
            q = r.as_quat()
            flips = (q[:-1] * q[1:]).sum(axis=1) < 0
            q[1:] *= np.cumprod(np.where(flips, -1.0, 1.0))[:, None]
            bones[side + joint] = q

        for joint, r in zip(
            ("UpperArm", "LowerArm", "Hand"),
            solve(target * sum(size) / sum(lengths), s, direction, normal, size),
            strict=True,
        ):
            write(joint, r)
        for i, digit in enumerate(("Index", "Middle", "Ring", "Little")):
            bend = 15 + 4 * i + 3 * sway
            spread = 3.0
            if name == "keys":
                bend = (
                    16
                    + i * 2
                    + 24 * np.maximum(0, np.sin(phase * 4 + i * np.pi / 2 + s)) ** 4
                )
                spread = 5.0
            elif s == -1:
                if name == "wave":
                    bend = 4 + 2 * sway + i
                    spread = 8.0
                elif name == "idea":
                    bend = 4 + sway if i == 0 else 66 + i * 4 + 3 * t
                elif name == "paint":
                    bend = 46 + 5 * i + 4 * t
                elif name == "phone":
                    bend = 10 + 2 * i + 1.5 * t
            for j, (part, ratio) in enumerate(
                zip(
                    ("Proximal", "Intermediate", "Distal"),
                    (0.69, 0.91, 0.47),
                    strict=True,
                )
            ):
                angles = vec(
                    0, s * (i - 1.3) * spread if j == 0 else 0, -s * bend * ratio
                )
                write(digit + part, Rotation.from_euler("XYZ", angles, degrees=True))
        for j, part in enumerate(("Metacarpal", "Proximal", "Distal")):
            curl = (26 if name == "paint" and s == -1 else 9) + 3 * sway
            write(
                "Thumb" + part,
                Rotation.from_euler(
                    "XYZ",
                    vec(
                        -8 if j == 0 else 0,
                        s * curl * (0.5 + j * 0.31),
                        -s * curl * 0.68,
                    ),
                    degrees=True,
                ),
            )
