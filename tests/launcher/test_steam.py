import os

import pytest

from gamesmith import steam as ST
from gamesmith import steamcfg as SC


def _steam(tmp_path, monkeypatch):
    root = tmp_path / 'Steam'
    lib2 = tmp_path / 'Games2'
    (root / 'steamapps' / 'common' / 'Alpha').mkdir(parents=True)
    (root / 'config').mkdir(parents=True)
    (lib2 / 'steamapps' / 'common' / 'Beta Game').mkdir(parents=True)
    (lib2 / 'steamapps' / 'common' / 'Proton 9.0 (Beta)').mkdir(parents=True)
    (lib2 / 'steamapps' / 'common' / 'Proton 9.0 (Beta)' / 'proton').write_text('')
    (root / 'steamapps' / 'libraryfolders.vdf').write_text(
        f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{root}"\n\t}}\n\t"1"\n\t{{\n\t\t"path"\t\t"{lib2}"\n\t}}\n}}\n')
    (root / 'steamapps' / 'appmanifest_10.acf').write_text(
        '"AppState"\n{\n"appid" "10"\n"name" "Alpha"\n"installdir" "Alpha"\n"SizeOnDisk" "2147483648"\n}')
    (lib2 / 'steamapps' / 'appmanifest_20.acf').write_text(
        '"AppState"\n{\n"appid" "20"\n"name" "Beta \\"Quoted\\" Game"\n"installdir" "Beta Game"\n}')
    (lib2 / 'steamapps' / 'appmanifest_1493710.acf').write_text(
        '"AppState"\n{\n"appid" "1493710"\n"name" "Proton Experimental"\n"installdir" "x"\n}')
    compat = root / 'compatibilitytools.d'
    for name, internal in (('GE-Proton9-20', 'GE-Proton9-20'), ('GE-Proton10-4', 'GE-Proton10-4'),
                           ('proton-cachyos-9.0', 'proton-cachyos'), ('NotProton', None)):
        d = compat / name
        d.mkdir(parents=True)
        if internal:
            (d / 'proton').write_text('')
            (d / 'compatibilitytool.vdf').write_text(
                f'"compatibilitytools"\n{{\n"compat_tools"\n{{\n"{internal}"\n{{\n"install_path" "."\n}}\n}}\n}}')
    monkeypatch.setattr(ST, 'STEAM_ROOTS', (str(root), str(root)))
    return root, lib2


def test_library_and_games(tmp_path, monkeypatch):
    root, lib2 = _steam(tmp_path, monkeypatch)
    assert len(ST.steam_roots()) == 1
    libs = ST.library_paths()
    assert str(lib2 / 'steamapps') in libs
    games = ST.installed()
    assert [g['name'] for g in games] == ['Alpha', 'Beta "Quoted" Game']
    assert games[0]['size_gb'] == 2.0


def test_proton_discovery_and_ranking(tmp_path, monkeypatch):
    _steam(tmp_path, monkeypatch)
    builds = ST.proton_builds()
    names = [b['name'] for b in builds]
    assert names[0] == 'GE-Proton10-4'
    assert 'NotProton' not in names
    valve = next(b for b in builds if b['kind'] == 'valve')
    assert valve['steam_name'] is None
    cachy = next(b for b in builds if 'cachyos' in b['name'])
    assert cachy['steam_name'] == 'proton-cachyos'


def test_launch_argv_fallbacks(monkeypatch):
    monkeypatch.setattr(ST.shutil, 'which', lambda n: '/usr/bin/steam' if n == 'steam' else None)
    assert ST.launch_argv(5) == ['steam', '-applaunch', '5']
    monkeypatch.setattr(ST.shutil, 'which', lambda n: '/usr/bin/xdg-open' if n == 'xdg-open' else None)
    assert ST.launch_argv(5) == ['xdg-open', 'steam://rungameid/5']


def test_vdf_roundtrip_with_escapes():
    text = '"a"\n{\n\t"k"\t\t"say \\"hi\\" \\\\ path"\n\t"n"\t\t"line\\nnext"\n\t"sub" { "x" "1" }\n}\n'
    d = SC.parse_vdf(text)
    assert d['a']['k'] == 'say "hi" \\ path'
    assert d['a']['n'] == 'line\nnext'
    assert SC.parse_vdf(SC.dump_vdf(d)) == d


@pytest.mark.parametrize('orig,expect_tail', [
    ('', '%command%'),
    ('-novid', '%command% -novid'),
    ('mangohud %command% -skip', 'mangohud gamemoderun %command% -dx11 -skip'),
])
def test_merge_options(orig, expect_tail):
    line = SC.merge_options({'DXVK_FILTER_DEVICE_NAME': 'NVIDIA GeForce $RTX'}, ['gamemoderun'],
                            ['-dx11'] if 'skip' in orig else [], orig)
    assert line.startswith('GAMESMITH=1 ')
    assert "DXVK_FILTER_DEVICE_NAME='NVIDIA GeForce $RTX'" in line
    assert line.endswith(expect_tail)
    assert line.count('gamemoderun') == 1


def test_merge_keeps_user_env_and_dedupes():
    line = SC.merge_options({'PROTON_ENABLE_NVAPI': '1'}, ['gamemoderun'], [],
                            'PROTON_ENABLE_NVAPI=0 gamemoderun %command%')
    assert 'PROTON_ENABLE_NVAPI=1' not in line
    assert line.count('gamemoderun') == 1


def test_write_and_restore(tmp_path, monkeypatch):
    root, _ = _steam(tmp_path, monkeypatch)
    uid = 12345
    cfgdir = root / 'userdata' / str(uid) / 'config'
    cfgdir.mkdir(parents=True)
    (cfgdir / 'localconfig.vdf').write_text(
        '"UserLocalConfigStore"\n{\n"Software"\n{\n"Valve"\n{\n"Steam"\n{\n"apps"\n{\n'
        '"10"\n{\n"LaunchOptions" "-novid"\n}\n}\n}\n}\n}\n}\n')
    other = root / 'userdata' / '999' / 'config'
    other.mkdir(parents=True)
    (other / 'localconfig.vdf').write_text('"UserLocalConfigStore"\n{\n}\n')
    os.utime(other / 'localconfig.vdf', None)
    (root / 'config' / 'loginusers.vdf').write_text(
        f'"users"\n{{\n"{SC.STEAMID64_BASE + uid}"\n{{\n"AccountName" "me"\n"MostRecent" "1"\n}}\n"{SC.STEAMID64_BASE + 999}"\n{{\n"MostRecent" "0"\n}}\n}}\n')
    (root / 'config' / 'config.vdf').write_text('"InstallConfigStore"\n{\n}\n')
    monkeypatch.setattr(SC, 'steam_running', lambda: False)

    assert SC.localconfig_path().endswith(f'/{uid}/config/localconfig.vdf')
    assert SC.read_game(10) == ('-novid', '')
    new = SC.merge_options({'X': '1'}, [], [], '-novid')
    SC.write_game(10, new, 'GE-Proton10-4')
    assert SC.read_game(10) == (new, 'GE-Proton10-4')
    assert (cfgdir / 'localconfig.vdf.gsbak').is_file()
    assert SC.original_options(10) == '-novid'
    assert SC.restore_game(10) is True
    assert SC.read_game(10) == ('-novid', '')
    assert SC.restore_game(10) is False


def test_write_refuses_when_steam_runs(monkeypatch):
    monkeypatch.setattr(SC, 'steam_running', lambda: True)
    with pytest.raises(RuntimeError):
        SC.write_game(1, 'x')
