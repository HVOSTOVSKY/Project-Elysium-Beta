"""Check the separate Qt package and journal in a clean profile."""

import json
import os
import subprocess
import sys

import fakegames

import install


def test_local_game_round_trip(tmp_path):
    home = tmp_path / "Профиль 家"
    steam = tmp_path / "Steam"
    runtime = steam / "steamapps/common/Proton/proton"
    runtime.parent.mkdir(parents=True)
    runtime.touch(mode=0o700)
    (steam / "steam.sh").touch()
    assert (
        install.main(
            [
                "--home",
                str(home),
                "--model",
                "fixture",
                "--yes",
                "--steam",
                str(steam),
                "--modules",
                "gamesmith,local_web,desktop_control",
            ]
        )
        == 0
    )
    env = dict(
        os.environ,
        HOME=str(tmp_path),
        PYTHONPATH="",
        PYTHONUTF8="1",
        QT_QPA_PLATFORM="offscreen",
    )

    def launch(*args):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(home / "run.py"), "gamesmith", *args],
            cwd=tmp_path,
            timeout=45,
            text=True,
            capture_output=True,
            env=env,
            check=True,
        ).stdout

    assert "1.3.0" in launch("--version")
    local = fakegames.rpgm_mv(str(tmp_path / "Trial"))
    launch("lib", "add-game", "--path", local)
    (row,) = json.loads(launch("library", "--cards"))
    assert row["key"] == local and row["engine"] == "RPG Maker MV"
    assert json.loads(launch("settings", "show", "--query", local))["overrides"]
    launch("progress", "--query", local, "--add", "Checkpoint")
    assert json.loads(launch("progress"))[0]["text"] == "Checkpoint"
    assert json.loads(launch("mods", "list", "--query", local)) == []
    assert (
        json.loads(launch("library", "--detail", local))["notes"][0]["text"]
        == "Checkpoint"
    )
    assert (home / "gamesmith/config/library.json").is_file()
    bridge = """
import os, sys
from contextlib import closing
from pathlib import Path
home = Path(sys.argv[1])
os.environ["ELY_HOME"] = str(home)
sys.path[:0] = [str(home / "lib"), str(home)]
from ely.app import App
with closing(App()) as app:
    web = app.registry.plugins["local_web"].instance
    web.app = app
    web.role = "admin"
    row, = web.gamesmith_panel("cards", "")["cards"]
    assert row["key"] == sys.argv[2]
    action = {"action":"gamesmith_game","op":"note","arg":"From panel","root":row["key"]}
    web.control(action)
    assert web.gamesmith_panel("detail", row["key"])["notes"][0]["text"] == "From panel"
    web.role = "guest"
    for operation in (lambda: web.gamesmith_panel("cards",""), lambda: web.control(action)):
        try:
            operation()
        except ValueError:
            continue
        raise AssertionError("Guest entered GameSmith")
"""
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", bridge, str(home), local],
        cwd=tmp_path,
        timeout=60,
        check=True,
        env=env,
    )
    assert len(json.loads(launch("progress"))) == 2
    launcher = home / "plugins/gamesmith/app/gamesmith"
    for path in (install.ROOT / "gamesmith").glob("*.py"):
        assert (launcher / path.name).read_bytes() == path.read_bytes()


def test_reject_steam_paths_outside_game_directory(tmp_path, monkeypatch):
    from gamesmith import steam

    store = tmp_path / "steamapps"
    folder = store / "common"
    folder.mkdir(parents=True)
    (store / "outside").mkdir()
    (folder / "link").symlink_to(store / "outside")
    monkeypatch.setattr(steam, "STEAM_ROOTS", [str(tmp_path)])
    for name in ("../outside", str(store / "outside"), "link", ".."):
        (store / "appmanifest_522.acf").write_text(
            f'"appid" "522"\n"name" "Outside"\n"installdir" "{name}"'
        )
        assert steam.installed() == []
