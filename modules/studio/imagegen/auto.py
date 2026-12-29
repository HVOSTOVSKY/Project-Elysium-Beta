"""Select models and LoRAs for an image request."""
from __future__ import annotations

import re
from pathlib import Path

from .budget import ram_available
from .purpose import by_experience, rejected

WANTS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("пиксел", "pixel", "8-бит", "8 bit", "спрайт"),
     ("pixel art", "pixelart", "pixel", "sprite")),
    (("аниме", "anime", "манга", "тян", "чиби"),
     ("anime", "manga", "chibi", "illustrious")),

    (("фурр", "фури", "furry", "антропоморф", "зверолюд", "анимал",
      "волчиц", "kemono", "anthro"),
     ("furry", "anthro", "kemono")),
    (("фото", "photo", "реалист", "realistic", "портрет"),
     ("photorealistic", "realistic", "photography", "portrait")),
    (("гравюр", "engraving", "штрих", "офорт", "тушь"),
     ("lineart", "monochrome", "sketch", "ink")),
    (("акварел", "watercolour", "watercolor", "гуашь", "живопис"),
     ("watercolor", "painting", "traditional media")),
    (("киберпанк", "cyberpunk", "неон", "sci-fi", "фантаст"),
     ("cyberpunk", "sci-fi", "scifi", "futuristic")),
    (("фэнтези", "fantasy", "эльф", "дракон", "маг"),
     ("fantasy", "dnd", "magic")),
    (("лого", "logo", "иконк", "icon", "плоск", "flat"),
     ("logo", "icon", "flat design", "vector")),
    (("3d", "рендер", "render", "блендер"),
     ("3d", "render", "blender")),

    (("мультяш", "мультик", "cartoon", "toon", "комикс", "comic"),
     ("cartoon", "toon", "comic", "anime")),
    (("попр", "исправ", "измен", "переделай", "edit", "inpaint"),
     ("edit", "правка")),
    (("пейзаж", "landscape", "природ", "лес", "гор", "море", "закат"),
     ("landscape", "scenery", "environment")),
    (("быстр", "набросок", "черновик", "quick", "draft"),
     ("fast",)),
    (("стиль", "стилиз", "style", "artstyle"),
     ("style", "artistic")),
)

def wanted_tags(prompt: str) -> set[str]:

    low = str(prompt or "").lower()
    out: set[str] = set()
    for words, tags in WANTS:
        if any(re.search(rf"(?<![\w]){re.escape(word)}", low)
               for word in words):
            out.update(tags)
    return out

FROM_TEXT: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("image edit", "image-edit", "editing", "inpaint", "instruct"),
     ("edit", "правка")),
    (("photoreal", "photo-real", "realistic", "photography", "cinematic"),
     ("photorealistic", "realistic")),
    (("anime", "manga", "danbooru", "waifu"), ("anime",)),
    (("furry", "anthro", "kemono", "fursona"), ("furry", "anthro")),
    (("pixel art", "pixel-art", "low poly", "lowpoly"), ("pixel art",)),
    (("3d render", "3dcg", "blender", "octane"), ("3d",)),
    (("cartoon", "toon", "comic"), ("cartoon",)),
    (("watercolor", "oil paint", "sketch", "painterly", "artstyle",
      "art style"), ("artistic", "style")),
    (("turbo", "lightning", "distilled", "few-step", "4-step", "8 steps"),
     ("fast",)),
    (("nsfw", "porn", "hentai", "explicit"), ("nsfw",)),
    (("landscape", "scenery", "environment"), ("landscape",)),
    (("portrait", "face", "character design"), ("portrait",)),
)

def _tags(entry) -> set[str]:

    found = {t.lower() for t in (entry.tags or [])}
    text = " ".join(str(x or "") for x in (
        entry.title, entry.name, entry.about, entry.prompt_note)).lower()
    for words, tags in FROM_TEXT:
        if any(word in text for word in words):
            found.update(tags)

    steps = int(getattr(entry, "steps", 0) or 0)
    if 0 < steps <= 12:
        found.add("fast")
    experience, _ = by_experience(entry.name)
    return found | experience

def _text(entry) -> str:
    """Collect an entry's tags, title and author description."""
    return " ".join(str(x or "") for x in (
        entry.title, entry.name, entry.about, entry.prompt_note,
        " ".join(entry.tags or []))).lower()

def score(entry, wants: set[str], prompt: str) -> float:

    if not wants:
        return 0.0
    own_ones = {t.lower() for t in (entry.tags or [])}
    derived = _tags(entry) - own_ones
    direct = len(wants & own_ones)
    indirect = len(wants & derived)
    if direct:
        return 2.0 + direct + 0.5 * indirect
    if indirect:
        return 1.5 + indirect

    text = _text(entry)
    return 1.0 if any(w in text for w in wants) else 0.0

def fits(entry, free_gb: float) -> bool:

    size = float(getattr(entry, "size_gb", 0) or 0)
    if not size or free_gb <= 0:
        return True
    return size + 1.0 <= free_gb

def free_ram_gb() -> float:
    """Report available memory or zero if the system cannot provide a reading."""
    return ram_available()

def shmem_gb() -> float:
    """Read shared memory in GB from Shmem in /proc/meminfo."""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("Shmem:"):
                return int(line.split()[1]) / (1024 ** 2)
    except (OSError, ValueError):
        pass
    return 0.0

def pick_model(registry, prompt: str, allow_nsfw: bool = True,
               free_gb: float | None = None, freeing_gb: float = 0.0,
               among: list | None = None):

    best, best_score = None, 0.0
    wants = wanted_tags(prompt)
    free = (free_ram_gb() if free_gb is None else free_gb) + max(0.0, freeing_gb)
    skipped = []

    for entry in (among if among is not None else registry.models()):
        if entry.nsfw and not allow_nsfw:
            continue

        if rejected(entry.name):
            continue
        value = score(entry, wants, prompt)
        if value <= 0 and among is None:
            continue
        if not fits(entry, free):

            skipped.append(entry)
            continue

        value += 0.1 if entry.steps else 0.0
        if best is None or value > best_score:
            best, best_score = entry, value
    if among is not None:
        return best
    if best is None and skipped:
        return None
    return best if best_score >= 2.0 else None

def general_fitting(registry, free_gb: float, allow_nsfw: bool = True):

    usable = [entry for entry in registry.models()
              if (allow_nsfw or not entry.nsfw) and fits(entry, free_gb)]
    if not usable:
        return None

    usable.sort(key=lambda e: (float(getattr(e, "size_gb", 0) or 0),
                               1 if e.steps else 0), reverse=True)
    return usable[0]

GENERIC_WANTS = {"style", "artistic", "anime", "manga", "girls", "illustrious",
                 "cartoon", "toon", "comic"}

def pick_loras(registry, model, prompt: str, limit: int = 2,
               allow_nsfw: bool = True, adult: bool = False) -> list[str]:

    wants = wanted_tags(prompt) - GENERIC_WANTS
    if not wants or model is None:
        return []
    ranked = []
    for entry in registry.loras():
        if entry.nsfw and not (allow_nsfw and adult):
            continue

        if entry.name.lower().startswith("moss_image_"):
            continue
        if entry.base and model.base and entry.base != model.base:
            continue
        value = score(entry, wants, prompt)
        if value >= 2.0:
            ranked.append((value, entry.title or entry.name))
    ranked.sort(key=lambda pair: -pair[0])
    return [name for _v, name in ranked[:max(0, limit)]]
