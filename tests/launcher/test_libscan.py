"""test libscan."""
import fakegames as F
import pytest


def test_add_root_scans_and_reports(tmp_path):
    from gamesmith import library, libscan
    F.unity(str(tmp_path / 'games' / 'Cool'))
    F.renpy(str(tmp_path / 'games' / 'Novel'))
    got = libscan.add_root(str(tmp_path / 'games'))
    assert got['total'] == 2 and sorted(got['new']) == ['Cool', 'Novel']
    lib = library.load()
    assert lib['roots'] == [str(tmp_path / 'games')]
    again = libscan.add_root(str(tmp_path / 'games'))
    assert again['new'] == [] and library.load()['roots'] == [str(tmp_path / 'games')]


def test_add_root_refuses_non_folder(tmp_path):
    from gamesmith import libscan
    with pytest.raises(ValueError):
        libscan.add_root(str(tmp_path / 'nope'))


def test_add_game_accepts_engine_and_refuses_empty_folder(tmp_path):
    from gamesmith import library, libscan
    root = F.unity(str(tmp_path / 'Lone'))
    got = libscan.add_game(root)
    assert got['name'] == 'Lone' and root in library.load()['games']
    empty = tmp_path / 'empty'
    empty.mkdir()
    with pytest.raises(ValueError, match='запускаемого'):
        libscan.add_game(str(empty))


def test_rescan_picks_up_new_game_and_keeps_steam_facts(tmp_path):
    from gamesmith import library, libscan
    (tmp_path / 'games').mkdir()
    libscan.add_root(str(tmp_path / 'games'))
    F.unity(str(tmp_path / 'games' / 'Later'))
    assert libscan.rescan()['new'] == ['Later']
    lib = library.load()
    root = str(tmp_path / 'games' / 'Later')
    lib['games'][root]['detect']['protondb'] = 'gold'
    library.save(lib)
    libscan.rescan()
    assert library.load()['games'][root]['detect']['protondb'] == 'gold'


def test_remove_root_forgets_its_games_but_not_files(tmp_path):
    from gamesmith import library, libscan
    root = F.unity(str(tmp_path / 'games' / 'Cool'))
    libscan.add_root(str(tmp_path / 'games'))
    got = libscan.remove_root(str(tmp_path / 'games'))
    assert got['forgotten'] == 1
    lib = library.load()
    assert lib['roots'] == [] and root not in lib['games']
    assert (tmp_path / 'games' / 'Cool').is_dir()


def test_system_report_lists_missing_tools_with_hints(monkeypatch):
    from gamesmith import libscan, sysprobe
    info = {'gpu': {'name': 'RTX 2070', 'driver': '580', 'proprietary': True},
            'session': {'type': 'wayland', 'compositor': 'kwin'}, 'displays': [],
            'distro': {'name': 'CachyOS', 'id': 'cachyos', 'pm': 'pacman'},
            'tools': {'gamescope': True, 'steam': True}, 'ptrace_scope': 1, 'nvidia_modeset': True}
    monkeypatch.setattr(sysprobe, 'probe', lambda force=False: info)
    got = libscan.system()
    assert got['lines'][0].startswith('Видеокарта: RTX 2070')
    tools = {t['tool']: t for t in got['tools']}
    assert tools['gamescope']['ok'] is True and tools['gamescope']['hint'] == ''
    assert tools['mangohud']['ok'] is False and 'pacman' in tools['mangohud']['hint']
    assert any('ptrace' in k for k in got['kernel'])
    assert {f['name'] for f in got['folders']} >= {'данные', 'движки', 'логи'}


def test_cli_lib_add_root_and_system(tmp_path, capsys, monkeypatch):
    import json

    from gamesmith import cli, sysprobe
    F.unity(str(tmp_path / 'games' / 'Cool'))
    assert cli.main(['lib', 'add-root', f'--path={tmp_path / "games"}']) == 0
    assert json.loads(capsys.readouterr().out)['new'] == ['Cool']
    assert cli.main(['lib', 'add-game', f'--path={tmp_path / "missing"}']) == 2
    monkeypatch.setattr(sysprobe, 'probe', lambda force=False: {'tools': {}, 'distro': {}})
    assert cli.main(['lib', 'system']) == 0
    assert json.loads(capsys.readouterr().out)['roots'][0]['games'] == 1


def test_remove_root_keeps_games_of_nested_root_still_searched(tmp_path):
    from gamesmith import library, libscan
    F.unity(str(tmp_path / 'hard' / 'A'))
    inner = F.unity(str(tmp_path / 'hard' / 'XXX' / 'B'))
    libscan.add_root(str(tmp_path / 'hard'))
    libscan.add_root(str(tmp_path / 'hard' / 'XXX'))
    got = libscan.remove_root(str(tmp_path / 'hard'))
    assert got['forgotten'] == 1 and inner in library.load()['games']
