"""Serve only readable gallery images inside the expected output directory."""
import os
import sqlite3
import time
from contextlib import nullcontext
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


@pytest.fixture
def summary(gallery):
    web, out = gallery
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE messages(role TEXT, ts REAL, session_id TEXT)")
    db.execute("INSERT INTO messages VALUES('user', ?, 'one')", (time.time(),))
    web.app = NS(store=NS(db=db), registry=NS(plugins={}))
    web.role = "guest"
    web.status = web.pulse = web.avatar_poll = lambda: {}
    web.live_feed = lambda after: {"last": after}
    try:
        yield web, out
    finally:
        db.close()


def test_today_counts_only_gallery_files_before_selecting_six(summary):
    web, out = summary
    now = time.time()
    old = now - 172800
    os.utime(out / "valid.png", (old, old))
    expected = []
    for i, ext in enumerate(["png", "webp", "jpg", "jpeg", "PNG", "JPEG", "Jpg"]):
        path = out / f"кадр-{i}.{ext}"
        path.write_bytes(b"frame")
        os.utime(path, (now - 70 + i, now - 70 + i))
        expected.insert(0, path.name)
        (out / f"кадр-{i}.json").write_text("{}")
    (out / "unfinished.png.tmp").touch()
    (out / "folder.png").mkdir()
    data = web.home_snapshot("18")
    today = data["today"]
    assert today["drawn"] == 7
    assert today["latest"] == expected[:6]
    assert (today["sessions"], today["turns"], today["address"]) == (1, 1, "")
    assert data["feed"]["last"] == "18"
    assert all(web.image_bytes(name) for name in today["latest"])


def test_today_keeps_older_images_without_counting_them_again(summary):
    web, out = summary
    old = time.time() - 172800
    os.utime(out / "valid.png", (old, old))
    (out / "metadata.json").touch()
    today = web.today()
    assert today["drawn"] == 0 and today["latest"] == ["valid.png"]


def test_today_does_not_list_an_unservable_link(summary):
    web, out = summary
    try:
        (out / "alias.png").symlink_to(out / "valid.png")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this file system")
    today = web.today()
    assert today["drawn"] == 1 and today["latest"] == ["valid.png"]
    assert [row["name"] for row in web.gallery()["images"]] == ["valid.png"]


def test_today_ignores_a_disappearing_directory(summary, monkeypatch):
    web, out = summary
    scan = os.scandir

    def denied(path):
        if path == out:
            raise PermissionError("volume no longer readable")
        return scan(path)

    monkeypatch.setattr(os, "scandir", denied)
    current = web.home_snapshot()["today"]
    assert current["turns"] == 1
    assert current["latest"] == [] and current["drawn"] == 0
    assert web.gallery() == {"images": [], "dir": str(out)}


def test_gallery_uses_the_same_order_and_limit_as_today(summary):
    web, out = summary
    stamp = int(time.time()) - 10
    for name in ("a.webp", "z.JPEG", "data.json", "valid.png"):
        (out / name).write_bytes(b"x" * 2048)
        os.utime(out / name, (stamp, stamp))
    if os.name != "nt":
        (out / "not\\servable.png").touch()
    assert web.gallery(0)["images"] == []
    assert web.gallery(2)["images"] == [
        {"name": name, "at": stamp, "kb": 2} for name in ("z.JPEG", "valid.png")
    ]
    assert web.today()["latest"] == [row["name"] for row in web.gallery()["images"]]
    assert web.today()["drawn"] == 3


def test_gallery_skips_a_file_removed_during_scan(summary, monkeypatch):
    web, out = summary
    calls = []
    scan = os.scandir

    def entry(name):
        def inspect(*, follow_symlinks):
            calls.append((name, follow_symlinks))
            return (out / name).lstat()
        return NS(name=name, stat=inspect)

    def changing(path):
        if path == out:
            return nullcontext(iter(map(entry, ("missing.jpg", "notes.json", "valid.png"))))
        return scan(path)

    monkeypatch.setattr(os, "scandir", changing)
    assert [row["name"] for row in web.gallery()["images"]] == ["valid.png"]
    assert calls == [("missing.jpg", False), ("valid.png", False)]
    assert web.home_snapshot()["today"]["drawn"] == 1
