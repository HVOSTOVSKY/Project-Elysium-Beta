"""Track image models, LoRAs and recommended settings."""
from __future__ import annotations

import json
import logging
import re
import statistics
import tempfile
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

from ely.core import quiet

from .parts import family

_log = logging.getLogger("ely.imagegen.registry")

KINSHIP: dict[str, dict[str, str]] = {
    "Anima": {"Anima": "родная", "Illustrious": "обычно", "Pony": "редко",
              "SDXL 1.0": "редко"},
    "Illustrious": {"Illustrious": "родная", "Anima": "часто",
                    "Pony": "редко", "SDXL 1.0": "редко"},
    "Pony": {"Pony": "родная", "SDXL 1.0": "редко"},
    "SDXL 1.0": {"SDXL 1.0": "родная", "Pony": "редко"},
    "Krea 2": {"Krea 2": "родная"},
    "Qwen": {"Qwen": "родная"},
    "Flux.1 D": {"Flux.1 D": "родная", "Flux.1 S": "редко"},

    "Flux.2 Klein 9B": {"Flux.2 Klein 9B": "родная"},
}

_MISSING_BASE = "неизвестна базовая модель"
UNKNOWN_BASES = {"", "Other", "unknown"}

NOISE_TAGS = {"base model", "model", "tool", "assets", "checkpoint", "lora",
              "fp8", "fp32", "gguf", "48bit", "comfyui", "style"}

DEFAULT_WEIGHT = 0.75

STACK_BUDGET = 1.1

TOOL_TAGS = {"slider", "tool", "detailer", "enhancer"}
MAX_TOOLS = 3

MAX_STACK = 6

@dataclass
class Entry:
    """Store the metadata for a single local file."""
    path: str
    name: str
    kind: str
    size_gb: float = 0.0
    sha256: str = ""

    title: str = ""
    version: str = ""
    base: str = ""
    kind_civitai: str = ""
    triggers: list[str] = field(default_factory=list)
    nsfw: bool = False

    steps: int | None = None
    cfg: float | None = None
    sampler: str = ""
    scheduler: str = ""
    sizes: list[list[int]] = field(default_factory=list)

    samples: int = 0

    model_id: int = 0
    tags: list[str] = field(default_factory=list)
    about: str = ""

    prompt_style: str = "unknown"
    prompt_note: str = ""
    prompt_sample: str = ""
    gaps: list[str] = field(default_factory=list)

    def is_tool(self) -> bool:

        low = {str(t).lower() for t in self.tags}
        return self.kind == "loras" and bool(low & TOOL_TAGS or "slider" in (self.title or self.name).lower())

    def purpose(self) -> str:
        """Summarize a model's purpose for the prompt catalog."""
        useful = [t for t in self.tags if t.lower() not in NOISE_TAGS]
        return ", ".join(useful[:5])

    def line(self) -> str:
        flag = "18+" if self.nsfw else "   "
        setup = (f"{self.steps} шагов, CFG {self.cfg}"
                 if self.steps else "настройки неизвестны")
        trig = f" · «{self.triggers[0]}»" if self.triggers else ""
        return f"{flag} {self.title or self.name} [{self.base or '?'}] {setup}{trig}"

def _median_int(values: list) -> int | None:

    nums = [v for v in values if isinstance(v, (int, float)) and 0 < v <= 200]
    return int(statistics.median(nums)) if nums else None

def _median_float(values: list) -> float | None:
    nums = [v for v in values if isinstance(v, (int, float)) and 0 <= v <= 30]
    return round(float(statistics.median(nums)), 1) if nums else None

def _mode(values: list) -> str:
    seen = [v for v in values if isinstance(v, str) and v.strip()]
    if not seen:
        return ""
    return max(set(seen), key=seen.count)

