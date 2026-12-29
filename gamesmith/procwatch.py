"""Identify currently running library games."""
import os
import re
import signal
import time

from gamesmith import paths

UID = os.getuid() if hasattr(os, 'getuid') else None
STEAM_KEYS = (b'SteamAppId=', b'SteamGameId=', b'STEAM_COMPAT_APP_ID=')
SESSION_KEY = 'GAMESMITH_SESSION'
NOT_GAMES = re.compile(r'(^|/)(dolphin|nautilus|thunar|kate|code|xdg-open|kioclient\S*|'
                       r'grep|rg|find|fish|bash|sh|zsh|less|cp|mv|rsync|tar|unzip|curl)$')


def _read(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError:
        return b''


def _index(games):
    from gamesmith.runners import prefix_for
    idx = []
    for g in games:
        root = g['root'].rstrip('/')
        steam_id = str(g.get('steam_appid') or '')
        idx.append({
            'root': root,
            'root_l': root.lower() + '/',
            'win_l': ('z:' + root.replace('/', '\\')).lower() + '\\',
            'appid': steam_id,
            'prefix': prefix_for(g) if g.get('name') else '',
            'compat': f'/compatdata/{steam_id}/' if steam_id else None,
        })
    return idx


def _match(proc_argv, env_blob, idx):
    argv0 = proc_argv[0].decode('utf-8', 'replace') if proc_argv else ''
    low0 = argv0.lower()
    args_l = ' '.join(a.decode('utf-8', 'replace') for a in proc_argv[1:]).lower()
    if NOT_GAMES.search(argv0):
        return None
    ours = argv0.startswith(tuple(paths.runtime_search_dirs()))
    for e in idx:
        if low0.startswith(e['root_l']) or low0.startswith(e['win_l']):
            return e['root']
        if ours and (e['root_l'] in args_l + '/' or e['root'].lower() in args_l):
            return e['root']
    if env_blob:
        env = set(env_blob.split(b'\x00'))
        for e in idx:
            if e['appid'] and any(key + e['appid'].encode() in env for key in STEAM_KEYS):
                return e['root']
            if e['compat'] and e['compat'].encode() in env_blob:
                return e['root']
            if e['prefix'] and f'WINEPREFIX={e["prefix"]}'.encode() in env:
                return e['root']
    return None


def snapshot(games, *, session=None):
    """Map game directories to matching process IDs."""
    if UID is None or not games:
        return {}
    try:
        processes = os.listdir('/proc')
    except OSError:
        return {}
    idx = _index(games)
    me = os.getpid()
    marker = f'{SESSION_KEY}={session}'.encode() if session and len(idx) == 1 else None
    out = {}
    for p in processes:
        if not p.isdigit() or int(p) == me:
            continue
        base = f'/proc/{p}'
        try:
            if os.stat(base).st_uid != UID:
                continue
        except OSError:
            continue
        argv = [a for a in _read(base + '/cmdline').split(b'\x00') if a]
        if not argv:
            continue
        a0 = argv[0].decode('utf-8', 'replace')
        env = _read(base + '/environ')
        tagged = marker and marker in env.split(b'\x00')
        if not tagged and (a0.endswith(('gamesmith.sh', '/steam', 'steamwebhelper')) or
                (os.path.basename(a0).startswith('python') and
                 any(b'gamesmith' in a for a in argv[1:3]))):
            continue
        root = idx[0]['root'] if tagged else _match(argv, env, idx)
        if root and _alive(int(p)):
            out.setdefault(root, []).append(int(p))
    return out


def _alive(pid):
    """Check whether a process is alive, treating zombies as terminated."""
    st = _read(f'/proc/{pid}/stat')
    if not st:
        return False
    try:
        state = st[st.rindex(b')') + 2:st.rindex(b')') + 3]
    except ValueError:
        return True
    return state not in (b'Z', b'X')


def stop(pids, grace=5.0):
    """Request a graceful exit before terminating unresponsive processes."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        alive = []
        for pid in pids:
            try:
                os.kill(pid, sig)
                alive.append(pid)
            except (ProcessLookupError, PermissionError):
                pass
        if sig == signal.SIGKILL or not alive:
            break
        t0 = time.time()
        while time.time() - t0 < grace:
            alive = [p for p in alive if _alive(p)]
            if not alive:
                return 0
            time.sleep(0.25)
        pids = alive
    time.sleep(0.3)
    return sum(1 for p in pids if _alive(p))


if __name__ == '__main__':
    from gamesmith import library as L
    lib = L.load()
    games = [e['detect'] for e in lib['games'].values() if e.get('detect')]
    for root, pids in snapshot(games).items():
        print(f'{os.path.basename(root)[:40]:42} процессов: {len(pids)}  {pids[:6]}')
