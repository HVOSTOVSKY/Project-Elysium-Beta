"""Give studio outputs versioned identifiers and allow independent copies."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ely.core.music_root import music_path
from ely.core.scope import current_scope
from ely.core.studio_store import write_guard

IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
AUDIO = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}
VIDEO = {".mov", ".avi", ".mkv", ".webm", ".mp4", ".m4v"}
LOCATIONS = {
    "imagine": ("imagegen/out",),
    "music": ("music/renders", "music/generations"),
    "video": ("video/exports", "video/generated"),
    "design": ("design/docs",),
}
TARGETS = {"image": ("design", "video", "imagine"), "audio": ("music", "video"),
           "video": ("video", "music")}

def _version(source: str, path: Path, info: os.stat_result) -> str:
    stamp = (str(path), info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)
    return source + "-" + hashlib.sha256(repr(stamp).encode()).hexdigest()[:24]

@dataclass(frozen=True)
class Asset:
    id: str
    source: str
    path: Path
    kind: str
    size: int
    modified: int

    def row(self) -> dict:
        title = self.path.parent.name if self.source == "design" else self.path.stem
        return {"id": self.id, "name": self.path.name, "title": title, "source": self.source,
                "kind": self.kind, "bytes": self.size, "modified": self.modified // 1_000_000,
                "targets": list(TARGETS[self.kind])}

    def copy(self, folder: Path) -> Path:
        """Stream a copy and verify its revision before and after reading."""
        digest = hashlib.sha256()
        if folder.is_symlink():
            raise ValueError("Папка назначения является ссылкой")
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder, prefix=".transfer-") as scratch:
            tmp = Path(scratch) / "media"
            with self.path.open("rb") as stream, tmp.open("wb") as out:
                if _version(self.source, self.path, os.fstat(stream.fileno())) != self.id:
                    raise ValueError("Исходный файл изменился")
                while data := stream.read(1024 * 1024):
                    digest.update(data)
                    out.write(data)
                if (_version(self.source, self.path, os.fstat(stream.fileno())) != self.id
                        or out.tell() != self.size):
                    raise ValueError("Файл изменился при копировании")
            target = folder / (digest.hexdigest()[:32] + self.path.suffix.lower())
            with write_guard(folder):
                if target.is_symlink():
                    raise ValueError("Ссылка вместо файла назначения")
                tmp.replace(target)
            return target

def checked_picture(path: Path) -> tuple[int, int]:
    """Validate the file structure and decode pixels before publishing."""
    from PIL import Image

    try:
        with Image.open(path) as image:
            w, h = image.size
            if max(w, h) > 16384 or w * h > 64_000_000:
                raise ValueError("Слишком большое изображение для макета")
            image.verify()
        with Image.open(path) as image:
            if image.size != (w, h):
                raise ValueError("Изображение изменилось при проверке")
            image.load()
    except (Image.DecompressionBombError, SyntaxError, OSError) as error:
        raise ValueError("Не удалось проверить изображение для макета") from error
    return w, h

def describe(source: str, path: Path) -> Asset | None:
    suffix = path.suffix.lower()
    if suffix in IMAGES:
        kind = "image"
    elif suffix in AUDIO:
        kind = "audio"
    elif suffix in VIDEO:
        kind = "video"
    else:
        return None
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or not info.st_size or path.name.startswith("."):
        return None
    return Asset(_version(source, path, info), source, path, kind, info.st_size, info.st_mtime_ns)

def _local_picture(path: Path) -> bool:
    meta = path.with_suffix(".json")
    try:
        info = meta.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 8 * 1024 * 1024:
            return False
        passport = json.loads(meta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return not path.name.startswith("imagine-")
    except (ValueError, OSError):
        return False
    return isinstance(passport, dict) and passport.get("scope", "") in (
        "", "desktop:imagine", "will:art", "default", current_scope())

def _owner_master(path: Path, profile_path: Path) -> bool:
    if path.suffix != ".flac" or not path.stem.startswith("ace"):
        return False
    meta = path.with_suffix(".json")
    try:
        info = meta.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 8 * 1024 * 1024:
            return False
        job = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(job, dict) and job.get("status") == "complete"
            and job.get("operation") != "upload" and not job.get("scope")
            and job.get("id") == path.stem and job.get("file") in (str(path), str(profile_path)))

def local_files(home: Path, source: str):
    for location in LOCATIONS[source]:
        folder = home / location
        if source == "music":
            try:
                folder = music_path(home, folder.relative_to(home / "music"))
            except ValueError:
                continue
        if not folder.is_dir() or folder.resolve() != folder:
            continue
        for path in folder.glob("*/preview.png" if source == "design" else "*"):
            if location == "music/generations" and not _owner_master(path, home / location / path.name):
                continue
            if path.parent.is_symlink() or not (asset := describe(source, path)):
                continue
            if source == "imagine" and (asset.kind != "image" or not _local_picture(path)):
                continue
            yield asset
