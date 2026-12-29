"""Distinguish a loader request, installed files and active state."""
import json
import zipfile

import fakegames as F
import pytest

from gamesmith import detect
from gamesmith import modloaders as ML


def test_unity_loader_status_checks_files_and_first_launch(tmp_path):
    game = detect.detect(F.unity(str(tmp_path / 'Unity'), il2cpp=True))
    assert ML.status(game)['phase'] == 'missing'
    (tmp_path / 'Unity' / ML.MANIFEST).write_text(json.dumps({'loaders': ['unity-il2cpp']}))
    assert ML.status(game)['phase'] == 'broken'
    (tmp_path / 'Unity' / 'winhttp.dll').write_bytes(b'x')
    core = tmp_path / 'Unity' / 'BepInEx' / 'core' / 'BepInEx.Unity.IL2CPP.dll'
    core.parent.mkdir(parents=True)
    core.write_bytes(b'x')
    plugin = tmp_path / 'Unity' / 'BepInEx' / 'plugins' / 'sinai-dev-UnityExplorer'
    plugin.mkdir(parents=True)
    (plugin / 'UnityExplorer.BIE.Unity.IL2CPP.CoreCLR.dll').write_bytes(b'x')
    assert ML.status(game)['phase'] == 'installed'
    log = tmp_path / 'Unity' / 'BepInEx' / 'LogOutput.log'
    log.write_text('Loaded UnityExplorer')
    assert ML.status(game)['phase'] == 'started'
    log.write_text('ERROR: plugin failed')
    assert ML.status(game)['phase'] == 'installed'


def test_unity_explorer_scene_failure_is_reported_as_unusable(tmp_path):
    game = detect.detect(F.unity(str(tmp_path / 'Unity'), il2cpp=True))
    root = tmp_path / 'Unity'
    (root / ML.MANIFEST).write_text(json.dumps({'loaders': ['unity-il2cpp']}))
    (root / 'winhttp.dll').write_bytes(b'x')
    core = root / 'BepInEx/core/BepInEx.Unity.IL2CPP.dll'
    core.parent.mkdir(parents=True)
    core.write_bytes(b'x')
    plugin = root / 'BepInEx/plugins/sinai-dev-UnityExplorer/UnityExplorer.dll'
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b'x')
    log = root / 'BepInEx/LogOutput.log'
    log.write_text('Loading [UnityExplorer 4.13.6]\n'
                   'Exception invoking onInitialized callback! System.NotSupportedException: '
                   'Method unstripping failed')
    assert ML.status(game)['phase'] == 'degraded'


def test_unity_chainloader_without_explorer_is_degraded(tmp_path):
    game = detect.detect(F.unity(str(tmp_path / 'Unity'), il2cpp=False))
    root = tmp_path / 'Unity'
    (root / ML.MANIFEST).write_text(json.dumps({'loaders': ['unity-mono']}))
    (root / 'winhttp.dll').write_bytes(b'x')
    core = root / 'BepInEx/core/BepInEx.dll'
    core.parent.mkdir(parents=True)
    core.write_bytes(b'x')
    plugin = root / 'BepInEx/plugins/sinai-dev-UnityExplorer/UnityExplorer.dll'
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b'x')
    (root / 'BepInEx/LogOutput.log').write_text('Chainloader startup complete\n')
    assert ML.status(game)['phase'] == 'degraded'


def test_unity_explorer_repair_only_replaces_managed_plugin(tmp_path, monkeypatch):
    game = detect.detect(F.unity(str(tmp_path / 'Unity'), il2cpp=True))
    root = tmp_path / 'Unity'
    core = root / 'BepInEx/core/BepInEx.Unity.IL2CPP.dll'
    core.parent.mkdir(parents=True)
    core.write_bytes(b'old core')
    (root / 'winhttp.dll').write_bytes(b'old proxy')
    plugin = root / 'BepInEx/plugins/sinai-dev-UnityExplorer/UnityExplorer.BIE.Unity.IL2CPP.CoreCLR.dll'
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b'old plugin')
    manual = root / 'BepInEx/plugins/UncenMod.dll'
    manual.write_bytes(b'player plugin')
    import hashlib
    rel = plugin.relative_to(root).as_posix()
    (root / ML.MANIFEST).write_text(json.dumps({
        'loaders': ['unity-il2cpp'], 'added': [rel],
        'hashes': {rel: hashlib.sha256(plugin.read_bytes()).hexdigest()}, 'backed_up': []}))
    (root / 'BepInEx/LogOutput.log').write_text(
        'UnityExplorer: Exception invoking onInitialized callback')
    archive = tmp_path / 'new.zip'
    with zipfile.ZipFile(archive, 'w') as out:
        out.writestr('plugins/sinai-dev-UnityExplorer/' + plugin.name, b'new plugin')
    monkeypatch.setattr(ML, '_download', lambda *_args, **_kw: str(archive))
    monkeypatch.setattr(ML, '_bepinex6_url', lambda: (_ for _ in ()).throw(
        AssertionError('repair must not download BepInEx again')))
    ML.install_unity(game)
    assert plugin.read_bytes() == b'new plugin'
    assert manual.read_bytes() == b'player plugin'
    assert core.read_bytes() == b'old core'
    assert ML.status(game)['phase'] == 'installed'


def test_unreal_loader_status_has_correct_shortcuts(tmp_path):
    game = detect.detect(F.unreal(str(tmp_path / 'Unreal')))
    status = ML.status(game)
    assert status['phase'] == 'missing'
    assert 'Ctrl+O' in status['hotkeys']
    assert 'F10' in status['hotkeys']


def test_unity_download_failure_does_not_leave_half_installed_loader(tmp_path, monkeypatch):
    game = detect.detect(F.unity(str(tmp_path / 'Unity')))
    archive = tmp_path / 'bepinex.zip'
    with zipfile.ZipFile(archive, 'w') as out:
        out.writestr('winhttp.dll', b'x')
    calls = iter((str(archive), RuntimeError('UnityExplorer недоступен')))

    def download(*_args, **_kwargs):
        result = next(calls)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(ML, '_download', download)
    with pytest.raises(RuntimeError, match='UnityExplorer недоступен'):
        ML.install_unity(game)
    assert not (tmp_path / 'Unity' / 'winhttp.dll').exists()
    assert not (tmp_path / 'Unity' / ML.MANIFEST).exists()
