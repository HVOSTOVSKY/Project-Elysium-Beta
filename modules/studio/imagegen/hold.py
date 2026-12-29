"""Guide diffusion with a reference image."""
from __future__ import annotations

MODES = {"style": 0.7, "structure": 0.8, "character": 0.55}

def resolve(mode: str, strength: float = 0.0) -> tuple[str, float]:
    """Resolve the reference mode and use its default strength when omitted."""
    name = str(mode or "").strip().lower()
    if name not in MODES:
        raise ValueError(name)
    try:
        value = float(strength or 0)
    except (TypeError, ValueError):
        value = 0.0
    if value <= 0:
        value = MODES[name]
    return name, max(0.0, min(1.5, value))

def fade(sigma, sigma_top) -> float:

    try:
        now = float(sigma.max()) if hasattr(sigma, "max") else float(sigma)
        top = float(sigma_top)
    except (TypeError, ValueError):
        return 1.0
    if top <= 0:
        return 1.0
    ratio = max(0.0, min(1.0, now / top))
    return 0.0 if ratio < 0.15 else ratio

def steer(pred, ref, mode: str, strength: float, sigma=None,
          sigma_top=None):
    """Guide the prediction toward the reference without changing its shape."""
    name, value = resolve(mode, strength)
    if sigma is not None and sigma_top is not None:
        value *= fade(sigma, sigma_top)
    fitted = _fit(ref, pred)
    if fitted is None or value <= 0:
        return pred
    if name == "style":
        return _style(pred, fitted, value)
    low_pred, high_pred = _split(pred)
    low_ref, _high_ref = _split(fitted)
    if name == "structure":
        return low_ref * value + low_pred * (1.0 - value) + high_pred

    styled = _style(pred, fitted, value * 0.6)
    low_styled, high_styled = _split(styled)
    return (low_ref * (value * 0.5) + low_styled * (1.0 - value * 0.5)
            + high_styled)

def attach(model, guide, mode: str, strength: float = 0.0):

    name, value = resolve(mode, strength)
    if not hasattr(model, "set_model_sampler_post_cfg_function"):
        return None

    model = model.clone() if hasattr(model, "clone") else model

    inner = getattr(model, "model", None)
    if inner is not None and hasattr(inner, "process_latent_in"):
        guide = inner.process_latent_in(guide)
    top: list[float] = []

    def hook(args):
        sigma = args.get("sigma")
        if sigma is not None and not top:
            top.append(float(sigma.max()) if hasattr(sigma, "max")
                       else float(sigma))
        return steer(args["denoised"], guide, name, value, sigma,
                     top[0] if top else None)

    model.set_model_sampler_post_cfg_function(
        hook, disable_cfg1_optimization=True)
    return model

def _style(pred, ref, strength: float):
    dims = tuple(range(2, pred.ndim))
    p_mean = pred.mean(dim=dims, keepdim=True)
    r_mean = ref.mean(dim=dims, keepdim=True)
    p_std = pred.std(dim=dims, keepdim=True).clamp_min(1e-5)
    r_std = ref.std(dim=dims, keepdim=True).clamp_min(1e-5)
    styled = (pred - p_mean) / p_std * r_std + r_mean
    return pred * (1.0 - strength) + styled * strength

def _split(latent):
    low = _blur(latent)
    return low, latent - low

def _blur(latent):
    import torch.nn.functional as F

    spatial = latent.shape[-2:]
    lead = latent.shape[:-2]
    flat = latent.reshape(-1, 1, *spatial)
    height = max(1, spatial[0] // 8)
    width = max(1, spatial[1] // 8)
    pooled = F.adaptive_avg_pool2d(flat, (height, width))
    up = F.interpolate(pooled, size=spatial, mode="bilinear",
                       align_corners=False)
    return up.reshape(*lead, *spatial)

def _fit(ref, pred):
    """Match the reference to the prediction shape or return None for incompatible channels."""
    ref = ref.to(device=pred.device, dtype=pred.dtype)
    while ref.ndim > pred.ndim and ref.shape[2] == 1:
        ref = ref.squeeze(2)
    while ref.ndim < pred.ndim:
        ref = ref.unsqueeze(2)
    if ref.ndim != pred.ndim or ref.shape[1] != pred.shape[1]:
        return None
    if ref.shape[0] == 1 and pred.shape[0] != 1:
        ref = ref.expand(pred.shape[0], *ref.shape[1:])
    if ref.shape[-2:] != pred.shape[-2:]:
        ref = _resize(ref, pred.shape[-2:])
    if ref.shape[2:-2] != pred.shape[2:-2]:
        return None
    return ref

def _resize(ref, size):
    import torch.nn.functional as F

    spatial = ref.shape[-2:]
    lead = ref.shape[:-2]
    flat = ref.reshape(-1, 1, *spatial)
    up = F.interpolate(flat, size=size, mode="bilinear", align_corners=False)
    return up.reshape(*lead, *size)
