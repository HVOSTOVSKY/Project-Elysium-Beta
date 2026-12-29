from gamesmith import detect, library


def test_deleted_executable_hides_game_but_keeps_profile(tmp_path):
    root = tmp_path / "game"
    root.mkdir()
    exe = root / "Game.exe"
    exe.touch()
    game = detect.detect(root)
    lib = library.load()
    lib["games"][str(root)] = {"detect": game, "runs": 4, "cfg": {"width": 1600}}
    assert library.available(lib) == [game]

    exe.unlink()
    assert library.available(lib) == []
    assert lib["games"][str(root)]["runs"] == 4

    exe.touch()
    assert library.available(lib) == [game]
    assert library.cfg_for(lib, str(root))["width"] == 1600


def test_uninstalled_steam_game_hidden_even_if_directory_remains(tmp_path, monkeypatch):
    game = {"root": str(tmp_path), "name": "Game", "run": "steam", "steam_appid": "99"}
    lib = library.load()
    lib["games"][str(tmp_path)] = {"detect": game}
    monkeypatch.setattr("gamesmith.steam.installed", lambda: [])
    assert library.available(lib) == []
    monkeypatch.setattr("gamesmith.steam.installed", lambda: [
        {"appid": "99", "root": str(tmp_path)}
    ])
    assert library.available(lib) == [game]
