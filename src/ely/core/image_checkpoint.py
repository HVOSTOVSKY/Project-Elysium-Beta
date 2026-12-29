"""Resolve a selected local model without scanning the library or loading weights."""

import json
from pathlib import Path


VAE_MARKERS = ("first_stage_model.", "vae.", "vae_decoder.")
TEXT_MARKERS = ("conditioner.embedders.", "text_encoders.", "cond_stage_model.",
                "text_model.", "te.")
DIFFUSION_MARKERS = ("model.diffusion_model.", "net.", "diffusion_model.",
                     "double_blocks.", "transformer.", "transformer_blocks.",
                     "single_blocks.", "joint_blocks.", "input_blocks.")

STANDALONE_VAE = ("decoder.", "encoder.", "post_quant_conv", "quant_conv")
STANDALONE_TEXT = ("layers.", "embed_tokens", "model.layers.", "norm.")

_TIMESTEP = ("t_embedder.", "time_embed.", "time_in.", "time_text_embed.",
             "timestep_embedder.", "time_embedding.", "time_proj.", "tmlp.",
             "tproj.", "adaln_single.", "t_block.", "temb.")
_BLOCKS = ("blocks.", "layers.", "transformer_blocks.", "double_blocks.",
           "single_blocks.", "joint_blocks.")

def _bare_diffusion(names: list[str]) -> bool:
    """Detect a standalone diffusion transformer without the usual key prefix."""
    blocks = any(n.startswith(_BLOCKS) for n in names)
    timestep = any(n.startswith(_TIMESTEP)
                   or any(f".{m}" in n for m in _TIMESTEP[:6])
                   for n in names)
    return blocks and timestep

def components(names: list[str]) -> set[str]:

    found: set[str] = set()
    for name in names:
        if any(name.startswith(m) for m in VAE_MARKERS):
            found.add("vae")
        elif any(name.startswith(m) for m in TEXT_MARKERS):
            found.add("text")
        elif any(name.startswith(m) for m in DIFFUSION_MARKERS):
            found.add("diffusion")
    if found:
        return found
    if names and _bare_diffusion(names):
        return {"diffusion"}

    if any(n.startswith(STANDALONE_VAE) for n in names):
        return {"vae"}
    if any(n.startswith(STANDALONE_TEXT) for n in names):
        return {"text"}
    return found


def _check_tensors(header, size):
    ranges = []
    for tensor in header.values():
        if not isinstance(tensor, dict):
            raise ValueError("Invalid tensor")
        dtype, shape, offsets = (tensor.get(k) for k in ("dtype", "shape", "data_offsets"))
        if (not isinstance(dtype, str) or not dtype
                or not isinstance(shape, list) or any(type(i) is not int or i < 0 for i in shape)
                or not isinstance(offsets, list) or len(offsets) != 2
                or any(type(i) is not int for i in offsets)
                or not 0 <= offsets[0] <= offsets[1] <= size):
            raise ValueError("Invalid tensor description")
        ranges.append(offsets)
    cursor = 0
    for start, end in sorted(ranges):
        if start != cursor:
            raise ValueError("Noncontiguous tensor offsets")
        cursor = end
    if not cursor or cursor != size or "diffusion" not in components(list(header)):
        raise ValueError("Expected a diffusion model with complete tensor data")


def local_checkpoint(roots, selection):
    selected = Path(selection).expanduser()
    if selected.suffix.lower() != ".safetensors" or ".." in selected.parts:
        raise ValueError("Expected a .safetensors checkpoint")
    matches = {}
    for root in roots:
        root = Path(root).expanduser().resolve()
        for kind in ("checkpoints", "diffusion_models"):
            folder = root / kind
            if selected.is_absolute():
                path = selected
            elif selected.parts[0] in ("checkpoints", "diffusion_models"):
                path = root / selected
            else:
                path = folder / selected
            if not path.is_relative_to(folder) or not path.is_file():
                continue
            if path.resolve() != path:
                raise ValueError("Redirected image checkpoint")
            matches[path] = kind
    if len(matches) != 1:
        raise ValueError("Expected one matching local checkpoint")
    path, kind = next(iter(matches.items()))
    with path.open("rb") as file:
        length = int.from_bytes(file.read(8), "little")
        if not 0 < length <= 64 * 1024 * 1024:
            raise ValueError("Invalid safetensors header size")
        payload = file.read(length)
        if len(payload) != length:
            raise ValueError("Truncated safetensors header")
    header = json.loads(payload)
    if not isinstance(header, dict):
        raise ValueError("Invalid safetensors header")
    metadata = header.pop("__metadata__", {})
    if not isinstance(metadata, dict) or not all(isinstance(v, str) for v in metadata.values()):
        raise ValueError("Invalid safetensors metadata or missing tensors")
    _check_tensors(header, path.stat().st_size - 8 - length)
    return path, kind, metadata
