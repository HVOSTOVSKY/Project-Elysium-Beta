"""Query the model for its latent dimensions."""
from __future__ import annotations


def latent_spec(model) -> dict:

    fmt = getattr(getattr(model, "model", model), "latent_format", None)
    return {
        "channels": int(getattr(fmt, "latent_channels", 4)),
        "dimensions": int(getattr(fmt, "latent_dimensions", 2)),
        "spacial": int(getattr(fmt, "spacial_downscale_ratio", 8)),
        "temporal": int(getattr(fmt, "temporal_downscale_ratio", 1)),
        "name": type(fmt).__name__ if fmt is not None else "неизвестен",
    }

def latent_shape(model, width: int, height: int, frames: int = 1) -> list[int]:
    """Compute the empty latent shape for a model and output size."""
    spec = latent_spec(model)
    step = max(1, spec["spacial"])
    h, w = max(1, height // step), max(1, width // step)
    if spec["dimensions"] >= 3:

        length = max(1, (frames - 1) // max(1, spec["temporal"]) + 1)
        return [1, spec["channels"], length, h, w]
    return [1, spec["channels"], h, w]

def snap(width: int, height: int, model) -> tuple[int, int]:

    step = max(1, latent_spec(model)["spacial"])
    return (max(step, width // step * step), max(step, height // step * step))
