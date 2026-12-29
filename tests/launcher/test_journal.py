"""Exercise the journal window against an isolated session database."""
import runpy
import sqlite3
import sys

import pytest

from gamesmith import __version__, sessions


def test_cli_version(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["gamesmith", "--version"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("gamesmith", run_name="__main__")
    assert exit_info.value.code == 0 and __version__ in capsys.readouterr().out


@pytest.fixture
def dialog(qt_app, tmp_path):
    pytest.importorskip("PySide6.QtWidgets")
    from gamesmith.journal import GameJournal

    window = GameJournal({"name": "Лес", "root": str(tmp_path)}, None)
    window.show()
    window.input.setPlainText("Перевал <день 2>")
    yield window
    window.input.clear()
    window.close()
    window.deleteLater()


def test_close_can_keep_editing_or_save(dialog, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    choice = QMessageBox.StandardButton
    monkeypatch.setattr(QMessageBox, "question", lambda *args: choice.Cancel)
    dialog.reject()
    assert dialog.isVisible() and dialog.input.toPlainText()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: choice.Save)
    dialog.close()
    assert not dialog.isVisible()
    assert [row["text"] for row in sessions.notes(root=dialog.game["root"])] == ["Перевал <день 2>"]


def test_failed_save_cannot_discard_draft(dialog, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    def fail(*args):
        raise sqlite3.OperationalError("busy")

    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Save)
    monkeypatch.setattr(sessions, "add_note", fail)
    dialog.close()
    assert dialog.isVisible() and "busy" in dialog.message.text()
    assert dialog.input.toPlainText() == "Перевал <день 2>"


def test_history_escapes_markup_and_tolerates_unknown_timestamp(dialog, monkeypatch):
    monkeypatch.setattr(sessions, "notes", lambda **kw: [{"text": "<b>лес</b>", "created": 1e100}])
    dialog.refresh()
    assert "<b>лес</b>" in dialog.history.toPlainText()


def test_discard_is_explicit(dialog, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Discard)
    dialog.reject()
    assert not dialog.isVisible()
    assert sessions.notes(root=dialog.game["root"]) == []
