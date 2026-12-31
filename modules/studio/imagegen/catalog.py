"""List, inspect, search and rebuild the model and LoRA catalog."""

from __future__ import annotations

import logging
import threading
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from ely.kernel import Risk, tool

from .choose import catalogue, plan, split_loras
from .civitai import CivitaiMixin
from .paths import library_paths
from .registry import UNKNOWN_BASES, Entry, Registry
from .studio import StudioMixin

if TYPE_CHECKING:
    from .scan import Scanner

SLIDER_HOWTO = ("Слайдер — LoRA-инструмент, а не стиль: вес со ЗНАКОМ задаёт "
                "направление и силу (плюс — в сторону названия, минус — в обратную: "
                "«weight slider» на −1.5 — худее, на +1.5 — полнее). Обычно −2…+2, "
                "начинай с ±1. Триггер не нужен, в промпте свойство не описывай — "
                "его двигает слайдер. Пиши в loras как «имя:-1.5»; к трём стилевым "
                "LoRA можно добавить до трёх слайдеров.")

_scan_lock = threading.Lock()

def _order_duplicates(entries: list[Entry], roots: tuple[Path, ...]) -> None:
    """Resolve equal filenames in library order without moving unrelated entries."""
    positions: dict[tuple[str, str], list[int]] = {}
    for index, entry in enumerate(entries):
        kind = "model" if entry.kind in ("checkpoints", "diffusion_models") else entry.kind
        positions.setdefault((kind, entry.name.casefold()), []).append(index)

    def rank(entry: Entry):
        path = Path(entry.path)
        for index, root in enumerate(roots):
            if path.is_relative_to(root / entry.kind):
                return index, len(path.parts), str(path)
        return len(roots), 0, ""

    for indices in positions.values():
        if len(indices) > 1:
            ordered = sorted((entries[i] for i in indices), key=rank)
            for index, entry in zip(indices, ordered, strict=True):
                entries[index] = entry


def _infer_missing_bases(registry: Registry, scanner: Scanner) -> None:
    """Classify local weights without changing the selection or library order."""
    from .scan import _version

    # A limited scan visits directories even when some replacements are pending.
    # Use the journal if the optional hash cache was cleared since the last scan.
    known = None
    probe = Registry(registry.path)
    for entry in registry.entries:
        if entry.kind not in ("checkpoints", "diffusion_models") or entry.base not in UNKNOWN_BASES:
            continue
        path = Path(entry.path)
        if (path.suffix.lower() != ".safetensors" or path.name != entry.name or ".." in path.parts
                or not any(path.is_relative_to(root / entry.kind) for root in scanner.roots)):
            continue
        try:
            before = _version(path)
            if entry.sha256:
                cached = scanner.cache.get(entry.path)
                if isinstance(cached, dict) and cached.get("sha256") == entry.sha256:
                    if cached.get("version") != before:
                        continue
                else:
                    if known is None:
                        known = scanner._known("files.jsonl", "path")
                    if (entry.path, before) not in known:
                        continue
            # include_checkpoint promotes an explicit selection among namesakes.
            # Probe a copy so a changed file cannot update the original row.
            candidate = replace(entry)
            probe.entries = [candidate]
            probe.include_checkpoint(scanner.roots, path)
            if _version(path) == before:
                entry.base, entry.gaps = candidate.base, candidate.gaps
        except (ValueError, OSError, RuntimeError):
            continue


