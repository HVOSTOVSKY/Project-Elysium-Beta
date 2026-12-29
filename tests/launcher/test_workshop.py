import json
from pathlib import Path

import fakegames as F
import pytest

from gamesmith import library as L
from gamesmith import rpgm_index as IDX


def test_game_actions_are_scoped_and_exported_to_menu(tmp_path):
    from gamesmith import workshop

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    game = {'root': root, 'name': 'MV', 'engine': 'rpgmaker-mv'}
    info = workshop.inspect(game)
    assert any(row['id'] == 1 for row in info['variables'])
    action = workshop.add_action(game, 'Открыть дверь', 'switch_on', 1, None)
    assert action['label'] == 'Открыть дверь'
    assert workshop.actions(game) == [action]
    index = json.loads(Path(L.index_path(root)).read_text(encoding='utf-8'))
    assert index['actions'] == [action]
    assert IDX.build_index(root)['actions'] == [action]
    Path(L.index_path(root)).unlink()
    assert json.loads(Path(workshop.sync_index(root)).read_text(encoding='utf-8'))['actions'] == [action]


def test_actions_reject_unknown_target_and_online_games(tmp_path):
    from gamesmith import workshop

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    game = {'root': root, 'name': 'MV', 'engine': 'rpgmaker-mv'}
    with pytest.raises(ValueError, match='переключател'):
        workshop.add_action(game, 'Неизвестный флаг', 'switch_on', 999, None)
    with pytest.raises(ValueError, match='сетев'):
        workshop.add_action(dict(game, online=True), 'Открыть дверь', 'switch_on', 1, None)
    assert workshop.actions(game) == []


def test_game_update_hides_action_if_target_meaning_changed(tmp_path):
    from gamesmith import workshop

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    game = {'root': root, 'name': 'MV', 'engine': 'rpgmaker-mv'}
    workshop.add_action(game, 'Открыть дверь', 'switch_on', 1, None)
    system = Path(root) / 'www' / 'data' / 'System.json'
    data = json.loads(system.read_text(encoding='utf-8'))
    data['switches'][1] = 'Другой флаг'
    system.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    refreshed = json.loads(Path(workshop.sync_index(root)).read_text(encoding='utf-8'))
    assert refreshed['actions'] == []
    assert len(workshop.actions(game)) == 1, 'черновик сохранён для разбора Элизой'


def test_unknown_game_inspect_identifies_engine(tmp_path):
    from gamesmith import workshop

    root = str(tmp_path / 'custom')
    (tmp_path / 'custom').mkdir()
    info = workshop.inspect({'root': root, 'name': 'Custom', 'engine': 'unknown', 'exes': ['game.exe']})
    assert info['engine'] == 'unknown'
    assert info['exes'] == ['game.exe']
    assert 'actions' not in info


def test_unreal_inspect_reports_actual_loader_shortcuts(tmp_path):
    from gamesmith import detect, workshop

    game = detect.detect(F.unreal(str(tmp_path / 'UE')))
    info = workshop.inspect(game)
    assert info['loader']['phase'] == 'missing'
    assert 'Ctrl+O' in info['loader']['hotkeys']


def test_workshop_refreshes_unknown_engine_before_eliza_inspects(tmp_path):
    from gamesmith import detect, workshop

    root = tmp_path / 'Coffee Story'
    root.mkdir()
    (root / 'Coffee.exe').write_bytes(b'MZ')
    (root / 'data.win').write_bytes(b'FORM\0\0\0\0GEN8')
    game = detect.detect(str(root))
    lib = L.load()
    lib['games'][str(root)] = {'detect': dict(game, engine='unknown', label='неизвестный движок')}
    L.save(lib)
    assert workshop.resolve('Coffee Story')['engine'] == 'gamemaker'


def test_workshop_cli_resolves_game_and_adds_action(tmp_path, capsys):
    from gamesmith import cli
    from gamesmith import detect as D

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    lib = L.load()
    lib['games'][root] = {'detect': D.detect(root)}
    L.save(lib)
    assert cli.main(['workshop', 'inspect', '--query=mv']) == 0
    assert json.loads(capsys.readouterr().out)['engine'] == 'rpgmaker-mv'
    assert cli.main(['workshop', 'add', '--query=mv', '--label=Открыть дверь',
                     '--kind=switch_on', '--target=1']) == 0
    assert json.loads(capsys.readouterr().out)['kind'] == 'switch_on'


