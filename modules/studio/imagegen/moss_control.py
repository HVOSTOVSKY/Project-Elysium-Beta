"""Guide pose and silhouette using the trained MOSS Image adapter."""
from __future__ import annotations

import math

from .paths import find_weight

LORA = "moss_image_color_depth_control"
MOGE_ORDER = ("moge_3_vitl", "moge_3_vitg", "moge_2", "moge_1")
END_PERCENT = 0.8
AREA = 1024 * 1024

def parts(models_root) -> tuple[str, str]:
    """Locate the adapter LoRA and MoGe weights or return empty paths."""
    lora = find_weight(models_root, "loras", LORA, prefix_only=True)
    for name in MOGE_ORDER:
        moge = find_weight(models_root, "geometry_estimation", name, prefix_only=True)
        if moge:
            return lora, moge
    return lora, ""

def size_for(width: int, height: int) -> tuple[int, int]:
    """Match the reference aspect ratio at about one megapixel with sides divisible by 16."""
    scale = math.sqrt(AREA / max(1, width * height))
    return (max(16, round(width * scale / 16) * 16),
            max(16, round(height * scale / 16) * 16))

def _disparity(depth):
    """Normalize inverse depth to the unit interval after clipping at percentiles 0.1 and 99.9."""
    import torch
    out = torch.zeros_like(depth)
    for i in range(depth.shape[0]):
        d = depth[i]
        valid = torch.isfinite(d) & (d > 0)
        if not valid.any():
            continue
        disp = torch.where(valid, 1.0 / d.clamp_min(1e-6), torch.zeros_like(d))
        lo, hi = torch.quantile(disp[valid], 0.001), torch.quantile(disp[valid], 0.999)
        norm = ((disp - lo) / (hi - lo).clamp_min(1e-6)).clamp(0.0, 1.0)
        out[i] = torch.where(valid, norm, torch.zeros_like(norm))
    return out

def _safe_precision(model) -> None:

    import torch
    if getattr(model.load_device, "type", "") == "cpu" and model.dtype in (torch.float16, torch.bfloat16):
        model.dtype = torch.float32

def geometry_map(moge_path: str, image, width: int, height: int,
                 mode: str = "mask", say=None):
    """Convert a normalized BHWC photo into a silhouette or depth map of the target size."""
    import comfy.model_management as mm
    import comfy.utils
    import torch
    from comfy.ldm.moge.model import MoGeModel

    sd = comfy.utils.load_torch_file(moge_path, safe_load=True)
    model = MoGeModel(sd)
    del sd
    _safe_precision(model)
    try:
        bchw = image[..., :3].movedim(-1, -3).contiguous()
        with torch.inference_mode():
            got = model.infer(bchw, resolution_level=7, refine_steps=2)
        if mode == "depth" and "depth" in got:
            flat = _disparity(got["depth"].float())
        else:
            flat = got["mask"].float() if "mask" in got else _disparity(got["depth"].float())
        rgb = flat.unsqueeze(1).expand(-1, 3, -1, -1)
        rgb = comfy.utils.common_upscale(rgb, width, height, "bilinear", "disabled")
        if say is not None:
            say(f"MoGe: карта «{mode}» {width}×{height}")
        return rgb.movedim(1, -1).cpu().contiguous()
    finally:
        del model
        mm.soft_empty_cache()

def attach(positive, negative, vae, depth_image, strength: float = 1.0,
           end_percent: float = END_PERCENT):
    """Combine zero color latents with depth latents as MOSSImageControl does."""
    import node_helpers
    import torch

    depth = vae.encode(depth_image[:, :, :, :3])
    control = torch.cat([torch.zeros_like(depth), depth], dim=1) * strength
    values = {"concat_latent_image": control}
    return (node_helpers.conditioning_set_values_with_timestep_range(
                positive, values, 0.0, end_percent),
            node_helpers.conditioning_set_values_with_timestep_range(
                negative, values, 0.0, end_percent))
