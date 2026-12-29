"""Interrupted book and asset writes must leave recoverable project files."""

import shutil
from pathlib import Path

import pytest

from modules.studio.imagegen.comics import book, story


@pytest.fixture
def chapter(tmp_path):
    db = book.Store(tmp_path / "Манга 漫画")
    data = story.board({"panels": [{"shot": "Ship"}]}, per_page=1)
    db.save(data)
    return db, data


def test_publish_failure_can_be_retried_without_litter(chapter, monkeypatch):
    db, data = chapter
    original = db.path.read_bytes()
    replace = Path.replace

    def fail(src, dest):
        if dest == db.path:
            raise OSError("Cannot rename")
        return replace(src, dest)

    data["title"] = "Revised"
    with monkeypatch.context() as m:
        m.setattr(Path, "replace", fail)
        with pytest.raises(OSError, match="Cannot rename"):
            db.save(data)
    assert db.path.read_bytes() == original and data["rev"] == 1
    assert not list(db.root.glob(".writing-*")) and not list(db.root.glob(".saving-*"))
    db.save(data)
    assert data["rev"] == 2 and db.read()["title"] == "Revised"
    assert (db.root / "history/00000001.json").read_bytes() == original


@pytest.mark.parametrize("redirect", ["history", "snapshot", "book"])
def test_redirected_revision_is_not_overwritten(chapter, redirect):
    db, data = chapter
    folder = db.root / "history"
    other = db.root / "not-history"
    other.mkdir()
    original = db.path.read_bytes()
    separate = other / "00000001.json"
    separate.write_bytes(original if redirect == "book" else b"another draft")
    saved = separate.read_bytes()
    if redirect == "history":
        folder.symlink_to(other, target_is_directory=True)
    elif redirect == "snapshot":
        folder.mkdir()
        (folder / separate.name).symlink_to(separate)
    else:
        db.path.unlink()
        db.path.symlink_to(separate)
    with pytest.raises(ValueError):
        db.save(data)
    assert data["rev"] == 1 and db.path.read_bytes() == original
    assert separate.read_bytes() == saved


@pytest.mark.parametrize("abort", [True, False])
def test_failed_or_inconsistent_asset_copy_is_not_installed(
    chapter, monkeypatch, abort
):
    from PIL import Image

    db, _ = chapter
    source = db.root / "source.png"
    Image.new("RGB", (11, 7), "purple").save(source)

    def damaged(src, dst):
        Path(dst).write_bytes(b"partial")
        if abort:
            raise OSError("volume full")
        return dst

    with monkeypatch.context() as m:
        m.setattr(shutil, "copyfile", damaged)
        with pytest.raises((OSError, ValueError)):
            db.keep(source)
    assert not list((db.root / "assets").iterdir())
    rel = db.keep(source)
    assert db.asset(rel).read_bytes() == source.read_bytes()
    assert db.keep(source) == rel


def test_a_modified_copy_cannot_stand_in_for_the_original(chapter):
    from PIL import Image

    db, _ = chapter
    source = db.root / "source.png"
    Image.new("RGB", (9, 10), "pink").save(source)
    dest = db.asset(db.keep(source))
    dest.write_bytes(b"other content")
    with pytest.raises(ValueError):
        db.keep(source)
    assert dest.read_bytes() == b"other content"


@pytest.mark.parametrize("ext", ["png", "jpg", "webp"])
def test_repeated_import_reuses_the_exact_file(chapter, ext):
    import hashlib

    from PIL import Image

    db, data = chapter
    path = db.root / f"кадр.{ext}"
    Image.new("RGB", (37, 51), "purple").save(path)
    raw = path.read_bytes()
    rel = db.keep(path)
    assert (
        rel
        == f"assets/{hashlib.sha256(raw).hexdigest()[:32]}.{'jpeg' if ext == 'jpg' else ext}"
    )
    assert db.keep(path) == rel
    data["pages"][0][0]["src"] = rel
    db.save(data)
    assert db.asset(db.read()["pages"][0][0]["src"]).read_bytes() == raw


def test_sync_failure_preserves_existing_history_and_allows_retry(chapter, monkeypatch):
    import os

    db, data = chapter
    previous = db.path.read_bytes()
    folder = db.root / "history"
    folder.mkdir()
    backup = folder / "00000001.json"
    backup.write_bytes(previous)

    def fail(fd):
        raise OSError("failed to sync")

    with monkeypatch.context() as m:
        m.setattr(os, "fsync", fail)
        with pytest.raises(OSError, match="failed to sync"):
            db.save(data)
    assert data["rev"] == 1 and db.path.read_bytes() == backup.read_bytes() == previous
    assert list(folder.iterdir()) == [backup]
    db.save(data)
    assert data["rev"] == 2 and backup.read_bytes() == previous
