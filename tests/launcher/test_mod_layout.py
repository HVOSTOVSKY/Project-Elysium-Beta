"""Check mod layout, wrapper removal and destination before installation."""
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest


def _zip(path, files):
    with zipfile.ZipFile(path, 'w') as z:
        for name, content in files.items():
            z.writestr(name, content)
    return str(path)


def _game(tmp_path, engine, **extra):
    root = tmp_path / 'game'
    root.mkdir(exist_ok=True)
    return dict({'root': str(root), 'name': 'Game', 'engine': engine, 'run': 'proton'}, **extra)


def test_unity_wrapper_folder_is_stripped_and_docs_skipped(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'unity')
    path = _zip(tmp_path / 'CoolMod-1.2.zip', {
        'CoolMod-1.2/BepInEx/plugins/cool.dll': 'MZ', 'CoolMod-1.2/README.txt': 'hi'})
    plan = ML.plan(game, path)
    assert plan['strip'] == 'CoolMod-1.2/'
    assert plan['target'] == ''
    assert plan['kind'] == 'bepinex'
    assert plan['skip'] == ['CoolMod-1.2/README.txt']
    assert plan['files'] == {'CoolMod-1.2/BepInEx/plugins/cool.dll': 'BepInEx/plugins/cool.dll'}
    assert plan['name'] == 'CoolMod 1.2'


def test_bare_unity_dlls_go_to_bepinex_plugins(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'unity')
    path = _zip(tmp_path / 'm.zip', {'Cool/cool.dll': 'MZ', 'Cool/cool.pdb': 'x'})
    plan = ML.plan(game, path)
    assert plan['kind'] == 'bepinex-plugin'
    assert set(plan['files'].values()) == {'BepInEx/plugins/cool.dll', 'BepInEx/plugins/cool.pdb'}


def test_bepinex_relative_layout_goes_under_bepinex(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'unity')
    path = _zip(tmp_path / 'm.zip', {'plugins/cool.dll': 'MZ', 'config/cool.cfg': 'a=1'})
    assert set(ML.plan(game, path)['files'].values()) == {'BepInEx/plugins/cool.dll', 'BepInEx/config/cool.cfg'}


def test_unreal_pak_goes_to_tilde_mods_of_the_real_project(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'unreal')
    paks = tmp_path / 'game' / 'Proj' / 'Content' / 'Paks'
    paks.mkdir(parents=True)
    (paks / 'Proj-Windows.pak').write_bytes(b'')
    path = _zip(tmp_path / 'm.zip', {'Better UI/BetterUI_P.pak': 'p', 'Better UI/BetterUI_P.utoc': 'u'})
    plan = ML.plan(game, path)
    assert plan['kind'] == 'ue-pak'
    assert set(plan['files'].values()) == {'Proj/Content/Paks/~mods/BetterUI_P.pak',
                                           'Proj/Content/Paks/~mods/BetterUI_P.utoc'}


def test_ue4ss_lua_mod_keeps_its_folder_and_gets_enabled(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'unreal')
    mods = tmp_path / 'game' / 'Proj' / 'Binaries' / 'Win64' / 'ue4ss' / 'Mods'
    mods.mkdir(parents=True)
    path = _zip(tmp_path / 'm.zip', {'pack/FastTravel/Scripts/main.lua': 'print(1)'})
    plan = ML.plan(game, path)
    assert plan['kind'] == 'ue4ss-lua'
    assert plan['files'] == {'pack/FastTravel/Scripts/main.lua':
                             'Proj/Binaries/Win64/ue4ss/Mods/FastTravel/Scripts/main.lua'}
    assert plan['extra'] == {'Proj/Binaries/Win64/ue4ss/Mods/FastTravel/enabled.txt': ''}


def test_bethesda_loose_files_go_to_data_and_fomod_is_flagged(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'unknown', steam_appid='489830')
    path = _zip(tmp_path / 'm.zip', {'Cool Mod/cool.esp': 'TES4', 'Cool Mod/meshes/a.nif': 'n'})
    plan = ML.plan(game, path)
    assert plan['kind'] == 'bethesda'
    assert set(plan['files'].values()) == {'Data/cool.esp', 'Data/meshes/a.nif'}
    fomod = _zip(tmp_path / 'f.zip', {'fomod/ModuleConfig.xml': '<x/>', '00 Core/cool.esp': 'TES4',
                                      '10 Option/opt.esp': 'TES4'})
    plan = ML.plan(game, fomod)
    assert any('FOMOD' in w for w in plan['warnings'])
    assert not plan['ok']


