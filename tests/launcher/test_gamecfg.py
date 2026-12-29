"""Test per-game settings without opening a Qt window."""
import json

import fakegames as F
import pytest

from gamesmith import detect as D
from gamesmith import gamecfg as G
from gamesmith import library as L


def _game(root):
    lib = L.load()
    game = D.detect(root)
    lib['games'][root] = {'detect': game}
    L.save(lib)
    return game


def test_options_and_set_value_share_library_with_window(tmp_path):
    game = _game(F.rpgm_mv(str(tmp_path / 'mv')))
    got = G.options(game)
    assert got['cheats']['enabled'] and not got['cheats']['on']
    assert {o['key'] for o in got['overrides']} >= {'gamescope'}
    assert 'mangohud' in {o['key'] for o in got['overrides']} | {g['key'][4:] for g in got['graphics']}
    assert got['index'] and not got['index']['ready']
    assert G.set_value(game, 'cheats', True)['cheats']['on']
    assert L.load()['games'][game['root']]['cfg']['cheats'] is True
    G.set_value(game, 'ov:mangohud', True)
    assert L.load()['games'][game['root']]['ov'] == {'mangohud': True}
    G.set_value(game, 'ov:mangohud', None)
    assert L.load()['games'][game['root']]['ov'] == {}
    with pytest.raises(ValueError):
        G.set_value(game, 'nwjs', '0.0.0-нет')
    with pytest.raises(ValueError):
        G.set_value(game, 'что-то', 1)


def test_online_game_refuses_gameplay_changes(tmp_path):
    game = dict(_game(F.rpgm_mv(str(tmp_path / 'mv'))), online=True)
    assert not G.options(game)['cheats']['enabled']
    with pytest.raises(ValueError):
        G.set_value(game, 'cheats', True)
    with pytest.raises(ValueError):
        G.act(game, 'revert_patch')


def test_forget_keeps_files_and_index_builds(tmp_path):
    root = F.rpgm_mv(str(tmp_path / 'mv'))
    game = _game(root)
    assert 'разобрана' in G.act(game, 'index')
    assert G.options(game)['index']['ready']
    assert 'Файлы игры не тронуты' in G.act(game, 'forget')
    assert root not in L.load()['games'] and (tmp_path / 'mv').is_dir()


def test_cli_settings_round_trip(tmp_path, capsys):
    from gamesmith import cli
    root = F.rpgm_mv(str(tmp_path / 'mv'))
    _game(root)
    assert cli.main(['settings', 'set', f'--query={root}', '--key=keep_eliza', '--value=true']) == 0
    assert json.loads(capsys.readouterr().out)['keep_eliza'] is True
    assert cli.main(['settings', 'do', f'--query={root}', '--op=взорвать']) == 2


def test_graphics_section_lists_features_and_saves_choice(tmp_path, monkeypatch):

    import fakegames as F

    from gamesmith import detect as D
    from gamesmith import gamecfg as C
    from gamesmith import graphics as G
    from gamesmith import library as L
    from gamesmith import sysprobe
    layers = tmp_path / 'layers'
    layers.mkdir()
    (layers / 'MangoHud.x86_64.json').write_text('{}')
    (layers / 'afmf-linux.json').write_text('{}')
    monkeypatch.setattr(G, 'LAYER_DIRS', (str(layers),))
    monkeypatch.setattr(sysprobe, 'probe', lambda force=False: {
        'gpu': {'vendor': 'nvidia', 'name': 'RTX 2070', 'proprietary': True}, 'session': {'wayland': True},
        'tools': {}, 'primary': {'w': 1920, 'h': 1080}})
    game = D.detect(F.unity(str(tmp_path / 'G')))
    lib = L.load()
    lib['games'][game['root']] = {'detect': game}
    L.save(lib)
    gfx = {g['key']: g for g in C.options(game)['graphics']}
    assert gfx['gfx:mangohud']['options'][0]['label'] == 'авто (выкл)'
    assert [o['value'] for o in gfx['gfx:framegen']['options']] == [None, 'off', 'afmf']
    assert not any(o['key'] == 'mangohud' for o in C.options(game)['overrides'])
    C.set_value(game, 'gfx:framegen', 'afmf')
    assert L.load()['games'][game['root']]['ov']['framegen'] == 'afmf'
    with pytest.raises(ValueError):
        C.set_value(game, 'gfx:framegen', 'lsfg')
    C.set_value(game, 'gfx:framegen', None)
    assert 'framegen' not in L.load()['games'][game['root']]['ov']
