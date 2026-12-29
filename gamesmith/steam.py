"""Discover installed Steam games and Proton builds."""
import glob
import json
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor

from gamesmith import paths

HOME = paths.HOME
FLATPAK_ID = 'com.valvesoftware.Steam'
STEAM_ROOTS = (
    os.path.join(HOME, '.local', 'share', 'Steam'),
    os.path.join(HOME, '.steam', 'steam'),
    os.path.join(HOME, '.steam', 'root'),
    os.path.join(HOME, '.var', 'app', FLATPAK_ID, '.local', 'share', 'Steam'),
    os.path.join(HOME, '.var', 'app', FLATPAK_ID, 'data', 'Steam'),
    os.path.join(HOME, 'snap', 'steam', 'common', '.local', 'share', 'Steam'),
)
SYSTEM_COMPAT_DIRS = ('/usr/share/steam/compatibilitytools.d',
                      '/usr/local/share/steam/compatibilitytools.d')
PAIR = re.compile(r'"((?:[^"\\]|\\.)*)"\s+"((?:[^"\\]|\\.)*)"')

SKIP_APPS = {'228980', '1070560', '1391110', '1493710', '1628350', '1826330', '1161040',
             '2180100', '2348590', '2805730', '3658110'}
SKIP_NAME = re.compile(
    r'^(proton\b|steam linux runtime|legacy steam runtime|steamworks|'
    r'steam controller|proton experimental|proton hotfix|proton voice|steamvr)',
    re.I)


def is_tool(appid, name):
    return appid in SKIP_APPS or bool(SKIP_NAME.match(name.strip()))


def steam_roots():
    """Deduplicate Steam installations reached by multiple paths."""
    out, seen = [], set()
    for r in ((os.environ['GAMESMITH_STEAM_ROOT'],) if os.environ.get('GAMESMITH_STEAM_ROOT') else STEAM_ROOTS):
        if not os.path.isdir(os.path.join(r, 'steamapps')) and \
                not os.path.isdir(os.path.join(r, 'config')):
            continue
        real = os.path.realpath(r)
        if real not in seen:
            seen.add(real)
            out.append(r)
    return out


def steam_root():
    roots = steam_roots()
    return roots[0] if roots else None


def is_flatpak_root(root):
    return f'{os.sep}.var{os.sep}app{os.sep}{FLATPAK_ID}' in os.path.realpath(root or '') or \
        f'/.var/app/{FLATPAK_ID}' in (root or '')


def _unq(s):
    return re.sub(r'\\(.)', r'\1', s)


def library_paths():
    out, seen = [], set()

    def add(p):
        real = os.path.realpath(p)
        if os.path.isdir(p) and real not in seen:
            seen.add(real)
            out.append(p)

    for root in steam_roots():
        add(os.path.join(root, 'steamapps'))
        vdf = os.path.join(root, 'steamapps', 'libraryfolders.vdf')
        try:
            with open(vdf, encoding='utf-8', errors='replace') as f:
                text = f.read()
        except OSError:
            continue
        for k, v in PAIR.findall(text):
            if k == 'path':
                add(os.path.join(_unq(v), 'steamapps'))
    return out


def installed():
    """List installed Steam games without runtime components."""
    seen, games = set(), []
    for apps in library_paths():
        for acf in glob.glob(os.path.join(apps, 'appmanifest_*.acf')):
            try:
                if os.path.islink(acf) or not os.path.isfile(acf) or os.path.getsize(acf) > 2_000_000:
                    continue
                with open(acf, encoding='utf-8', errors='replace') as f:
                    d = {k: _unq(v) for k, v in PAIR.findall(f.read())}
            except OSError:
                continue
            appid, name = d.get('appid', ''), d.get('name', '')
            folder = d.get('installdir', '')
            if not appid or not name or not folder or appid in seen or is_tool(appid, name):
                continue
            if (not re.fullmatch("[0-9]{1,10}", appid)
                    or os.path.basename(acf) != f"appmanifest_{appid}.acf"
                    or folder in (".", "..") or re.search(r"[\\/:\x00]", folder)):
                continue
            path = os.path.join(apps, 'common', folder)
            if os.path.islink(path) or os.path.islink(os.path.dirname(path)):
                continue
            if not os.path.isdir(path):
                continue
            seen.add(appid)
            size = d.get('SizeOnDisk', '0')
            games.append({
                'appid': appid, 'name': name, 'root': path,
                'size_gb': round(int(size) / 2**30, 1) if re.fullmatch('[0-9]{1,18}', size) else 0,
            })
    games.sort(key=lambda g: g['name'].lower())
    return games


def as_library_entry(g, detect_fn):
    """Normalize a Steam title to the local game record format."""
    res = detect_fn(g['root'])
    res['name'] = g['name']
    res['steam_appid'] = g['appid']
    res['source'] = 'steam'
    if res.get('run') != 'native':
        res['run'] = 'steam'
    return res


def launch_argv(appid):
    """Build the launch command for the detected Steam installation."""
    if shutil.which('steam'):
        return ['steam', '-applaunch', str(appid)]
    if shutil.which('flatpak') and any(is_flatpak_root(r) for r in steam_roots()):
        return ['flatpak', 'run', FLATPAK_ID, '-applaunch', str(appid)]
    if shutil.which('xdg-open'):
        return ['xdg-open', f'steam://rungameid/{appid}']
    return None


def app_id(value):
    if type(value) not in (str, int):
        return ''
    value = str(value)
    return value if re.fullmatch(r'[1-9][0-9]{0,9}', value) and int(value) <= 0xFFFFFFFF else ''


