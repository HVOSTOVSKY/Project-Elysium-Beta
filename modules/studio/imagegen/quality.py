"""Check generated output for unusable images."""
from __future__ import annotations

import logging

from ely.core import quiet

_log = logging.getLogger("ely.imagegen.quality")

CLIPPING_LIMIT = 25.0
NEAR_BLACK = 2
NEAR_WHITE = 253

NOISE_LIMIT = 20.0

SCENE_CLIP_LIMIT = 45.0
BOTH_EDGES = 3.0

def clipping(array) -> tuple[float, float]:
    """Measure black and white pixel percentages."""

    if getattr(array, "ndim", 0) == 3 and array.shape[-1] in (3, 4):
        rgb = array[..., :3]
        return (float((rgb < NEAR_BLACK).all(axis=-1).mean()) * 100,
                float((rgb > NEAR_WHITE).all(axis=-1).mean()) * 100)
    total = array.size or 1
    black = float((array < NEAR_BLACK).sum()) / total * 100
    white = float((array > NEAR_WHITE).sum()) / total * 100
    return black, white

def roughness(array) -> float:

    try:
        import numpy as np
    except Exception as fault:                                    # noqa: BLE001
        quiet.warn(_log, "quality.roughness: %s", fault)
        return -1.0
    try:
        flat = np.asarray(array, dtype=np.int16)
    except Exception as fault:                                    # noqa: BLE001
        quiet.warn(_log, "quality.roughness: %s", fault)

        return -1.0
    if flat.ndim < 2 or flat.shape[1] < 2:
        return 0.0
    return float(np.abs(np.diff(flat, axis=1)).mean())

def looks_broken(array) -> tuple[bool, str]:

    black, white = clipping(array)
    rough = roughness(array)
    numbers = (f"чёрного {black:.1f} %, белого {white:.1f} %, "
               f"разброс соседей {rough:.1f}")
    if rough < 0:

        if black + white > CLIPPING_LIMIT:
            return True, (f"похоже на несошедшийся шум по яркости: "
                          f"{black:.1f} % чёрного, {white:.1f} % белого")
        return False, (f"чёрного {black:.1f} %, белого {white:.1f} %; "
                       f"разброс соседей ПОСЧИТАТЬ НЕ УДАЛОСЬ — проверка "
                       f"неполная, серый шум она не ловит")
    if rough >= NOISE_LIMIT:
        return True, (f"похоже на шум: разброс соседних точек {rough:.1f} "
                      f"при потолке {NOISE_LIMIT:.0f}. У настоящей картинки "
                      f"соседи похожи, у шума независимы. Обычно это значит, "
                      f"что сэмплер не сошёлся: другие числа или другой путь "
                      f"сэмплинга")
    if black + white <= CLIPPING_LIMIT:
        return False, numbers

    if black + white < SCENE_CLIP_LIMIT and min(black, white) < BOTH_EDGES:
        return False, numbers + " — много одного края, но картинка гладкая: " \
                                "похоже на тёмную или светлую сцену"
    return True, (f"похоже на несошедшийся шум: {black:.1f} % точек в чёрном "
                  f"и {white:.1f} % в белом при потолке {CLIPPING_LIMIT:.0f} %. "
                  f"Обычно это значит, что модели нужны другие числа или "
                  f"особая настройка сэмплинга")
