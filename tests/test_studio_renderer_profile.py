"""Check rendering with explicit configuration and an unrelated default profile."""

import logging
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely.core.store import Store
from ely.kernel.config import Config
from modules.studio.design.plugin import DesignPlugin
from modules.studio.music import forge_bank, native
from modules.studio.music.piece import Note, Piece, Track
from modules.studio.music.plugin import MusicPlugin
from modules.studio.studios import creative
from modules.studio.studios.plugin import StudiosPlugin


class RenderProbe(Exception):
    pass


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    active, other = tmp_path / "Активный дом 東京", tmp_path / "other"
    name = "elysium-desktop.exe" if os.name == "nt" else "elysium-desktop"
    for root in (active, other):
        binary = root / "bin" / name
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o755)
    monkeypatch.setenv("ELY_HOME", str(other))
    monkeypatch.delenv("ELY_STUDIO", raising=False)
    monkeypatch.delenv("ELYSIUM_DESKTOP_RENDERER", raising=False)
    config = tmp_path / "ely.toml"
    config.write_text(f'locale="ru"\n[paths]\nhome="{active.name}"\n', encoding="utf-8")
    cfg = Config.load(config)
    assert cfg.paths.home == active
    store = Store(active / "test.db")
    ctx = SimpleNamespace(cfg=cfg, home=active, log=logging.getLogger("pair"), store=store, bus=Mock())
    try:
        yield ctx, active / "bin" / name
    finally:
        store.db.close()


@pytest.mark.parametrize("stage", ["score", "instruments", "design", "arrangement", "cover"])
@pytest.mark.parametrize("explicit", [False, True])
def test_renderer_environment_is_scoped_to_its_job(profiles, monkeypatch, stage, explicit):
    ctx, binary = profiles
    inherited = os.environ["ELY_HOME"]
    if explicit:
        binary = ctx.home.parent / "override" / binary.name
        binary.parent.mkdir()
        binary.touch(mode=0o755)
        monkeypatch.setenv("ELYSIUM_DESKTOP_RENDERER", str(binary))

    def run(args, **kwargs):
        assert Path(args[0]) == binary
        assert kwargs.get("env", os.environ)["ELY_HOME"] == str(ctx.home)
        assert os.environ["ELY_HOME"] == inherited
        raise RenderProbe(args[1])

    monkeypatch.setattr(subprocess, "run", run)
    if stage == "design":
        design = DesignPlugin()
        design.setup(ctx)
        llm = SimpleNamespace(chat_json=Mock(return_value={
            "summary": "color", "ops": [{"do": "bg", "fill": "#112233"}],
        }))
        with pytest.raises(RenderProbe, match="--dz-render"):
            design.compose(llm, "Cover", "post", "Paint the sky blue")
        design.teardown()
        return

    music = MusicPlugin()
    music.setup(ctx)
    try:
        if stage == "score":
            song = Piece("dawn", "Dawn", tracks=[Track("Sea", notes=[Note(63, 0, .25)])])
            with pytest.raises(RenderProbe, match="--render-daw"):
                music.render_files(song)
        elif stage == "instruments":
            with pytest.raises(RenderProbe, match="--forge-catalog"):
                forge_bank.for_plugin(music)
        elif stage == "cover":
            with pytest.raises(RenderProbe, match="--dz-render"):
                creative.paint(binary, "input.json", "preview.png", home=ctx.home)
        else:
            studio = StudiosPlugin()
            studio.setup(ctx)
            monkeypatch.setattr(studio, "_plugin", {"music": music}.__getitem__)
            cfg = {"title": "Dawn", "style": "pulse", "bpm": 120, "seed": 7}
            job = creative.Session(studio, "a" * 32, cfg, None)
            try:
                with pytest.raises(RenderProbe, match="--forge-catalog"):
                    job.build()
            finally:
                job.worker.close()
                studio.teardown()
    finally:
        music.teardown()


def test_missing_binary_cannot_silently_select_the_other_profile(profiles, monkeypatch):
    from modules.studio.design.plugin import _renderer
    ctx, binary = profiles
    binary.unlink()
    monkeypatch.setattr(native.shutil, "which", lambda _: None)
    monkeypatch.delenv("CARGO_TARGET_DIR", raising=False)
    monkeypatch.delenv("CARGO_BUILD_TARGET_DIR", raising=False)
    assert native.executable(ctx.home) != native.executable()
    assert not _renderer(ctx.home)[0]
    assert _renderer()[0]
