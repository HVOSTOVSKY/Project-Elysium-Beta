"""Native plugin ordering: headers, dependencies, explicit rules and safe apply."""
import struct
import zipfile
from pathlib import Path

import pytest


def plugin_bytes(*masters, master=False):
    payload = b'HEDR' + struct.pack('<HfII', 12, 1.7, 0, 0x800)
    for name in masters:
        value = name.encode('utf-8') + b'\0'
        payload += b'MAST' + struct.pack('<H', len(value)) + value
        payload += b'DATA' + struct.pack('<H', 8) + b'\0' * 8
    return struct.pack('<4sIIIII', b'TES4', len(payload), int(master), 0, 0, 0) + payload


def game_at(tmp_path):
    root = tmp_path / 'steamapps/common/Skyrim Special Edition'
    (root / 'Data').mkdir(parents=True)
    (root / 'Data/Skyrim.esm').write_bytes(plugin_bytes(master=True))
    local = tmp_path / 'steamapps/compatdata/489830/pfx/drive_c' / 'users' / 'steamuser/AppData/Local/Skyrim Special Edition'
    local.mkdir(parents=True)
    (local / 'plugins.txt').write_text('# existing\n-Disabled.esp\n')
    return {'root': str(root), 'name': 'Skyrim Special Edition', 'engine': 'unknown',
            'steam_appid': '489830', 'run': 'steam'}, local / 'plugins.txt'


def import_plugin(tmp_path, game, name, *masters):
    from gamesmith import managed_mods

    archive = tmp_path / (name + '.zip')
    with zipfile.ZipFile(archive, 'w') as out:
        out.writestr('Data/' + name + '.esp', plugin_bytes(*masters))
    return managed_mods.import_archive(game, str(archive), name)


def test_header_parser_reads_masters_and_flags(tmp_path):
    from gamesmith import plugin_order

    path = tmp_path / 'Patch.esp'
    path.write_bytes(plugin_bytes('Skyrim.esm', 'Base.esm', master=True))
    info = plugin_order.read_header(path)
    assert info['masters'] == ['Skyrim.esm', 'Base.esm']
    assert info['master'] is True


def test_missing_master_blocks_enable_before_copy(tmp_path):
    from gamesmith import managed_mods, plugin_order

    game, _config = game_at(tmp_path)
    patch = import_plugin(tmp_path, game, 'Patch', 'Base.esp')
    with pytest.raises(ValueError, match='Base.esp'):
        managed_mods.enable(game, patch['id'])
    assert not (Path(game['root']) / 'Data/Patch.esp').exists()
    base = import_plugin(tmp_path, game, 'Base', 'Skyrim.esm')
    managed_mods.enable(game, base['id'])
    managed_mods.enable(game, patch['id'])
    plan = plugin_order.plan(game)
    assert plan['errors'] == []
    assert plan['order'] == ['Skyrim.esm', 'Base.esp', 'Patch.esp']


def test_apply_order_keeps_disabled_entries_and_backs_up(tmp_path):
    from gamesmith import managed_mods, plugin_order

    game, config = game_at(tmp_path)
    base = import_plugin(tmp_path, game, 'Base', 'Skyrim.esm')
    managed_mods.enable(game, base['id'])
    result = plugin_order.apply(game)
    content = config.read_text()
    assert '*Base.esp' in content
    assert '-Disabled.esp' in content
    assert result['backup'] and Path(result['backup']).read_text() == '# existing\n-Disabled.esp\n'


def test_rule_cycle_is_rejected_without_changing_registry(tmp_path):
    from gamesmith import managed_mods, plugin_order

    game, _config = game_at(tmp_path)
    base = import_plugin(tmp_path, game, 'Base', 'Skyrim.esm')
    patch = import_plugin(tmp_path, game, 'Patch', 'Base.esp')
    managed_mods.enable(game, base['id'])
    managed_mods.enable(game, patch['id'])
    with pytest.raises(ValueError, match='цикл'):
        plugin_order.add_rule(game, 'Base.esp', 'Patch.esp', 'Элиза: предпочесть патч')
    assert plugin_order.rules(game) == []


def test_manual_rule_can_be_removed_without_writing_plugins_txt(tmp_path):
    from gamesmith import managed_mods, plugin_order

    game, config = game_at(tmp_path)
    first = import_plugin(tmp_path, game, 'First', 'Skyrim.esm')
    second = import_plugin(tmp_path, game, 'Second', 'Skyrim.esm')
    managed_mods.enable(game, first['id'])
    managed_mods.enable(game, second['id'])
    before = config.read_bytes()
    plugin_order.add_rule(game, 'First.esp', 'Second.esp', 'manual')
    assert plugin_order.plan(game)['order'].index('Second.esp') < plugin_order.plan(game)['order'].index('First.esp')
    plugin_order.remove_rule(game, 'First.esp', 'Second.esp')
    assert plugin_order.rules(game) == []
    assert config.read_bytes() == before


def test_imported_profile_plugin_priority_is_used_for_sorting(tmp_path):
    from gamesmith import managed_mods, plugin_order

    game, _config = game_at(tmp_path)
    first = import_plugin(tmp_path, game, 'First', 'Skyrim.esm')
    second = import_plugin(tmp_path, game, 'Second', 'Skyrim.esm')
    ids = [first['id'], second['id']]
    managed_mods.store_profile(game, 'Imported', ids, ids,
                               ['Second.esp', 'First.esp'])
    managed_mods.apply_profile(game, 'Imported')
    report = plugin_order.plan(game)
    assert report['errors'] == []
    assert report['order'] == ['Skyrim.esm', 'Second.esp', 'First.esp']


def test_staged_disabled_mod_does_not_hide_existing_external_plugin(tmp_path):
    from gamesmith import plugin_order

    game, config = game_at(tmp_path)
    (Path(game['root']) / 'Data/Existing.esp').write_bytes(plugin_bytes('Skyrim.esm'))
    config.write_text('*Existing.esp\n')
    import_plugin(tmp_path, game, 'Existing', 'Skyrim.esm')
    report = plugin_order.plan(game)
    assert 'Existing.esp' in report['order']
    plugin_order.apply(game)
    assert '*Existing.esp' in config.read_text()


def test_invalid_config_encoding_blocks_write_without_data_loss(tmp_path):
    from gamesmith import plugin_order

    game, config = game_at(tmp_path)
    config.write_bytes(b'\xff*Unknown.esp\n')
    before = config.read_bytes()
    assert any('UTF-8' in error for error in plugin_order.plan(game)['errors'])
    with pytest.raises(ValueError, match='UTF-8'):
        plugin_order.apply(game)
    assert config.read_bytes() == before
