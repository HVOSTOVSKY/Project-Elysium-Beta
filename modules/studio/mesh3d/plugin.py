"""Workstation entry point for local mesh jobs."""

from ely.kernel import Manifest, Plugin

from .studio import Studio


class MeshPlugin(Plugin):
    manifest = Manifest(name="mesh3d", version="0.1.0")

    def setup(self, ctx):
        self.studio = Studio(ctx.cfg.paths.home, getattr(ctx.cfg, "mesh3d", None))

    def handle(self, data):
        return self.studio.handle(data)

    def teardown(self):
        self.studio.close()
