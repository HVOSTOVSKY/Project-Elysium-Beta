"""Use Qwen Image 2.1 in Imagine and keep heavy imports inside its worker."""
from __future__ import annotations

import importlib
from pathlib import Path

BASE = "Qwen Image 2.1 Turbo · Sakura"
MODEL = "Sakura-Image-2.1-Turbo-Q4_K_M-3.77GiB.gguf"
OLD = "qwen-image-2.1-UC-Q4_K_M.gguf"

SIGMAS = (1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0.0)
TEXT = "Sakura-TextEncoder-Qwen3VL-8B-Uncensored-bf16.safetensors"
VAE = "qwen_image_2.1_vae_bf16.safetensors"

def register(registry, roots):
    """Keep the local model registered when the Civitai scanner only reports safetensors files."""
    from .registry import Entry

    for root in roots:
        path = Path(root) / "diffusion_models" / MODEL
        if not path.is_file():
            continue
        registry.entries[:] = [e for e in registry.entries if e.name not in (OLD, MODEL)]
        registry.entries.append(Entry(
            path=str(path), name=MODEL, title=BASE, base=BASE, kind="diffusion_models",
            size_gb=round(path.stat().st_size / 2**30, 2), steps=8, cfg=1.0,
            sampler="euler", scheduler="simple", sizes=[[2048, 2048]],
            prompt_style="natural", version="Q4_K_M", nsfw=True,
            about="8 шагов · генерация 2K и правка по инструкции с 1–10 фото."))
        return

def parts(path, comfy_root):
    path = Path(path)
    if path.name != MODEL:
        return {}, f"Для {BASE} нужен {MODEL}"
    root = path.parent.parent
    files = {"text": root / "text_encoders" / TEXT, "vae": root / "vae" / VAE}
    for file in [*files.values(), Path(comfy_root) / "custom_nodes/ComfyUI-GGUF/nodes.py"]:
        if not file.is_file():
            return {}, f"{BASE}: отсутствует {file}"
    with path.open("rb") as stream:
        if stream.read(4) != b"GGUF":
            return {}, f"Повреждён заголовок {MODEL}"
    return {"whole": False, **{key: str(file) for key, file in files.items()}}, ""

def encode(clip, request, vae):
    import torch
    from comfy_extras.nodes_qwen import TextEncodeQwenImage21

    from .reference import load_image

    images = {}
    if request.edit:
        if not request.reference:
            raise ValueError("Для правки Qwen Image 2.1 выбери исходник")
        paths = request.references or [request.reference]
        if not 1 <= len(paths) <= 10:
            raise ValueError("Qwen принимает от 1 до 10 фотографий")
        for index, path in enumerate(paths, 1):
            images[f"image_{index}"] = load_image(path, spec_step=1, max_side=3072)

    with torch.inference_mode():
        result = TextEncodeQwenImage21.execute(
            clip, request.prompt, request.negative, vae=vae, images=images,
            resolution=round((request.width * request.height) ** 0.5))
    if images:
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
