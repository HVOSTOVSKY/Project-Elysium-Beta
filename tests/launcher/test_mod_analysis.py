"""Bounded game inspection and source drafts for Eliza."""
import json
from pathlib import Path

import pytest


def game_at(tmp_path, engine):
    root = tmp_path / engine
    root.mkdir()
    return {'root': str(root), 'name': engine, 'engine': engine, 'run': 'proton'}, root


@pytest.mark.parametrize('engine,marker,needle', [
    ('unity', 'Demo_Data/Managed/Assembly-CSharp.dll', 'Mono'),
    ('unreal', 'Demo/Content/Paks/base.pak', 'PAK'),
    ('godot', 'demo.pck', 'PCK'),
    ('gamemaker', 'data.win', 'data.win'),
])
def test_inspection_reports_evidence_and_limits(tmp_path, engine, marker, needle):
    from gamesmith import mod_analysis

    game, root = game_at(tmp_path, engine)
    file = root / marker
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b'FORM')
    if engine == 'godot':
        game['pck'] = 'demo.pck'
    report = mod_analysis.inspect(game)
    assert needle in ' '.join(report['evidence'])
    assert report['route'] and report['limit'] and report['steps']
    assert report['documentation'].startswith('https://')
    assert report['files_scanned'] == 1


def test_text_read_refuses_escape_symlinks_private_and_binary(tmp_path):
    from gamesmith import mod_analysis

    game, root = game_at(tmp_path, 'unknown')
    (root / 'scripts').mkdir()
    (root / 'scripts/logic.lua').write_text('money = 5\n')
    (root / 'scripts/link.lua').symlink_to(root / 'scripts/logic.lua')
    (root / 'data.win').write_bytes(b'FORM\0GEN8')
    (root / 'saves').mkdir()
    (root / 'saves/slot.json').write_text('{"secret":"save"}')
    assert mod_analysis.read_text(game, 'scripts/logic.lua')['content'] == 'money = 5\n'
    for path in ('../outside.txt', 'scripts/link.lua', 'data.win', 'saves/slot.json'):
        with pytest.raises(ValueError):
            mod_analysis.read_text(game, path)


def test_draft_stays_outside_game_and_is_listed(tmp_path, monkeypatch):
    from gamesmith import mod_drafts

    monkeypatch.setenv('GAMESMITH_HOME', str(tmp_path / 'state'))
    game, root = game_at(tmp_path, 'godot')
    result = mod_drafts.create(game, 'Меньше гринда', 'less_grind.gd', 'extends Node\n')
    assert result['status'].startswith('исходник')
    assert len(list(root.iterdir())) == 0
    assert mod_drafts.list_drafts(game)[0]['file'] == 'less_grind.gd'
    with pytest.raises(ValueError, match='Недопустимое имя'):
        mod_drafts.create(game, 'Плохой путь', '../escape.gd', 'x')
    with pytest.raises(ValueError, match='сетевой'):
        mod_drafts.create(dict(game, online=True), 'Запрет', 'test.gd', 'x')
    outside = tmp_path / 'outside.gd'
    outside.write_text('safe')
    source = Path(result['path'])
    source.unlink()
    source.symlink_to(outside)
    with pytest.raises(ValueError, match='ссылками'):
        mod_drafts.create(game, 'Меньше гринда', 'less_grind.gd', 'extends Node\n')
    assert outside.read_text() == 'safe'


def test_cli_read_and_draft_use_same_game_scope(tmp_path, monkeypatch, capsys):
    import io
    import sys

    from gamesmith import cli, workshop

    monkeypatch.setenv('GAMESMITH_HOME', str(tmp_path / 'state'))
    game, root = game_at(tmp_path, 'unity')
    (root / 'settings.json').write_text('{"grind": 1}')
    monkeypatch.setattr(workshop, 'resolve', lambda _: game)
    assert cli.main(['workshop', 'read', '--query=unity', '--file=settings.json']) == 0
    assert json.loads(capsys.readouterr().out)['content'] == '{"grind": 1}'
    monkeypatch.setattr(sys, 'stdin', io.StringIO('public class Mod {}'))
    assert cli.main(['workshop', 'draft', '--query=unity', '--name=Test mod', '--file=Mod.cs']) == 0
    assert json.loads(capsys.readouterr().out)['file'] == 'Mod.cs'
    assert (root / 'Mod.cs').exists() is False
