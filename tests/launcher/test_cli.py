import fakegames as F

from gamesmith import cli


def test_doctor_runs(capsys):
    assert cli.main(['doctor']) == 0
    out = capsys.readouterr().out
    assert 'Программы:' in out and 'Папки:' in out


def test_scan(tmp_path, capsys):
    F.library(str(tmp_path))
    assert cli.main(['scan', str(tmp_path)]) == 0
    assert 'Planet Godot' in capsys.readouterr().out


def test_scan_empty(tmp_path):
    assert cli.main(['scan', str(tmp_path)]) == 1


def test_ui_play_flag_reaches_window(monkeypatch):
    """Verify that Eliza's launch request selects the requested game."""
    seen = {}
    import gamesmith.ui as ui
    monkeypatch.setattr(ui, "main", lambda argv=None, **kw: seen.update(kw) or 0)
    assert cli.main(["ui", "--select=Planet Godot", "--play"]) == 0
    assert seen == {"selection": "Planet Godot", "steam_appid": "", "play": True}


def test_auto_play_only_on_exact_name():
    from gamesmith.ui import pick_to_play
    games = [{"name": "Planet Godot"}, {"name": "Planet Godot 2"}]
    assert pick_to_play(games, "planet godot")["name"] == "Planet Godot"
    assert pick_to_play(games, "Planet") is None, "неоднозначно — не угадывать"
    assert pick_to_play([{"name": "Одна"}], "одн")["name"] == "Одна", "единственное совпадение — можно"


def test_progress_and_history_by_root_keep_same_title_games_separate(tmp_path, capsys):
    import json
    import sys

    from gamesmith import sessions

    def query(command, value):
        assert cli.main([command, "--query", value]) == 0
        return json.loads(capsys.readouterr().out)

    for disk in ("A", "B"):
        path = tmp_path / disk / "Порт"
        path.mkdir(parents=True)
        game = {"root": str(path), "name": "Port", "engine": "test", "run": "native"}
        sessions.run(game, [sys.executable, "-c", "pass"], {}, str(path / "run.log"), lambda *_: None)
        sessions.add_note(game, disk)
    capsys.readouterr()
    root = tmp_path / "A" / "Порт"
    for command in ("history", "progress"):
        assert len(query(command, "pOr")) == 2
        assert not query(command, str(tmp_path / "C" / "Порт"))
        row, = query(command, str(root) + "/")
        if command == "history":
            assert row["root"] == str(root) and row["exit_code"] == 0
        else:
            assert row["text"] == "A"
