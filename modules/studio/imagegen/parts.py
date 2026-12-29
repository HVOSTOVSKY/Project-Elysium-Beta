"""Identify the components present in a model file and those still needed."""
from __future__ import annotations

import json
import logging
import struct
from pathlib import Path

from ely.core import quiet
from ely.core.image_checkpoint import components as components

_log = logging.getLogger("ely.imagegen.parts")

def tensor_names(path: str | Path, header_cap: int = 200 * 1024 * 1024) -> list[str]:
    """Read tensor names from the header without loading all the weights."""
    try:
        with Path(path).open("rb") as handle:
            length = struct.unpack("<Q", handle.read(8))[0]
            if length <= 0 or length > header_cap:
                return []
            raw = handle.read(length)
            if len(raw) != length:
                return []
            head = json.loads(raw)
            if not isinstance(head, dict):
                return []
    except Exception as fault:
        quiet.warn(_log, "parts.tensor_names: %s", fault)
        return []
    return [k for k in head if k != "__metadata__"]

FAMILY_PARTS: dict[str, dict] = {
    "Anima": {
        "vae": "qwenimagevae",
        "text": "miaomiaoHarem_anima13_txt",

        "text_alt": "qwen35_4b",
        "note": "qwen35_4b требует особой ноды кодирования под Anima",
    },
    "Qwen": {
        "vae": "qwenimagevae",
        "text": "qwenImage_qwen25Vl7bFp8Scaled",
    },
    "Krea 2": {
        "vae": "qwenimagevae",
        "text": "qwen3VL4BAbliteratedComfyui_v10",
    },
    "Flux.2 Klein 9B": {

        "vae": "diffusion_pytorch_model",
        "text": "uncensoredQwen38BLLMFor_uncensoredINT8",

        "unsupported": ("энкодер Qwen3-8B в INT8 ComfyUI разворачивает во "
                        "float32 (~32 ГБ) — картинка идёт часами; нужен "
                        "энкодер Qwen3-8B в fp8 или bf16"),
    },

    "MOSS Image": {
        "vae": "flux2-vae",
        "text": "qwen3.5_9b",
        "comfy_min": "0.42.0",
    },

    "Flux.1 D": {"unsupported": "нужен двойной CLIP, сборка не отлажена"},
}

PART_SOURCES: dict[str, dict] = {
    "qwenimagevae": {"version": 3080418, "file": 2959656, "gb": 0.24,
                     "name": "qwenimagevae_v10.safetensors"},
    "miaomiaoHarem_anima13_txt": {"version": 2698710, "file": 2584763, "gb": 1.11,
                                  "name": "miaomiaoHarem_anima13_txt.safetensors"},
    "qwenImage_qwen25Vl7bFp8Scaled": {"version": 2089462, "file": 1985224, "gb": 8.74,
                                      "name": "qwenImage_qwen25Vl7bFp8Scaled.safetensors"},
    "qwen3VL4BAbliteratedComfyui_v10": {"version": 3070870, "file": 2949789, "gb": 8.27,
                                        "name": "qwen3VL4BAbliteratedComfyui_v10.safetensors"},
    "qwen3.5_9b": {"version": 3409868, "file": 3301910, "gb": 9.08,
                   "name": "qwen3.5_9b_int8_convrot.safetensors"},
}

_FAMILY_TAILS = ("Turbo", "Base", "Distilled", "Lightning")

def family(base: str) -> str:
    """Normalize Civitai base families while retaining unknown names."""
    base = str(base or "").strip()
    head, _, tail = base.rpartition(" ")
    if head in FAMILY_PARTS and tail in _FAMILY_TAILS:
        return head
    return base

NEEDS_WORKFLOW: dict[str, str] = {
    "bigasp25": ("автор пишет: «не обычная SDXL, скорее всего работает только "
                 "в ComfyUI, нужен особый граф и вторая модель V1 Low». "
                 "Проверено: при любых числах выходит шум"),
}

def workflow_only(filename: str) -> str:
    """Explain why a single render call cannot use this model, if applicable."""
    lowered = str(filename).lower()
    for key, reason in NEEDS_WORKFLOW.items():
        if key in lowered:
            return reason
    return ""

def missing_parts(base: str, inside: set[str]) -> list[str]:
    """List missing components by their display names."""
    if "diffusion" not in inside:
        return []
    recipe = FAMILY_PARTS.get(family(base)) or {}
    if recipe.get("unsupported"):
        return [f"не поддерживается: {recipe['unsupported']}"]
    lack = []
    if "vae" not in inside:
        lack.append(f"VAE ({recipe.get('vae', 'какой — неизвестно')})")
    if "text" not in inside:
        lack.append(f"текстовый энкодер ({recipe.get('text', 'какой — неизвестно')})")
    return lack

def describe(inside: set[str], base: str) -> str:
    """Summarize whether the catalog entry requires separate files."""
    if "diffusion" not in inside:
        return "часть, не модель"
    lack = missing_parts(base, inside)
    if not lack:
        return "всё в одном"
    return "нужны: " + ", ".join(lack)
