import stat
import subprocess
import time
from pathlib import Path

import fakegames as F

from gamesmith import detect as D
from gamesmith import paths, procwatch
from gamesmith import runners as R
from gamesmith import tuning as T


def _fake_nw(version='0.92.0'):
    d = Path(paths.runtimes_dir()) / f'nwjs-sdk-v{version}-linux-x64'
    d.mkdir(parents=True)
    nw = d / 'nw'
    with nw.open('w', encoding='utf-8') as f:
        f.write('#!/bin/sh\nsleep 30\n')
    nw.chmod(0o755)
    return str(nw)


def test_rpgm_command_uses_nwjs(tmp_path, sysinfo):
    g = D.detect(F.rpgm_mv(str(tmp_path / 'mv')))
    argv, _env, notes = R.build_command(g, {}, T.make_recipe(g, sysinfo))
    assert argv is None and 'NW.js' in notes[0]
    nw = _fake_nw()
    argv, _env, _ = R.build_command(g, {}, T.make_recipe(g, sysinfo))
    assert argv[0] == nw and argv[1] == g['root']
    assert not any(a.startswith('--remote-debugging-port') for a in argv)


def test_proton_command_structure(tmp_path, sysinfo, monkeypatch):
    monkeypatch.setattr(R.shutil, 'which', lambda n: '/usr/bin/' + n if n in ('umu-run', 'gamescope') else None)
    g = D.detect(F.unity(str(tmp_path / 'Weird: Name')))
    r = T.make_recipe(g, sysinfo)
    argv, env, _ = R.build_command(g, {}, r)
    i = argv.index('--')
    assert argv[0] == 'gamescope' and argv[i + 1] == 'gamemoderun' and argv[i + 2] == 'umu-run'
    assert argv[-1].endswith('Game.exe')
    assert env['WINEPREFIX'].endswith('Weird_ Name')
    assert Path(env['WINEPREFIX']).is_dir()


def test_wine_fallback_drops_proton_env(tmp_path, monkeypatch):
    monkeypatch.setattr(R.shutil, 'which', lambda n: '/usr/bin/wine' if n == 'wine' else None)
    g = D.detect(F.kirikiri(str(tmp_path / 'k')))
    argv, env, notes = R.build_command(g, {'proton': '/x/GE'})
    assert argv[0] == 'wine' and Path(argv[1]).is_absolute()
    assert 'PROTONPATH' not in env and 'GAMEID' not in env


def test_renpy_restores_exec_bit(tmp_path):
    root = F.renpy(str(tmp_path / 'rp'))
    sh = Path(root) / 'Game.sh'
    sh.chmod(0o644)
    g = D.detect(root)
    argv, _, _ = R.build_command(g, {})
    assert argv[-1] == str(sh) and sh.stat().st_mode & stat.S_IXUSR


def test_launch_writes_log(tmp_path, sysinfo):
    g = D.detect(F.rpgm_mv(str(tmp_path / 'mv')))
    _fake_nw()
    proc, notes = R.launch(g, {}, T.make_recipe(g, sysinfo))
    try:
        assert proc is not None
        log = R.log_path(g)
        assert Path(log).is_file() and '# команда:' in Path(log).read_text(encoding='utf-8')
    finally:
        proc.kill()
        proc.wait()


def test_running_game_detected_and_stopped(tmp_path):
    root = F.unity(str(tmp_path / 'Native Game'), native=True)
    g = D.detect(root)
    proc = subprocess.Popen(['bash', '-c', 'exec -a "$0" sleep 30', str(Path(root) / 'Game.x86_64')])
    try:
        for _ in range(30):
            snap = procwatch.snapshot([g])
            if g['root'] in snap:
                break
            time.sleep(0.1)
        assert proc.pid in snap.get(g['root'], [])
        assert procwatch.stop([proc.pid], grace=2) == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_launch_reports_missing_binary(tmp_path):
    g = D.detect(F.unity(str(tmp_path / 'u'), native=True))
    g['linux_bin'] = 'missing.x86_64'
    proc, notes = R.launch(g, {})
    assert proc is None and any('не удалось' in n for n in notes)
