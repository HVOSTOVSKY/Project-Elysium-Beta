"""libscan."""
import os

from gamesmith import detect as D
from gamesmith import library as L
from gamesmith import steam as ST

KEEP = ('steam_appid', 'source', 'protondb')


def sync_steam(lib):
    return bool(ST.steam_root() or lib['settings'].get('sync_steam') or any(
        (e.get('detect') or {}).get('steam_appid') for e in lib['games'].values()))


def discover(roots, known, steam):
    """Combine scanned folders, known local games and installed Steam games."""
    found = {g['root']: g for g in D.scan(roots)}
    for root in known:
        if root not in found and os.path.isdir(root):
            found[root] = D.detect(root)
    if steam:
        for g in ST.installed():
            found[g['root']] = ST.as_library_entry(g, D.detect)
    return list(found.values())


def merge(lib, found):
    """Merge discoveries and return whether anything changed and the new roots."""
    changed, new = False, []
    for g in found:
        if g['root'] not in lib['games']:
            new.append(g['root'])
        entry = lib['games'].setdefault(g['root'], {})
        old = entry.get('detect') or {}
        for k in KEEP:
            if k in old:
                g.setdefault(k, old[k])
        if old.get('source') == 'steam' and g.get('source') != 'steam':
            g['name'] = old.get('name', g['name'])
            if g.get('run') != D.NATIVE:
                g['run'] = 'steam'
        if g != old:
            entry['detect'] = g
            entry.pop('missing', None)
            changed = True
    return changed, new


def _report(lib, new):
    games = L.available(lib)
    names = {g['root']: g['name'] for g in games}
    return {'total': len(games), 'native': sum(1 for g in games if g.get('run') == D.NATIVE),
            'new': sorted(names[r] for r in new if r in names), 'roots': list(lib['roots'])}


def rescan(lib=None):
    lib = lib if lib is not None else L.load()
    known = [r for r, e in lib['games'].items() if e.get('detect') and not e['detect'].get('steam_appid')]
    found = discover(list(lib['roots']), known, sync_steam(lib))
    changed, new = merge(lib, found)
    if changed:
        L.save(lib)
    return _report(lib, new)


def _folder(path):
    path = os.path.realpath(os.path.expanduser(str(path or '')))
    if not os.path.isdir(path):
        raise ValueError('Нужна существующая папка')
    return path


def add_root(path):
    """Remember a library directory and scan it immediately."""
    path = _folder(path)
    lib = L.load()
    if path not in lib['roots']:
        lib['roots'].append(path)
        L.save(lib)
    return rescan(lib)


def remove_root(path):
    """Remove a search directory and its library entries without deleting game files."""
    path = os.path.realpath(os.path.expanduser(str(path or '')))
    lib = L.load()
    if path not in lib['roots']:
        raise ValueError('Такой папки в поиске нет')
    lib['roots'].remove(path)
    def under(r, base):
        return r == base or r.startswith(base + os.sep)
    gone = [r for r, e in lib['games'].items()
            if under(r, path) and not any(under(r, other) for other in lib['roots'])
            and not (e.get('detect') or {}).get('steam_appid')]
    for r in gone:
        lib['games'].pop(r, None)
    L.save(lib)
    return dict(_report(lib, []), forgotten=len(gone))


def add_game(path):
    """Add a single game by directory, as in the launcher."""
    g = D.detect(_folder(path))
    if g['engine'] == D.UNKNOWN and not g.get('exes'):
        raise ValueError('В этой папке нет ни знакомого движка, ни запускаемого файла. '
                         'Выбери папку, где лежит сама игра.')
    lib = L.load()
    entry = lib['games'].setdefault(g['root'], {})
    entry['detect'] = g
    entry.pop('missing', None)
    L.save(lib)
    return {'name': g['name'], 'label': g.get('label', ''), 'root': g['root']}


def system(force=False):
    """Summarize hardware, software installation commands, kernel and directories."""
    from gamesmith import nwjs, paths, sysprobe
    info = sysprobe.probe(force=force)
    dist = info.get('distro') or {}
    tools = [{'tool': tool, 'ok': bool(info.get('tools', {}).get(tool)), 'why': why,
              'hint': '' if info.get('tools', {}).get(tool) else sysprobe.install_hint(tool, dist)}
             for tool, (_pkg, why) in sysprobe.TOOLS.items()]
    kernel = []
    scope = info.get('ptrace_scope', 0)
    kernel.append(f'ptrace_scope = {scope}: ' + ('сканер памяти читает игры, запущенные из GameSmith.'
                                                 if scope <= 1 else 'сканер памяти не сможет читать игры.'))
    if info.get('userns_restricted'):
        kernel.append('Непривилегированные user namespaces запрещены — NW.js пойдёт без песочницы.')
    if (info.get('gpu') or {}).get('proprietary'):
        kernel.append('nvidia-drm.modeset = ' + ('1' if info.get('nvidia_modeset') else '0 — gamescope не заработает'))
    lib = L.load()
    roots = [{'path': r, 'games': sum(1 for g in lib['games'] if g == r or g.startswith(r + os.sep))}
             for r in lib['roots']]
    return {
        'lines': sysprobe.describe(info),
        'tools': tools,
        'runtimes': {'nwjs': [b['version'] for b in nwjs.builds()],
                     'proton': [b['name'] for b in ST.proton_builds()],
                     'steam': list(ST.steam_roots())},
        'kernel': kernel,
        'folders': [{'name': n, 'path': p} for n, p in (
            ('настройки', paths.config_dir()), ('данные', paths.data_dir()),
            ('движки', paths.runtimes_dir()), ('логи', paths.logs_dir()))],
        'roots': roots,
    }
