"""Read and update Steam launch options."""
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import time

from gamesmith import paths, sysprobe
from gamesmith import steam as ST

MARK = 'GAMESMITH=1'
STEAMID64_BASE = 76561197960265728


def backup_path():
    return os.path.join(paths.config_dir(), 'steam_original.json')


_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*')
_UNESC = {'n': '\n', 't': '\t', '\\': '\\', '"': '"'}
_ESC = {'\\': '\\\\', '"': '\\"', '\n': '\\n', '\t': '\\t'}


def _unescape(s):
    return re.sub(r'\\(.)', lambda m: _UNESC.get(m.group(1), '\\' + m.group(1)), s)


def _escape(s):
    return ''.join(_ESC.get(c, c) for c in str(s))


def parse_vdf(text):
    stack, cur, key = [], {}, None
    root = cur
    for m in _TOKEN.finditer(text):
        s, brace = m.group(1), m.group(2)
        if s is None and brace is None:
            continue
        if brace == '{':
            new = {}
            cur[key if key is not None else ''] = new
            stack.append(cur)
            cur, key = new, None
        elif brace == '}':
            if not stack:
                break
            cur = stack.pop()
            key = None
        else:
            val = _unescape(s)
            if key is None:
                key = val
            else:
                cur[key] = val
                key = None
    return root


def dump_vdf(d, depth=0):
    out = []
    tab = '\t' * depth
    for k, v in d.items():
        if isinstance(v, dict):
            out.append(f'{tab}"{_escape(k)}"\n{tab}{{\n{dump_vdf(v, depth + 1)}{tab}}}\n')
        else:
            out.append(f'{tab}"{_escape(k)}"\t\t"{_escape(v)}"\n')
    return ''.join(out)


def _ci(d, *path, create=False):
    """Traverse Steam settings with case-insensitive keys."""
    for p in path:
        if not isinstance(d, dict):
            return None
        hit = next((k for k in d if k.lower() == p.lower()), None)
        if hit is None:
            if not create:
                return None
            d[p] = {}
            hit = p
        d = d[hit]
    return d


def steam_root():
    for r in ST.steam_roots():
        if os.path.isdir(os.path.join(r, 'config')):
            return r
    return None


def _active_account(root):
    """Identify the most recently used Steam account."""
    try:
        with open(os.path.join(root, 'config', 'loginusers.vdf'), encoding='utf-8', errors='replace') as f:
            users = _ci(parse_vdf(f.read()), 'users') or {}
    except OSError:
        return None
    best = None
    for sid, u in users.items():
        if not isinstance(u, dict) or not sid.isdigit():
            continue
        recent = next((v for k, v in u.items() if k.lower() == 'mostrecent'), '0')
        stamp = next((v for k, v in u.items() if k.lower() == 'timestamp'), '0')
        rank = (recent == '1', int(stamp) if stamp.isdigit() else 0)
        if best is None or rank > best[0]:
            best = (rank, int(sid) - STEAMID64_BASE)
    return str(best[1]) if best and best[1] > 0 else None


def localconfig_path():
    root = steam_root()
    if not root:
        return None
    acc = _active_account(root)
    if acc:
        p = os.path.join(root, 'userdata', acc, 'config', 'localconfig.vdf')
        if os.path.isfile(p):
            return p
    cands = glob.glob(os.path.join(root, 'userdata', '*', 'config', 'localconfig.vdf'))
    return max(cands, key=os.path.getmtime) if cands else None


def config_path():
    root = steam_root()
    p = os.path.join(root, 'config', 'config.vdf') if root else None
    return p if p and os.path.isfile(p) else None


def steam_running():
    return bool(sysprobe.is_running('steam', 'steamwebhelper'))


def shutdown_steam(timeout=40, on_step=None):
    """Request a graceful Steam shutdown and wait for it to finish."""
    if not steam_running():
        return True
    argv = ST.shutdown_argv()
    if not argv:
        return False
    try:
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        return False
    for i in range(timeout * 2):
        time.sleep(0.5)
        if on_step and i % 4 == 0:
            on_step(f'жду, пока Steam закроется… {i // 2} с')
        if not steam_running():
            time.sleep(1.5)
            return True
    return False