def entry_from_raw(record: dict) -> Entry:

    entry = Entry(
        path=record.get("path", ""),
        name=record.get("name", ""),
        kind=record.get("kind", ""),
        size_gb=float(record.get("size_gb") or 0),
        sha256=record.get("sha256", ""),
    )
    civitai = record.get("civitai") or {}
    local = record.get("local") or {}

    if civitai and not civitai.get("_error"):
        model = civitai.get("model") or {}
        entry.title = model.get("name") or ""
        entry.version = civitai.get("name") or ""

        entry.base = family(civitai.get("baseModel") or "")
        entry.kind_civitai = model.get("type") or ""
        entry.model_id = int(civitai.get("modelId") or 0)
        entry.nsfw = bool(model.get("nsfw"))
        entry.triggers = [w for w in (civitai.get("trainedWords") or []) if w]

        metas = [image.get("meta") or {} for image in (civitai.get("images") or [])]
        metas = [m for m in metas if m]
        entry.samples = len(metas)
        entry.steps = _median_int([m.get("steps") for m in metas])
        entry.cfg = _median_float([m.get("cfgScale") for m in metas])
        entry.sampler = _mode([m.get("sampler") for m in metas])
        entry.scheduler = _mode([m.get("scheduler") for m in metas])
        sizes: dict[tuple[int, int], int] = {}
        for image in civitai.get("images") or []:
            if not image.get("meta"):
                continue
            size = _generation_size(image["meta"], image)
            if size:
                sizes[size] = sizes.get(size, 0) + 1
        entry.sizes = [list(k) for k, _ in
                       sorted(sizes.items(), key=lambda kv: -kv[1])[:3]]

        from .prompting import detect
        texts = [m.get("prompt") for m in metas if m.get("prompt")]
        entry.prompt_style, entry.prompt_note = detect(texts)
        if texts:

            entry.prompt_sample = " ".join(str(texts[0]).split())[:180]

    if not entry.base:
        entry.base = family(local.get("ss_base_model_version") or "")

    low = entry.name.lower()
    if not entry.base and low.startswith("moss_image"):
        entry.base = "MOSS Image"
        if entry.kind == "diffusion_models":
            base_ckpt = "_base_" in low
            entry.title = entry.title or ("MOSS-Image Base" if base_ckpt else "MOSS-Image SFT")
            entry.steps = entry.steps or (50 if base_ckpt else 25)
            entry.cfg = entry.cfg or (3.0 if base_ckpt else 2.5)
            entry.sampler = entry.sampler or ("euler" if base_ckpt else "er_sde")
        elif entry.kind == "loras":
            entry.title = entry.title or ("MOSS-Image: правка (служебная LoRA)"
                                          if "edit" in low else
                                          "MOSS-Image: цвет и глубина (служебная LoRA)")
    if not entry.triggers:
        entry.triggers = _triggers_from_tags(local.get("ss_tag_frequency"))

    if not entry.base:
        entry.gaps.append(_MISSING_BASE)
    if entry.kind == "loras" and not entry.triggers:
        entry.gaps.append("нет триггерных слов")
    if entry.steps is None:
        entry.gaps.append("нет параметров генерации")
    return entry

SUSPECT_META_SIDE = 640

def _side_pair(w, h) -> tuple[int, int] | None:
    if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
        return (w, h)
    return None

def _generation_size(meta: dict, image: dict) -> tuple[int, int] | None:

    meta_size = _side_pair(meta.get("width"), meta.get("height"))
    real = _side_pair(image.get("width"), image.get("height"))
    if meta_size is None:
        return real
    if (real is not None and max(meta_size) <= SUSPECT_META_SIDE
            and real[0] * real[1] >= 2 * meta_size[0] * meta_size[1]):
        return real
    return meta_size

def _triggers_from_tags(raw) -> list[str]:

    try:
        data = json.loads(raw) if isinstance(raw, str) else (raw or {})
        counts: dict[str, int] = {}
        for group in data.values():
            if isinstance(group, dict):
                for tag, n in group.items():
                    if isinstance(n, int):
                        counts[tag] = counts.get(tag, 0) + n
        top = sorted(counts.items(), key=lambda kv: -kv[1])[:3]
        return [tag for tag, n in top if n > 5 and len(tag) > 2]
    except Exception as fault:
        quiet.warn(_log, "registry._triggers_from_tags: %s", fault)
        return []

