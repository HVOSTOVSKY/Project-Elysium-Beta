"""Reuse studio art direction while respecting chat settings and limits."""

import re
from pathlib import Path

from ely.core.creative import local_art

PALETTES = {
    "dusk": "violet shadows, warm peach edge light, quiet twilight, fine film grain",
    "pulse": "nocturnal teal, electric lime highlights, flowing reflections, syncopated geometry",
    "fracture": "obsidian and vermilion, sharp fractured silhouettes, amber backlight",
}

def direction(title, style, subject, seed, feedback):
    if style not in PALETTES or not subject.strip():
        raise ValueError("Укажи сюжет и стиль")
    correction = " Revision: " + feedback.strip() if feedback.strip() else ""
    return {
        "prompt": f"Square record sleeve for {title}. {subject.strip()}. {PALETTES[style]}. "
        "One focal point in the upper two thirds. Leave the bottom quarter quiet."
        + correction,
        "negative": "watermark, logos, typography, letters, caption, split screen",
        "seed": seed,
        "width": 1024,
        "height": 1024,
    }

def generate(imagegen, comfy, plan, reference=None):
    token = local_art.set(True)
    try:
        art = imagegen._art_request()
        art._asked = imagegen._asked.copy()
        return _render(art, comfy, plan, reference)
    finally:
        local_art.reset(token)

def _render(imagegen, comfy, plan, reference):
    request = plan.copy()
    prompt = request.pop("prompt")
    report = imagegen.image_prompting(prompt, negative=request["negative"])
    prepared, negative = imagegen.prepared_prompt()
    entry = imagegen._prompted.get(imagegen._scope())
    if not prepared or not entry or entry[2] != prompt:
        raise ValueError("Подготовка иллюстрации не удалась. " + str(report)[:120])
    request.update(prompt=prepared, negative=negative or request["negative"])
    if reference:
        result = imagegen.imagine_draw(
            **request, reference=str(reference), denoise=0.43
        )
    else:
        result = comfy.imagine_art(imagegen, **request)
    found = re.search(r"^(?:файл: |MEDIA:)(.+)$", str(result), re.M)
    if not found:
        raise ValueError("Студия не вернула иллюстрацию. " + str(result)[:120])
    path = Path(found.group(1).strip()).resolve(strict=True)
    roots = [imagegen.dir.resolve() / "out"]
    if not reference:
        roots.append(comfy.output_dir.expanduser().resolve())
    if path.suffix.lower() not in {".jpg", ".png", ".jpeg", ".webp"} or not any(
        path.is_relative_to(p) for p in roots
    ):
        raise ValueError("Иллюстрация вне каталога генератора")
    return path
