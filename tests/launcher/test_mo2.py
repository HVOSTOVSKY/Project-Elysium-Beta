"""Import MO2 collection data into GameSmith without running MO2."""
import json

import pytest


def collection(tmp_path):
    pack = tmp_path / 'downloaded-pack'
    for name in ('Patch', 'Base', 'Textures'):
        folder = pack / 'mods' / name
        folder.mkdir(parents=True)
        (folder / (name + '.txt')).write_text(name)
        (folder / 'meta.ini').write_text('[General]\n')
    profile = pack / 'profiles' / 'Default'
    profile.mkdir(parents=True)
    (pack / 'ModOrganizer.ini').write_text('[Settings]\n')
    (profile / 'modlist.txt').write_text('+Patch\n+Base\n+Missing mod\n-Textures\n')
    (profile / 'plugins.txt').write_text('*Base.esm\n*Patch.esp\n')
    return pack, profile


def game_at(tmp_path):
    root = tmp_path / 'Skyrim'
    root.mkdir()
    return {'root': str(root), 'name': 'Skyrim', 'engine': 'unknown',
            'steam_appid': '489830', 'run': 'steam'}


def test_link_existing_collection_is_read_only(tmp_path, monkeypatch):
    from gamesmith import mo2, paths

    monkeypatch.setenv('GAMESMITH_HOME', str(tmp_path / 'state'))
    pack, profile = collection(tmp_path)
    game = game_at(tmp_path)
    before = (profile / 'modlist.txt').read_bytes()
    info = mo2.link_instance(game, pack)
    assert info['mods'] == 3
    assert info['profiles'][0]['missing'] == ['Missing mod']
    assert mo2.linked_instance(game) == info
    assert (profile / 'modlist.txt').read_bytes() == before
    assert list((tmp_path / 'Skyrim').iterdir()) == []
    assert str(paths.data_dir()) in str(mo2._link_file(game))


def test_import_profile_preserves_sources_and_stages_native_priority(tmp_path, monkeypatch):
    from gamesmith import managed_mods, mo2

    monkeypatch.setenv('GAMESMITH_HOME', str(tmp_path / 'state'))
    pack, profile = collection(tmp_path)
    game = game_at(tmp_path)
    before = (profile / 'modlist.txt').read_bytes()
    result = mo2.import_profile(game, pack, 'Default')
    assert result['profile'] == 'Сборка Default'
    assert result['imported'] == 3
    assert 'Missing mod' in result['missing']
    rows = managed_mods.list_mods(game)
    assert [row['name'] for row in rows] == ['Textures', 'Base', 'Patch']
    assert all(not row['enabled'] for row in rows)
    assert managed_mods.profiles(game) == ['Сборка Default']
    assert (profile / 'modlist.txt').read_bytes() == before
    assert list((tmp_path / 'Skyrim').iterdir()) == []
    assert all('meta.ini' not in row['files'] for row in rows)


def test_collection_rejects_bad_layout_and_traversal(tmp_path):
    from gamesmith import mo2

    pack = tmp_path / 'pack'
    pack.mkdir()
    game = game_at(tmp_path)
    with pytest.raises(ValueError, match='ModOrganizer.ini'):
        mo2.link_instance(game, pack)
    (pack / 'ModOrganizer.ini').touch()
    (pack / 'mods').mkdir()
    (pack / 'profiles').mkdir()
    assert mo2.link_instance(game, pack)['profiles'] == []
    with pytest.raises(ValueError, match='Некорректное имя профиля'):
        mo2.import_profile(game, pack, '../escape')


def test_cli_exposes_collection_import(tmp_path, monkeypatch, capsys):
    from gamesmith import cli, workshop

    monkeypatch.setenv('GAMESMITH_HOME', str(tmp_path / 'state'))
    pack, _profile = collection(tmp_path)
    game = game_at(tmp_path)
    monkeypatch.setattr(workshop, 'resolve', lambda _: game)
    assert cli.main(['mods', 'mo2-import', '--query=Skyrim', f'--file={pack}', '--profile=Default']) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['profile'] == 'Сборка Default'
    assert result['enabled'] == 2


def test_import_rejects_long_profile_before_staging(tmp_path):
    from gamesmith import mo2

    pack, _profile = collection(tmp_path)
    game = game_at(tmp_path)
    with pytest.raises(ValueError, match='слишком длинное'):
        mo2.import_profile(game, pack, 'P' * 80)
    assert list((tmp_path / 'Skyrim').iterdir()) == []


def test_imported_profile_cannot_deploy_to_anticheat_game(tmp_path, monkeypatch):
    from gamesmith import managed_mods, mo2

    monkeypatch.setenv('GAMESMITH_HOME', str(tmp_path / 'state'))
    pack, _profile = collection(tmp_path)
    game = game_at(tmp_path)
    mo2.import_profile(game, pack, 'Default')
    game['anticheat'] = True
    with pytest.raises(ValueError, match='античитом'):
        managed_mods.apply_profile(game, 'Сборка Default')
    assert list((tmp_path / 'Skyrim').iterdir()) == []
