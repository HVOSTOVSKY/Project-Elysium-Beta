"""Versioned storage for Irida documents and their assets."""

from __future__ import annotations

import json
import logging
import re
import secrets
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from ely.core.studio_store import atomic_write, next_revision, revision, write_guard

_log = logging.getLogger("ely.design.docs")
_SNAPSHOT = re.compile(r"[0-9]{1,12}\.[0-9]{3}\.json")
VERSIONS = 30
MAX_BYTES = 20 << 20

PRESETS = {
    "slide": ("Слайд 16:9", 1920, 1080),
    "post": ("Пост 1:1", 1080, 1080),
    "story": ("Сторис 9:16", 1080, 1920),
    "logo": ("Логотип", 1024, 1024),
    "card": ("Визитка", 1050, 600),
    "a4": ("A4", 1240, 1754),
    "site": ("Сайт 1440", 1440, 3200),
    "phone": ("Телефон 390", 390, 844),
}

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")

class Conflict(Exception):
    """Signal a revision mismatch when a document changed after opening."""

    def __init__(self, updated: float):
        super().__init__(f"документ изменился ({updated})")
        self.updated = updated

class Docs:
    def __init__(self, home: Path):
        self.root = Path(home) / "docs"

    def _dir(self, doc_id: str) -> Path | None:
        if not isinstance(doc_id, str) or not _ID.fullmatch(doc_id):
            return None
        d = self.root / doc_id
        if d.is_symlink() or self.root.is_symlink():
            raise ValueError("Ссылка вместо папки документа")
        return d

    def new(self, title: str, preset: str = "slide", w: float = 0, h: float = 0, bg: str = "") -> dict:
        return self.publish(self.draft(title, preset, w, h, bg))

    @staticmethod
    def draft(title: str, preset: str = "slide", w: float = 0, h: float = 0, bg: str = "") -> dict:

        label, pw, ph = PRESETS.get(preset, ("Свой размер", 1920, 1080))
        def clamp(v):
            return int(max(1, min(16384, round(float(v or 0)))))
        if preset == "custom":
            w, h = clamp(w), clamp(h)
        else:
            w, h = (clamp(w) if w else pw), (clamp(h) if h else ph)
        doc_id = time.strftime("%Y%m%d") + "-" + secrets.token_hex(3)
        fills = [] if bg == "transparent" else [{"kind": "solid", "color": bg if bg.startswith("#") else "bg"}]
        frame = {"id": "f1", "kind": "frame", "name": f"{label} 1", "x": 0, "y": 0, "w": w, "h": h,
                 "fills": fills, "children": []}
        return {"id": doc_id, "title": title.strip() or label, "preset": preset,
               "pages": [{"name": "Страница 1", "frames": [frame]}],
               "colors": [["bg", "#ffffff"], ["ink", "#16121f"], ["accent", "#7c5cff"]],
               "updated": 0.0}

    @staticmethod
    def _encode(doc: dict) -> str:
        raw = json.dumps(doc, ensure_ascii=False, allow_nan=False)
        if len(raw.encode()) > MAX_BYTES:
            raise ValueError("документ больше 20 МБ — картинки кладите в ассеты")
        return raw

    def publish(self, doc: dict, prepare: Callable[[Path], None] | None = None,
                *, origin: dict | None = None) -> dict:
        """Publish the document and its assets without holding the lock during media writes."""
        target = self._dir(doc["id"])
        if target is None:
            raise ValueError("неверный id документа")
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".draft-") as folder:
            staged = Path(folder) / "ready"
            assets = staged / "assets"
            assets.mkdir(parents=True)
            if prepare is not None:
                prepare(assets)
            self._validate(doc, target.name)
            body = dict(doc, updated=next_revision(0))
            atomic_write(staged / "doc.json", self._encode(body))
            with write_guard(self.root):
                if origin is not None:
                    current = self.get(origin["id"])
                    if current is None or current["updated"] != origin["updated"]:
                        raise Conflict(current["updated"] if current else 0.0)
                if target.exists() or target.is_symlink():
                    raise Conflict((self.get(target.name) or {}).get("updated", 0.0))
                staged.rename(target)
        return body

    def get(self, doc_id: str) -> dict | None:
        d = self._dir(doc_id)
        if d is None or not (d / "doc.json").is_file():
            return None
        file = d / "doc.json"
        if file.is_symlink():
            raise ValueError("Ссылка вместо файла документа")
        doc = json.loads(file.read_text(encoding="utf-8"))
        self._validate(doc, doc_id)
        return doc

    @staticmethod
    def _validate(doc: dict, doc_id: str) -> None:
        if (not isinstance(doc, dict) or doc.get("id") != doc_id
                or not isinstance(doc.get("pages"), list)
                or any(not isinstance(page, dict) or not isinstance(page.get("frames"), list)
                       or not all(isinstance(frame, dict) for frame in page["frames"])
                       for page in doc["pages"])):
            raise ValueError("Повреждён документ")
        revision(doc.get("updated", 0))

    def save(self, doc: dict, expect: float | None) -> dict:
        if not isinstance(doc, dict):
            raise ValueError("Неверный формат документа")
        d = self._dir(doc.get("id", ""))
        if d is None:
            raise ValueError("неверный id документа")
        self._validate(doc, d.name)
        with write_guard(self.root):
            old = self.get(d.name)
            at = revision(old.get("updated", 0)) if old else 0.0
            if expect is not None and abs(at - revision(expect)) > 1e-6:
                raise Conflict(at)
            body = dict(doc, updated=next_revision(at))
            raw = self._encode(body)
            self.assets(d.name)
            vers = d / "versions"
            if old is not None:
                atomic_write(vers / f"{at:.3f}.json", json.dumps(old, ensure_ascii=False))
            atomic_write(d / "doc.json", raw)
            if old is not None:
                try:
                    for stale in self.versions(d.name)[:-VERSIONS]:
                        stale.unlink(missing_ok=True)
                except OSError as error:
                    _log.warning("Saved %s but could not prune old revisions: %s", d.name, error)
            return body

    def versions(self, doc_id: str) -> list[Path]:
        d = self._dir(doc_id)
        if d is None:
            return []
        folder = d / "versions"
        if folder.is_symlink() or not folder.is_dir():
            return []
        return sorted(
            (path for path in folder.iterdir() if _SNAPSHOT.fullmatch(path.name)
             and not path.is_symlink() and path.is_file()),
            key=lambda path: float(path.stem),
        )

    def assets(self, doc_id: str) -> Path:
        d = self._dir(doc_id)
        if d is None:
            raise ValueError("неверный id документа")
        if (d / "assets").is_symlink():
            raise ValueError("Ссылка вместо папки ресурсов")
        (d / "assets").mkdir(parents=True, exist_ok=True)
        return d / "assets"

    def list(self) -> list[dict]:
        out = []
        for f in self.root.glob("*/doc.json") if self.root.is_dir() else []:
            try:
                doc = self.get(f.parent.name)
                if doc is None:
                    continue
            except (OSError, ValueError, OverflowError) as error:
                _log.warning("Skipping unreadable document %s: %s", f.parent.name, error)
                continue
            frames = sum(len(p.get("frames", [])) for p in doc.get("pages", []))
            out.append({"id": doc.get("id", f.parent.name), "title": doc.get("title", ""),
                        "preset": doc.get("preset", ""), "updated": doc.get("updated", 0), "frames": frames})
        out.sort(key=lambda x: -float(x["updated"] or 0))
        return out

    def rename(self, doc_id: str, title: str) -> dict:
        doc = self.get(doc_id)
        title = title.strip()[:120]
        if doc is None or not title:
            return {"error": "нет документа или пустое имя"}
        doc["title"] = title
        saved = self.save(doc, expect=doc.get("updated", 0))
        return {"id": doc_id, "title": title, "updated": saved["updated"]}

    def copy(self, doc_id: str) -> dict:
        doc = self.get(doc_id)
        if doc is None:
            return {"error": "нет такого документа"}
        twin = dict(doc, id=time.strftime("%Y%m%d") + "-" + secrets.token_hex(3), title=f"{doc.get('title', '')} (копия)", updated=0.0)
        src = self.root / doc_id / "assets"

        def duplicate(dst: Path) -> None:
            if src.is_symlink():
                raise ValueError("Ссылка вместо папки ресурсов")
            if src.is_dir():
                for f in src.iterdir():
                    if f.name != ".studio.lock" and f.is_file() and not f.is_symlink():
                        shutil.copy2(f, dst / f.name)

        saved = self.publish(twin, duplicate, origin=doc)
        return {"doc": saved}

    def delete(self, doc_id: str) -> dict:
        """Move the document to $ELY_HOME/design/trash for recovery."""
        d = self._dir(doc_id)
        if d is None or not d.is_dir():
            return {"error": "нет такого документа"}
        trash = self.root.parent / "trash"
        trash.mkdir(parents=True, exist_ok=True)
        with write_guard(self.root):
            shutil.move(str(d), str(trash / f"{doc_id}.{time.time_ns()}"))
        return {"deleted": doc_id, "result": "документ в design/trash — вернуть можно оттуда"}

    def action(self, data: dict) -> dict:
        """Handle list, new, get, save, rename, copy and delete at /api/design/doc."""
        try:
            return self._action(data)
        except Conflict as error:
            return {"saved": False, "conflict": True, "updated": error.updated,
                    "result": "Документ изменили в другом месте. Открой заново."}
        except (TypeError, ValueError, OSError, OverflowError) as error:
            return {"saved": False, "error": str(error), "result": str(error)}

    def _action(self, data: dict) -> dict:
        act = data.get("action", "")
        if act == "list":
            return {"docs": self.list(), "presets": {k: v[0] for k, v in PRESETS.items()}}
        if act == "new":
            return {"doc": self.new(str(data.get("title", "")), str(data.get("preset", "slide")),
                                    float(data.get("w") or 0), float(data.get("h") or 0), str(data.get("bg") or ""))}
        if act == "rename":
            return self.rename(str(data.get("id", "")), str(data.get("title", "")))
        if act == "copy":
            return self.copy(str(data.get("id", "")))
        if act == "delete":
            return self.delete(str(data.get("id", "")))
        if act == "get":
            doc = self.get(str(data.get("id", "")))
            return {"doc": doc} if doc is not None else {"error": "нет такого документа"}
        if act == "save":
            doc = self.save(data.get("doc") or {}, data.get("expect"))
            return {"saved": True, "updated": doc["updated"]}
        return {"error": f"неизвестное действие «{act}»"}
