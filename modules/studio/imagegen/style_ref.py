"""Pass reference images through the text encoder as part of a style prompt."""
from __future__ import annotations

import math
import re

from .paths import ModelRoots

VL_SIDE = 384

WORKS = {"moss"}
STYLE_STRENGTH = 0.02
_MARK = "Picture {}: <|vision_start|><|image_pad|><|vision_end|>"

def family(base: str) -> str:
    """Identify a supported image-aware encoder or return an empty string."""
    low = str(base or "").lower()
    if "moss" in low:
        return "moss"
    if "krea" in low:
        return "krea"
    return ""

def shrink(image, comfy_utils):
    """Limit BHWC references to a pixel area of 384 squared for the encoder."""
    scale = min(1.0, math.sqrt(VL_SIDE * VL_SIDE / (image.shape[1] * image.shape[2])))
    return comfy_utils.common_upscale(
        image.movedim(-1, 1), round(image.shape[2] * scale),
        round(image.shape[1] * scale), "area", "disabled").movedim(1, -1)[:, :, :, :3]

def encode(clip, prompt: str, images: list, base: str, strength: float = 1.0):
    """Condition on the prompt and references or use text alone if none are supplied."""
    import comfy.utils
    kind = family(base)
    if not images or not kind or strength <= 0:
        return clip.encode_from_tokens_scheduled(clip.tokenize(prompt))
    vl = [shrink(image, comfy.utils) for image in images]
    if kind == "moss":

        prompt = "".join(_MARK.format(i + 1) for i in range(len(vl))) + prompt
    tokens = clip.tokenize(prompt, images=vl)
    conditioning = clip.encode_from_tokens_scheduled(tokens)
    if kind == "moss" and strength != 1.0:
        conditioning = _attention_bias(conditioning, tokens, strength)
    return conditioning

def _attention_bias(conditioning, tokens, strength: float):
    """Adjust attention by adding log(strength) to each image token."""
    import comfy.text_encoders.qwen_vl
    import node_helpers
    import torch
    weight = math.log(strength)
    bias: list[float] = []
    for t in next(iter(tokens.values()))[0]:
        if isinstance(t[0], dict):
            _, grid = comfy.text_encoders.qwen_vl.process_qwen2vl_images(t[0]["data"], patch_size=16)
            bias += [weight] * (int(grid[0, 1] * grid[0, 2]) // 4)
        else:
            bias.append(0.0)
    return node_helpers.conditioning_set_values(
        conditioning, {"context_attention_bias": torch.tensor([bias])})

def style_strength(hold_strength: float = 0.0) -> float:

    h = float(hold_strength or 0) or 0.7
    return round(STYLE_STRENGTH * 5 ** ((min(1.0, max(0.1, h)) - 0.7) / 0.3), 5)

def route(request, held: str, reference: str, models_root: ModelRoots) -> str:

    if not reference:
        return ""
    if held == "style" and family(request.base) in WORKS:
        request.style_refs = [reference]
        request.reference, request.hold, request.denoise = "", "", 1.0
        request.style_strength = style_strength(request.hold_strength)
        return "энкодер"
    if held == "structure" and family(request.base) == "moss":
        from . import moss_control
        lora, moge = moss_control.parts(models_root)
        if lora and moge:
            request.loras = [*request.loras, (lora, 1.0)]
            request.moss_control = "mask"
            return "адаптер"
    return ""


def self_portrait(request, studio, scope, source):
    """Choose local identity and lighting samples for the owner's personal MOSS drawings."""
    from ely.core.portrait import STYLE, drawing_request, traits
    from ely.core.scope import current_role

    from .comics.batch import IN_BATCH, SCENE

    if (family(request.base) != "moss" or current_role() != "admin" or IN_BATCH.get() or SCENE.get() is not None
            or request.edit or request.reference or request.references or request.mask or request.hold or request.style_refs):
        return
    description, asked = source, ""
    entry = getattr(studio, "_prompted", {}).get(scope)
    if entry and source and source == entry[1] == studio.prepared_prompt(scope)[0]:
        description = entry[2]
        signature = getattr(studio, "_prompted_recipes", {}).get(scope)
        if signature and len(signature) == 7:
            asked = drawing_request(signature[3])
    if STYLE[0] not in traits(description, asked):
        return
    scene = (description + " " + asked).lower()
    expressive = re.search("улыб|сме[её]|смущ|прищур|ехид|эмоци|laugh|smil|blush|wink|笑|照れ|脸红|眨眼|ウインク", scene)
    sheet = "expressions" if expressive else "design"
    if re.search("микрофон|озвуч|запис[ьи] голос|кино|проектор|microphone|cinema|voiceover|projector|マイク|映画|配音|麦克风|电影", scene):
        lighting = "cinema"
    elif re.search("музык|роял|пиан|закат|наушник|music|piano|sunset|音楽|音乐|ピアノ|钢琴|夕日|夕阳", scene):
        lighting = "music"
    elif re.search("мастерск|инструмент|компьютер|ремонт|дневно|workshop|daylight|repair|工房|修理|工作室|维修", scene):
        lighting = "workshop"
    else:
        lighting = "night"
    folder = studio.dir / "eliza"
    if folder.is_symlink():
        return
    refs = [folder / (name + ".png") for name in (sheet, lighting)]
    request.style_refs = [str(p) for p in refs if not p.is_symlink() and p.is_file()]
    if request.style_refs:
        request.style_strength = style_strength()
        request.prompt += (" Use the references for Eliza's design and brushwork only. "
                           "Keep the requested scene, pose, lighting and character count.")
