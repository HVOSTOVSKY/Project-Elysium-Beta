"""Preserve a finished chapter if its next export fails."""

from pathlib import Path
from zipfile import ZipFile

import pytest

FORMATS = ("pdf", "cbz", "zip", "png", "webp")


@pytest.fixture
def chapter(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from modules.studio.imagegen.comics import book, paper, story

    app = QApplication.instance() or QApplication([])
    data = story.board({"panels": [{"shot": "Pier"}, {"shot": "Sky"}]}, per_page=1)
    store = book.Store(tmp_path / "Комикс 漫画")
    store.save(data)
    assets = store.asset("assets")
    assets.mkdir()
    (assets / "sample.jpg").write_bytes(b"attachment")
    yield store, data, paper
    assert app


def contents(dest):
    if dest.is_dir():
        return {p.name: p.read_bytes() for p in dest.iterdir()}
    return dest.read_bytes()


@pytest.mark.parametrize("ext", FORMATS)
@pytest.mark.parametrize("repeat", [True, False])
def test_failed_render_keeps_finished_chapter(chapter, tmp_path, monkeypatch, ext, repeat):
    from PySide6.QtGui import QColor

    store, data, paper = chapter
    path = tmp_path / ("Книга." + ext)
    dest = path.with_suffix("") if ext in ("png", "webp") else path
    if repeat:
        assert paper.publish(store, data, path) == dest
        before = contents(dest)
    data["title"] = "Different"
    observed = []

    def render(q, store, book, page):
        observed.append(page)
        if page:
            raise OSError("injected draw failure")
        q.fillRect(0, 0, 1200, 2000, QColor("red"))

    def missing_asset(*args):
        observed.append("attachment")
        raise OSError("injected read failure")

    monkeypatch.setattr(paper, "draw", render)
    monkeypatch.setattr(ZipFile, "write", missing_asset)
    with pytest.raises(OSError, match="injected"):
        paper.publish(store, data, path)
    assert observed == (["attachment"] if ext == "zip" else [0, 1])
    if repeat:
        assert contents(dest) == before
    else:
        assert not dest.exists()


def test_failed_pdf_closes_device_before_cleanup(chapter, tmp_path, monkeypatch):
    store, data, paper = chapter
    opened = []
    device = paper.QFile

    def track(name):
        opened.append(device(name))
        return opened[-1]

    def fail(*_):
        raise OSError("render failed")

    monkeypatch.setattr(paper, "QFile", track)
    monkeypatch.setattr(paper, "draw", fail)
    with pytest.raises(OSError, match="render failed"):
        paper.publish(store, data, tmp_path / "file.pdf")
    assert opened and not opened[0].isOpen()


@pytest.mark.parametrize("previous", [True, False])
def test_page_replacement_rolls_back(chapter, tmp_path, monkeypatch, previous):
    store, data, paper = chapter
    path = tmp_path / "pages.png"
    dest = path.with_suffix("")
    dest.mkdir()
    if previous:
        (dest / "001.png").write_bytes(b"first")
    (dest / "002.png").write_bytes(b"second")
    (dest / "001.webp").write_bytes(b"other format")
    (dest / "notes.txt").write_text("user")
    original = contents(dest)
    replace = Path.replace
    failed = []

    def locked(page, target):
        if target == dest / "002.png" and not failed:
            failed.append(page)
            raise PermissionError("page locked")
        return replace(page, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", locked)
        with pytest.raises(PermissionError, match="page locked"):
            paper.publish(store, data, path)
    assert failed and contents(dest) == original
    assert not list(tmp_path.glob(".previous-*"))
    assert not list(tmp_path.glob(".chapter-*"))
    assert paper.publish(store, data, path) == dest
    after = contents(dest)
    assert all(after[n].startswith(b"\x89PNG") for n in ("001.png", "002.png"))
    assert after["notes.txt"] == b"user" and after["001.webp"] == b"other format"


@pytest.mark.parametrize("ext", FORMATS)
def test_redirected_export_keeps_other_files(chapter, tmp_path, ext):
    store, data, paper = chapter
    outside = tmp_path / "original"
    outside.write_bytes(b"original")
    path = tmp_path / ("image." + ext)
    if ext in ("webp", "png"):
        folder = path.with_suffix("")
        folder.mkdir()
        target = folder / ("002." + ext)
    else:
        target = path
    target.symlink_to(outside)
    with pytest.raises(ValueError):
        paper.publish(store, data, path)
    assert outside.read_bytes() == b"original" and target.is_symlink()
    assert not (path.with_suffix("") / ("001." + ext)).exists()
