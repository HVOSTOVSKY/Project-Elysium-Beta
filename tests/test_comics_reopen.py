"""Opening Comics must not depend on an unavailable neighboring book."""

import os
from pathlib import Path

import pytest


@pytest.mark.parametrize("damage", ["missing", "file-link", "directory-link", "stat"])
def test_auto_open_uses_newest_local_book(tmp_path, monkeypatch, damage):
    monkeypatch.setenv("ELY_LOCALE", "ru")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from modules.studio.imagegen.comics.editor import Editor

    app = QApplication.instance() or QApplication([])
    home = tmp_path / "comics"
    first = Editor(home)
    first.name.setText("Маяк")
    first.apply()
    original = first.db.path
    first.close()
    saved = original.read_bytes()
    older = home / "earlier" / "book.json"
    older.parent.mkdir()
    older.write_bytes(saved)
    os.utime(older, (1, 1))
    extra = home / "late" / "book.json"
    external = tmp_path / "elsewhere" / "book.json"
    external.parent.mkdir()
    external.write_bytes(saved)
    os.utime(external, (2000000000, 2000000000))
    if damage == "directory-link":
        extra.parent.symlink_to(external.parent, target_is_directory=True)
    else:
        extra.parent.mkdir()
        if damage == "missing":
            extra.symlink_to(tmp_path / "gone")
        elif damage == "file-link":
            extra.symlink_to(external)
        else:
            extra.write_bytes(saved)
            stat = Path.stat

            def offline(path, *args, **kwargs):
                if path == extra:
                    raise PermissionError("offline")
                return stat(path, *args, **kwargs)

            monkeypatch.setattr(Path, "stat", offline)

    second = Editor(home)
    try:
        assert second.db.path == original
        assert second.book["title"] == "Маяк"
    finally:
        second.close()
    assert app and original.read_bytes() == external.read_bytes() == saved
