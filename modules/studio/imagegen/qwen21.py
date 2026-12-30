"""Use Qwen Image 2.1 in Imagine and keep heavy imports inside its worker."""
from __future__ import annotations

import importlib
import os
from pathlib import Path

from .paths import file_present, library_paths

BASE = "Qwen Image 2.1 Turbo · Sakura"
MODEL = "Sakura-Image-2.1-Turbo-Q4_K_M-3.77GiB.gguf"
OLD = "qwen-image-2.1-UC-Q4_K_M.gguf"

SIGMAS = (1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0.0)
TEXT = "Sakura-TextEncoder-Qwen3VL-8B-Uncensored-bf16.safetensors"
VAE = "qwen_image_2.1_vae_bf16.safetensors"


def _asset(roots: tuple[Path, ...], kind: str, filename: str) -> Path | None:
    """Only use the named component, in library order and then by directory depth."""
    folders = (kind, "clip") if kind == "text_encoders" else (kind,)
    for root in roots:
        for folder in folders:
            base = root / folder
            direct = base / filename
            if file_present(direct):
                return direct
            # Path.rglob and Path.is_file can raise on disconnected drives on Python 3.11.
            matches = (
                Path(parent) / filename
                for parent, _, files in os.walk(base, followlinks=False)
                if filename in files and file_present(Path(parent) / filename)
            )
            found = min(matches, key=lambda file: (len(file.parts), str(file)), default=None)
            if found is not None:
                return found
    return None


def register(registry, roots):
    """Keep the local model registered when the Civitai scanner only reports safetensors files."""
    from .registry import Entry

    path = _asset(library_paths(roots), "diffusion_models", MODEL)
    if path is None:
        return
    try:
        size = path.stat().st_size
    except OSError:
        return
    registry.entries[:] = [e for e in registry.entries if e.name not in (OLD, MODEL)]
    registry.entries.append(Entry(
        path=str(path), name=MODEL, title=BASE, base=BASE, kind="diffusion_models",
        size_gb=round(size / 2**30, 2), steps=8, cfg=1.0,
        sampler="euler", scheduler="simple", sizes=[[2048, 2048]],
        prompt_style="natural", version="Q4_K_M", nsfw=True,
        about="8 шагов · генерация 2K и правка по инструкции с 1–10 фото."))


def parts(path, comfy_root, roots=()):
    path = Path(path)
    if path.name != MODEL:
        return {}, f"Для {BASE} нужен {MODEL}"
    libraries = library_paths(roots)
    files = {}
    for key, kind, name in (("text", "text_encoders", TEXT), ("vae", "vae", VAE)):
        found = _asset(libraries, kind, name)
        if found is None:
            # Older registry entries may point to a self-contained external bundle.
            found = path.parent.parent / kind / name
            if not file_present(found):
                return {}, f"{BASE}: отсутствует {kind}/{name}"
        files[key] = found
    node = Path(comfy_root) / "custom_nodes/ComfyUI-GGUF/nodes.py"
    if not file_present(node):
        return {}, f"{BASE}: отсутствует {node}"
    try:
        with path.open("rb") as stream:
            if stream.read(4) != b"GGUF":
                return {}, f"Повреждён заголовок {MODEL}"
    except OSError as error:
        return {}, f"{BASE}: не удалось прочитать {MODEL} ({error})"
    return {"whole": False, **{key: str(file) for key, file in files.items()}}, ""

def encode(clip, request, vae):
    import torch
    from comfy_extras.nodes_qwen import TextEncodeQwenImage21

    from .reference import load_image

    images = {}
    scene = getattr(request, "style_refs", ()) if not request.edit else ()
    if request.edit or scene:
        if not scene and not request.reference:
            raise ValueError("Для правки Qwen Image 2.1 выбери исходник")
        paths = scene or request.references or [request.reference]
        if not 1 <= len(paths) <= 10:
            raise ValueError("Qwen принимает от 1 до 10 фотографий")
        for index, path in enumerate(paths, 1):
            # ComfyUI derives the latent grid from the first reference. Fit, never stretch.
            fit = {"canvas": (request.width, request.height)} if scene and index == 1 else {}
            images[f"image_{index}"] = load_image(path, spec_step=1, max_side=3072, **fit)

    with torch.inference_mode():
        result = TextEncodeQwenImage21.execute(
            clip, request.prompt, request.negative, vae=vae, images=images,
            resolution=round((request.width * request.height) ** 0.5))
    if images and request.edit:
        request.edit_latent = result[2]["samples"]
        h, w = request.edit_latent.shape[-2:]
        request.width, request.height = w * 16, h * 16
    return result[0], result[1]

def load_model(path):
    import comfy.sd
    from comfy_extras.nodes_qwen import QwenImage21Cache

    gg = importlib.import_module("custom_nodes.ComfyUI-GGUF.nodes")
    state, extra = gg.gguf_sd_loader(path)
    model = comfy.sd.load_diffusion_model_state_dict(
        state, model_options={"custom_operations": gg.GGMLOps()},
        metadata=extra.get("metadata", {}))
    if model is None:
        raise RuntimeError(f"ComfyUI не распознал {MODEL}")
    model = gg.GGUFModelPatcher.clone(model)
    model.patch_on_device = False
    return QwenImage21Cache.execute(model, "auto", "default")[0]
