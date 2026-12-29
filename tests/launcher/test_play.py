"""Verify Game Center launches without a launcher window."""
import json

import fakegames as F
import pytest

from gamesmith import detect as D
from gamesmith import library as L
from gamesmith import play


def _lib(root):
    lib = L.load()
    lib['games'][root] = {'detect': D.detect(root)}
    L.save(lib)
    return lib


def test_missing_engine_asks_before_touching_anything(tmp_path, monkeypatch):
    root = F.rpgm_mv(str(tmp_path / 'mv'))
    _lib(root)
    monkeypatch.setattr(play.nwjs, 'pick', lambda *_a: None)
    launched = []
    monkeypatch.setattr(play.R, 'launch', lambda *a, **k: launched.append(a) or (1, []))
    with pytest.raises(play.Need) as need:
        play.start(D.detect(root), sysinfo={})
    assert need.value.kind == 'download' and 'NW.js' in need.value.text and not launched


def test_launch_marks_played_and_returns_notes(tmp_path, monkeypatch):
    root = F.rpgm_mv(str(tmp_path / 'mv'))
    _lib(root)
    monkeypatch.setattr(play.nwjs, 'pick', lambda *_a: '/nw')
    monkeypatch.setattr(play.R, 'launch', lambda game, cfg, recipe, tracked: (4242, ['лог: x']))
    got = play.start(D.detect(root), sysinfo={})
    assert got['pid'] == 4242 and 'лог: x' in got['notes']
    assert (L.load()['games'][root].get('runs') or 0) >= 1


def test_steam_running_asks_and_keep_skips(tmp_path, monkeypatch):
    from gamesmith import steamcfg as SC

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    game = dict(D.detect(root), steam_appid='10', engine='unity', run='steam')
    lib = _lib(root)

    class Recipe:
        steam = {'wrap': [], 'env': {}, 'args': [], 'compat': None}
        wrap = []
        env = {}
    monkeypatch.setattr(play.T, 'make_recipe', lambda *_a, **_k: Recipe())
    monkeypatch.setattr(SC, 'steam_running', lambda: True)
    monkeypatch.setattr(SC, 'read_game', lambda _a: ('old', 'proton'))
    monkeypatch.setattr(SC, 'merge_options', lambda *a: 'new')
    monkeypatch.setattr(SC, 'original_options', lambda _a: 'old')
    written = []
    monkeypatch.setattr(SC, 'write_game', lambda *a: written.append(a))
    monkeypatch.setattr(play.R, 'launch', lambda *a, **k: (7, []))
    with pytest.raises(play.Need) as need:
        play.start(game, lib=lib, sysinfo={})
    assert need.value.kind == 'steam_close' and not written
    assert play.start(game, lib=lib, sysinfo={}, steam='keep')['pid'] == 7 and not written


def test_cli_play_reports_need_with_code_3(tmp_path, monkeypatch, capsys):
    from gamesmith import cli

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    _lib(root)
    monkeypatch.setattr(play.nwjs, 'pick', lambda *_a: None)
    monkeypatch.setattr('gamesmith.sysprobe.probe', lambda *a, **k: {})
    assert cli.main(['play', f'--query={root}']) == 3
    assert json.loads(capsys.readouterr().out)['need'] == 'download'


def test_find_steam_game_by_appid_adds_it_to_library(tmp_path, monkeypatch):
    """Resolve steam:<appid> requests from Game Center."""
    from gamesmith import steam as ST

    root = F.rpgm_mv(str(tmp_path / 'steamgame'))
    monkeypatch.setattr(ST, 'installed', lambda: [{'appid': '77', 'name': 'Steam MV', 'root': root}])
    lib = L.load()
    game = play.find('steam:77', lib)
    assert game['steam_appid'] == '77' and game['name'] == 'Steam MV'
    assert L.load()['games'][root]['detect']['steam_appid'] == '77'
    with pytest.raises(ValueError):
        play.find('steam:78', lib)