class CatalogMixin(CivitaiMixin, StudioMixin):

    dir: Path
    log: logging.Logger
    registry: Registry
    _requested_checkpoint: str = ""
    default_checkpoint: str = ""

    if TYPE_CHECKING:
        def _allow_nsfw(self, scope: str = "") -> bool: ...
        def _scope(self) -> str: ...
        def _roots(self) -> list[str]: ...

    @tool("Inspect registered image models and compatible LoRAs. Use their exact identifiers.")
    def image_registry(self, model: str = "", loras: str = "",
                       query: str = "") -> str:
        allow = self._allow_nsfw(self._scope())
        if not self.registry.entries:
            return ("реестр пуст. Собрать: ely images scan "
                    "(читает файлы с диска и спрашивает CivitAI)")

        if query and not model:
            return self._search(query, allow)
        if not model:
            head = ("Чем можно рисовать. Выбирай по строке «под» и по числам; "
                    "потом позови этот же инструмент с model=… за подробностями.\n")
            return head + catalogue(self.registry, allow_nsfw=allow)

        if not loras:
            return self._about(model, allow)

        names = split_loras(loras, self.registry)
        recipe = plan(self.registry, model, names, allow_nsfw=allow)
        if not recipe.model:
            return "\n".join(recipe.warnings) or "не собралось"
        out = [recipe.summary()]
        if recipe.warnings:
            out.append("Оговорки: " + "; ".join(recipe.warnings))
        return "\n".join(out)

    def _about(self, name: str, allow: bool) -> str:
        """Describe a model's settings, author notes and compatible assets."""
        from .choose import _find
        entry = _find(self.registry, name, ("checkpoints", "diffusion_models"))
        if entry is None:
            entry = _find(self.registry, name, ("loras",))
        if entry is None:
            return f"нет такого в реестре: «{name}». Посмотри каталог без аргументов."
        if entry.nsfw and not allow:
            return "это недоступно в текущем разговоре"

        rows = [f"{entry.title or entry.name} [{entry.base or 'база неизвестна'}]"]
        if entry.steps:
            rows.append(f"Числа с CivitAI по {entry.samples} примерам: "
                        f"{entry.steps} шагов, CFG {entry.cfg}, "
                        f"{entry.sampler or 'сэмплер не указан'}"
                        + (f"/{entry.scheduler}" if entry.scheduler else "")
                        + (f", {entry.sizes[0][0]}×{entry.sizes[0][1]}"
                           if entry.sizes else ""))
        if entry.purpose():
            rows.append(f"Метки автора: {entry.purpose()}")
        if entry.prompt_style and entry.prompt_style != "unknown":
            from .prompting import rules_for
            rows.append(f"Промпт: {entry.prompt_style} — {entry.prompt_note}")
            rows.append(rules_for(entry.prompt_style, entry.base))
            if entry.prompt_sample:
                rows.append(f"Так пишет автор: {entry.prompt_sample}")
        if entry.about:
            rows.append(f"Автор пишет: {entry.about}")
        if entry.is_tool():
            rows.append(SLIDER_HOWTO)
        if entry.triggers:
            rows.append(f"Триггеры: {', '.join(entry.triggers)}")
        if entry.gaps:
            rows.append(f"Неизвестно: {', '.join(entry.gaps)}")

        if entry.kind != "loras":
            every = self.registry.loras(base=entry.base, allow_nsfw=allow)
            fitting = [e for e in every if not e.is_tool()]
            tools = [e for e in every if e.is_tool()]
            if fitting:
                names = ", ".join((e.title or e.name) for e in fitting[:8])
                rows.append(f"Подходящих LoRA: {len(fitting)}. Например: {names}")
            else:
                rows.append("Подходящих LoRA под эту базу нет.")
            if tools:
                rows.append("Слайдеры и инструменты (вес со знаком, см. ниже): "
                            + ", ".join((e.title or e.name) for e in tools[:10]))
                rows.append(SLIDER_HOWTO)
        return "\n".join(rows)

    def _search(self, query: str, allow: bool) -> str:

        words = [w for w in query.lower().split() if len(w) > 2]
        if not words:
            return "пустой запрос"

        scored: list[tuple[int, Entry]] = []
        for entry in self.registry.entries:
            if entry.nsfw and not allow:
                continue
            hay = " ".join([entry.title or "", entry.name, entry.base,
                            " ".join(entry.tags), entry.about]).lower()
            score = sum(1 for w in words if w in hay)
            if score:
                scored.append((score, entry))
        if not scored:
            return (f"по «{query}» ничего не нашлось. Посмотри каталог без "
                    f"аргументов — там всё, что есть.")
        scored.sort(key=lambda pair: -pair[0])
        rows = [f"Нашлось по «{query}» (совпадение слов, не смысла — "
                f"выбирай сама):"]
        for _score, entry in scored[:6]:
            kind = "LoRA" if entry.kind == "loras" else "модель"
            rows.append(f"- {entry.title or entry.name} ({kind}, "
                        f"{entry.base or '?'})"
                        + (f" — {entry.purpose()}" if entry.purpose() else ""))
        return "\n".join(rows)

    def rebuild(self) -> int:
        """Rebuild the registry from local metadata without downloading files."""
        with _scan_lock:
            return self._publish_registry()

    def _arrange_registry(self, registry: Registry, scanned: tuple[Path, ...] = ()) -> str:
        roots = library_paths(self._roots())
        _order_duplicates(registry.entries, roots or scanned)
        if self._requested_checkpoint:
            try:
                return registry.include_checkpoint(roots, self._requested_checkpoint)
            except (OSError, ValueError, RuntimeError) as error:
                self.log.warning("Could not register the configured checkpoint: %s", error)
        return ""

    def _publish_registry(self, scanner: Scanner | None = None) -> int:
        from . import qwen21
        from .scan import Scanner

        folders = scanner.scanned_dirs if scanner is not None else None
        scanned = scanner.roots if scanner is not None else ()

        raw = self.dir / "raw"
        fresh = Registry(self.registry.path)
        fresh.build_from_raw(
            raw / "files.jsonl", raw / "civitai-models.jsonl",
            raw / "civitai-loras.jsonl", cards=raw / "cards.jsonl")
        if folders is not None:
            # A partial scan cannot restore old metadata for an unvisited library.
            fresh.entries = [e for e in fresh.entries if Path(e.path).parent in folders]
        if fresh.entries:
            _infer_missing_bases(fresh, scanner or Scanner(self.dir.parent, self._roots()))
        if folders is not None:
            known = {entry.path for entry in fresh.entries}
            fresh.entries.extend(entry for entry in self.registry.entries if entry.path not in known)
        qwen21.register(fresh, self._roots())
        if folders is not None:
            fresh.forget_missing({p for p in folders if p.is_dir()}, save=False)
        checkpoint = self._arrange_registry(fresh, scanned)
        if fresh.entries or folders is not None:
            fresh.save()
            self.registry.entries = fresh.entries
            self.default_checkpoint = checkpoint
        return len(self.registry.entries)

    @tool("Rescan local image assets and refresh registry entries.", risk=Risk.WRITE)
    def imagine_rescan(self, limit: int = 8) -> str:
        return self.rescan(limit=max(0, int(limit or 0)))

    def rescan(self, limit: int = 0, roots: list[str] | None = None) -> str:

        with _scan_lock:
            return self._rescan(limit, roots)

    def _rescan(self, limit: int, roots: list[str] | None) -> str:
        from .scan import Scanner
        where = library_paths(self._roots() if roots is None else roots)
        if not where:
            return ("не задано, где искать модели. Пропиши в ely.toml:\n"
                    "[imagegen]\nroots = [\"/путь/к/ComfyUI/models\"]")
        scanner = Scanner(self.dir.parent, where,
                          on_progress=lambda t: self.log.info("скан: %s", t))
        stats = scanner.scan(limit=limit)
        if not scanner.scanned_dirs:
            return "Папки моделей недоступны. Реестр сохранён без изменений."
        total = self._publish_registry(scanner)
        parts = [f"{k}: {v}" for k, v in stats.items() if v]
        if not parts:
            return f"новых файлов нет, в реестре {total}"
        return f"{', '.join(parts)}; всего в реестре {total}"
