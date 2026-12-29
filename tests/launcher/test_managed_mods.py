import zipfile
from pathlib import Path

import pytest


def _archive(path, **files):
    with zipfile.ZipFile(path, 'w') as archive:
        for name, content in files.items():
            archive.writestr(name, content)


def test_import_enable_disable_keeps_game_clean(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity'}
    archive = tmp_path / 'mod.zip'
    _archive(archive, **{'BepInEx/plugins/grind.dll': 'mod'})
    entry = mods.import_archive(game, str(archive), 'Less grind')
    assert not (root / 'BepInEx/plugins/grind.dll').exists()
    assert mods.list_mods(game)[0]['enabled'] is False
    mods.enable(game, entry['id'])
    assert (root / 'BepInEx/plugins/grind.dll').read_text() == 'mod'
    mods.disable(game, entry['id'])
    assert not (root / 'BepInEx/plugins/grind.dll').exists()


def test_loose_unity_dll_goes_to_bepinex_plugins(tmp_path, monkeypatch):
    from gamesmith import managed_mods as mods
    from gamesmith import modloaders

    root = tmp_path / 'game'
    root.mkdir()
    source = root / 'UncenMod.dll'
    source.write_bytes(b'MZ' + b'plugin')
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity', 'run': 'proton'}
    monkeypatch.setattr(modloaders, 'status', lambda _game: {'phase': 'installed'})
    entry = mods.import_dll(game, str(source), 'UncenMod')
    assert list(entry['files']) == ['BepInEx/plugins/UncenMod.dll']
    assert not (root / 'BepInEx/plugins/UncenMod.dll').exists()
    mods.enable(game, entry['id'])
    assert (root / 'BepInEx/plugins/UncenMod.dll').read_bytes() == source.read_bytes()
    mods.disable(game, entry['id'])
    assert source.read_bytes() == b'MZplugin'


def test_manual_unity_plugin_is_visible_but_not_overwritten(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    plugin = root / 'BepInEx/plugins/UncenMod.dll'
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b'MZplugin')
    source = root / 'UncenMod.dll'
    source.write_bytes(b'MZplugin')
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity', 'run': 'proton'}
    assert 'BepInEx/plugins/UncenMod.dll' in mods.external_plugins(game)
    with pytest.raises(ValueError, match='уже лежит'):
        mods.import_dll(game, str(source), 'UncenMod')
    assert plugin.read_bytes() == b'MZplugin'


def test_single_dll_zip_for_unity_uses_bepinex_plugin_folder(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity', 'run': 'proton'}
    archive = tmp_path / 'UncenMod.zip'
    _archive(archive, **{'UncenMod.dll': b'MZplugin'})
    entry = mods.import_archive(game, str(archive), 'UncenMod')
    assert list(entry['files']) == ['BepInEx/plugins/UncenMod.dll']


def test_reimport_old_single_dll_zip_stages_corrected_path(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity', 'run': 'native'}
    archive = tmp_path / 'UncenMod.zip'
    _archive(archive, **{'UncenMod.dll': b'MZplugin'})
    old = mods.import_archive(game, str(archive), 'UncenMod')
    game['run'] = 'proton'
    corrected = mods.import_archive(game, str(archive), 'UncenMod')
    assert corrected['id'] != old['id']
    assert list(corrected['files']) == ['BepInEx/plugins/UncenMod.dll']
    assert mods.import_archive(game, str(archive), 'UncenMod')['id'] == corrected['id']
    assert list(mods.list_mods(game)[0]['files']) == ['UncenMod.dll']


def test_root_loader_dll_in_zip_keeps_explicit_root_path(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity', 'run': 'proton'}
    archive = tmp_path / 'loader.zip'
    _archive(archive, **{'winhttp.dll': b'MZloader'})
    entry = mods.import_archive(game, str(archive), 'Loader')
    assert list(entry['files']) == ['winhttp.dll']


def test_legacy_enabled_root_dll_is_flagged_as_not_loaded(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity', 'run': 'proton'}
    entry = {'name': 'UncenMod', 'files': {'UncenMod.dll': 'hash'}, 'enabled': True}
    issue = mods.placement_issue(game, entry)
    assert 'BepInEx/plugins' in issue and 'корне' in issue


def test_legacy_root_dll_cannot_be_enabled_again_as_fake_success(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity', 'run': 'native'}
    archive = tmp_path / 'old.zip'
    _archive(archive, **{'UncenMod.dll': b'MZplugin'})
    entry = mods.import_archive(game, str(archive), 'UncenMod')
    game['run'] = 'proton'
    with pytest.raises(ValueError, match='BepInEx/plugins'):
        mods.enable(game, entry['id'])
    assert not (root / 'UncenMod.dll').exists()


def test_conflict_and_external_change_are_preserved(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity'}
    archive = tmp_path / 'mod.zip'
    _archive(archive, **{'BepInEx/plugins/grind.dll': 'mod'})
    entry = mods.import_archive(game, str(archive), 'Less grind')
    target = root / 'BepInEx/plugins/grind.dll'
    target.parent.mkdir(parents=True)
    target.write_text('other mod')
    with pytest.raises(ValueError, match='занят'):
        mods.enable(game, entry['id'])
    assert target.read_text() == 'other mod'
    target.unlink()
    mods.enable(game, entry['id'])
    target.write_text('user edit')
    with pytest.raises(ValueError, match='изменён'):
        mods.disable(game, entry['id'])
    assert target.read_text() == 'user edit'


def test_mod_order_replaces_winner_and_restores_lower_layer(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unknown'}
    first_zip, second_zip = tmp_path / 'first.zip', tmp_path / 'second.zip'
    _archive(first_zip, **{'Data/loot.txt': 'first'})
    _archive(second_zip, **{'Data/loot.txt': 'second'})
    first = mods.import_archive(game, str(first_zip), 'First')
    second = mods.import_archive(game, str(second_zip), 'Second')
    assert mods.conflicts(game)[0]['mods'] == [first['id'], second['id']]
    mods.enable(game, first['id'])
    mods.enable(game, second['id'])
    target = root / 'Data/loot.txt'
    assert target.read_text() == 'second'
    mods.reorder(game, [second['id'], first['id']])
    assert target.read_text() == 'first'
    assert [row['id'] for row in mods.list_mods(game)] == [second['id'], first['id']]
    mods.disable(game, first['id'])
    assert target.read_text() == 'second'
    mods.disable(game, second['id'])
    assert not target.exists()


def test_reorder_preserves_externally_modified_winner(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unknown'}
    first_zip, second_zip = tmp_path / 'first.zip', tmp_path / 'second.zip'
    _archive(first_zip, **{'Data/loot.txt': 'first'})
    _archive(second_zip, **{'Data/loot.txt': 'second'})
    first = mods.import_archive(game, str(first_zip), 'First')
    second = mods.import_archive(game, str(second_zip), 'Second')
    mods.enable(game, first['id'])
    mods.enable(game, second['id'])
    target = root / 'Data/loot.txt'
    target.write_text('player edit')
    with pytest.raises(ValueError, match='изменён'):
        mods.reorder(game, [second['id'], first['id']])
    assert target.read_text() == 'player edit'
    assert [row['id'] for row in mods.list_mods(game)] == [first['id'], second['id']]


def test_linked_mod_folder_is_not_moved_or_edited(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    source = tmp_path / 'mo2' / 'mods' / 'Less Grind'
    root.mkdir()
    source.mkdir(parents=True)
    (source / 'Data').mkdir()
    (source / 'Data' / 'grind.txt').write_text('less')
    game = {'root': str(root), 'name': 'Game', 'engine': 'unknown'}
    entry = mods.import_directory(game, str(source), 'Less Grind')
    assert entry['source'] == str(source)
    mods.enable(game, entry['id'])
    assert (root / 'Data/grind.txt').read_text() == 'less'
    assert (source / 'Data/grind.txt').read_text() == 'less'
    mods.disable(game, entry['id'])
    assert not (root / 'Data/grind.txt').exists()
    assert (source / 'Data/grind.txt').read_text() == 'less'


def test_linked_bethesda_mod_can_target_data_folder(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'Skyrim'
    source = tmp_path / 'mo2' / 'mods' / 'Textures'
    root.mkdir()
    (source / 'textures').mkdir(parents=True)
    (source / 'textures' / 'sky.dds').write_bytes(b'texture')
    game = {'root': str(root), 'name': 'Skyrim Special Edition', 'engine': 'unknown',
            'steam_appid': '489830'}
    entry = mods.import_directory(game, str(source), 'Textures', target_subdir='Data')
    assert list(entry['files']) == ['Data/textures/sky.dds']
    mods.enable(game, entry['id'])
    assert (root / 'Data/textures/sky.dds').read_bytes() == b'texture'
    mods.disable(game, entry['id'])
    assert (source / 'textures/sky.dds').read_bytes() == b'texture'
    assert not (root / 'Data/textures/sky.dds').exists()


def test_linked_source_change_blocks_enable(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    source = tmp_path / 'mods' / 'Texture'
    root.mkdir()
    source.mkdir(parents=True)
    (source / 'sky.dds').write_bytes(b'old')
    game = {'root': str(root), 'name': 'Game', 'engine': 'unknown'}
    entry = mods.import_directory(game, str(source), 'Texture')
    (source / 'sky.dds').write_bytes(b'new')
    with pytest.raises(ValueError, match='после импорта'):
        mods.enable(game, entry['id'])
    assert not (root / 'sky.dds').exists()


def test_conflicts_show_manual_file_before_enabling(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unknown'}
    archive = tmp_path / 'mod.zip'
    _archive(archive, **{'Data/loot.txt': 'mod'})
    entry = mods.import_archive(game, str(archive), 'Mod')
    target = root / 'Data/loot.txt'
    target.parent.mkdir()
    target.write_text('manual')
    assert mods.conflicts(game) == [{'path': 'Data/loot.txt', 'mods': [entry['id']],
                                    'winner': None, 'case_conflict': False,
                                    'external': True}]


def test_profiles_switch_enabled_mods_and_priority_together(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unknown'}
    archives = []
    for label in ('first', 'second'):
        path = tmp_path / (label + '.zip')
        _archive(path, **{'Data/loot.txt': label})
        archives.append(mods.import_archive(game, str(path), label.title()))
    first, second = (row['id'] for row in archives)
    mods.enable(game, first)
    mods.save_profile(game, 'First only')
    mods.enable(game, second)
    mods.reorder(game, [second, first])
    mods.save_profile(game, 'Both reversed')
    assert mods.profiles(game) == ['Both reversed', 'First only']
    mods.apply_profile(game, 'First only')
    assert (root / 'Data/loot.txt').read_text() == 'first'
    assert [(row['id'], row['enabled']) for row in mods.list_mods(game)] == [
        (first, True), (second, False)]
    mods.apply_profile(game, 'Both reversed')
    assert (root / 'Data/loot.txt').read_text() == 'first'
    assert [(row['id'], row['enabled']) for row in mods.list_mods(game)] == [
        (second, True), (first, True)]


def test_archive_cannot_escape_or_link_outside_game(tmp_path):
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'unity'}
    archive = tmp_path / 'bad.zip'
    _archive(archive, **{'../outside': 'bad'})
    with pytest.raises(ValueError, match='путь'):
        mods.import_archive(game, str(archive), 'Bad')
    assert not (tmp_path / 'outside').exists()


def test_mods_cli_and_dialog_show_staged_archive(tmp_path, capsys):
    from gamesmith import cli
    from gamesmith import detect as D
    from gamesmith import library as L

    root = tmp_path / 'game'
    root.mkdir()
    (root / 'GameAssembly.dll').write_bytes(b'')
    (root / 'Game.exe').write_bytes(b'')
    game = D.detect(str(root))
    lib = L.load()
    lib['games'][str(root)] = {'detect': game}
    L.save(lib)
    archive = tmp_path / 'mod.zip'
    _archive(archive, **{'BepInEx/plugins/grind.dll': 'mod'})
    assert cli.main(['mods', 'import', '--query=game', f'--file={archive}', '--name=Less grind']) == 0
    assert 'Less grind' in capsys.readouterr().out
    assert cli.main(['mods', 'list', '--query=game']) == 0
    assert 'Less grind' in capsys.readouterr().out


def test_mods_cli_imports_loose_dll_to_plugin_path(tmp_path, capsys):
    import json

    import fakegames as F

    from gamesmith import cli
    from gamesmith import detect as D
    from gamesmith import library as L

    root = F.unity(str(tmp_path / 'Unity'), il2cpp=True)
    game = D.detect(root)
    lib = L.load()
    lib['games'][root] = {'detect': game}
    L.save(lib)
    source = tmp_path / 'UncenMod.dll'
    source.write_bytes(b'MZplugin')
    assert cli.main(['mods', 'import', '--query=Unity', f'--file={source}', '--name=UncenMod']) == 0
    entry = json.loads(capsys.readouterr().out)
    assert list(entry['files']) == ['BepInEx/plugins/UncenMod.dll']


def test_generated_rpgm_mod_is_staged_then_loaded_and_removed(tmp_path):
    import fakegames as F

    from gamesmith import managed_mods as mods
    from gamesmith.play import sync_scripts

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    game = {'root': root, 'name': 'MV', 'engine': 'rpgmaker-mv'}
    entry = mods.create_script(game, 'Меньше гринда', 'window.__lessGrind = true;')
    assert entry['enabled'] is False
    assert not (Path(root) / 'www' / entry['script_rel']).exists()
    assert 'window.__lessGrind' in mods.preview(game, entry['id'])
    mods.enable(game, entry['id'])
    sync_scripts(game)
    html = (Path(root) / 'www' / 'index.html').read_text(encoding='utf-8')
    from urllib.parse import unquote
    assert entry['script_rel'] in unquote(html)
    mods.disable(game, entry['id'])
    sync_scripts(game)
    html = (Path(root) / 'www' / 'index.html').read_text(encoding='utf-8')
    assert entry['script_rel'] not in unquote(html)


def test_invalid_generated_script_is_rejected_when_node_is_available(tmp_path):
    import shutil

    if not shutil.which('node'):
        pytest.skip('Node.js не установлен')
    from gamesmith import managed_mods as mods

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'Game', 'engine': 'rpgmaker-mz'}
    with pytest.raises(ValueError, match='синтаксис'):
        mods.create_script(game, 'Ошибка', 'function () {')
    assert mods.list_mods(game) == []


def test_mod_dialog_opens_eliza_draft_for_selected_game(tmp_path, monkeypatch):
    pytest.importorskip('PySide6')
    from gamesmith import elysium
    from gamesmith.mods_dialog import ModsDialog

    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'My RPG', 'engine': 'rpgmaker-mz'}
    drafts = []
    monkeypatch.setattr(elysium, 'open_draft', drafts.append)
    dialog = ModsDialog(game)
    dialog.ask_eliza.click()
    assert 'My RPG' in drafts[0] and 'gamesmith inspect' in drafts[0]
    dialog.close()


def test_mod_dialog_shows_manually_installed_dll(tmp_path):
    pytest.importorskip('PySide6')
    from gamesmith.mods_dialog import ModsDialog

    root = tmp_path / 'game'
    plugin = root / 'BepInEx/plugins/UncenMod.dll'
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b'MZplugin')
    dialog = ModsDialog({'root': str(root), 'name': 'Game', 'engine': 'unity', 'run': 'proton'})
    assert 'DLL' in dialog.import_dll_button.text()
    assert 'UncenMod.dll' in dialog.external.text()
    dialog.close()


def test_mod_dialog_separates_profiles_and_analysis_and_filters_mods(tmp_path, monkeypatch):
    pytest.importorskip('PySide6')
    from gamesmith import managed_mods
    from gamesmith.mods_dialog import ModsDialog

    monkeypatch.setenv('GAMESMITH_HOME', str(tmp_path / 'state'))
    root = tmp_path / 'game'
    root.mkdir()
    game = {'root': str(root), 'name': 'My game', 'engine': 'unknown'}
    source = tmp_path / 'mod'
    source.mkdir()
    (source / 'balance.json').write_text('{}')
    managed_mods.import_directory(game, str(source), 'Balance fix')
    dialog = ModsDialog(game)
    assert [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())] == [
        'Моды', 'Профили и сборки', 'Разбор игры и Элиза']
    dialog.search.setText('balance')
    assert dialog.list.count() == 1 and 'Balance fix' in dialog.list.item(0).text()
    dialog.search.setText('nothing')
    assert 'не найдены' in dialog.list.item(0).text()
    dialog.tabs.setCurrentIndex(2)
    assert 'Путь моддинга' in dialog.analysis_text.toPlainText()
    dialog.close()
