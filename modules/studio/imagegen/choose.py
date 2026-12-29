"""Choose a model, compatible assets and generation settings."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .registry import (
    DEFAULT_WEIGHT,
    MAX_STACK,
    MAX_TOOLS,
    STACK_BUDGET,
    Entry,
    Registry,
    compatible,
)

SAFE_KINSHIP = {"родная", "часто", "обычно"}

def is_caption(trigger: str) -> bool:

    text = str(trigger or "").strip()
    return len(text.split()) > 6 or ". " in text or text.endswith(".")

@dataclass
class Recipe:
    """Record which files to load and the parameters to use for a render."""
    model: str = ""
    model_path: str = ""
    base: str = ""
    loras: list[tuple[str, float]] = field(default_factory=list)
    steps: int = 0
    cfg: float = 0.0
    sampler: str = ""
    scheduler: str = ""
    size: tuple[int, int] = (1024, 1024)
    triggers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    files: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        parts = [f"{self.model} [{self.base}]",
                 f"{self.steps} шагов, CFG {self.cfg}"]
        if self.sampler:
            parts.append(self.sampler + (f"/{self.scheduler}"
                                         if self.scheduler else ""))
        parts.append(f"{self.size[0]}×{self.size[1]}")
        if self.loras:
            parts.append("LoRA: " + ", ".join(f"{n} {w}" for n, w in self.loras))
        if self.triggers:
            parts.append("в промпт добавь: " + ", ".join(self.triggers))
        return " · ".join(parts)

def catalogue(registry: Registry, allow_nsfw: bool = True,
              budget: int = 1800) -> str:

    lines: list[str] = []
    used = 0
    for entry in registry.models():
        if entry.nsfw and not allow_nsfw:
            continue
        setup = (f"{entry.steps} шагов, CFG {entry.cfg}"
                 if entry.steps else "числа неизвестны")
        purpose = entry.purpose()
        line = f"- {entry.title or entry.name} [{entry.base or '?'}] — {setup}"
        if entry.prompt_style and entry.prompt_style != "unknown":
            line += f"; промпт: {entry.prompt_style}"
        if purpose:
            line += f"; под: {purpose}"
        if used + len(line) > budget:
            lines.append(f"- …ещё {len(registry.models()) - len(lines)}")
            break
        lines.append(line)
        used += len(line)
    return "\n".join(lines)

BASE_SUFFIX_RX = re.compile(r"\s*\[[^\]]*\]\s*$")
WORD_RX = re.compile(r"[a-z0-9]+")

def _words(text: str) -> list[str]:

    return WORD_RX.findall(str(text).lower())

def _titles(entry: Entry) -> list[str]:

    title = (entry.title or "").lower().strip()
    if not title:
        return []
    parts = [p.strip() for p in title.split("/") if p.strip()]
    return [title] + [p for p in parts if p != title]

def _score(entry: Entry, needle: str) -> int:

    titles = _titles(entry)
    filename = entry.name.lower()
    stem = filename.split(".")[0]

    if needle in (filename, stem) or needle in titles:
        return 100
    title_words = _words(titles[0] if titles else "")
    needle_words = _words(needle)
    if not needle_words:
        return 0

    haystack_words = set(title_words) | set(_words(f"{filename} {entry.version}"))
    if not all(w in haystack_words for w in needle_words):

        if not any(needle in t for t in titles):
            return 0

    if any(t.startswith(needle) for t in titles):
        return 90
    if all(w in title_words for w in needle_words):
        return 80
    if any(needle in t for t in titles):
        return 70
    if all(w in _words(filename) for w in needle_words):
        return 50
    if needle in filename:
        return 30
    return 10

def _find(registry: Registry, name: str, kinds: tuple[str, ...]) -> Entry | None:

    needle = BASE_SUFFIX_RX.sub("", name.strip()).strip().lower()
    if not needle:
        return None
    pool = [e for e in registry.present() if e.kind in kinds]
    best: Entry | None = None
    best_score = 0
    for entry in pool:
        score = _score(entry, needle)
        if score <= 0:
            continue

        if score > best_score or (score == best_score and best is not None
                                  and len(entry.name) < len(best.name)):
            best, best_score = entry, score
    return best

def _fit_weights(count: int) -> list[float]:

    if count <= 0:
        return []
    weights = [DEFAULT_WEIGHT] * count
    total = sum(weights)
    if total > STACK_BUDGET:
        scale = STACK_BUDGET / total
        weights = [round(w * scale, 2) for w in weights]
    return weights

def flow_shift_for(base: str) -> float:

    name = str(base or "").strip().lower()
    if "qwen" in name:
        return 3.1
    if "flux" in name or "krea" in name:
        return 3.0
    if "sd3" in name or "aura" in name:
        return 3.0
    return 0.0

def _best_size(entry) -> tuple[int, int]:

    from .qwen21 import BASE
    cap = 2048**2 if getattr(entry, "base", "") == BASE else 1_800_000
    sizes = [(int(s[0]), int(s[1])) for s in (entry.sizes or [])
             if len(s) == 2]
    fit = [s for s in sizes if s[0] * s[1] <= cap]
    if fit:
        best = max(fit, key=lambda wh: wh[0] * wh[1])
    elif sizes:

        best = _scaled(sizes[0], FLOOR_AREA)
    else:
        return (1024, 1024)
    if _needs_floor(getattr(entry, "base", "")) and \
            best[0] * best[1] < 0.9 * FLOOR_AREA:
        best = _scaled(best, FLOOR_AREA)
    return best

FLOOR_AREA = 1024 * 1024
FLOOR_FAMILIES = ("krea", "qwen", "flux", "anima", "sdxl", "illustrious",
                  "pony", "noob")

def _needs_floor(base: str) -> bool:
    name = str(base or "").lower()
    return any(key in name for key in FLOOR_FAMILIES)

def _scaled(size: tuple[int, int], area: int) -> tuple[int, int]:
    """Preserve aspect ratio at a target area with sides divisible by 64."""
    w, h = size
    k = (area / float(w * h)) ** 0.5
    return (max(64, round(w * k / 64) * 64), max(64, round(h * k / 64) * 64))

_WEIGHT = re.compile(r"^(.*?):\s*(-?\d+(?:\.\d+)?)\s*$")

def weight_of(raw: str) -> tuple[str, float | None]:
    """Parse an optional weight between -2 and 2, returning None if omitted."""
    got = _WEIGHT.match(str(raw or "").strip())
    if not got:
        return str(raw or "").strip(), None
    return got.group(1).strip(), max(-2.0, min(2.0, float(got.group(2))))

def split_loras(raw: str, registry: Registry) -> list[str]:

    known = {str(n).strip().lower() for e in registry.entries or [] if e.kind == "loras"
             for n in (e.name, e.title) if n}
    parts = str(raw or "").split(",")
    out: list[str] = []
    i = 0
    while i < len(parts):
        for j in range(i, len(parts)):
            whole = ",".join(parts[i:j + 1]).strip()
            name, weight = weight_of(whole)
            if weight is not None or name.lower() in known:
                out.append(whole)
                i = j + 1
                break
        else:
            if parts[i].strip():
                out.append(parts[i].strip())
            i += 1
    return out

def plan(registry: Registry, model: str, loras: list[str] | None = None,
         allow_nsfw: bool = True, size: tuple[int, int] | None = None) -> Recipe:

    recipe = Recipe()
    entry = _find(registry, model, ("checkpoints", "diffusion_models"))
    if entry is None:
        recipe.warnings.append(f"нет модели «{model}» — посмотри каталог")
        return recipe
    if entry.nsfw and not allow_nsfw:
        recipe.warnings.append(f"модель «{entry.title or entry.name}» "
                               f"недоступна в этом разговоре")
        return recipe

    recipe.model = entry.title or entry.name
    recipe.model_path = entry.path
    recipe.base = entry.base
    recipe.steps = entry.steps or 25
    recipe.cfg = entry.cfg if entry.cfg is not None else 5.0
    recipe.sampler = entry.sampler
    recipe.scheduler = entry.scheduler

    recipe.size = ((int(size[0]), int(size[1])) if size
                   else _best_size(entry))
    if not entry.steps:
        recipe.warnings.append("числа для этой модели неизвестны, взяты общие")

    chosen: list[Entry] = []
    wanted: dict[int, float] = {}
    tools: list[tuple[Entry, float]] = []
    used: set[tuple[str, str]] = set()
    for raw in (loras or []):

        name, want = weight_of(raw)
        found = _find(registry, name, ("loras",))
        if found is None:
            recipe.warnings.append(f"нет LoRA «{name}»")
            continue
        if not Path(found.path).exists():

            recipe.warnings.append(
                f"LoRA «{found.title or found.name}» не найдена на диске — "
                f"рисую без неё и без её триггеров")
            continue
        if found.nsfw and not allow_nsfw:
            recipe.warnings.append(f"LoRA «{found.title or found.name}» "
                                   f"недоступна в этом разговоре")
            continue
        fit = compatible(found.base, entry.base)
        if fit == "нет":
            recipe.warnings.append(
                f"«{found.title or found.name}» под {found.base}, а модель "
                f"на {entry.base} — не встанет, пропускаю")
            continue
        if fit not in SAFE_KINSHIP:
            recipe.warnings.append(
                f"«{found.title or found.name}» под {found.base} на "
                f"{entry.base} — {fit}, может не сработать")

        identity = (("sha256", found.sha256.lower()) if found.sha256
                    else ("path", os.path.realpath(found.path)))
        if identity in used:
            recipe.warnings.append(f"«{found.title or found.name}» — повтор того же файла, не накладываю дважды")
            continue
        used.add(identity)
        if found.is_tool():

            if len(tools) >= MAX_TOOLS:
                recipe.warnings.append(f"больше {MAX_TOOLS} слайдеров разом — "
                                       f"«{found.title or found.name}» не беру")
            else:
                tools.append((found, want if want is not None else 1.0))
            continue
        if len(chosen) >= MAX_STACK:
            recipe.warnings.append(
                f"предел набора — {MAX_STACK} стилевых LoRA; "
                f"«{found.title or found.name}» не беру")
            continue
        if want is not None:
            wanted[len(chosen)] = want
        chosen.append(found)

    weights = _fit_weights(len(chosen))
    selected = chosen + [e for e, _ in tools]

    titles = [e.title or e.name for e in selected]
    keys = [e.name if titles.count(t) > 1 else t for e, t in zip(selected, titles, strict=True)]
    keys = [e.path if keys.count(k) > 1 else k for e, k in zip(selected, keys, strict=True)]
    recipe.loras = [(key, wanted.get(i, w))
                    for i, (key, w) in enumerate(zip(keys[:len(chosen)], weights, strict=True))]
    recipe.loras += [(key, w) for key, (_e, w) in zip(keys[len(chosen):], tools, strict=True)]
    recipe.files = {key: e.path for key, e in zip(keys, selected, strict=True)}

    seen: set[str] = set()
    for source in chosen + [e for e, _ in tools]:
        captions = [w for w in source.triggers if is_caption(w)]
        if captions:

            recipe.warnings.append(
                f"у «{source.title or source.name}» триггеры — готовые описания "
                f"({len(captions)}), в промпт их не подмешиваю: впиши нужное сам")
        for word in source.triggers:
            if word not in seen and not is_caption(word):
                seen.add(word)
                recipe.triggers.append(word)
    for source in chosen:
        if not source.triggers:
            recipe.warnings.append(
                f"у «{source.title or source.name}» неизвестны триггерные "
                f"слова — без них она может не проявиться")
    return recipe
