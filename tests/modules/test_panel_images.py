"""Serve only readable gallery images inside the expected output directory."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from modules.communications.local_web.plugin import LocalWebPlugin


@pytest.fixture
def gallery(tmp_path):
    web = LocalWebPlugin()
    web.ctx = NS(cfg=NS(paths=NS(home=tmp_path)))
    out = web._out_dir()
    out.mkdir(parents=True)
    (out / "valid.png").write_bytes(b"frame")
    return web, out


def test_image_boundary_and_read_limit(gallery):
    web, out = gallery
    assert web.image_bytes("valid.png", limit=5) == (b"frame", "image/png")
    assert web.image_bytes("valid.png", limit=4) is None
    assert web.image_bytes("valid.png", limit=-2) is None
    (out.parent / "other.png").write_bytes(b"outside")
    (out / "data.txt").write_bytes(b"text")
    for bad in ("../other.png", "..\\other.png", "data.txt", "missing.jpg", "invalid\0.png"):
        assert web.image_bytes(bad) is None


def test_image_symlink_is_not_a_gallery_item(gallery):
    web, out = gallery
    try:
        (out / "pointer.png").symlink_to(out / "valid.png")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this file system")
    assert web.image_bytes("pointer.png") is None


@pytest.mark.parametrize("limit", [None, 10])
@pytest.mark.parametrize("replace", [False, True])
def test_changed_between_lookup_and_read(gallery, monkeypatch, limit, replace):
    web, out = gallery
    original = Path.resolve
    frame = out / "valid.png"

    replacement = out / "replacement.png"
    replacement.write_bytes(b"later")

    def remove_after_lookup(path, *args, **kw):
        resolved = original(path, *args, **kw)
        if path == frame:
            if replace:
                replacement.replace(path)
            else:
                path.unlink()
        return resolved

    monkeypatch.setattr(Path, "resolve", remove_after_lookup)
    assert web.image_bytes("valid.png", limit=limit) is None
