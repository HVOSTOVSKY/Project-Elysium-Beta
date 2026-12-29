"""Solve wrist positions for retargeted DesktopHeart gestures."""

from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-8)


def aim(source, target):
    a, b = unit(source), unit(target)
    return Rotation.from_quat(
        np.column_stack((np.cross(a, b), 1 + (a * b).sum(axis=1)))
    )


def hand_position(bones, side):
    sign = 1 if side == "left" else -1
    upper = Rotation.from_quat(bones[side + "UpperArm"])
    lower = Rotation.from_quat(bones[side + "LowerArm"])
    elbow = upper.apply([sign * 0.255, 0, 0])
    return elbow + (upper * lower).apply([sign * 0.23, 0, 0])


def fit_hands(bones, gesture):

    targets = {
        "Phone": (0.094, 0.083, 0.086),
        "Drink": (-0.065, -0.005, 0.19),
        "ReadBook": (0.022, -0.20, 0.22),
        "CheekRest": (-0.10, 0.07, 0.08),
        "Yawn": (-0.08, 0.035, 0.16),
        "Wave": (0.21, 0.175, 0.14),
    }
    if gesture not in targets:
        return
    for side, sign in (("left", 1), ("right", -1)):
        arm, forearm = side + "UpperArm", side + "LowerArm"
        upper = Rotation.from_quat(bones[arm])
        lower = Rotation.from_quat(bones[forearm])
        elbow = upper.apply([sign * 0.255, 0, 0])
        hand = elbow + (upper * lower).apply([sign * 0.23, 0, 0])
        if side == "left" and gesture != "ReadBook":
            if gesture != "CheekRest":
                continue
            goal = (0.035, -0.42, 0.075)
        else:
            goal = targets[gesture]
        target = np.array([sign * goal[0], goal[1], goal[2]]) + 0.22 * (
            hand - hand.mean(axis=0)
        )
        direction = unit(target)
        pole = 0.3 * unit(elbow) + np.array([sign * 0.60, -0.85, -0.28])
        pole = unit(pole - direction * (pole * direction).sum(axis=1, keepdims=True))
        distance = np.linalg.norm(target, axis=1, keepdims=True).clip(0.04, 0.48)
        along = (0.255**2 - 0.23**2 + distance**2) / (2 * distance)
        new_elbow = direction * along + pole * np.sqrt(
            np.maximum(0, 0.255**2 - along**2)
        )
        fitted = aim(elbow, new_elbow) * upper
        world_forearm = fitted * lower
        final = (
            aim(world_forearm.apply([sign, 0, 0]), target - new_elbow) * world_forearm
        )
        bones[arm] = fitted.as_quat()
        bones[forearm] = (fitted.inv() * final).as_quat()
