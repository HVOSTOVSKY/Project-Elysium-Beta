"""Render a local, user-provided avatar in a factory Blender session."""

import subprocess
import uuid
from pathlib import Path

from ely.dependencies import executable
from ely.kernel import Plugin, Risk, tool


class Avatar(Plugin):
    def setup(self, ctx):
        self.blender = executable("blender")
        if not self.blender:
            raise ValueError("Blender")
        self.folder = ctx.home / "avatar"

    @tool("Render a portrait of the configured GLB avatar in Blender.", risk=Risk.WRITE)
    def avatar_preview(self, yaw: int = 0) -> str:
        source = self.folder / "avatar.glb"
        if not source.is_file() or source.is_symlink():
            raise ValueError("avatar/avatar.glb")
        target = self.folder / (uuid.uuid4().hex + ".png")
        subprocess.run(
            [
                self.blender,
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "--python",
                str(Path(__file__).with_name("portrait.py")),
                "--",
                str(source),
                str(target),
                str(yaw % 360),
            ],
            capture_output=True,
            check=True,
            timeout=300,
        )
        if not target.is_file():
            raise ValueError("missing render")
        return str(target)
