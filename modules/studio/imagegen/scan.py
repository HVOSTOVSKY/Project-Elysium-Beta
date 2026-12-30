"""Add newly discovered model files to the registry."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import struct
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path

from ely.core import quiet

from .paths import file_present, library_paths

_log = logging.getLogger("ely.imagegen.scan")
_is_junction = getattr(os.path, "isjunction", lambda _: False)

USER_AGENT = "Elysium/0.1 (image registry)"
API = "https://civitai.com/api/v1"

KINDS = ("checkpoints", "diffusion_models", "loras", "vae", "text_encoders",
         "clip", "unet")
PAUSE = 0.35

def _version(path: Path) -> str:
    info = path.stat()
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"

def sha256(path: Path, cache: dict) -> str:
    version = _version(path)
    key = str(path)
    hit = cache.get(key)
    if isinstance(hit, dict) and hit.get("version") == version:
        value = hit.get("sha256")
        if isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value):
            return value
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 22):
            digest.update(chunk)
    if _version(path) != version:
        raise OSError(f"Файл изменён во время чтения: {path}")
    result = digest.hexdigest()
    cache[key] = {"version": version, "sha256": result}
    return result

def _get(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        return {"_error": f"HTTP {error.code}"}
    except Exception as error:
        return {"_error": type(error).__name__}

def by_hash(digest: str) -> dict:
    return _get(f"{API}/model-versions/by-hash/{digest}")

def model_card(model_id: int) -> dict:
    return _get(f"{API}/models/{model_id}")

def local_meta(path: Path) -> dict:
    """Read embedded safetensors metadata offline."""
    try:
        with path.open("rb") as handle:
            length = struct.unpack("<Q", handle.read(8))[0]
            if length > 64 * 1024 * 1024:
                return {}
            return json.loads(handle.read(length)).get("__metadata__", {})
    except Exception as fault:
        quiet.warn(_log, "scan.local_meta: %s", fault)
        return {}

class Scanner:
    def __init__(self, home: Path, roots: Sequence[str | Path],
                 on_progress=None):

        self.dir = Path(home) / "imagegen"
        self.raw = self.dir / "raw"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.roots = library_paths([str(r) for r in roots])
        self.scanned_dirs: set[Path] = set()
        self.cache_path = self.dir / "hash-cache.json"
        self.say = on_progress or (lambda text: None)
        try:
            self.cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if not isinstance(self.cache, dict):
                raise ValueError("неверный формат кэша")
        except FileNotFoundError:

            self.cache = {}
        except Exception as error:                       # noqa: BLE001

            self.say(f"кэш хэшей не прочитан ({error}) — всё будет "
                     f"пересчитано заново")
            self.cache = {}

    def _known(self, name: str, key: str) -> set:
        path = self.raw / name
        seen = set()
        broken = 0
        if path.exists():
            for line in path.read_bytes().splitlines():
                try:
                    row = json.loads(line)
                    seen.add((row[key], row.get("version")) if key == "path" else row[key])
                except Exception as fault:                        # noqa: BLE001
                    quiet.warn(_log, "scan._known: %s", fault)

                    broken += 1
        if broken:
            self.say(f"в кэше {name} не разобрано строк: {broken} "
                     f"из {broken + len(seen)}")
        return seen

    def _append(self, name: str, record: dict) -> None:
        payload = json.dumps(record, ensure_ascii=False).encode("utf-8") + b"\n"
        with (self.raw / name).open("a+b") as handle:
            # Leave an interrupted record untouched and start a new JSON line.
            if handle.tell():
                handle.seek(-1, os.SEEK_END)
                if handle.read(1) != b"\n":
                    payload = b"\n" + payload
            handle.write(payload)

    def _online_lookup(self, path: Path, kind: str) -> bool:
        """Keep external hash queries limited to the original flat layout."""
        return path.suffix == ".safetensors" and any(
            path.parent == root / kind for root in self.roots
        )

    def files(self) -> list[tuple[Path, str]]:
        self.scanned_dirs.clear()
        found: list[tuple[Path, str]] = []
        for root in self.roots:
            for kind in KINDS:
                for parent, dirs, names in os.walk(root / kind, followlinks=False):
                    base = Path(parent)
                    self.scanned_dirs.add(base)
                    dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                                     and not _is_junction(base / d))
                    for name in sorted(names):
                        path = base / name
                        if path.suffix.lower() not in (".safetensors", ".sft"):
                            continue
                        if not self._online_lookup(path, kind) and path.is_symlink():
                            continue
                        if file_present(path):
                            found.append((path, kind))
        return found

    def scan(self, limit: int = 0) -> dict:

        done_paths = self._known("files.jsonl", "path")
        done_cards = self._known("cards.jsonl", "modelId")
        stats = {"новых": 0, "опознано": 0, "не найдено": 0, "карточек": 0,
                 "осталось": 0}
        for path, kind in self.files():
            try:
                if (str(path), _version(path)) in done_paths:
                    continue
                if limit > 0 and stats["новых"] >= limit:
                    stats["осталось"] += 1
                    continue
                size = path.stat().st_size
                self.say(f"{path.name} ({size / 2**30:.1f} ГБ)")
                digest = sha256(path, self.cache)
            except OSError as error:
                self.say(f"Файл недоступен: {path} ({error})")
                stats["осталось"] += 1
                continue
            stats["новых"] += 1
            with tempfile.TemporaryDirectory(dir=self.dir) as temp:
                tmp = Path(temp) / self.cache_path.name
                tmp.write_text(json.dumps(self.cache), encoding="utf-8")
                tmp.replace(self.cache_path)
            online = self._online_lookup(path, kind)
            data = by_hash(digest) if online else {}
            if not isinstance(data, dict):
                data = {"_error": "неверный ответ каталога"}
            meta = local_meta(path)
            version = self.cache[str(path)]["version"]
            try:
                size = path.stat().st_size
                if _version(path) != version:
                    raise OSError(f"Файл изменён во время сканирования: {path}")
            except OSError as error:
                self.say(str(error))
                stats["осталось"] += 1
                continue
            ok = bool(data) and not data.get("_error")
            stats["опознано" if ok else "не найдено"] += 1
            self._append("files.jsonl", {
                "path": str(path), "name": path.name, "kind": kind,
                "size_gb": round(size / 2**30, 3),
                "sha256": digest, "version": version, "local": meta, "civitai": data})
            model_id = data.get("modelId") if ok else None
            if isinstance(model_id, int) and model_id not in done_cards:
                card = model_card(model_id)
                if not isinstance(card, dict):
                    self.say(f"Некорректная карточка модели {model_id}")
                    time.sleep(PAUSE)
                    continue
                done_cards.add(model_id)
                stats["карточек"] += 1
                text = re.sub(r"<[^>]+>", " ", str(card.get("description") or ""))
                tags = card.get("tags")
                tags = [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []
                self._append("cards.jsonl", {
                    "modelId": model_id, "name": card.get("name"),
                    "type": card.get("type"), "tags": tags,
                    "description": re.sub(r"\s+", " ", text).strip()[:1200],
                    "error": card.get("_error")})
                time.sleep(PAUSE)
            if online:
                time.sleep(PAUSE)
        return stats
