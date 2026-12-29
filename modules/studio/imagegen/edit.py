"""Edit an image from instructions with Qwen Image Edit."""
from __future__ import annotations

import math
import os


def _area(name: str, default: int) -> int:
    try:
        side = int(os.environ.get(name, "") or 0)
    except ValueError:
        side = 0
    return side * side if side >= 256 else default

VL_AREA = _area("ELY_EDIT_VL_SIDE", 704 * 704)
LATENT_AREA = _area("ELY_EDIT_LATENT_SIDE", 1024 * 1024)
TARGET_AREA = VL_AREA

def fit(samples, comfy_utils, area: int = 0):

    area = area or VL_AREA
    height, width = samples.shape[2], samples.shape[3]
    scale = math.sqrt(area / max(1, width * height))
    new_w = max(64, int(round(width * scale)) // 8 * 8)
    new_h = max(64, int(round(height * scale)) // 8 * 8)
    return comfy_utils.common_upscale(
        samples, new_w, new_h, "area", "disabled")

def build(clip, vae, prompt: str, image, say=None):

    import comfy.model_management as mm
    import comfy.utils
    import node_helpers

    samples = image.movedim(-1, 1)

    vl_image = fit(samples, comfy.utils, VL_AREA).movedim(1, -1)[:, :, :, :3]
    scaled = fit(samples, comfy.utils, LATENT_AREA).movedim(1, -1)[:, :, :, :3]

    ref_latent = None
    if vae is not None:

        mm.soft_empty_cache()
        ref_latent = vae.encode(scaled)
        mm.soft_empty_cache()
    if say is not None:
        say(f"правка: латент {scaled.shape[2]}×{scaled.shape[1]}, "
            f"образец для энкодера {vl_image.shape[2]}×{vl_image.shape[1]}"
            + (" (латент оригинала приложен)" if ref_latent is not None else ""))

    tokens = clip.tokenize(prompt, images=[vl_image])
    conditioning = clip.encode_from_tokens_scheduled(tokens)
    if ref_latent is not None:

        conditioning = node_helpers.conditioning_set_values(
            conditioning, {"reference_latents": [ref_latent]}, append=True)
    return conditioning, ref_latent

def supported(base: str) -> bool:

    low = str(base or "").lower()
    return "qwen" in low or is_moss(base)

MOSS_EDIT_LORA = "moss_image_edit_lora"
MOSS_EDIT_METHOD = "index_timestep_zero_text_start"
MOSS_EDIT_CFG = 4.0

MOSS_EDIT_AREA = _area("ELY_MOSS_EDIT_AREA", 768 * 1024)
MOSS_REF_AREA = _area("ELY_MOSS_REF_AREA", 360 * 1024)

def is_moss(base: str) -> bool:
    return "moss" in str(base or "").lower()

def moss_lora(root) -> str:
    """Find the official MOSS editing LoRA under loras or return an empty string."""
    from .paths import find_weight
    return find_weight(root, "loras", MOSS_EDIT_LORA, prefix_only=True)

def moss_image(image, comfy_utils, area: int = 0):
    """Resize a BHWC reference to the target pixel area with sides divisible by 16."""
    samples = image.movedim(-1, 1)
    height, width = samples.shape[2], samples.shape[3]
    scale = math.sqrt((area or MOSS_EDIT_AREA) / max(1, width * height))
    new_w = max(16, round(width * scale / 16) * 16)
    new_h = max(16, round(height * scale / 16) * 16)
    scaled = comfy_utils.common_upscale(samples, new_w, new_h, "area", "disabled")
    return scaled.movedim(1, -1)[:, :, :, :3]

def moss_attach(positive, negative, ref_latent):
    """Use the source image in both conditioning branches as ComfyUI does."""
    import node_helpers
    values = {"reference_latents": [ref_latent],
              "reference_latents_method": MOSS_EDIT_METHOD}
    return (node_helpers.conditioning_set_values(positive, values),
            node_helpers.conditioning_set_values(negative, values))

def explain(base: str) -> str:
    """Explain why the requested edit is unavailable."""
    if supported(base):
        return ""
    return (f"модель на базе «{base or '?'}» не умеет править по указанию — "
            f"это умеют Qwen Image Edit и MOSS Image (с LoRA правки). Либо выбери "
            f"такую в меню, либо "
            f"перерисуй по образцу: imagine(from_last_image=True, denoise=…)")
