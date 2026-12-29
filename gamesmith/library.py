"""Manage the game library, launch profiles and analysis cache."""
import hashlib
import json
import os
import time
from copy import deepcopy
from pathlib import Path

from ely.core.studio_store import write_guard

from gamesmith import paths

DEFAULT_CFG = {
    'gamescope': False, 'fullscreen': False, 'grab_cursor': True,
    'gamemode': False, 'mangohud': False, 'dxvk_async': False,
    'width': 1280, 'height': 720,
    'nwjs': None, 'proton': None, 'exe': None,
    'cheats': False, 'debug_port': None,
}
DEFAULT_SETTINGS = {'animations': True}


def lib_file():
    return os.path.join(paths.config_dir(), 'library.json')


def cache_dir():
    return os.path.join(paths.data_dir(), 'index-cache')


def _ensure():
    paths.ensure(paths.config_dir())
    paths.ensure(cache_dir())


def _empty():
    return {'roots': [], 'games': {}, 'defaults': dict(DEFAULT_CFG),
            'settings': dict(DEFAULT_SETTINGS)}


class _Library(dict):
    """Retain the source revision to reconcile edits by the UI and agent."""

    def __init__(self, value: dict):
        super().__init__(value)
        self.base = deepcopy(value)


def _recover(value: object) -> tuple[dict, bool]:
    lib = value if isinstance(value, dict) else {}
    damaged = lib is not value
    for key, default in _empty().items():
        if not isinstance(lib.setdefault(key, default), type(default)):
            lib[key] = default
            damaged = True
    roots = [root for root in lib['roots'] if isinstance(root, str) and root]
    damaged |= roots != lib['roots']
    lib['roots'] = roots
    for root, entry in list(lib['games'].items()):
        if not root or not isinstance(entry, dict):
            del lib['games'][root]
            damaged = True
            continue
        detect = entry.get('detect')
        if detect is not None and (not isinstance(detect, dict) or detect.get('root') != root
                                   or not isinstance(detect.get('name'), str)):
            del entry['detect']
            damaged = True
        for key, kind in [('cfg', dict), ('runs', int)]:
            if key in entry and not isinstance(entry[key], kind):
                del entry[key]
                damaged = True
    for key, default_value in DEFAULT_SETTINGS.items():
        lib['settings'].setdefault(key, default_value)
    if lib['defaults'].get('debug_port') == 9222:
        lib['defaults']['debug_port'] = None
    return lib, damaged


def _read(path: Path) -> dict:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return _empty()
    try:
        lib, damaged = _recover(json.loads(raw))
    except (ValueError, RecursionError):
        lib, damaged = _empty(), True
    if damaged:
        backup = path.with_name(f'{path.name}.broken-{hashlib.sha256(raw).hexdigest()[:16]}')
        if not backup.is_file() or backup.read_bytes() != raw:
            paths.atomic_write(backup, raw)
    return lib


def load() -> _Library:
    _ensure()
    return _Library(_read(Path(lib_file())))


_MISSING = object()


def _merge(base, edit, disk, keys=()):
    if edit == base:
        return disk
    if disk == base:
        return edit
    if isinstance(edit, dict) and isinstance(disk, dict) and (base is _MISSING or isinstance(base, dict)):
        original = {} if base is _MISSING else base
        result = {}
        for key in dict.fromkeys([*disk, *edit]):
            value = _merge(original.get(key, _MISSING), edit.get(key, _MISSING),
                           disk.get(key, _MISSING), (*keys, key))
            if value is not _MISSING:
                result[key] = value
        return result
    if keys == ('roots',):
        removed = set(base) - set(edit)
        return [root for root in disk if root not in removed] + [
            root for root in edit if root not in base and root not in disk]
    if len(keys) == 3 and keys[0] == 'games' and isinstance(edit, int) and isinstance(disk, int):
        previous = 0 if base is _MISSING else base
        if keys[2] == 'runs' and min(edit, disk) >= previous:
            return disk + edit - previous
        if keys[2] == 'last_played':
            return max(edit, disk)
    if edit == disk:
        return disk
    raise OSError('Настройки игры изменились в другом окне. Открой библиотеку заново.')


def save(lib: dict) -> None:
    _ensure()
    path = Path(lib_file())
    with write_guard(path.parent):
        disk = _read(path)
        updated = _merge(lib.base, dict(lib), disk) if isinstance(lib, _Library) else dict(lib)
        paths.atomic_write(path, json.dumps(updated, ensure_ascii=False, indent=2, allow_nan=False))
        if isinstance(lib, _Library):
            lib.clear()
            lib.update(updated)
            lib.base = deepcopy(updated)


