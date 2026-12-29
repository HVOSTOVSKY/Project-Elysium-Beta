"""Share studio outputs through the application registry for the local owner."""

from __future__ import annotations

import json
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any

from ely.core.creative import creative as sketch_queue
from ely.core.music_root import music_path
from ely.core.scope import current_role, current_scope
from ely.kernel import Context, Manifest, Plugin, Risk, tool

from .catalog import LOCATIONS, TARGETS, Asset, checked_picture, describe, local_files
from .creative import THEMES, Session, session_status, validate


class StudiosPlugin(Plugin):
    manifest = Manifest(name="studios", version="0.1.0",
                        provides=["tool:studio_assets", "tool:studio_transfer", "tool:studio_sketch", "tool:studio_sketch_status"],
                        permissions=["fs_write"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.home = Path(ctx.cfg.paths.home).resolve()
        self.app: Any = None

    def _owner(self):
        if current_role() != "admin":
            raise ValueError("Обмен между студиями доступен только владельцу")

    def _plugin(self, name):
        entry = self.app.registry.plugins.get(name)
        instance = getattr(entry, "instance", None)
        if instance is None:
            raise ValueError(f"Плагин {name} недоступен")
        return instance

    def _items(self, source: str):
        if source == "gamesmith":
            games = self._plugin("desktop").game_panel("cards", "")
            for card in games["cards"]:
                for key in ("header", "capsule", "hero", "logo", "icon"):
                    if card.get(key) and (asset := describe(source, Path(card[key]))):
                        if asset.kind == "image":
                            yield asset
            return
        if source and source not in LOCATIONS:
            raise ValueError("Неизвестная студия")
        for name in ([source] if source else LOCATIONS):
            yield from local_files(self.home, name)

    def assets(self, source: str = "", limit: int = 24, offset: int = 0) -> dict:
        self._owner()
        start = max(0, int(offset))
        count = min(100, max(1, int(limit)))
        found = {item.id: item for item in self._items(source)}
        ordered = sorted(found.values(), key=lambda a: (a.modified, a.id), reverse=True)
        return {"assets": [a.row() for a in ordered[start:start + count]],
                "total": len(found)}

    def _folder(self, relative: str) -> Path:
        if relative == "music" or relative.startswith("music/"):
            return music_path(self.home, Path(relative).relative_to("music"))
        folder = self.home / relative
        if folder.resolve() != folder:
            raise ValueError("Папка назначения указывает за пределы студии")
        return folder

    def _design(self, asset: Asset, design) -> dict:
        w, h = checked_picture(asset.path)
        docs = design.docs
        doc = docs.draft(asset.path.stem, "custom", w, h, "transparent")

        def attach(folder: Path) -> None:
            path = asset.copy(folder)
            doc["pages"][0]["frames"][0]["children"].append({
                "id": "img1", "kind": "image", "image": path.name, "name": asset.path.stem,
                "x": 0, "y": 0, "w": w, "h": h, "opacity": 1.0,
            })

        saved = docs.publish(doc, attach)
        return {"document": saved["id"], "updated": saved["updated"]}

    def transfer(self, ident: str, target: str) -> dict:
        self._owner()
        if not re.fullmatch(r"[a-z]+-[0-9a-f]{24}", ident):
            raise ValueError("Нужен идентификатор из studio_assets")
        asset = next((a for a in self._items(ident.split("-")[0]) if a.id == ident), None)
        if not asset:
            raise ValueError("Файл изменился или недоступен. Обнови список.")
        if target not in TARGETS[asset.kind]:
            raise ValueError(f"Студия {target} не поддерживает этот тип файла")
        plugin = self._plugin("imagegen" if target == "imagine" else target)
        if target == "design":
            result = self._design(asset, plugin)
        elif target == "video":
            web = self._plugin("local_web")
            result = plugin.import_asset(web, lambda: asset.copy(self._folder("video/assets")))
        elif target == "music":
            folder = self._folder("music/samples/Студии")
            if asset.kind == "video":
                path = plugin.library.import_soundtrack(asset.copy(self._folder("video/assets")), folder)
            else:
                path = asset.copy(folder)
            result = {"sample": path.relative_to(plugin.library.root.resolve()).as_posix()}
        else:
            result = {"reference": str(asset.copy(self._folder("imagegen/references")))}
        self._require_context().bus.emit("studio.transferred", source=asset.source, target=target,
                          asset_id=asset.id, kind=asset.kind)
        return {"ok": True, "target": target, **result}

    @tool("List studio assets by source with pagination.")
    def studio_assets(self, source: str = "", limit: int = 12, offset: int = 0) -> str:
        try:
            return json.dumps(self.assets(source, limit, offset), ensure_ascii=False)
        except (ValueError, OSError, TypeError) as error:
            return f"ОШИБКА: {error}"

    @tool("Transfer a selected asset to the requested studio using its ID.",
          risk=Risk.WRITE)
    def studio_transfer(self, asset_id: str, target: str) -> str:
        try:
            return json.dumps(self.transfer(asset_id, target), ensure_ascii=False)
        except (ValueError, OSError, TypeError, subprocess.SubprocessError) as error:
            return f"ОШИБКА: {error}"

    @tool(
        "Prepare a studio sketch from the creative brief, tempo and optional references. Include "
        "video or narration only when requested.",
        risk=Risk.WRITE,
    )
    def studio_sketch(
        self,
        title: str,
        style: str = "dusk",
        bpm: int = 0,
        seed: int = 42,
        reference: str = "",
        subject: str = "",
        feedback: str = "",
        video: bool = False,
        narration: str = "",
    ) -> str:
        try:
            self._owner()
            validate(title, style, bpm, seed, subject, feedback, narration)
            if type(video) is not bool or (narration and not video):
                raise ValueError("Для озвучки включи video")
            asset = None
            if reference:
                if not re.fullmatch(r"(imagine|design)-[0-9a-f]{24}", reference):
                    raise ValueError("Используй id картинки из studio_assets")
                asset = next(
                    (
                        a
                        for a in self._items(reference.split("-")[0])
                        if a.id == reference and a.kind == "image"
                    ),
                    None,
                )
                if not asset:
                    raise ValueError("Референс изменился или недоступен")
            job = uuid.uuid4().hex
            cfg = {
                "title": title.strip(),
                "style": style,
                "bpm": bpm or THEMES[style][0],
                "seed": seed,
                "subject": subject,
                "feedback": feedback,
                "video": video,
                "narration": narration,
            }
            session = Session(self, job, cfg, asset)
            session.enqueue(sketch_queue, current_scope())
            return json.dumps({"id": job, "status": "queued"})
        except (TypeError, ValueError, RuntimeError, OSError) as error:
            return f"ОШИБКА: {error}"

    @tool(
        "Check progress and outputs of a studio sketch by ID."
    )
    def studio_sketch_status(self, id: str) -> str:
        try:
            self._owner()
            if not re.fullmatch("[0-9a-f]{32}", id):
                raise ValueError("Некорректный id эскиза")
            return session_status(self._folder(f"studios/sketches/{id}/status.json"))
        except (TypeError, ValueError, OSError) as error:
            return f"ОШИБКА: {error}"
