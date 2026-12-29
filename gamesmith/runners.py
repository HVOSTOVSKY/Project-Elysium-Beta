"""Select a launch method and build the command for a game."""
import glob
import os
import shlex
import shutil
import stat
import subprocess
import time

from gamesmith import nwjs, paths
from gamesmith import steam as ST

HOME = paths.HOME


def nwjs_builds():
    return nwjs.builds()


def proton_builds():
    return ST.proton_builds()


def session_env():
    """Start games in the current desktop session."""
    env = {k: v for k, v in os.environ.items() if v != ''}
    if not hasattr(os, 'getuid'):
        return env
    uid = os.getuid()
    run = f'/run/user/{uid}'
    if os.path.isdir(run):
        env.setdefault('XDG_RUNTIME_DIR', run)
    if os.path.exists(f'{run}/bus'):
        env.setdefault('DBUS_SESSION_BUS_ADDRESS', f'unix:path={run}/bus')
    if not env.get('WAYLAND_DISPLAY'):
        socks = sorted(p for p in glob.glob(f'{run}/wayland-*') if not p.endswith('.lock'))
        if socks:
            env['WAYLAND_DISPLAY'] = os.path.basename(socks[0])
    if not env.get('DISPLAY'):
        xs = sorted(glob.glob('/tmp/.X11-unix/X*'))
        if xs:
            env['DISPLAY'] = ':' + os.path.basename(xs[0])[1:]
    if not env.get('XAUTHORITY'):
        for x in glob.glob(f'{run}/xauth_*') + glob.glob(f'{run}/.mutter-Xwaylandauth.*') \
                + [os.path.join(HOME, '.Xauthority')]:
            if os.path.isfile(x):
                env['XAUTHORITY'] = x
                break
    return env


def _make_exec(path):
    """Handle missing executable permissions on extracted files and external drives."""
    try:
        st = os.stat(path)
        if not st.st_mode & stat.S_IXUSR:
            os.chmod(path, st.st_mode | 0o111)
        return True
    except OSError:
        return os.access(path, os.X_OK)


def gamescope_prefix(cfg):
    """Configure the nested compositor from explicit settings."""
    if not cfg.get('gamescope') or not shutil.which('gamescope'):
        return []
    w, h = cfg.get('width', 1280), cfg.get('height', 720)
    cmd = ['gamescope', '-W', str(w), '-H', str(h)]
    if cfg.get('fullscreen'):
        cmd.append('-f')
    if cfg.get('grab_cursor', True):
        cmd.append('--force-grab-cursor')
    if cfg.get('mangohud') and shutil.which('mangohud'):
        cmd.append('--mangoapp')
    return cmd + ['--']


def build_command(game, cfg=None, recipe=None):
    """Return launch arguments, environment variables and notes."""
    cfg = dict(cfg or {})
    env = session_env()
    notes = []
    eng, root = game['engine'], game['root']

    if recipe is not None:
        env.update(recipe.env)
        wrap = recipe.wrap
        prefix = wrap + (['--'] if wrap else []) + list(recipe.pre)
        extra = list(recipe.extra_args)
    else:
        prefix = gamescope_prefix(cfg)
        if cfg.get('gamemode') and shutil.which('gamemoderun'):
            prefix = ['gamemoderun'] + prefix
        extra = []

    if game.get('steam_appid') and eng not in ('rpgmaker-mv', 'rpgmaker-mz'):
        return steam_command(game, cfg, env, notes, prefix)

    if eng in ('rpgmaker-mv', 'rpgmaker-mz'):
        nw = nwjs.pick(cfg.get('nwjs'))
        if not nw:
            return None, env, ['NW.js ещё не скачан']
        argv = [nw['path'], root] + extra
        notes.append(f"нативный NW.js {nw['version']}, без Wine")
        return prefix + argv, env, notes

    if eng == 'renpy' and game.get('has_linux_lib') and game.get('sh'):
        sh = os.path.join(root, game['sh'])
        notes.append("нативный запуск Ren'Py, без Wine")
        if _make_exec(sh):
            return prefix + [sh] + extra, env, notes
        return prefix + ['sh', sh] + extra, env, notes

    if eng in ('unity', 'godot') and game.get('linux_bin'):
        b = os.path.join(root, game['linux_bin'])
        if not _make_exec(b):
            notes.append('файл игры нельзя сделать исполняемым — диск смонтирован с noexec?')
        notes.append('нативная сборка для Linux')
        return prefix + [b] + extra, env, notes

    if eng == 'godot' and game.get('pck') and not game.get('godot_csharp'):
        from gamesmith import godot as GD
        ver = game.get('godot_version')
        if not ver:
            got = GD.detect_version(os.path.join(root, game['pck']))
            ver = got[0] if got else None
        have = GD.installed_engines()
        tag = f'{ver}-stable' if ver else None
        if tag and tag in have:
            notes.append(f'нативный движок Godot {ver}, без Wine')
            return prefix + [have[tag], '--main-pack',
                             os.path.join(root, game['pck'])] + extra, env, notes
        notes.append(f'движок Godot {ver or "нужной версии"} ещё не скачан — иду через Proton')

    return proton_command(game, cfg, env, notes, prefix)


