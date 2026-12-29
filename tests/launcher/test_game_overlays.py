"""Player-selected local overlays, rollback, and packaged assets."""

import json
from pathlib import Path
from zipfile import ZipFile

import fakegames as F
import pytest

from ely.install import static_asset
from gamesmith import detect, gamecfg, paths, play
from tools.package_modules import package


def tree(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("factory", [F.rpgm_mv, F.rpgm_mz, F.renpy, F.godot])
def test_overlay_lifecycle(tmp_path, factory):
    root = Path(factory(str(tmp_path / "Game 日本語")))
    game = detect.detect(str(root))
    before = tree(root)
    assert gamecfg.options(game)["cheats"]["enabled"]
    from gamesmith import patcher

    for _ in range(2):
        play.patch_cheats(game, True)
        assert patcher.is_patched(root)
        after = tree(root)
        if game["engine"] in play.RPGM:
            web = Path(game["web_root"])
            assert (web / "index.html").read_text().count(patcher.MARK_OPEN) == 1
            assert (web / "gamesmith.menu.js").is_file()
        elif game["engine"] == "renpy":
            assert (root / "game/gamesmith.rpy").is_file()
        else:
            assert (root / "override.cfg").read_text().count('GameSmith=') == 1
        assert after != before
    play.patch_cheats(game, False)
    assert tree(root) == before
    assert not patcher.is_patched(root)


def test_edited_installation_or_conflict_is_preserved(tmp_path):
    from gamesmith import patcher

    root = Path(F.rpgm_mz(str(tmp_path / "MZ")))
    game = detect.detect(str(root))
    menu = root / "gamesmith.menu.js"
    menu.write_text("custom")
    before = tree(root)
    with pytest.raises(patcher.PatchError):
        play.patch_cheats(game, True)
    assert tree(root) == before
    menu.unlink()
    play.patch_cheats(game, True)
    index = root / "index.html"
    index.write_text(index.read_text() + "local change")
    modified = tree(root)
    for enabled in (False, True):
        with pytest.raises(patcher.PatchError):
            play.patch_cheats(game, enabled)
        assert tree(root) == modified


@pytest.mark.parametrize("reason", ["protected", "online", "anticheat", "multiplayer"])
def test_locked_game_cannot_enable_overlay(tmp_path, reason):
    root = Path(F.rpgm_mv(str(tmp_path / "game"), protected=reason == "protected"))
    game = dict(detect.detect(str(root)), **{reason: True})
    before = tree(root)
    assert not gamecfg.options(game)["cheats"]["enabled"]
    with pytest.raises(ValueError):
        play.patch_cheats(game, True)
    assert tree(root) == before


def test_packaged_overlay_files(tmp_path):
    with ZipFile(package("gamesmith", tmp_path)) as archive:
        for name in ["compat.js", "menu.js", "gamesmith.rpy", "gamesmith.gd"]:
            key = "app/gamesmith/overlay/" + name
            assert static_asset("gamesmith", key)
            assert archive.read("gamesmith/" + key) == (Path(paths.OVERLAY_DIR) / name).read_bytes()
        assert not static_asset("gamesmith", "app/gamesmith/overlay/unknown.js")


def test_revert_does_not_trust_game_files(tmp_path):
    from gamesmith import patcher

    root = Path(F.rpgm_mz(str(tmp_path / "MZ")))
    other = tmp_path / "custom"
    other.write_text("keep")
    (root / patcher.MANIFEST).write_text(json.dumps({"added": ["../custom"], "extra": [str(other)]}))
    patcher.revert(root)
    assert other.read_text() == "keep"


def test_nwjs_roundtrip_loads_readable_script_names(tmp_path):
    from gamesmith import managed_mods, patcher

    root = Path(F.rpgm_mv(str(tmp_path / "MV")))
    game = detect.detect(str(root))
    package_path = root / "package.json"
    settings = json.loads(package_path.read_bytes())
    settings["chromium-args"] += " --lang=ja --disable-devtools-test"
    package_path.write_text(json.dumps(settings))
    original = package_path.read_bytes()
    entry = managed_mods.create_script(game, "Новая тема", "window.test = true;")
    managed_mods.enable(game, entry["id"])
    play.patch_cheats(game, True)
    index = root / "www/index.html"
    assert entry["script_rel"] in index.read_text()
    assert json.loads(package_path.read_bytes())["chromium-args"] == "--lang=ja --disable-devtools-test"
    managed_mods.disable(game, entry["id"])
    play.patch_cheats(game, True)
    assert entry["script_rel"] not in index.read_text()
    patcher.revert(root)
    assert original == package_path.read_bytes()


def test_partial_write_rolls_back_all_targets(tmp_path, monkeypatch):
    from gamesmith import patcher

    root = Path(F.rpgm_mv(str(tmp_path / "MV")))
    before = tree(root)
    write = paths.atomic_write

    def fail_at_index(path, data):
        if Path(path).name == "index.html":
            raise OSError("no space")
        write(path, data)

    monkeypatch.setattr(paths, "atomic_write", fail_at_index)
    with pytest.raises(patcher.PatchError):
        patcher.apply(root, paths.OVERLAY_DIR)
    assert tree(root) == before
    assert not patcher.is_patched(root)


def test_game_path_link_cannot_redirect_menu(tmp_path):
    from gamesmith import patcher

    root = Path(F.rpgm_mz(str(tmp_path / "MZ")))
    existing = tmp_path / "existing"
    existing.write_text("keep")
    (root / patcher.MENU_NAME).symlink_to(existing)
    with pytest.raises(patcher.PatchError):
        patcher.apply(root, paths.OVERLAY_DIR)
    assert existing.read_text() == "keep"


def test_renpy_preserves_compiled_cache_outside_game_on_revert(tmp_path):
    from gamesmith import patcher

    root = Path(F.renpy(str(tmp_path / "renpy")))
    game = detect.detect(str(root))
    cache = root / "game/gamesmith.rpyc"
    cache.write_bytes(b"RENPY RPC2existing")
    with pytest.raises(patcher.PatchError):
        play.patch_cheats(game, True)
    assert cache.read_bytes() == b"RENPY RPC2existing"
    cache.unlink()
    play.patch_cheats(game, True)
    cache.write_bytes(b"unknown data")
    with pytest.raises(patcher.PatchError):
        play.patch_cheats(game, False)
    assert cache.read_bytes() == b"unknown data"
    compiled = b"RENPY RPC2compiled"
    cache.write_bytes(compiled)
    play.patch_cheats(game, False)
    assert not cache.exists()
    assert any(p.read_bytes() == compiled for p in Path(paths.state_dir()).rglob("*.rpyc"))
    play.patch_cheats(game, True)
    play.patch_cheats(game, False)
