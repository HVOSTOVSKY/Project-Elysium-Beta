import sys
from pathlib import Path

import pytest


def test_progress_is_scoped_to_the_game_and_available_to_cli(tmp_path):
    from gamesmith import sessions
    game = {"name": "Puzzle", "root": str(tmp_path / "game")}
    other = game | {"root": str(tmp_path / "other")}
    sessions.add_note(game, "  Нашёл ключ.\nКак открыть северную дверь?  ")
    sessions.add_note(other, "Другая установка той же игры")
    note, = sessions.notes(root=game["root"])
    assert note["text"] == "Нашёл ключ.\nКак открыть северную дверь?"
    assert note["session_id"] is None
    from gamesmith.cli import main
    assert main(["progress", "--query=Puzzle", "--limit", "2"]) == 0


def test_failed_preparation_is_recorded(tmp_path, monkeypatch):
    from gamesmith import sessions

    def fail():
        raise RuntimeError("Модель занята")

    monkeypatch.setenv("GAMESMITH_ELYSIUM_HOME", str(tmp_path))
    monkeypatch.setenv('GAMESMITH_ELYSIUM_PORT', '8770')
    monkeypatch.setattr(sessions, "_release_model", fail)
    game = {"name": "Puzzle", "root": str(tmp_path), "engine": "native", "run": "native"}
    with pytest.raises(RuntimeError, match="Модель занята"):
        sessions.run(game, [sys.executable, "-c", "pass"], {}, str(tmp_path / "game.log"), lambda *_: None)
    row, = sessions.history()
    assert row["state"] == "failed" and row["exit_code"] is None
    assert not Path(row["log"]).exists()
    monitor_log = row["log"] + ".monitor"
    Path(monitor_log).write_text("Модель занята")
    assert sessions.latest_log(game["root"]) == monitor_log


def test_draft_carries_notes_without_local_paths():
    from gamesmith.elysium import discussion
    game = {"name": "Puzzle", "root": "/private/install"}
    notes = [{"text": "Ключ найден"}]
    history = [{"state": "ended", "duration_seconds": 123, "log": "/private/run.log"}]
    draft = discussion(game, notes, history, hints=True)
    assert "Ключ найден" in draft and "без спойлеров" in draft.casefold()
    assert str(123 // 60) + " мин" in draft
    assert "/private" not in draft


def test_desktop_handoff_sends_draft_as_utf8_and_checks_confirmation(tmp_path, monkeypatch):
    import os
    import socket
    import threading
    from pathlib import Path

    from gamesmith.elysium import open_draft
    tmp_path = Path(os.environ["XDG_RUNTIME_DIR"])
    got = []
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(tmp_path / "elysium-desktop.sock"))
        server.listen()
        server.settimeout(5)

        def receive():
            connection, _ = server.accept()
            with connection, connection.makefile("rb") as data:
                got.append(data.read())
                connection.sendall(b"ok")

        thread = threading.Thread(target=receive)
        thread.start()
        open_draft("Открыл дверь\nЧто дальше?")
        thread.join(5)
    assert got == ["draft\nОткрыл дверь\nЧто дальше?".encode()]


def test_keep_eliza_holds_the_lock_but_leaves_the_model(tmp_path, monkeypatch):
    """Check VRAM ownership when Eliza remains available during play."""
    from gamesmith import sessions

    def must_not_run():
        raise AssertionError("модель выгружать нельзя")

    monkeypatch.setenv("GAMESMITH_ELYSIUM_HOME", str(tmp_path))
    monkeypatch.setenv('GAMESMITH_ELYSIUM_PORT', '8770')
    monkeypatch.setattr(sessions, "_release_model", must_not_run)
    game = {"name": "Puzzle", "root": str(tmp_path), "engine": "native", "run": "native", "keep_eliza": True}
    sessions.run(game, [sys.executable, "-c", "pass"], {}, str(tmp_path / "game.log"), lambda *_: None)
    row, = sessions.history()
    assert row["state"] in ("ended", "running")


def test_note_added_from_cli_by_folder(tmp_path, capsys):
    """Check notes entered through a Game Center card."""
    import json

    import fakegames as F

    from gamesmith import cli, sessions
    from gamesmith import detect as D
    from gamesmith import library as L

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    lib = L.load()
    lib['games'][root] = {'detect': D.detect(root)}
    L.save(lib)
    assert cli.main(['progress', f'--query={root}', '--add=  у моста  ']) == 0
    assert json.loads(capsys.readouterr().out)['text'] == 'у моста'
    assert sessions.notes(root=root)[0]['text'] == 'у моста'
    assert cli.main(['progress', f'--query={root}', '--add=' + 'я' * 800]) == 2
