'Elysium'
from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import re
import stat
import tempfile
import threading
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING

from ely.core.refusal import has_minor, minor_in_art

from . import civitai_api as api
from .parts import FAMILY_PARTS, PART_SOURCES, family
from .paths import find_weight
from .registry import TOOL_TAGS

if TYPE_CHECKING:
    from .registry import Registry

SHOP_KINDS = {
    "lora": {"types": "LORA"},
    "checkpoint": {"types": "Checkpoint"},
    "slider": {"types": "LORA", "tag": "slider"},
    "tool": {"types": "LORA", "tag": "tool"},
    "all": {},
}

WHOLE_BASES = ("SDXL", "Pony", "Illustrious", "NoobAI", "SD 1.5", "SD 1.4", "SD 2")
THUMB = 450
COVER_TTL = 24 * 3600
_SAFE_LEVELS = {"None", "PG", "", "1"}

# Only CDN responses belong to this budget. The desktop also saves explicit
# PNG references and the model browser stores its own catalog in this folder.
FEED_LIMIT = 1024**3
_FEED_FILE = re.compile(r"[a-f0-9]{20}\.img")
_FEED_LOCK = threading.Lock()
_FETCH_LOCKS = tuple(threading.Lock() for _ in range(64))


def _feed_stamp(folder: Path) -> tuple[int, int, int]:
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("Нужен каталог кеша CivitAI без ссылки")
    return info.st_dev, info.st_ino, info.st_mtime_ns


def _trim_feed(folder: Path, keep: Path, limit: int) -> int:
    """Inspect only regular, private feed files. Return bytes left on disk."""
    _feed_stamp(folder)
    rows = []
    with os.scandir(folder) as entries:
        for entry in entries:
            if not _FEED_FILE.fullmatch(entry.name):
                continue
            try:
                meta = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1:
                rows.append((meta.st_mtime_ns, entry.name, meta))
    total = sum(info.st_size for _, _, info in rows)
    if total > limit:
        for _, name, old in sorted(rows):
            if total <= limit * 3 // 4:
                break
            path = folder / name
            if path == keep:
                continue
            try:
                current = path.lstat()
                if (not os.path.samestat(current, old) or current.st_nlink != 1
                        or current.st_mtime_ns != old.st_mtime_ns):
                    continue
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                logging.getLogger(__name__).warning("Could not evict Civitai thumbnail %s", name)
                continue
            total -= old.st_size
    return total


def thumb_url(url: str, width: int = THUMB) -> str:
    """Request a Civitai image at a given width using the CDN path."""
    m = re.match(r"^(https://image\.civitai\.com/[^/]+/[^/]+)", str(url or ""))
    return f"{m.group(1)}/width={int(width)}" if m else ""

def plain(text: str, limit: int = 6000) -> str:
    """Convert the author's HTML into text while retaining paragraphs and lists."""
    t = re.sub(r"(?i)<br\s*/?>|</p>|</h\d>|</li>", "\n", str(text or ""))
    t = re.sub(r"(?i)<li[^>]*>", "• ", t)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n\s*\n+", "\n\n", t)
    return t.strip()[:limit]

def is_tool(tags: list[str], name: str = "") -> bool:
    low = {str(t).lower() for t in tags or []}
    return bool(low & TOOL_TAGS) or "slider" in str(name).lower()

def unsafe_image(item: dict, prompt: str = "") -> bool:
    """Hide examples flagged as involving minors or containing an unsafe prompt."""
    if item.get("minor"):
        return True
    level = str(item.get("nsfwLevel") or "None")
    if minor_in_art(prompt):
        return True
    return level not in _SAFE_LEVELS and has_minor(prompt)

_PRECISION = re.compile(r"\b(?:fp8|fp16|bf16|fp32|nvfp4|fp4|int8|int4|gguf|q[2-8](?:_k)?(?:_[a-z0-9]+)?|e4m3fn|pruned|full)\b", re.I)

def _precision(name: object) -> str:
    """Read the precision suffix from a version name or return an empty string."""
    got = _PRECISION.search(str(name or ""))
    return got.group(0).lower() if got else ""

def _bare(name: object) -> str:
    """Group version names that differ only in precision."""
    return re.sub(r"[^a-z0-9.]+", " ", _PRECISION.sub(" ", str(name or "")).lower()).strip()

MAX_RESOURCES = 8

