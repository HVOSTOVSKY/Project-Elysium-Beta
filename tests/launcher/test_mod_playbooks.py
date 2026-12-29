"""Eliza receives an engine-specific workflow and game evidence."""
import json

import pytest


@pytest.mark.parametrize('engine,expected', [
    ('unity', 'BaseUnityPlugin'), ('unreal', 'mods.txt'),
    ('godot', 'load_resource_pack'), ('gamemaker', 'data.win'),
    ('renpy', '.rpyc'), ('rpgmaker-mv', 'gamesmith_mod'),
    ('rpgmaker-rgss', 'Ruby'), ('wolfrpg', 'Data.wolf'),
    ('kirikiri', 'XP3'),
    ('unknown', 'самописный'),
])
def test_guide_distinguishes_engine_workflows(tmp_path, engine, expected):
    from gamesmith.mod_playbooks import guide

    root = tmp_path / engine
    root.mkdir()
    game = {'root': str(root), 'name': engine, 'engine': engine, 'run': 'proton'}
    report = guide(game)
    assert expected in ' '.join(report['workflow'])
    assert report['common'] and report['verify']
    assert not report['locked']


def test_guide_uses_real_backend_and_blocks_online_modding(tmp_path):
    from gamesmith.mod_playbooks import guide

    root = tmp_path / 'Unity'
    root.mkdir()
    (root / 'GameAssembly.dll').write_bytes(b'MZ')
    game = {'root': str(root), 'name': 'Unity', 'engine': 'unity', 'run': 'proton', 'multiplayer': True}
    report = guide(game)
    assert report['locked'] is True
    assert 'IL2CPP' in ' '.join(report['workflow'])
    assert 'Только чтение' in report['status']
    assert 'не создавай' in report['workflow'][0]
    assert not any('установки' in step for step in report['common'])


def test_cli_exposes_guide_and_unreal_lua_draft(tmp_path, monkeypatch, capsys):
    import io
    import sys

    from gamesmith import cli, workshop

    monkeypatch.setenv('GAMESMITH_HOME', str(tmp_path / 'state'))
    root = tmp_path / 'Unreal'
    root.mkdir()
    game = {'root': str(root), 'name': 'Unreal', 'engine': 'unreal', 'run': 'proton'}
    monkeypatch.setattr(workshop, 'resolve', lambda _: game)
    assert cli.main(['workshop', 'guide', '--query=Unreal']) == 0
    assert 'mods.txt' in ' '.join(json.loads(capsys.readouterr().out)['workflow'])
    monkeypatch.setattr(sys, 'stdin', io.StringIO('print("ready")'))
    assert cli.main(['workshop', 'draft', '--query=Unreal', '--name=Test Lua', '--file=main.lua']) == 0
    draft = json.loads(capsys.readouterr().out)
    assert draft['file'] == 'main.lua'
    assert not (root / 'main.lua').exists()