def test_workshop_cli_stages_eliza_script_without_enabling(tmp_path, capsys, monkeypatch):
    import io
    import sys

    from gamesmith import cli, managed_mods
    from gamesmith import detect as D

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    lib = L.load()
    lib['games'][root] = {'detect': D.detect(root)}
    L.save(lib)
    monkeypatch.setattr(sys, 'stdin', io.StringIO('window.__example = true;'))
    assert cli.main(['workshop', 'script', '--query=mv', '--name=Пример']) == 0
    row = json.loads(capsys.readouterr().out)
    assert row['generated'] is True and row['enabled'] is False
    assert managed_mods.preview(D.detect(root), row['id']) == 'window.__example = true;'


def test_protected_rpgm_reports_limit_without_traceback(tmp_path):
    from gamesmith import workshop

    root = F.rpgm_mv(str(tmp_path / 'protected'), protected=True)
    game = {'root': root, 'name': 'Protected', 'engine': 'rpgmaker-mv'}
    info = workshop.inspect(game)
    assert info['protected'] is True
    with pytest.raises(ValueError, match='зашифр'):
        workshop.add_action(game, 'Открыть дверь', 'switch_on', 1, None)


def test_resolve_by_exact_folder_beats_name_ambiguity(tmp_path):
    """Use the directory key to distinguish multiple installations."""
    from gamesmith import detect as D
    from gamesmith import workshop

    one = F.rpgm_mv(str(tmp_path / 'mv'))
    two = F.rpgm_mv(str(tmp_path / 'mv copy'))
    lib = L.load()
    lib['games'][one] = {'detect': D.detect(one)}
    lib['games'][two] = {'detect': D.detect(two)}
    L.save(lib)
    assert workshop.resolve(two)['root'] == two


def test_resolve_by_parent_folder_of_one_game(tmp_path):

    from gamesmith import detect as D
    from gamesmith import workshop

    game = F.rpgm_mv(str(tmp_path / 'Pack' / 'Windows'))
    other = F.rpgm_mv(str(tmp_path / 'Two' / 'a'))
    F.rpgm_mv(str(tmp_path / 'Two' / 'b'))
    lib = L.load()
    for root in (game, other, str(tmp_path / 'Two' / 'b')):
        lib['games'][root] = {'detect': D.detect(root)}
    L.save(lib)
    assert workshop.resolve(str(tmp_path / 'Pack'))['root'] == game
    assert workshop.resolve(str(tmp_path / 'Pack') + '/')['root'] == game
    with pytest.raises(ValueError, match='Несколько'):
        workshop.resolve(str(tmp_path / 'Two'))


@pytest.mark.parametrize("outcome", ["recover", "syntax", "timeout"])
def test_script_syntax_timeout(tmp_path, capsys, monkeypatch, outcome):
    import io
    import subprocess
    import sys
    from types import SimpleNamespace

    from gamesmith import cli, detect, managed_mods

    root = F.rpgm_mv(str(tmp_path / 'mv'))
    game = detect.detect(root)
    lib = L.load()
    lib['games'][root] = {'detect': game}
    L.save(lib)
    code = 'window.__example = true;'
    calls = []

    def check(args, **kwargs):
        assert args == ['node-test', '--check', '-']
        assert kwargs == {'input': code, 'text': True, 'capture_output': True, 'timeout': 5}
        calls.append(args)
        if outcome == 'timeout' or (outcome == 'recover' and len(calls) == 1):
            raise subprocess.TimeoutExpired(args, 5, stderr=code)
        return subprocess.CompletedProcess(args, int(outcome == 'syntax'), stderr='SyntaxError')

    find = managed_mods.shutil.which
    monkeypatch.setattr(managed_mods.shutil, 'which', lambda name: 'node-test' if name == 'node' else find(name))
    monkeypatch.setattr(managed_mods, 'subprocess', SimpleNamespace(run=check, TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(sys, 'stdin', io.StringIO(code))
    status = cli.main(['workshop', 'script', '--query=mv', '--name=Example'])
    output = capsys.readouterr()
    assert len(calls) == (1 if outcome == 'syntax' else 2)
    entries = managed_mods.list_mods(game)
    if outcome == 'recover':
        assert status == 0 and len(entries) == 1
        draft = json.loads(output.out)
        assert draft['syntax_checked'] is True and draft['enabled'] is False
        assert managed_mods.preview(game, draft['id']) == code
    else:
        assert status == 2 and not entries and not output.out
        assert ('SyntaxError' if outcome == 'syntax' else 'timed out') in output.err
        assert code not in output.err