def _first_sentences(text: str, limit: int = 260) -> str:

    clean = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(text or ""))).strip()
    if not clean:
        return ""
    noise = re.compile(
        r"https?://|instagram|ko-?fi|patreon|discord|boosty|twitter|buy me|"
        r"подпишись|донат|like and|follow me", re.I)
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", clean) if p.strip()]
    useful = [p for p in parts if not noise.search(p)]
    body = " ".join(useful) if useful else clean
    if len(body) <= limit:
        return body
    cut = body[:limit]
    stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[:stop + 1] if stop > limit // 2 else cut).strip() + "…"

def compatible(lora_base: str, model_base: str) -> str:

    lora_base, model_base = family(lora_base), family(model_base)
    if lora_base in UNKNOWN_BASES or model_base in UNKNOWN_BASES:
        return "неизвестно"
    if lora_base == model_base:
        return "родная"
    known = KINSHIP.get(lora_base)
    if known is None:

        return "неизвестно"
    return known.get(model_base, "нет")


def _cached_entry(record: dict) -> Entry:
    """Keep malformed optional display data out of catalogue and recipe lookups."""
    entry = Entry(**record)
    entry.base = family(entry.base)
    if not isinstance(entry.title, str):
        entry.title = ""
    for field_name in ("tags", "triggers", "gaps"):
        values = getattr(entry, field_name)
        if isinstance(values, str):
            values = [values]
        clean = [v for v in values if isinstance(v, str) and v] if isinstance(values, list) else []
        setattr(entry, field_name, clean)
    sizes = entry.sizes if isinstance(entry.sizes, list) else []
    entry.sizes = [size for size in sizes if isinstance(size, list) and len(size) == 2
                   and all(type(side) is int and side > 0 for side in size)]
    return entry


_CHECKPOINT_KEYS = {
    "Anima": ("blocks.0.mlp.layer1.weight", "llm_adapter.blocks.0.cross_attn.q_proj.weight"),
    "Krea 2": ("txtfusion.projector.weight", "first.weight", "blocks.0.attn.wq.weight"),
    "MOSS Image": ("shared_block_modulation.weight", "layers.0.proj.ffn_up_gate.weight"),
}


def _checkpoint_family(path: Path) -> str:
    """Match one unambiguous ComfyUI architecture within one tensor namespace."""
    from .parts import tensor_names

    names = set(tensor_names(path, header_cap=64 * 1024 * 1024))
    matches = {
        base for base, keys in _CHECKPOINT_KEYS.items()
        if any(all(prefix + key in names for key in keys)
               for prefix in ("model.diffusion_model.", "diffusion_model.", "net.", ""))
    }
    return matches.pop() if len(matches) == 1 else ""


def _paired_examples(images: list, turbo: bool, digest: str) -> dict:
    """Use only settings observed together, never independent medians."""
    counts: Counter[tuple[int, float]] = Counter()
    seen = set()
    for image in images:
        if not isinstance(image, dict):
            continue
        meta = image.get("meta")
        if not isinstance(meta, dict):
            continue
        claimed = meta.get("Model hash")
        if claimed and (not isinstance(claimed, str) or len(claimed) < 8
                        or not digest.startswith(claimed.casefold())):
            continue
        steps, cfg = meta.get("steps"), meta.get("cfgScale")
        if isinstance(steps, bool) or isinstance(cfg, bool):
            continue
        try:
            steps, cfg = float(steps), float(cfg)
        except (TypeError, ValueError, OverflowError):
            continue
        if not (steps.is_integer() and 1 <= steps <= 80 and 0.5 <= cfg <= 15):
            continue
        key = image.get("hash") or image.get("id")
        if key is None:
            key = image.get("url") or meta.get("seed")
        if type(key) not in (str, int) or key == "" or key in seen:
            continue
        seen.add(key)
        counts[int(steps), round(cfg, 2)] += 1
    if not counts:
        return {}
    (n, scale), votes = counts.most_common(1)[0]
    if votes < 3 or votes * 5 < len(seen) * 3 or (turbo and (n > 16 or scale > 4)):
        return {}
    return {"steps": n, "cfg": scale, "support": votes, "examples": len(seen)}


