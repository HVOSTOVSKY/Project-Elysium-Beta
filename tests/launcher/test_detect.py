from pathlib import Path

import fakegames as F

from gamesmith import detect as D
from gamesmith import godot as GD


def test_engines_detected(tmp_path):
    F.library(str(tmp_path))
    found = {g['name']: g for g in D.scan([str(tmp_path)])}
    assert found['Лесная сказка MV']['engine'] == 'rpgmaker-mv'
    assert found['Neon Rain [v1.2]']['engine'] == 'rpgmaker-mz'
    assert found['Summer Days']['engine'] == 'renpy' and found['Summer Days']['run'] == D.NATIVE
    assert found['Cave Story Unity']['engine'] == 'unity' and found['Cave Story Unity']['run'] == D.WINE
    assert found['Planet Godot']['engine'] == 'godot' and found['Planet Godot']['run'] == D.NATIVE
    assert found['Sky Unreal']['label'] == 'Unreal Engine 5.1'
    assert found['Old Novel']['engine'] == 'kirikiri'


def test_brackets_in_path_do_not_break_globs(tmp_path):
    root = F.unity(str(tmp_path / 'Game [Build 7] (copy)'), native=True)
    g = D.detect(root)
    assert g['engine'] == 'unity' and g['run'] == D.NATIVE and g['linux_bin'] == 'Game.x86_64'


def test_protected_rpgm(tmp_path):
    g = D.detect(F.rpgm_mv(str(tmp_path / 'p'), protected=True))
    assert g['protected'] is True


def test_godot_embedded_and_csharp(tmp_path):
    emb = D.detect(F.godot(str(tmp_path / 'emb'), embedded=True, version='4.3'))
    assert emb['pck'] == 'game.exe' and emb['pck_embedded'] and emb['godot_version'] == '4.3'
    assert emb['run'] == D.NATIVE
    cs = D.detect(F.godot(str(tmp_path / 'cs'), csharp=True))
    assert cs['godot_csharp'] and cs['run'] == D.WINE


def test_godot_project_settings_and_user_dir(tmp_path):
    root = F.godot(str(tmp_path / 'g'), name='Star: Road')
    st = GD.project_settings(str(Path(root) / 'game.pck'))
    assert st['application/config/name'] == 'Star: Road'
    assert GD.user_dir(st, '/d') == '/d/godot/app_userdata/Star- Road'
    root2 = F.godot(str(tmp_path / 'g2'), custom_dir='studio/mygame')
    st2 = GD.project_settings(str(Path(root2) / 'game.pck'))
    assert GD.user_dir(st2, '/d') == '/d/studio/mygame'


def test_godot_pck_rel_filebase_and_embedded(tmp_path):
    data = F.pck_bytes({'res://project.binary': F.project_binary({'application/config/name': 'X'})},
                       flags=2)
    p = tmp_path / 'a.pck'
    p.write_bytes(data)
    assert GD.project_settings(str(p))['application/config/name'] == 'X'
    emb = D.detect(F.godot(str(tmp_path / 'e'), name='Y', embedded=True))
    st = GD.project_settings(str(Path(emb['root']) / 'game.exe'))
    assert st['application/config/name'] == 'Y'


def test_scan_skips_hidden_and_depth(tmp_path):
    F.rpgm_mz(str(tmp_path / '.hidden' / 'g'))
    F.rpgm_mz(str(tmp_path / 'a' / 'b' / 'c' / 'd' / 'e'))
    assert D.scan([str(tmp_path)]) == []


def test_unknown_folder(tmp_path):
    (tmp_path / 'docs').mkdir()
    assert D.detect(str(tmp_path / 'docs'))['engine'] == D.UNKNOWN


def test_gamemaker_data_win_is_not_unknown(tmp_path):
    root = tmp_path / 'Coffee Story'
    root.mkdir()
    (root / 'Coffee.exe').write_bytes(b'MZ')
    (root / 'data.win').write_bytes(b'FORM\0\0\0\0GEN8')
    game = D.detect(str(root))
    assert game['engine'] == 'gamemaker'
    assert game['label'] == 'GameMaker'


def test_incidental_data_win_is_not_gamemaker(tmp_path):
    root = tmp_path / 'other'
    root.mkdir()
    (root / 'Game.exe').write_bytes(b'MZ')
    (root / 'data.win').write_bytes(b'not a GameMaker archive')
    assert D.detect(str(root))['engine'] == D.UNKNOWN


def test_rgss_version_ignores_helper_dlls(tmp_path):

    root = tmp_path / 'Descendants'
    (root / 'Data').mkdir(parents=True)
    (root / 'System').mkdir()
    (root / 'Game.ini').write_text('[Game]\nLibrary=System\\RGSS300.dll\n')
    (root / 'RGSSFocus.dll').write_bytes(b'')
    (root / 'System' / 'RGSS300.dll').write_bytes(b'')
    game = D.detect(str(root))
    assert game['label'] == 'RPG Maker VX Ace', game['label']
    assert game['rgss'] == 'RGSS300.dll'