def action_argv(action, appid, root=None):
    """Hand off to Steam's own install dialog or launch command."""
    appid = app_id(appid)
    verb = {'install': 'install', 'play': 'rungameid'}.get(action)
    if not appid or not verb:
        return None
    uri = f'steam://{verb}/{appid}'
    flatpak = shutil.which('flatpak')
    if flatpak and (is_flatpak_root(root) if root else any(is_flatpak_root(r) for r in steam_roots())):
        return [flatpak, 'run', FLATPAK_ID, uri]
    if native := shutil.which('steam'):
        return [native, uri]
    if opener := shutil.which('xdg-open'):
        return [opener, uri]
    return None


def shutdown_argv():
    if shutil.which('steam'):
        return ['steam', '-shutdown']
    if shutil.which('flatpak') and any(is_flatpak_root(r) for r in steam_roots()):
        return ['flatpak', 'run', FLATPAK_ID, '-shutdown']
    return None


def compat_dirs():
    """Find third-party Proton compatibility directories."""
    out = [os.path.join(r, 'compatibilitytools.d') for r in steam_roots()]
    out += [os.path.join(HOME, '.steam', 'root', 'compatibilitytools.d'),
            os.path.join(HOME, '.local', 'share', 'Steam', 'compatibilitytools.d')]
    out += list(SYSTEM_COMPAT_DIRS)
    seen, res = set(), []
    for d in out:
        real = os.path.realpath(d)
        if os.path.isdir(d) and real not in seen:
            seen.add(real)
            res.append(d)
    return res


def _compat_internal_name(d):
    """Read the Steam identifier from a compatibility tool manifest."""
    try:
        with open(os.path.join(d, 'compatibilitytool.vdf'), encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError:
        return os.path.basename(d)
    m = re.search(r'"compat_tools"\s*\{\s*"((?:[^"\\]|\\.)+)"', text)
    return _unq(m.group(1)) if m else os.path.basename(d)


def proton_builds():
    """Describe installed Proton paths, build names, sources and Steam identifiers."""
    out, seen = [], set()
    for base in compat_dirs():
        for d in glob.glob(os.path.join(base, '*')):
            if not os.path.isfile(os.path.join(d, 'proton')):
                continue
            real = os.path.realpath(d)
            if real in seen:
                continue
            seen.add(real)
            out.append({'path': d, 'name': os.path.basename(d), 'kind': 'custom',
                        'steam_name': _compat_internal_name(d)})
    for lib in library_paths():
        for d in glob.glob(os.path.join(lib, 'common', 'Proton*')):
            if not os.path.isfile(os.path.join(d, 'proton')):
                continue
            real = os.path.realpath(d)
            if real in seen:
                continue
            seen.add(real)
            out.append({'path': d, 'name': os.path.basename(d), 'kind': 'valve', 'steam_name': None})
    out.sort(key=proton_rank, reverse=True)
    return out


def _nums(s):
    return tuple(int(x) for x in re.findall(r'\d+', s))


def proton_rank(b):
    """Rank Proton builds, preferring game-specific compatibility fixes."""
    n = b['name'].lower()
    if 'ge-proton' in n or n.startswith('proton-ge') or 'proton-ge' in n:
        return (4,) + _nums(n)
    if 'cachyos' in n:
        return (3,) + _nums(n)
    if 'umu-proton' in n:
        return (2,) + _nums(n)
    if 'experimental' in n:
        return (1, 999)
    if 'hotfix' in n or 'easyanticheat' in n or 'battleye' in n:
        return (-1,)
    return (1,) + _nums(n)


def pick_proton():
    """Return the best installed build or None."""
    builds = proton_builds()
    return builds[0] if builds else None


TIER_RU = {'platinum': 'идеально', 'gold': 'отлично', 'silver': 'с мелочами',
           'bronze': 'с трудом', 'borked': 'не работает', 'native': 'родная для Linux',
           'pending': 'мало отзывов'}


def _protondb_cache_path():
    return os.path.join(paths.cache_dir(), 'protondb.json')


def protondb_tiers(appids, max_age=7 * 86400, timeout=6):
    """Fetch community compatibility ratings for multiple games."""
    from gamesmith import net
    cp = _protondb_cache_path()
    try:
        with open(cp, encoding='utf-8') as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    out, todo = {}, []
    for a in map(str, appids):
        hit = cache.get(a)
        if hit and now - hit.get('at', 0) < max_age:
            out[a] = hit.get('tier')
        else:
            todo.append(a)
    offline = []

    def one(a):
        if len(offline) >= 3:
            return a, None, False
        try:
            data = net.fetch_json(f'https://www.protondb.com/api/v1/reports/summaries/{a}.json',
                                  timeout=timeout)
            return a, data.get('trendingTier') or data.get('tier'), True
        except net.DownloadError as e:
            if 'HTTP Error 404' in str(e):
                return a, None, True
            offline.append(a)
            return a, None, False

    if todo:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for a, tier, ok in ex.map(one, todo):
                if ok:
                    cache[a] = {'tier': tier, 'at': now}
                    out[a] = tier
    if todo:
        try:
            paths.atomic_write(cp, json.dumps(cache))
        except OSError:
            pass
    return out


def protondb_tier(appid, **kw):
    return protondb_tiers([appid], **kw).get(str(appid))


if __name__ == '__main__':
    print('Steam:', ', '.join(steam_roots()) or 'не найден')
    for p in library_paths():
        print('  библиотека:', p)
    for b in proton_builds():
        print(f"  Proton: {b['name']}  ({b['kind']}, в Steam: {b['steam_name'] or '—'})")
    for g in installed():
        print(f"  {g['appid']:>8}  {g['size_gb']:>6} ГБ  {g['name']}")
