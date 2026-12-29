"""Preserve faces in SDXL using the adapter or fall back to latent guidance."""
from __future__ import annotations

import hashlib
import importlib.util
import logging
import sys
import threading
from pathlib import Path

from ely.core import quiet

_log = logging.getLogger("ely.imagegen.ipadapter")

FACE_MODEL = "ip-adapter-plus-face_sdxl_vit-h.safetensors"
CLIP_VISION = "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"
NODE_DIR = "custom_nodes/comfyui_ipadapter_plus"

WEIGHT = 0.75
END_AT = 0.85

_IMPORT_LOCK = threading.RLock()

def files(comfy_root: str) -> tuple[Path, Path, Path]:
    root = Path(comfy_root)
    return (root / "models" / "ipadapter" / FACE_MODEL,
            root / "models" / "clip_vision" / CLIP_VISION,
            root / NODE_DIR)

def available(comfy_root: str) -> bool:
    face, vision, node = files(comfy_root)
    return face.is_file() and vision.is_file() and (node / "__init__.py").is_file()

def is_sdxl(model) -> bool:
    try:
        import comfy.model_base as base
        return isinstance(getattr(model, "model", None),
                          (base.SDXL, base.SDXLRefiner))
    except Exception as fault:                                             # noqa: BLE001
        quiet.warn(_log, "ipadapter.is_sdxl: %s", fault)
        return False

def _node(comfy_root: str):
    """Import IPAdapterPlus as a custom_nodes package to support relative imports."""
    directory = files(comfy_root)[2].resolve()
    suffix = hashlib.sha256(bytes(directory)).hexdigest()
    name = f"_ely_ipadapter_plus_{suffix}"
    with _IMPORT_LOCK:
        if name in sys.modules:
            return importlib.import_module(f"{name}.IPAdapterPlus")
        spec = importlib.util.spec_from_file_location(
            name, directory / "__init__.py",
            submodule_search_locations=[str(directory)])
        if spec is None or spec.loader is None:
            raise ImportError("узел comfyui_ipadapter_plus не найден")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
            return importlib.import_module(f"{name}.IPAdapterPlus")
        except BaseException:
            for key in tuple(sys.modules):
                if key == name or key.startswith(name + "."):
                    sys.modules.pop(key, None)
            raise

def apply(model, image, strength: float, comfy_root: str, say=print):
    """Apply the reference face to SDXL or return None to use latent guidance."""
    if not is_sdxl(model) or not available(comfy_root):
        return None
    try:
        import comfy.clip_vision
        plus = _node(comfy_root)
        face, vision, _node_dir = files(comfy_root)
        adapter = plus.ipadapter_model_loader(str(face))
        encoder = comfy.clip_vision.load(str(vision))
        weight = WEIGHT * (strength / 0.55 if strength > 0 else 1.0)
        weight = max(0.2, min(1.2, weight))
        patched, _face = plus.ipadapter_execute(
            model.clone(), adapter, encoder,
            image=image, weight=weight, weight_type="linear",
            start_at=0.0, end_at=END_AT, embeds_scaling="V only")
        say(f"удержание персонажа: IP-Adapter Plus Face, вес {weight:.2f}")
        return patched
    except Exception as error:                                    # noqa: BLE001
        say(f"IP-Adapter не подключился ({error}) — латентное удержание")
        return None
