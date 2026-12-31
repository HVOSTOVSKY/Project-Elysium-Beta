"""Redraw a reference image or a selected region."""
from __future__ import annotations

import re
from dataclasses import dataclass

DENOISE_MIN, DENOISE_MAX = 0.05, 1.0
DENOISE_DEFAULT = 0.55

MAX_SOURCE_SIDE = 1536

ASK = re.compile(
    r"(?<![а-яёa-z])(?:инпейнт\w*|inpaint\w*|img2img|"
    r"держи\s+(?:лицо|образец)|лицо\s+как\s+(?:раньше|было)|"
    r"same\s+face|keep\s+(?:the\s+)?face|"
    r"по\s+образцу\s+лица|с\s+тем\s+же\s+лицом|"
    r"то\s+же\s+лицо)(?![а-яёa-z])",
    re.I)

def asked(text: str) -> bool:
    """Detect an explicit request for inpainting or face retention."""
    return bool(ASK.search(text or ""))

@dataclass
class Reference:
    """Pair a reference with its intended use."""
    path: str
    denoise: float = DENOISE_DEFAULT
    mask_path: str = ""
    grow_mask: int = 6

def load_image(path: str, spec_step: int = 8,
               max_side: int = MAX_SOURCE_SIDE, *, canvas: tuple[int, int] | None = None):

    import numpy as np
    import torch
    from PIL import Image, ImageOps

    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
    if canvas is not None:
        from PIL import ImageFilter

        # Keep the complete subject. Extend edge colours instead of repeating the face.
        w, h = canvas
        if min(w, h) < 1 or max(w, h) > max_side:
            raise ValueError("Scene reference canvas exceeds image limits")
        scale = min(w / image.width, h / image.height)
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        subject = image.resize(size, Image.Resampling.LANCZOS)
        dx, dy = w - subject.width, h - subject.height
        if dx or dy:
            pad = ((dy // 2, dy - dy // 2), (dx // 2, dx - dx // 2), (0, 0))
            edges = np.pad(np.asarray(subject), pad, mode="edge")
            image = Image.fromarray(edges).filter(ImageFilter.GaussianBlur(min(canvas) / 24))
            image.paste(subject, (dx // 2, dy // 2))
        else:
            image = subject
    w, h = image.size
    if max(w, h) > max_side:
        scale = max_side / max(w, h)
        w, h = int(w * scale), int(h * scale)
    step = max(1, spec_step)
    w, h = max(step, w // step * step), max(step, h // step * step)
    if (w, h) != image.size:
        image = image.resize((w, h), Image.Resampling.LANCZOS)
    array = np.asarray(image).astype("float32") / 255.0

    return torch.from_numpy(array)[None, ...]

def load_mask(path: str, size, grow: int = 0):

    from PIL import Image, ImageOps

    with Image.open(path) as source:
        mask = ImageOps.exif_transpose(source).convert("L").resize(size, Image.Resampling.LANCZOS)
    return _soft_mask(mask, grow)


def inpaint_inputs(path: str, pixels):
    """Use the same mask snapshot for denoising and the final composite."""
    import numpy as np
    from PIL import Image, ImageOps

    original = Image.fromarray(np.rint(pixels[0].cpu().numpy() * 255).astype(np.uint8))
    with Image.open(path) as source:
        alpha = ImageOps.exif_transpose(source).convert("L").resize(original.size, Image.Resampling.NEAREST)
    return _soft_mask(alpha, 6).unsqueeze(1), (original, alpha)


def _soft_mask(mask, grow):
    import numpy as np
    import torch
    from PIL import ImageFilter

    if grow > 0:
        mask = mask.filter(ImageFilter.GaussianBlur(radius=grow))
    array = np.asarray(mask).astype("float32") / 255.0
    return torch.from_numpy(array)[None, ...]

def clamp_denoise(value: float) -> float:
    try:
        return max(DENOISE_MIN, min(DENOISE_MAX, float(value)))
    except (TypeError, ValueError):
        return DENOISE_DEFAULT

def checkpoint_of(path: str) -> str:

    import json
    from pathlib import Path

    if not path:
        return ""
    side = Path(path).with_suffix(".json")
    if not side.is_file():
        return ""
    try:
        data = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return ""
    req = data.get("request") if isinstance(data, dict) else None
    raw = ""
    if isinstance(req, dict):
        raw = str(req.get("model_path") or "")
    if not raw and isinstance(data, dict):
        raw = str(data.get("model") or "")
    return Path(raw).name if raw else ""

def same_checkpoint(left: str, right: str) -> bool:
    """Compare checkpoints, treating an unspecified checkpoint as unknown."""
    from pathlib import Path

    a = Path(str(left or "")).name.casefold()
    b = Path(str(right or "")).name.casefold()
    if not a or not b:
        return True
    return a == b

def describe(denoise: float) -> str:
    """Explain how the selected strength affects the output."""
    if denoise <= 0.35:
        return "правка деталей: композиция и лица останутся"
    if denoise <= 0.6:
        return "переработка: образец узнаётся, но переосмыслен"
    if denoise <= 0.85:
        return "по мотивам: останется компоновка и палитра"
    return "почти с нуля: от образца не останется почти ничего"
