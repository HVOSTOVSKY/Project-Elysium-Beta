"""Access Civitai metadata, resolve links and download files."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://civitai.com/api/v1"
USER_AGENT = "Elysium/0.6 (civitai)"
TOKEN_ENV = "ELY_CIVITAI_TOKEN"

_FOLDERS = {"lora": "loras", "locon": "loras", "dora": "loras", "lycoris": "loras",
            "checkpoint": "checkpoints", "vae": "vae"}

KINDS = {"lora": "LORA", "лора": "LORA", "locon": "LoCon", "dora": "DoRA",
         "checkpoint": "Checkpoint", "model": "Checkpoint", "модель": "Checkpoint",
         "vae": "VAE"}

_IMAGE = re.compile(r"civitai\.(?:com|red)/images/(\d+)", re.I)
_MODEL = re.compile(r"civitai\.(?:com|red)/models/(\d+)", re.I)
_VERSION = re.compile(r"modelVersionId=(\d+)", re.I)

def token(profile=None) -> str:
    """Use the loaded profile snapshot, even when it has no credential."""
    cfg = getattr(getattr(profile, "ctx", None), "cfg", None)
    env = getattr(cfg, "environment", None)
    value = (os.environ if env is None else env).get(TOKEN_ENV)
    return value.strip() if isinstance(value, str) else ""


def _request(url: str, tok: str) -> urllib.request.Request:
    origin = urllib.parse.urlsplit(url)
    if origin.scheme != "https" or origin.netloc.lower() not in {
        "civitai.com", "civitai.com:443", "www.civitai.com", "www.civitai.com:443",
    }:
        raise ValueError("Unexpected Civitai origin")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if tok:
        # Only the initial request needs the key. Storage redirects are signed.
        request.add_unredirected_header("Authorization", f"Bearer {tok}")
    return request


def get(path: str, params: dict | None = None, *, profile=None) -> dict:
    query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in ("", None)})
    url = f"{API}{path}" + (f"?{query}" if query else "")
    try:
        with urllib.request.urlopen(_request(url, token(profile)), timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as error:
        return {"_error": f"HTTP {error.code}"}
    except (OSError, ValueError) as error:
        return {"_error": type(error).__name__}

def image_id(text: str) -> int | None:
    """Parse a numeric image ID or a link from either supported domain."""
    text = str(text or "").strip()
    found = _IMAGE.search(text)
    if found:
        return int(found.group(1))
    return int(text) if text.isdigit() else None

def meta_of(item: dict) -> dict:

    meta = item.get("meta") or {}
    if not isinstance(meta, dict):
        return {}
    if isinstance(meta.get("meta"), dict):
        meta = meta["meta"]
    return meta if isinstance(meta, dict) else {}

def model_ref(text: str) -> tuple[int, int]:
    """Extract model and version IDs from a model link or return zeros."""
    found = _MODEL.search(str(text or ""))
    if not found:
        return 0, 0
    version = _VERSION.search(str(text))
    return int(found.group(1)), int(version.group(1)) if version else 0

def folder_for(kind: str) -> str:
    return _FOLDERS.get(str(kind or "").lower(), "")

def resources(meta: dict) -> list[dict]:

    out: list[dict] = []
    seen: set = set()

    def add(name="", kind="", weight=None, digest="", version=0):
        key = version or digest.lower() or name.lower()
        if not key or key in seen:
            return
        seen.add(key)
        if digest:
            seen.add(digest.lower())
        out.append({"name": name, "kind": kind.lower(), "weight": weight,
                    "hash": digest.lower(), "version_id": int(version or 0)})

    def rows(key):
        value = meta.get(key)
        return value if isinstance(value, list) else []

    for row in rows("civitaiResources"):
        if isinstance(row, dict):
            version = str(row.get("modelVersionId") or "")
            if version.isdecimal() and len(version) < 19:
                add(kind=str(row.get("type") or ""), weight=row.get("weight"), version=int(version))
    for row in rows("resources") + rows("additionalResources"):
        if isinstance(row, dict):
            name = re.sub(r"\.safetensors$", "", str(row.get("name") or ""))
            add(name=name, kind=str(row.get("type") or ""), weight=row.get("weight")
                if row.get("weight") is not None else row.get("strength"),
                digest=str(row.get("hash") or ""))
    hashes = meta.get("hashes")
    for label, digest in (hashes if isinstance(hashes, dict) else {}).items():
        kind, _, name = str(label).partition(":")
        add(name=name or kind, kind="lora" if name else kind, digest=str(digest or ""))
    return out

def primary_file(version: dict) -> dict:
    """Prefer the primary weights file, then the first safetensors file."""
    files = [f for f in version.get("files") or [] if isinstance(f, dict)]
    for f in files:
        if f.get("primary"):
            return f
    for f in files:
        if str(f.get("name", "")).endswith(".safetensors"):
            return f
    return files[0] if files else {}

def triggers(version: dict) -> str:
    """Split comma-separated trigger words and discard empty trailing fields."""
    words = [str(w).strip().strip(",.").strip() for w in version.get("trainedWords") or []]
    return ", ".join(w for w in words if w)

def size_text(size_kb: float) -> str:
    mb = float(size_kb or 0) / 1024
    return f"{mb / 1024:.1f} ГБ" if mb >= 1024 else f"{mb:.0f} МБ"

IMAGE_LIMIT = 12 * 2**20

def fetch_image(url: str, dest: Path) -> bool:
    """Fetch an example of up to 12 MB from image.civitai.com only."""
    if not str(url).startswith("https://image.civitai.com/"):
        return False
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            if not str(resp.headers.get("Content-Type", "")).startswith("image/"):
                return False
            body = resp.read(IMAGE_LIMIT + 1)
    except (OSError, ValueError):
        return False
    if len(body) > IMAGE_LIMIT or not body:
        return False
    dest.write_bytes(body)
    return True

def _open(url: str, tok: str):
    return urllib.request.urlopen(_request(url, tok), timeout=60)

def _download_target(dest: Path, digest: str) -> tuple[Path, bool]:
    """Choose an unused filename or verify the existing file by its full digest."""
    for width in (0, *range(12, 65, 4)):
        target = dest.with_name(f"{dest.stem}--{digest[:width]}{dest.suffix}") if width else dest
        try:
            with target.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() == digest:
                    return target, True
        except FileNotFoundError:
            return target, False
    raise FileExistsError("даже имя с полным SHA256 занято другим содержимым")

def download(url: str, dest: Path, sha256: str, token: str,
             progress=None) -> tuple[bool, str]:

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    done = 0
    try:
        if re.fullmatch(r"[0-9a-fA-F]{64}", sha256):
            target, present = _download_target(dest, sha256.lower())
            if present:
                return True, f"{target.name} уже есть в {target.parent} — SHA256 совпал"

        with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".civitai-",
                                         suffix=".part") as out:
            with _open(url, token) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                while chunk := resp.read(1 << 20):
                    out.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
            actual = digest.hexdigest()
            if sha256 and actual != sha256.lower():
                return False, "SHA256 не совпал с карточкой Civitai — файл выброшен"
            out.flush()
            while True:
                target, present = _download_target(dest, actual)
                if present:
                    return True, f"{target.name} уже есть в {target.parent} — SHA256 совпал"
                try:
                    os.link(out.name, target)
                    return True, f"{target.name}, {done / 2**20:.0f} МБ"
                except FileExistsError:
                    continue
    except urllib.error.HTTPError as error:
        hint = " (ключ не подошёл или нет доступа)" if error.code in (401, 403) else ""
        return False, f"Civitai ответил HTTP {error.code}{hint}"
    except (OSError, ValueError) as error:
        return False, f"закачка оборвалась: {type(error).__name__}"
