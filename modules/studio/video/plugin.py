"""Video timeline commands for local sessions and the studio panel."""

import json
import shutil
from pathlib import Path

from ely.kernel import Manifest, Plugin, Risk, tool


class VideoPlugin(Plugin):
    manifest = Manifest(name="video", version="0.2.0")

    def setup(self, ctx):
        if not all(shutil.which(p) for p in ("ffmpeg", "ffprobe")):
            raise ValueError("FFmpeg + ffprobe")
        from .studio import Studio

        self.studio = Studio(ctx.home)
        self.inbox = self.studio.base / "import"
        self.inbox.mkdir(exist_ok=True)

    def teardown(self):
        studio = getattr(self, "studio", None)
        if studio is not None:
            studio.close()
        super().teardown()

    @staticmethod
    def handle(web, data):
        from .studio import handle

        return handle(web, data)

    @tool(
        "Manage a local timeline. Actions state, new, import (filename in video/import), split (index and seconds), trim (index, start and seconds), left, right, duplicate, undo, preview or export. Clip indices start at zero.",
        risk=Risk.WRITE,
    )
    def video_edit(
        self,
        action: str,
        filename: str = "",
        index: int = 0,
        seconds: float = 0,
        start: float = 0,
    ) -> str:
        if action in ("preview", "export"):
            return self.studio.render_file(action == "preview")
        with self.studio.lock:
            data = {"action": action, "index": index}
            if action == "import":
                source = (self.inbox / filename).resolve(strict=True)
                if source.parent != self.inbox.resolve() or not source.is_file():
                    raise ValueError("video/import")
                data["paths"] = [str(source)]
            elif action == "split":
                data["at"] = seconds
            elif action == "trim":
                data.update(action="edit", duration=seconds, start=start)
            elif action not in ("new", "left", "right", "duplicate", "undo", "state"):
                raise ValueError("unknown action")
            if action != "state":
                self.studio.call(data)
            return json.dumps(
                {
                    "title": self.studio.p["title"],
                    "clips": [
                        {
                            "name": Path(c["path"]).name,
                            "seconds": c["duration"],
                            "kind": c["kind"],
                        }
                        for c in self.studio.p["clips"]
                    ],
                },
                ensure_ascii=False,
            )

    @staticmethod
    def sketch_api():
        from .creative import timeline
        from .render import probe, render
        from .studio import _project

        return timeline, _project, probe, render

    @staticmethod
    def import_asset(web, copy_media):
        from .studio import current

        return current(web).import_asset(copy_media)