def test_renpy_scripts_go_to_game_folder(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'renpy')
    plan = ML.plan(game, _zip(tmp_path / 'm.zip', {'patch.rpy': 'init python: pass'}))
    assert plan['files'] == {'patch.rpy': 'game/patch.rpy'}


def test_unknown_layout_is_said_honestly(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'gamemaker')
    plan = ML.plan(game, _zip(tmp_path / 'm.zip', {'stuff/thing.bin': 'x'}))
    assert plan['kind'] == 'unknown'
    assert plan['warnings']


def test_folder_matching_game_tree_is_an_overlay(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'gamemaker')
    (tmp_path / 'game' / 'datafiles').mkdir()
    src = tmp_path / 'src' / 'Wrapper' / 'datafiles'
    src.mkdir(parents=True)
    (src / 'lang.json').write_text('{}')
    plan = ML.plan(game, str(tmp_path / 'src'))
    assert plan['kind'] == 'overlay'
    assert plan['files'] == {'Wrapper/datafiles/lang.json': 'datafiles/lang.json'}


def test_install_puts_only_planned_files_and_enables_cleanly(tmp_path, monkeypatch):
    from gamesmith import managed_mods, modloaders
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'unity')
    monkeypatch.setattr(modloaders, 'status', lambda _g: {'phase': 'installed'})
    path = _zip(tmp_path / 'CoolMod.zip', {'CoolMod/BepInEx/plugins/cool.dll': 'MZ', 'CoolMod/README.md': 'x'})
    entry = ML.install(game, path)
    assert list(entry['files']) == ['BepInEx/plugins/cool.dll']
    assert entry['name'] == 'CoolMod' and entry['enabled'] is False
    managed_mods.enable(game, entry['id'])
    assert (tmp_path / 'game' / 'BepInEx/plugins/cool.dll').read_text() == 'MZ'
    assert not (tmp_path / 'game' / 'README.md').exists()
    assert ML.install(game, path)['id'] == entry['id']
    assert len(managed_mods.list_mods(game)) == 1


def test_install_from_folder_copies_and_writes_extra(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'unreal')
    (tmp_path / 'game' / 'P' / 'Binaries' / 'Win64' / 'Mods').mkdir(parents=True)
    src = tmp_path / 'FastTravel' / 'Scripts'
    src.mkdir(parents=True)
    (src / 'main.lua').write_text('print(1)')
    entry = ML.install(game, str(tmp_path / 'FastTravel'), 'Fast travel')
    assert set(entry['files']) == {'P/Binaries/Win64/Mods/FastTravel/Scripts/main.lua',
                                   'P/Binaries/Win64/Mods/FastTravel/enabled.txt'}


def test_rpgm_single_js_becomes_script_mod(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'rpgmaker-mv')
    js = tmp_path / 'FastWalk.js'
    js.write_text('(function(){ var x = 1; })();')
    plan = ML.plan(game, str(js))
    assert plan['kind'] == 'rpgm-script'
    entry = ML.install(game, str(js))
    assert entry['script_rel'] == 'gamesmith.mods/FastWalk.js'


def test_escaping_paths_are_refused(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'unity')
    path = _zip(tmp_path / 'm.zip', {'../evil.dll': 'MZ'})
    with pytest.raises(ValueError):
        ML.plan(game, path)


@pytest.mark.skipif(not shutil.which('bsdtar') or not shutil.which('7z'), reason='нет bsdtar/7z')
def test_7z_archive_is_read_through_bsdtar(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'renpy')
    src = tmp_path / 'src' / 'Wrap'
    src.mkdir(parents=True)
    (src / 'patch.rpy').write_text('init python: pass')
    archive = tmp_path / 'm.7z'
    subprocess.run(['7z', 'a', str(archive), 'Wrap'], cwd=tmp_path / 'src', check=True,
                   capture_output=True)
    plan = ML.plan(game, str(archive))
    assert plan['files'] == {'Wrap/patch.rpy': 'game/patch.rpy'}
    entry = ML.install(game, str(archive), 'Patch')
    assert list(entry['files']) == ['game/patch.rpy']
    assert (Path(ML.MM._base(game)) / entry['id'] / 'game/patch.rpy').is_file()


def test_owner_target_overrides_unknown_layout(tmp_path):
    from gamesmith import mod_layout as ML
    game = _game(tmp_path, 'gamemaker')
    path = _zip(tmp_path / 'm.zip', {'stuff/thing.bin': 'x'})
    plan = ML.plan(game, path, target='datafiles')
    assert plan['ok'] and plan['files'] == {'stuff/thing.bin': 'datafiles/thing.bin'}