class ShopMixin:
    dir: Path
    log: logging.Logger
    registry: Registry

    if TYPE_CHECKING:
        def _local_by(self, digest: str = "", sha256: str = ""): ...
        def _comfy_out(self) -> Path | None: ...
        def _out(self) -> Path: ...
        @staticmethod
        def _passport_of(path: Path) -> dict: ...
        def _roots(self) -> list[str]: ...
        def civitai_install(self, version_id: int, version: dict | None = None, folder: str = "",
                            file_id: int = 0, name: str = "") -> str: ...

    def support(self, base: str, kind: str) -> str:
        """Explain whether Imagine can use this asset."""
        base = family(str(base or ""))
        if str(kind).upper() in ("LORA", "LOCON", "DORA"):
            ours = [e.title or e.name for e in self.registry.models() if family(e.base) == base]
            return (f"под нашу «{ours[0]}»" + (f" и ещё {len(ours) - 1}" if len(ours) > 1 else "")
                    if ours else f"моделей {base or '?'} у нас нет — LoRA не к чему подключить")
        if str(kind) != "Checkpoint":
            return ""
        recipe = FAMILY_PARTS.get(base)
        if recipe is None:
            if any(base.startswith(w) for w in WHOLE_BASES):
                return "всё в одном файле — встанет как есть"
            return f"базу {base or '?'} Imagine не знает — встанет, только если файл «всё в одном»"
        if recipe.get("unsupported"):
            return f"Imagine не рисует: {recipe['unsupported']}"
        lack = self._lacking(recipe)
        fetch = [f"{name} «{needle}» ({PART_SOURCES[needle]['gb']:.1f} ГБ)"
                 for _, name, needle in lack if needle in PART_SOURCES]
        by_hand = [f"{name} «{needle}»" for _, name, needle in lack if needle not in PART_SOURCES]
        words = []
        if fetch:
            words.append(f"{base}: докачаю при установке " + ", ".join(fetch))
        if by_hand:
            words.append("положить самому (докачать неоткуда): " + ", ".join(by_hand))
        return "; ".join(words) or f"{base}: VAE и энкодер для неё уже есть"

    def _lacking(self, recipe: dict) -> list[tuple[str, str, str]]:
        """List missing recipe components by key, name and filename fragment."""
        return [(key, name, recipe[key]) for key, name in (("vae", "VAE"), ("text", "энкодер"))
                if recipe.get(key) and not self._has_part(key, recipe[key])]

    def install_with_parts(self, version_id: int) -> str:

        version = api.get(f"/model-versions/{int(version_id)}", profile=self)
        if version.get("_error"):
            return f"Civitai не ответил: {version['_error']}"
        said = [self.civitai_install(int(version_id), version)]
        if str((version.get("model") or {}).get("type") or "") != "Checkpoint":
            return said[0]
        recipe = FAMILY_PARTS.get(family(str(version.get("baseModel") or ""))) or {}
        if recipe.get("unsupported"):
            return said[0]
        for key, name, needle in self._lacking(recipe):
            src = PART_SOURCES.get(needle)
            folder = "vae" if key == "vae" else "text_encoders"
            if src is None:
                said.append(f"{name} «{needle}» докачать неоткуда — положи в {folder} сам")
                continue
            said.append(f"{name} «{needle}»: " + self.civitai_install(
                int(src["version"]), folder=folder, file_id=int(src["file"]), name=str(src["name"])))
        return "\n".join(said)

    def _has_part(self, key: str, needle: str) -> bool:
        return bool(find_weight(self._roots(), "vae" if key == "vae" else "text_encoders", needle))

    def _shop_row(self, item: dict) -> dict | None:
        versions = item.get("modelVersions") or []
        if not versions or minor_in_art(str(item.get("name") or "")) or item.get("minor"):
            return None
        v = versions[0]
        f = api.primary_file(v)
        sha = str((f.get("hashes") or {}).get("SHA256") or "")
        images = [i for i in v.get("images") or [] if not i.get("minor") and i.get("type", "image") == "image"]
        stats = item.get("stats") or {}
        tags = [str(t) for t in item.get("tags") or []]
        return {"model_id": item.get("id"), "version_id": v.get("id"), "name": item.get("name"),
                "version": v.get("name"), "type": item.get("type"), "base": v.get("baseModel"),
                "size": api.size_text(f.get("sizeKB") or 0), "nsfw": bool(item.get("nsfw")),
                "triggers": api.triggers(v)[:160], "tags": tags[:8], "tool": is_tool(tags, item.get("name", "")),
                "downloads": stats.get("downloadCount"), "rating": stats.get("thumbsUpCount"),
                "have": bool(sha and self._local_by(sha256=sha)),
                "preview": thumb_url(images[0].get("url")) if images else "",
                "support": self.support(str(v.get("baseModel") or ""), str(item.get("type") or "")),
                "link": f"https://civitai.com/models/{item.get('id')}?modelVersionId={v.get('id')}"}

    def _api_browse(self, data: dict) -> dict:
        """Browse models by type, base, date range, sort order and search cursor."""
        kind = SHOP_KINDS.get(str(data.get("kind") or "all"), {})
        params = {**kind, "sort": str(data.get("sort") or "Most Downloaded"),
                  "period": str(data.get("period") or "Week"), "nsfw": "true", "limit": 24,
                  "query": str(data.get("query") or "").strip(),
                  "baseModels": str(data.get("base") or "").strip(),
                  "cursor": str(data.get("cursor") or "")}
        if params["query"]:
            params.pop("period")
        got = api.get("/models", params, profile=self)
        if got.get("_error"):
            raise ValueError(f"Civitai не ответил: {got['_error']}")
        rows = [r for r in (self._shop_row(m) for m in got.get("items") or []) if r]
        return {"items": rows, "cursor": str((got.get("metadata") or {}).get("nextCursor") or "")}

    def _api_model(self, data: dict) -> dict:
        model_id = int(data.get("model_id") or 0)
        if not model_id:
            raise ValueError("нет model_id")
        got = api.get(f"/models/{model_id}", profile=self)
        if got.get("_error"):
            raise ValueError(f"Civitai не ответил: {got['_error']}")
        versions = []
        selected = str(data.get("version") or "")
        available = got.get("modelVersions") or []
        first = (next((v for v in available if str(v.get("name") or "") == selected
                       or f"id:{v.get('id')}" == selected), {}) if selected else (available or [{}])[0])
        shown = available[:8]
        if first and first not in shown:
            shown = [first, *shown[:7]]
        for v in shown:
            f = api.primary_file(v)
            sha = str((f.get("hashes") or {}).get("SHA256") or "")
            versions.append({
                "id": v.get("id"), "name": v.get("name"), "base": v.get("baseModel"),
                "published": str(v.get("publishedAt") or "")[:10],
                "size": api.size_text(f.get("sizeKB") or 0), "file": f.get("name", ""),
                "triggers": api.triggers(v)[:300], "have": bool(sha and self._local_by(sha256=sha)),
                "about": plain(v.get("description") or "", 1500),
                "support": self.support(str(v.get("baseModel") or ""), str(got.get("type") or ""))})

        stats = got.get("stats") or {}
        return {"model_id": model_id, "name": got.get("name"), "type": got.get("type"),
                "creator": (got.get("creator") or {}).get("username", ""),
                "tags": [str(t) for t in got.get("tags") or []][:14],
                "tool": is_tool(got.get("tags") or [], got.get("name", "")),
                "downloads": stats.get("downloadCount"), "rating": stats.get("thumbsUpCount"),
                "about": plain(got.get("description") or ""), "versions": versions,
                "example_version": first.get("name") or "",
                "examples": self._examples(int(first.get("id") or 0)),
                "examples_note": ("У установленной версии нет карточки на CivitAI — примеры другой версии не показываю."
                                  if selected and not first else ""),
                "link": f"https://civitai.com/models/{model_id}"}

    def _examples(self, version_id: int, limit: int = 12) -> list[dict]:
        """Show version examples with reusable prompts and generation settings."""
        if not version_id:
            return []
        got = api.get("/images", {"modelVersionId": version_id, "limit": limit * 2,
                                  "nsfw": "X", "withMeta": "true", "sort": "Most Reactions"}, profile=self)
        return [r for r in (self._image_row(x) for x in got.get("items") or []) if r][:limit]

    def _image_row(self, x: dict) -> dict | None:
        if not isinstance(x, dict) or not isinstance(x.get("meta") or {}, dict):
            return None
        if str(x.get("type") or "image") != "image":
            return None
        meta = api.meta_of(x) or {}
        prompt = str(meta.get("prompt") or "")
        if unsafe_image(x, prompt):
            return None
        level = str(x.get("nsfwLevel") or "None")
        site = "civitai.com" if level in _SAFE_LEVELS else "civitai.red"
        size = meta.get("Size") or (f"{x.get('width')}x{x.get('height')}" if x.get("width") else "")
        url = str(x.get("url") or "")
        return {"id": x.get("id"), "thumb": thumb_url(url), "full": thumb_url(url, 1280),
                "prompt": prompt[:4000], "negative": str(meta.get("negativePrompt") or "")[:2000],
                "model": str(meta.get("Model") or x.get("baseModel") or ""),
                "base": str(x.get("baseModel") or ""), "steps": meta.get("steps"), "cfg": meta.get("cfgScale"),
                "sampler": str(meta.get("sampler") or ""), "seed": meta.get("seed"), "size": str(size),
                "nsfw": level not in _SAFE_LEVELS, "author": str(x.get("username") or ""),
                "resources": api.resources(meta)[:MAX_RESOURCES],
                "link": f"https://{site}/images/{x.get('id')}"}

    def _api_feed(self, data: dict) -> dict:
        """Filter recent Civitai images by date, sort order and content preferences."""
        params = {"limit": 40, "withMeta": "true",
                  "sort": str(data.get("sort") or "Newest"),
                  "period": str(data.get("period") or "Day"),
                  "nsfw": str(data.get("nsfw") or "X"),
                  "cursor": str(data.get("cursor") or "")}
        if data.get("base"):
            params["baseModels"] = str(data["base"])
        ident = int(data.get("image_id") or 0)
        if ident:
            params = {"imageId": ident, "withMeta": "true", "nsfw": params["nsfw"]}
        got = api.get("/images", params, profile=self)
        if got.get("_error"):
            raise ValueError(f"Civitai не ответил: {got['_error']}")
        rows = [r for r in (self._image_row(x) for x in got.get("items") or []) if r]
        if ident:
            rows = [r for r in rows if str(r["id"]) == str(ident)]
            if params["nsfw"] == "None":
                rows = [r for r in rows if not r["nsfw"]]
            return {"items": rows[:1], "cursor": ""}
        if data.get("with_prompt"):
            rows = [r for r in rows if r["prompt"]]
        return {"items": rows, "cursor": str((got.get("metadata") or {}).get("nextCursor") or "")}

    def _api_resources(self, data: dict) -> dict:

        rows = []
        for res in (data.get("items") or [])[:MAX_RESOURCES]:
            if not isinstance(res, dict):
                continue
            version: dict = {}
            if res.get("version_id"):
                version = api.get(f"/model-versions/{int(res['version_id'])}", profile=self)
            elif res.get("hash"):
                version = api.get(f"/model-versions/by-hash/{res['hash']}", profile=self)
            if version.get("_error"):
                version = {}
            model = version.get("model") or {}
            kind = str(model.get("type") or res.get("kind") or "")
            f = api.primary_file(version)
            sha = str((f.get("hashes") or {}).get("SHA256") or "")
            local = (self._local_by(sha256=sha) if sha else None) or \
                (self._local_by(digest=str(res["hash"])) if res.get("hash") else None)
            rows.append({"name": str(model.get("name") or res.get("name") or f"версия {res.get('version_id') or '?'}"),
                         "version": str(version.get("name") or ""), "base": str(version.get("baseModel") or ""),
                         "kind": "LoRA" if kind.lower() in ("lora", "locon", "dora") else
                                 ("модель" if kind.lower() in ("checkpoint", "model") else kind),
                         "weight": res.get("weight"), "model_id": int(version.get("modelId") or 0),
                         "version_id": int(version.get("id") or res.get("version_id") or 0),
                         "have": local is not None})
        return {"items": rows}

    def _api_thumb(self, data: dict) -> dict:
        """Cache a Civitai image and return its local path to the desktop client."""
        url = str(data.get("url") or "")
        if not url.startswith("https://image.civitai.com/"):
            raise ValueError("картинки — только с image.civitai.com")
        cache = Path(self.dir) / "civitai-cache"
        cache.mkdir(parents=True, exist_ok=True)
        dest = cache / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".img")
        # Serialise identical downloads without holding the eviction lock over
        # network I/O. A reader never sees an incomplete image.
        with _FETCH_LOCKS[hash(url) % len(_FETCH_LOCKS)]:
            with _FEED_LOCK:
                stamp = _feed_stamp(cache)
                try:
                    info = dest.lstat()
                except FileNotFoundError:
                    info = None
                if info is not None:
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise ValueError("Недопустимый файл кеша CivitAI")
                    if info.st_size:
                        os.utime(dest, follow_symlinks=False)
                        self._account_feed(dest, stamp, 0)
                        return {"path": str(dest)}
            with tempfile.TemporaryDirectory(dir=cache.parent, prefix=".civitai-") as tmp:
                part = Path(tmp) / dest.name
                if not api.fetch_image(url, part) or not part.is_file():
                    raise ValueError("картинка не скачалась")
                size = part.stat().st_size
                if not 0 < size <= FEED_LIMIT:
                    raise ValueError("Недопустимый размер картинки CivitAI")
                with _FEED_LOCK:
                    stamp = _feed_stamp(cache)
                    os.replace(part, dest)
                    self._account_feed(dest, stamp, size)
        return {"path": str(dest)}

    def _account_feed(self, dest: Path, previous: tuple[int, int, int], added: int) -> None:
        """Recount on first access, external changes or overflow, never per tile."""
        stamp, total = getattr(self, "_feed_usage", (None, 0))
        total += added
        if stamp != previous or total > FEED_LIMIT:
            total = _trim_feed(dest.parent, dest, FEED_LIMIT)
        self._feed_usage = (_feed_stamp(dest.parent), total)

    def _api_installed(self, _data: dict) -> dict:
        rows = []
        for e in self.registry.entries:
            if e.kind not in ("checkpoints", "diffusion_models", "loras") or not Path(e.path).exists():
                continue
            rows.append({"path": e.path, "name": e.name, "title": e.title or e.name, "base": e.base,
                         "kind": "LoRA" if e.kind == "loras" else "модель", "size_gb": round(e.size_gb, 1),
                         "version": e.version, "model_id": e.model_id, "nsfw": e.nsfw,
                         "tool": is_tool(e.tags, e.title or e.name)})
        rows.sort(key=lambda r: (r["kind"] != "модель", str(r["base"]), str(r["title"]).lower()))
        return {"items": rows}

    def _api_cover(self, data: dict) -> dict:
        """Cache an installed model's cover and latest version by model ID for a day."""
        model_id = int(data.get("model_id") or 0)
        if not model_id:
            return {}
        cache = Path(self.dir) / "civitai-cache" / "models"
        cache.mkdir(parents=True, exist_ok=True)
        card_path = cache / f"{model_id}.json"
        card: dict = {}
        if card_path.is_file() and time.time() - card_path.stat().st_mtime < COVER_TTL:
            try:
                card = json.loads(card_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                self.log.info("кэш карточки %s не прочитался: %s", model_id, error)
        if not card:
            card = api.get(f"/models/{model_id}", {"nsfw": "true"}, profile=self)
            if card.get("_error"):
                raise ValueError(f"Civitai не ответил: {card['_error']}")
            card_path.write_text(json.dumps(card, ensure_ascii=False), encoding="utf-8")
        ours = str(data.get("version") or "")
        base = str(data.get("base") or "")
        versions = card.get("modelVersions") or []
        same = [v for v in versions if family(str(v.get("baseModel") or "")) == family(base)]
        mine = next((v for v in same if v.get("name") == ours), None)

        later = [v for v in same if _bare(v.get("name")) != _bare(ours)
                 and (mine is None or str(v.get("publishedAt") or "") > str(mine.get("publishedAt") or ""))]
        newer = None
        if later:
            fresh = [v for v in later if _bare(v.get("name")) == _bare(later[0].get("name"))]
            newer = next((v for v in fresh if _precision(v.get("name")) == _precision(ours)), fresh[0])
        update = ({"version_id": newer.get("id"), "name": newer.get("name")}
                  if newer and ours and newer.get("name") != ours else {})
        images = [i for v in versions[:1] for i in v.get("images") or [] if not i.get("minor")]
        return {"cover": thumb_url(images[0].get("url")) if images else "", "update": update}

    def _trash(self, path: Path) -> None:
        done = subprocess.run(["gio", "trash", str(path)], capture_output=True, text=True, timeout=30)
        if done.returncode:
            raise ValueError(f"в корзину не ушло: {done.stderr.strip()[:200]}")

    def _api_remove(self, data: dict) -> dict:
        """Move weights to the trash and remove their entry from the registry."""
        path = str(data.get("path") or "")
        entry = next((e for e in self.registry.entries if e.path == path), None)
        if entry is None:
            raise ValueError("такой записи в реестре нет")
        if Path(path).exists():
            self._trash(Path(path))
        self.registry.entries = [e for e in self.registry.entries if e.path != path]
        self.registry.save()
        self.log.info("студия: %s — в корзину и из реестра", entry.name)
        return {"ok": True, "text": f"«{entry.title or entry.name}» в корзине, из реестра убрана"}

    def _api_gallery_delete(self, data: dict) -> dict:
        """Trash a gallery image and its sidecar only from the two designated directories."""
        path = Path(str(data.get("path") or ""))
        homes = [d.resolve() for d in (self._out(), self._comfy_out()) if d is not None]
        if not path.is_file() or path.parent.resolve() not in homes:
            raise ValueError("картинка не из галереи")
        scope = str(data.get("_scope") or "")
        if scope and self._passport_of(path).get("scope") != scope:
            raise ValueError("это не твоя картинка")
        self._trash(path)
        passport = path.with_suffix(".json")
        if passport.is_file():
            self._trash(passport)
        return {"ok": True}