@lru_cache(maxsize=64)
def _cached_hint(path: Path, revision: str, key: tuple[str, str, str]) -> dict:
    """Read legacy scan data once per checkpoint revision without decoding unrelated cards."""
    result = {}
    digest = key[2].encode("ascii")
    with path.open("rb") as stream:
        for line in stream:
            if digest not in line:
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(row, dict) or row.get("kind") not in ("checkpoints", "diffusion_models", "unet"):
                continue
            if (row.get("path"), row.get("version"), row.get("sha256")) != key:
                continue
            card = row.get("civitai")
            if not isinstance(card, dict) or card.get("_error"):
                continue
            turbo = _is_turbo(Path(key[0]).name) or _is_turbo(card.get("name"))
            images = card.get("images")
            pair = _paired_examples(images, turbo, key[2]) if isinstance(images, list) else {}
            result = dict(pair, turbo=turbo)
    return result


def _is_turbo(name: object) -> bool:
    if not isinstance(name, str):
        return False
    marker = r"(?:turbo|lightning|few[-_ ]?step)(?![a-z])"
    if re.search(r"(?<![a-z])(?:non?|without)[-_. ]*" + marker, name, re.I):
        return False
    return bool(re.search(r"(?<![a-z])" + marker, name, re.I))


class Registry:
    """Persist the model registry for frequent reads and occasional updates."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: list[Entry] = []

    def auto_hint(self, model_path: str) -> dict:
        """Bind examples to the actual checkpoint, including replacement in place."""
        from .scan import _version

        entry = next((e for e in self.entries if e.path == model_path), None)
        fallback = {"turbo": True} if _is_turbo(Path(model_path).stem) else {}
        if not entry or not isinstance(entry.sha256, str) or not re.fullmatch("[a-f0-9]{64}", entry.sha256):
            return fallback
        source = self.path.parent / "raw" / "files.jsonl"
        try:
            key = (model_path, _version(Path(model_path)), entry.sha256)
            hint = _cached_hint(source, _version(source), key)
            if _version(Path(model_path)) != key[1]:
                return {}
            return hint.copy() or fallback
        except OSError:
            return fallback

    def include_checkpoint(self, roots, selected):
        from ely.core.image_checkpoint import local_checkpoint

        path, kind, local = local_checkpoint(roots, selected)
        # The drawing tool uses the filename. Keep the validated selection first
        # among its namesakes without discarding their metadata.
        namesakes = [i for i, entry in enumerate(self.entries)
                     if entry.kind in ("checkpoints", "diffusion_models")
                     and entry.name.casefold() == path.name.casefold()]
        for i in namesakes:
            entry = self.entries[i]
            if Path(entry.path) == path and entry.kind == kind:
                first = namesakes[0]
                self.entries[first], self.entries[i] = entry, self.entries[first]
                break
        else:
            entry = entry_from_raw({
                "path": str(path), "name": path.name, "kind": kind,
                "size_gb": round(path.stat().st_size / 2**30, 3), "local": local,
            })
            self.entries.insert(namesakes[0] if namesakes else len(self.entries), entry)
        if entry.base in UNKNOWN_BASES:
            base = family(local.get("ss_base_model_version", ""))
            if base in UNKNOWN_BASES:
                base = _checkpoint_family(path)
            if base:
                entry.base = base
                entry.gaps = [gap for gap in entry.gaps if gap != _MISSING_BASE]
        return entry.name

    def load(self) -> int:
        if not self.path.exists():
            return 0
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
                raise ValueError("некорректная структура реестра")
            entries = [_cached_entry(item) for item in data["entries"]]
            if any(not all(isinstance(v, str) and v for v in (e.path, e.name, e.kind)) for e in entries):
                raise ValueError("некорректная запись реестра")
        except (TypeError, ValueError, OSError) as error:
            _log.warning("Не удалось загрузить реестр: %s", error)
            return 0
        self.entries = entries
        return len(self.entries)

    def forget_missing(self, folders: set[Path] | None = None, *, save: bool = True) -> int:

        alive: list[Entry] = []
        gone: list[Entry] = []
        for entry in self.entries:
            path = Path(entry.path)
            if folders is not None and path.parent not in folders:
                alive.append(entry)
                continue
            try:
                path.stat()
            except FileNotFoundError:
                gone.append(entry)
                continue
            except OSError as error:
                _log.warning("Файл временно недоступен: %s", error)
            alive.append(entry)
        if gone:
            _log.warning("в реестре %d записей без файлов, забываю: %s",
                         len(gone), ", ".join(e.name for e in gone[:6]))
            previous, self.entries = self.entries, alive
            try:
                if save:
                    self.save()
            except OSError as error:
                self.entries = previous
                _log.warning("почищенный реестр не сохранился: %s", error)
        return len(self.entries)

    def present(self) -> list[Entry]:

        alive = [e for e in self.entries if Path(e.path).exists()]
        return alive or list(self.entries)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "entries": [asdict(e) for e in self.entries]}

        with tempfile.TemporaryDirectory(dir=self.path.parent) as temp:
            tmp = Path(temp) / self.path.name
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)

    def build_from_raw(self, *paths: Path, cards: Path | None = None) -> int:

        by_id: dict[int, dict] = {}
        if cards and Path(cards).exists():
            for line in Path(cards).read_bytes().splitlines():
                try:
                    card = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(card, dict) and isinstance(card.get("modelId"), int):
                    by_id[card["modelId"]] = card
        seen: set[str] = set()
        verified: dict[tuple[str, str], Entry] = {}
        entries: list[Entry] = []
        for source in paths:
            if not Path(source).exists():
                continue
            for line in reversed(Path(source).read_bytes().splitlines()):
                try:
                    record = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(record, dict) or not all(
                    isinstance(record.get(k), str) and record[k] for k in ("path", "name", "kind")
                ):
                    continue
                # A replaced path may still describe the bytes now in another folder.
                digest = record.get("sha256")
                reusable = isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest)
                duplicate = record["path"] in seen
                if duplicate and (not reusable or (record["kind"], digest) in verified):
                    continue
                try:
                    entry = entry_from_raw(record)
                except (ValueError, TypeError, AttributeError, OverflowError) as error:
                    _log.warning("Пропущена неверная запись реестра: %s", error)
                    continue
                seen.add(entry.path)
                card = by_id.get(entry.model_id)
                if card:
                    tags = card.get("tags")
                    if isinstance(tags, list):
                        entry.tags = [t for t in tags if isinstance(t, str) and t]
                    description = card.get("description")
                    if isinstance(description, str):
                        entry.about = _first_sentences(description)
                if reusable and entry.model_id:
                    verified.setdefault((entry.kind, entry.sha256), entry)
                if not duplicate:
                    entries.append(entry)
        for index, entry in enumerate(entries):
            if entry.model_id or not isinstance(entry.sha256, str):
                continue
            cached = verified.get((entry.kind, entry.sha256))
            if cached is not None:
                moved = deepcopy(cached)
                moved.path, moved.name, moved.size_gb = entry.path, entry.name, entry.size_gb
                moved.nsfw = moved.nsfw or entry.nsfw
                entries[index] = moved
        self.entries = sorted(entries, key=lambda e: (e.kind, e.name))
        return len(self.entries)

    def models(self, usable_only: bool = True) -> list[Entry]:

        from .parts import workflow_only
        out = [e for e in self.present()
               if e.kind in ("checkpoints", "diffusion_models")]
        if usable_only:
            out = [e for e in out if not workflow_only(e.name)]
        return out

    def loras(self, base: str = "", allow_nsfw: bool = True) -> list[Entry]:

        out = []
        seen_hashes: set[str] = set()
        for entry in self.present():
            if entry.kind != "loras":
                continue
            if entry.nsfw and not allow_nsfw:
                continue
            if base and compatible(entry.base, base) in ("нет", "редко"):
                continue

            digest = entry.sha256.lower()
            if digest and digest in seen_hashes:
                continue
            if digest:
                seen_hashes.add(digest)
            out.append(entry)
        return out

    def stack_ok(self, chosen: list[Entry], weights: list[float]) -> tuple[bool, str]:
        """Check the number and combined weight of automatically stacked LoRAs."""
        if len(chosen) > MAX_STACK:
            return False, f"больше {MAX_STACK} LoRA разом начинают спорить"
        total = sum(weights)
        if total > STACK_BUDGET:
            return False, (f"суммарный вес {total:.2f} выше {STACK_BUDGET}: "
                           f"картинка развалится")
        return True, "ок"
