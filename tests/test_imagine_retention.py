"""Keep generated artwork by default and test explicit cleanup in temporary directories."""

import logging
import os
import subprocess
from pathlib import Path

import pytest

from modules.studio.imagegen.retention import apply_cleanup, plan_cleanup


def test_only_top_level_regular_files(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "image.png").write_bytes(b"x")
    image = tmp_path / "img.png"
    image.write_bytes(b"x")
    (tmp_path / "alias.png").symlink_to(image)
    if hasattr(os, "mkfifo"):
        os.mkfifo(tmp_path / "pipe")
    assert plan_cleanup(tmp_path, 0) == [image]


@pytest.mark.parametrize("n,mb", [(-1, 0), (1, -1), (0, float("inf")), (0, float("nan"))])
def test_invalid_limits_are_rejected(tmp_path, n, mb):
    with pytest.raises(ValueError):
        plan_cleanup(tmp_path, n, mb)


def test_stable_order_and_protected_newest(tmp_path):
    for name in ("c", "b", "a"):
        f = tmp_path / name
        f.write_bytes(b"x")
        os.utime(f, ns=(1, 1))
    assert plan_cleanup(tmp_path, 1) == [tmp_path / "a", tmp_path / "b"]


def test_unavailable_trash_preserves_both_versions(tmp_path, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("gio")

    monkeypatch.setattr(subprocess, "run", missing)
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    out = tmp_path / "imagegen" / "out"
    out.mkdir(parents=True)
    image = out / "same.png"
    for version in (b"first", b"second"):
        image.write_bytes(version)
        assert apply_cleanup(out, 0) == [str(image)]
    saved = (tmp_path / "backups" / "trash").rglob("same.png")
    assert sorted(p.read_bytes() for p in saved) == [b"first", b"second"]


def test_root_symlink_is_not_a_cleanup_target(tmp_path):
    real = tmp_path / "actual"
    real.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(real)
    with pytest.raises(ValueError):
        plan_cleanup(link, 0)


def test_failed_stat_is_logged(tmp_path, monkeypatch, caplog):
    file = tmp_path / "locked"
    file.touch()
    original = Path.lstat

    def stat(path):
        if path == file:
            raise PermissionError("locked")
        return original(path)
    monkeypatch.setattr(Path, "lstat", stat)
    assert not plan_cleanup(tmp_path, 0)
    assert "locked" in caplog.text


def test_rotated_file_replaced_after_plan_is_preserved(tmp_path, monkeypatch):
    from modules.studio.imagegen.cleanup import move_to_trash
    file = tmp_path / "fresh"
    file.write_bytes(b"old")
    before = file.lstat()
    file.write_bytes(b"new upload")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("replacement removed"))
    assert move_to_trash([(file, before)], home=tmp_path) == []
    assert file.read_bytes() == b"new upload"


def test_keep_drawings_by_default(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from modules.studio.imagegen import retention
    from modules.studio.imagegen.plugin import ImagegenPlugin

    calls = []
    monkeypatch.setattr(retention, "apply_cleanup", lambda *a, **kw: calls.append((a, kw)) or ["old.png"])
    studio = ImagegenPlugin()
    studio.dir = tmp_path
    studio.ctx = SimpleNamespace(cfg=SimpleNamespace(imagegen={}))
    studio.log = logging.getLogger(__name__)
    studio._drawn = {}
    for i in range(90):
        studio.remember_drawing({"scope": "home", "source": "imagine", "paths": [f"{i}.png"]})
    assert studio._last_drawn["home"] == "89.png"
    assert not calls
    for value in (None, False, "false", "true", 1):
        studio.ctx.cfg.imagegen["auto_cleanup_on_low_disk"] = value
        assert studio.cleanup_under_pressure() == []
    assert not calls
    studio.ctx.cfg.imagegen["auto_cleanup_on_low_disk"] = True
    assert studio.cleanup_under_pressure(30, 500) == ["old.png"]
    assert len(calls) == 1 and calls[0][1]["free_needed_mb"] == 500