def available(lib):
    """Keep settings and history for games on disconnected drives."""
    from gamesmith import steam

    games = [e['detect'] for e in lib['games'].values() if e.get('detect')]
    installed = {(g['appid'], os.path.realpath(g['root'])) for g in steam.installed()} \
        if any(g.get('steam_appid') for g in games) else set()
    return sorted((g for g in games if _available(g, cfg_for(lib, g['root']), installed)),
                  key=lambda g: g['name'].casefold())


def _available(game, cfg, installed):
    root = game['root']
    if game.get('steam_appid'):
        return (str(game['steam_appid']), os.path.realpath(root)) in installed
    if not os.path.isdir(root):
        return False
    if game.get('web_root'):
        web = game['web_root']
        core = 'rmmz_core.js' if game['engine'] == 'rpgmaker-mz' else 'rpg_core.js'
        return all(os.path.isfile(p) for p in (
            os.path.join(web, 'js', core), os.path.join(web, 'index.html')))
    if game.get('run') == 'native':
        native = [game.get('sh'), game.get('linux_bin'), game.get('pck')]
        if any(p and os.path.isfile(os.path.join(root, p)) for p in native):
            return True
        if game.get('engine') == 'unreal':
            from glob import escape, glob
            if any(os.path.isfile(p) and os.access(p, os.X_OK)
                   for p in glob(os.path.join(escape(root), '*', 'Binaries', 'Linux', '*'))):
                return True
    candidates = [cfg.get('exe')] if cfg.get('exe') else [
        game.get('ue_exe'), *(game.get('exes') or [])]
    return any(p and os.path.isfile(os.path.join(root, p)) for p in candidates)


def local_games(games):
    steam_roots = {os.path.realpath(g['root']) for g in games if g.get('steam_appid')}
    return [g for g in games if not g.get('steam_appid') and os.path.realpath(g['root']) not in steam_roots]


def catalog(query='', recommend=False, limit=20, *, local_only=False):
    """Share a summary with Eliza while keeping paths and launch settings local."""
    from gamesmith.sessions import activity, history, library_stats

    lib = load()
    stats = library_stats()
    played = {}
    for session in history(100) if recommend else ():
        if session["state"] == "ended" and (session["duration_seconds"] or 0) >= 60:
            played[session['engine']] = played.get(session['engine'], 0) + 1
    needle = query.strip().casefold()
    rows = []
    games = available(lib)
    for game in local_games(games) if local_only else games:
        entry = lib['games'][game['root']]
        if needle and needle not in f"{game['name']} {game.get('label', '')}".casefold():
            continue
        count, last = activity(entry, stats.get(game['root'], {}))
        score = played.get(game.get('engine'), 0)
        rows.append({'name': game['name'], 'engine': game.get('label'),
                     'protondb': game.get('protondb'), 'runner': game.get('run'),
                     'last_played': last, 'launches': count,
                     'reason': ('Ещё не запускалась; похожий движок уже встречался в истории.'
                                if recommend and not count and score else
                                'Ещё не запускалась.' if recommend and not count else ''),
                     '_score': score})
    if recommend:
        rows.sort(key=lambda r: (bool(r['launches']), -r['_score'], r['launches'],
                                 r['runner'] != 'native', r['name'].casefold()))
    return [{k: v for k, v in row.items() if k != '_score'}
            for row in rows[:max(1, min(100, limit))]]


def cfg_for(lib, root):
    """Merge default settings with per-game overrides."""
    cfg = dict(DEFAULT_CFG)
    cfg.update(lib.get('defaults') or {})
    cfg.update((lib['games'].get(root) or {}).get('cfg') or {})
    return cfg


def set_cfg(lib, root, key, value):
    entry = lib['games'].setdefault(root, {})
    entry.setdefault('cfg', {})[key] = value


def index_path(root):
    """Hash the full path to distinguish analysis files for games with identical names."""
    _ensure()
    root = root.rstrip('/')
    tag = hashlib.sha1(root.encode('utf-8', 'surrogateescape')).hexdigest()[:10]
    fresh = os.path.join(cache_dir(), f'{paths.safe_name(os.path.basename(root), 60)}-{tag}.json')
    if not os.path.isfile(fresh):
        legacy = os.path.join(cache_dir(), os.path.basename(root).replace('/', '_')[:80] + '.json')
        if os.path.isfile(legacy):
            return legacy
    return fresh


def has_index(root):
    return os.path.isfile(index_path(root))


def mark_played(lib, root):
    entry = lib['games'].setdefault(root, {})
    entry['last_played'] = int(time.time())
    entry['runs'] = entry.get('runs', 0) + 1