def _load(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        return parse_vdf(f.read())


def _save(path, data):
    if not os.path.exists(path + '.gsbak'):
        shutil.copy2(path, path + '.gsbak')
    paths.atomic_write(path, dump_vdf(data))


def _originals():
    try:
        with open(backup_path(), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _store_originals(d):
    paths.atomic_write(backup_path(), json.dumps(d, ensure_ascii=False, indent=2))


def _remember(appid, opts, tool):
    d = _originals()
    if str(appid) not in d:
        d[str(appid)] = {'launch': opts, 'compat': tool}
        _store_originals(d)


def read_game(appid):
    """Read the current launch options and Proton selection."""
    lc, cf = localconfig_path(), config_path()
    opts, tool = '', ''
    if lc:
        app = _ci(_load(lc), 'UserLocalConfigStore', 'Software', 'Valve', 'Steam', 'apps', str(appid))
        if app:
            opts = next((v for k, v in app.items() if k.lower() == 'launchoptions'), '')
    if cf:
        m = _ci(_load(cf), 'InstallConfigStore', 'Software', 'Valve', 'Steam', 'CompatToolMapping', str(appid))
        if isinstance(m, dict):
            tool = m.get('name', '')
    return opts, tool


def merge_options(ours_env, ours_wrap, ours_args, original):
    """Build launch options while preserving the player's existing settings."""
    before, after = '', ''
    orig = original or ''
    if MARK in orig:
        orig = ''
    if '%command%' in orig:
        before, _, after = orig.partition('%command%')
    elif orig.strip():
        after = ' ' + orig.strip()
    before = before.strip()
    have = before.split()
    wrap = [w for w in ours_wrap if not (w in ('gamemoderun', 'mangohud') and w in have)]
    theirs = {w.split('=', 1)[0] for w in have if '=' in w}
    env = ' '.join(f'{k}={_q(v)}' for k, v in ours_env.items() if k not in theirs)
    parts = [MARK, env, before, ' '.join(_q(w) for w in wrap), '%command%']
    line = ' '.join(p for p in parts if p)
    extra = ' '.join(_q(a) for a in ours_args)
    return (line + (' ' + extra if extra else '') + after).strip()


def _q(v):
    """Quote launch arguments for the shell used by Steam."""
    v = str(v)
    return v if re.fullmatch(r'[\w./:,@=+%-]*', v) and v else shlex.quote(v)


def write_game(appid, launch_options, compat_tool=None):
    """Write launch settings only while Steam is closed."""
    if steam_running():
        raise RuntimeError('Steam запущен — он перезапишет изменения при выходе')
    lc, cf = localconfig_path(), config_path()
    if not lc:
        raise RuntimeError('не найден localconfig.vdf — Steam ни разу не запускался?')
    old_opts, old_tool = read_game(appid)
    _remember(appid, old_opts, old_tool)

    data = _load(lc)
    app = _ci(data, 'UserLocalConfigStore', 'Software', 'Valve', 'Steam', 'apps', str(appid), create=True)
    key = next((k for k in app if k.lower() == 'launchoptions'), 'LaunchOptions')
    app[key] = launch_options
    _save(lc, data)

    if compat_tool is not None and cf:
        conf = _load(cf)
        mp = _ci(conf, 'InstallConfigStore', 'Software', 'Valve', 'Steam', 'CompatToolMapping', create=True)
        if compat_tool:
            mp[str(appid)] = {'name': compat_tool, 'config': '', 'priority': '250'}
        else:
            mp.pop(str(appid), None)
        _save(cf, conf)


def restore_game(appid):
    """Restore the launch settings saved before GameSmith changed them."""
    orig = _originals().get(str(appid))
    if orig is None:
        return False
    write_game(appid, orig.get('launch', ''), orig.get('compat', ''))
    d = _originals()
    d.pop(str(appid), None)
    _store_originals(d)
    return True


def original_options(appid):
    o = _originals().get(str(appid))
    return o['launch'] if o else None