def pick_exe(game, cfg):
    if cfg.get('exe'):
        return cfg['exe']
    if game.get('wolf_exe'):
        return game['wolf_exe']
    exes = game.get('exes') or []
    if game.get('ue_exe') and not exes:
        return game['ue_exe']
    if not exes:
        return None
    for pref in ('Game.exe', 'game.exe', 'nw.exe'):
        if pref in exes:
            return pref
    for d in glob.glob(os.path.join(glob.escape(game['root']), '*_Data')):
        cand = os.path.basename(d)[:-5] + '.exe'
        if cand in exes:
            return cand
    if game.get('ue_exe'):
        return game['ue_exe']
    skip = ('unins', 'setup', 'install', 'vcredist', 'dxsetup', 'crashpad', 'crashhandler',
            'crashreport', 'launcherhelper', 'redist', 'ue4prereq', 'dotnet', 'notification_helper')
    cand = [e for e in exes if not any(s in e.lower() for s in skip)] or exes

    def size(e):
        try:
            return os.path.getsize(os.path.join(game['root'], e))
        except OSError:
            return 0
    return max(cand, key=size)


def steam_command(game, cfg, env, notes, prefix=None):
    """Launch Steam titles through Steam to preserve its runtime settings."""
    appid = game['steam_appid']
    argv = ST.launch_argv(appid)
    if not argv:
        return None, env, notes + ['Steam не найден: нет ни команды steam, ни Flatpak-версии']
    notes.append(f'запуск через Steam (приложение {appid})')
    if prefix:
        notes.append('обёртки применяются через параметры запуска в самом Steam')
    return argv, env, notes


def prefix_for(game, cfg=None):
    """Keep a separate compatibility prefix for each game."""
    cfg = cfg or {}
    if cfg.get('prefix'):
        return cfg['prefix']
    base = paths.prefixes_dir()
    legacy = os.path.join(base, game['name'])
    if '/' not in game['name'] and os.path.isdir(legacy):
        return legacy
    return os.path.join(base, paths.safe_name(game['name']))


def proton_command(game, cfg, env, notes, prefix=None):
    """Run Proton outside Steam with umu-run."""
    exe = pick_exe(game, cfg)
    if not exe:
        return None, env, notes + ['не нашёл .exe для запуска']
    exe_path = os.path.join(game['root'], exe)

    wine_prefix = prefix_for(game, cfg)
    try:
        os.makedirs(wine_prefix, exist_ok=True)
    except OSError as e:
        return None, env, notes + [f'не удалось создать префикс {wine_prefix}: {e}']
    env['WINEPREFIX'] = wine_prefix
    env.setdefault('GAMEID', str(cfg.get('gameid') or '0'))
    env.setdefault('STORE', 'none')

    proton = cfg.get('proton')
    if proton:
        env['PROTONPATH'] = proton
        notes.append(f'Proton: {os.path.basename(proton)}')
    if cfg.get('dxvk_async'):
        env['DXVK_ASYNC'] = '1'

    if shutil.which('umu-run'):
        argv = ['umu-run', exe_path]
        notes.append(f'umu-run + Proton, префикс {os.path.basename(wine_prefix)}')
    elif shutil.which('wine'):
        argv = ['wine', exe_path]
        for k in ('PROTONPATH', 'GAMEID', 'STORE'):
            env.pop(k, None)
        notes.append('umu-run не найден — откат на системный wine')
    else:
        return None, env, notes + ['ни umu-run, ни wine не установлены']

    if prefix is None:
        prefix = gamescope_prefix(cfg)
    return list(prefix) + argv, env, notes


def log_path(game):
    d = paths.ensure(paths.logs_dir())
    return os.path.join(d, paths.safe_name(game['name'], 60) + '.log')


LOGGED_ENV = ('PROTON', 'WINE', 'STORE', 'GAMEID', 'DXVK', '__GL', '__NV', '__VK', 'DRI_PRIME',
              'MANGOHUD', 'XMODIFIERS', 'SDL_')


def start_command(game, argv, env, lp):
    allow_hints = (game.get("overlay") is True and game.get("engine") in ("rpgmaker-mv", "rpgmaker-mz")
                   and not any(game.get(k) for k in ("online", "multiplayer", "protected", "anticheat")))
    grants = {"GAMESMITH_HINT_LOCALE", "GAMESMITH_HINT_KEY", "GAMESMITH_ELYSIUM_PORT"}
    env = {k: v for k, v in env.items()
           if (allow_hints and k in grants) or (k not in grants
               and not k.upper().startswith(("ELY_", "GAMESMITH_RELEASE_"))
               and not k.upper().endswith(("_API_KEY", "_TOKEN", "_PASSWORD", "_SECRET")))}
    with open(lp, 'w', encoding='utf-8') as f:
        f.write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write('# команда: ' + shlex.join(argv) + '\n')
        f.write('# окружение: ' + ' '.join(
            f'{k}={v}' for k, v in sorted(env.items()) if k.startswith(LOGGED_ENV)) + '\n\n')
        f.flush()
        return subprocess.Popen(argv, env=env, cwd=game['root'],
                                stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                start_new_session=True)


def launch(game, cfg=None, recipe=None, *, tracked=False):
    """Launch the game and record its output for diagnostics."""
    argv, env, notes = build_command(game, cfg, recipe)
    if not argv:
        return None, notes
    lp = log_path(game)
    try:
        if tracked:
            from uuid import uuid4

            from gamesmith import sessions
            base = os.path.splitext(lp)[0]
            lp = f"{base}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}.log"
            proc, note = sessions.launch(game, argv, env, lp)
            if note:
                notes.append(note)
        else:
            proc = start_command(game, argv, env, lp)
    except (OSError, RuntimeError) as e:
        return None, notes + [f'не удалось запустить {argv[0]}: {e}']
    notes.append(f'лог: {lp}')
    return proc, notes


if __name__ == '__main__':
    import sys

    from gamesmith.detect import detect
    g = detect(sys.argv[1])
    argv, env, notes = build_command(g, {'gamescope': False})
    print(f"{g['label']}: {g['name']}")
    for n in notes:
        print('  •', n)
    print('  команда:', shlex.join(argv or []))
