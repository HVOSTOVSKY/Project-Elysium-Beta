"""Play and organise an isolated two-volume library through the installed API."""

import hashlib
import json
from contextlib import closing
from zipfile import ZipFile

import pytest

from ely import dependencies
from ely.app import App
from ely.install import install
from ely.kernel.config import Config
from tools.package_modules import package


@pytest.fixture()
def library(tmp_path, monkeypatch):
    root = tmp_path / "steamapps"
    folder = root / "common" / "Test"
    folder.mkdir(parents=True)
    (root / "appmanifest_42.acf").write_text(
        '"appid" "42"\n"name" "Trial"\n"installdir" "Test"'
    )
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    monkeypatch.delenv("ELY_GAMESMITH_ROOT", raising=False)
    monkeypatch.setattr(dependencies, "steam", lambda root: tmp_path)
    monkeypatch.setattr(dependencies, "compatibility", lambda root: True)
    (tmp_path / "ely.toml").write_text(
        '[webui]\nenabled=true\n[gamesmith]\nassets=["42"]\n'
    )
    for name in ["gamesmith", "local_web"]:
        archive = package(name, tmp_path)
        install(archive, hashlib.sha256(archive.read_bytes()).hexdigest(), tmp_path)
    cfg = Config.load(tmp_path / "ely.toml")
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        web.app = app
        web.role = "admin"
        yield web, folder


def action(web, op, arg=""):
    return web.control(
        {"action": "gamesmith_game", "op": op, "root": "steam:42", "arg": arg}
    )


def test_play_notes_and_restart(library, monkeypatch):
    web, folder = library
    plugin = web._plug("gamesmith")
    web.role = "guest"
    with pytest.raises(ValueError):
        action(web, "note", "guest")
    web.role = "admin"
    action(web, "note", "Chapter 2")
    assert web.gamesmith_panel("detail", "steam:42")["notes"][0]["text"] == "Chapter 2"
    launched = []

    def launch(appid):
        launched.append(appid)

    monkeypatch.setattr(plugin, "launch", launch)
    monkeypatch.setattr(
        plugin, "running", lambda directory: bool(launched) and directory == folder
    )
    assert action(web, "play")["name"] == "Trial"
    assert launched == ["42"]
    plugin.observe()
    with pytest.raises(ValueError):
        action(web, "play")
    launched.clear()
    plugin.observe()
    assert web.gamesmith_panel("detail", "steam:42")["sessions"][0]["state"] == "ended"
    with pytest.raises(ValueError):
        plugin.control("play", "steam:13", "")
    assert not launched
    with closing(App(web.app.cfg)) as other:
        games = other.registry.plugins["gamesmith"].instance
        view = games.panel("detail", "steam:42")
        assert view["notes"][0]["text"] == "Chapter 2" and len(view["sessions"]) == 1


def test_assets_restore_conflicts_and_user_edits(library, tmp_path):
    web, folder = library

    def load(label, filename="en/ui.txt"):
        file = tmp_path / (label + ".zip")
        with ZipFile(file, "w") as z:
            z.writestr(filename, label)
        data = action(web, "mod_inspect", str(file))
        assert data["plan"]["count"] == 1
        return action(
            web,
            "mod_install",
            json.dumps({"path": str(file), "name": label, "enable": True}),
        )

    first = load("Blue")
    uid = first["mods"][0]["id"]
    action(web, "profile_save", "Ocean")
    dest = folder / "Mods/Elysium/en/ui.txt"
    assert dest.read_text() == "Blue"
    next_mod = load("Red")
    assert dest.read_text() == "Red" and next_mod["mods"][0]["conflicts"] == 1
    action(web, "mod_down", uid)
    assert dest.read_text() == "Blue"
    action(web, "mod_off", uid)
    assert dest.read_text() == "Red"
    action(web, "profile_apply", "Ocean")
    assert dest.read_text() == "Blue"
    dest.write_text("User")
    with pytest.raises(ValueError):
        action(web, "mod_off", uid)
    assert dest.read_text() == "User"
    assert web.gamesmith_panel("detail", "steam:42")["profiles"]["active"] == "Ocean"
    for path in ("../bad.txt", "evil.exe", "x/../../bad.txt", "con.txt", "a\\b.txt"):
        with pytest.raises(ValueError):
            load("Invalid", path)
    assert not (folder / "bad.txt").exists()


def test_observe_fixture_process_and_start_failure(library, monkeypatch):
    import shutil
    import subprocess

    pytest.importorskip("psutil")
    web, folder = library
    plugin = web._plug("gamesmith")
    sleep = shutil.which("sleep")
    if sleep is None:
        pytest.skip("Needs a native test program")
    exe = shutil.copy2(sleep, folder / "sleep")
    running = []

    def start(appid):
        assert appid == "42"
        running.append(subprocess.Popen([exe, "10"]))

    def fail(appid):
        raise OSError("test client unavailable")

    monkeypatch.setattr(plugin, "launch", fail)
    with pytest.raises(OSError):
        action(web, "play")
    assert not plugin.detail("steam:42")["sessions"]
    monkeypatch.setattr(plugin, "launch", start)
    try:
        action(web, "play")
        assert running[-1].poll() is None, "The fixture exited before observation"
        plugin.observe()
        assert plugin.detail("steam:42")["sessions"][0]["state"] == "running"
    finally:
        for proc in running:
            proc.terminate()
            proc.wait(timeout=5)
    plugin.observe()
    assert plugin.detail("steam:42")["sessions"][0]["state"] == "ended"


def test_reject_redirected_or_unmanaged_asset_directories(library, tmp_path):
    web, folder = library
    file = tmp_path / "Pack.zip"
    with ZipFile(file, "w") as z:
        z.writestr("ui.txt", "Edited")
    dest = folder / "Mods/Elysium"
    dest.mkdir(parents=True)
    (dest / "ui.txt").write_text("Original")
    with pytest.raises(ValueError):
        action(web, "mod_install", json.dumps({"path": str(file), "enable": True}))
    assert (dest / "ui.txt").read_text() == "Original"
    assert not web.gamesmith_panel("detail", "steam:42")["mods"]
    original = dest.rename(dest.with_name("Original"))
    try:
        dest.symlink_to(original, target_is_directory=True)
    except OSError:
        pytest.skip("No link support")
    with pytest.raises(ValueError):
        action(web, "mod_install", json.dumps({"path": str(file), "enable": True}))
    assert (original / "ui.txt").read_text() == "Original"
