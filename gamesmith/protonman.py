"""Local Proton versions, update checks and installation."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime

from gamesmith import library as L
from gamesmith import net, paths
from gamesmith import steam as ST

FAMILIES = {
    'ge': {'repo': 'GloriousEggroll/proton-ge-custom', 'label': 'GE-Proton',
           'asset': re.compile(r'^GE-Proton[\d-]+?(-x86_64)?\.tar\.gz$')},
    'cachyos': {'repo': 'CachyOS/proton-cachyos', 'label': 'Proton-CachyOS',
                'asset': re.compile(r'^proton-cachyos-[\d.]+-\d{8}-slr-x86_64\.tar\.xz$')},
}
TTL = 6 * 3600
BAD_TIERS = ('borked', 'bronze')


def fetch_json(url, timeout=20):
    return net.fetch_json(url, timeout=timeout)


def fetch_text(url, timeout=20):
    return net.fetch(url, timeout=timeout, limit=64 * 1024).decode('utf-8', 'replace')


def _state_path(name):
    return os.path.join(paths.cache_dir(), name)


def _read(name, default):
    try:
        with open(_state_path(name), encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(name, data):
    paths.ensure(paths.cache_dir())
    paths.atomic_write(_state_path(name), json.dumps(data, ensure_ascii=False))


def family_of(name):
    low = name.lower()
    if 'ge-proton' in low or 'proton-ge' in low:
        return 'ge'
    if 'cachyos' in low:
        return 'cachyos'
    return None


def _core(tag):
    """Extract the directory version from a release tag."""
    return tag.removeprefix('cachyos-').removesuffix('-slr')


def _rank(name):
    """Order Proton versions numerically, including GE and CachyOS builds."""
    return tuple(int(x) for x in re.findall(r'\d+', name.replace('x86_64', '')))


def _has(tag, names):
    core = _core(tag)
    return any(n == core or n.startswith(core + '-') or (tag.startswith('cachyos') and core in n) for n in names)


def _ids(builds):
    """Read build identifiers from directories and version files."""
    out = []
    for b in builds:
        out.append(b['name'])
        try:
            with open(os.path.join(b['path'], 'version'), encoding='utf-8', errors='replace') as fh:
                parts = fh.read(200).split()
            if len(parts) >= 2:
                out.append(parts[1])
        except OSError:
            pass
    return out


def _ts(text):
    try:
        return int(datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp())
    except (ValueError, AttributeError):
        return 0


def releases(force=False, fetch=None):
    """Return release families, retrieval time and offline status."""
    fetch = fetch or fetch_json
    cached = _read('proton-releases.json', {})
    if not force and cached.get('families') and time.time() - cached.get('at', 0) < TTL:
        return dict(cached, offline=False)
    out = {}
    try:
        for fam, spec in FAMILIES.items():
            rows = fetch(f"https://api.github.com/repos/{spec['repo']}/releases?per_page=20")
            found = []
            for rel in rows if isinstance(rows, list) else []:
                if rel.get('prerelease') or rel.get('draft'):
                    continue
                assets = {a.get('name', ''): a for a in rel.get('assets') or []}
                pick = next((a for n, a in assets.items() if spec['asset'].match(n)), None)
                if not pick:
                    continue
                stem = re.sub(r'\.tar\.(gz|xz)$', '', pick['name'])
                sha = assets.get(stem + '.sha512sum')
                found.append({'tag': rel['tag_name'], 'published': _ts(rel.get('published_at', '')),
                              'asset': pick['name'], 'url': pick['browser_download_url'],
                              'size': int(pick.get('size') or 0),
                              'sha_url': sha['browser_download_url'] if sha else ''})
            out[fam] = found
    except (net.DownloadError, OSError, ValueError, KeyError, TypeError):
        if cached.get('families'):
            return dict(cached, offline=True)
        return {'at': 0, 'families': {f: [] for f in FAMILIES}, 'offline': True}
    data = {'at': int(time.time()), 'families': out}
    _write('proton-releases.json', data)
    return dict(data, offline=False)


def steam_mapping():
    """Map Steam app IDs to selected compatibility builds, including the default."""
    from gamesmith import steamcfg as SC
    path = SC.config_path()
    if not path:
        return {}
    try:
        node = SC._ci(SC._load(path), 'InstallConfigStore', 'Software', 'Valve', 'Steam', 'CompatToolMapping')
    except (OSError, ValueError):
        return {}
    out = {}
    for appid, row in (node or {}).items():
        name = SC._ci(row, 'name') if isinstance(row, dict) else None
        if isinstance(name, str) and name:
            out[str(appid)] = name
    return out


def _user_compat():
    root = ST.steam_root()
    base = os.path.join(root, 'compatibilitytools.d') if root else os.path.join(
        ST.HOME, '.local', 'share', 'Steam', 'compatibilitytools.d')
    return base


def _kind(build):
    real = os.path.realpath(build['path'])
    if any(real.startswith(os.path.realpath(d) + os.sep) for d in ST.SYSTEM_COMPAT_DIRS):
        return 'system'
    return build['kind']


def _size(path):
    total = 0
    for folder, _dirs, names in os.walk(path):
        for n in names:
            try:
                total += os.lstat(os.path.join(folder, n)).st_size
            except OSError:
                pass
    return total


def _games(lib):
    return {r: e['detect'] for r, e in lib['games'].items() if isinstance(e.get('detect'), dict)}


def holders(builds, lib, mapping):
    """Describe which games depend on each compatibility build."""
    games = _games(lib)
    by_appid = {str(g.get('steam_appid')): g['name'] for g in games.values() if g.get('steam_appid')}
    present = set(by_appid)
    try:
        for g in ST.installed():
            by_appid.setdefault(str(g.get('appid')), g.get('name') or '')
            present.add(str(g.get('appid')))
    except OSError:
        present = set()
    out = {b['name']: [] for b in builds}
    for b in builds:
        names = {b['name'], b.get('steam_name') or b['name']}
        for appid, tool in mapping.items():
            if appid != '0' and present and appid not in present:
                continue
            if tool in names:
                out[b['name']].append('Steam: по умолчанию для всех игр' if appid == '0'
                                      else f"Steam: {by_appid.get(appid, 'игра ' + appid)}")
        for root, entry in lib['games'].items():
            chosen = (entry.get('cfg') or {}).get('proton')
            if chosen and os.path.realpath(chosen) == os.path.realpath(b['path']):
                out[b['name']].append(f"GameSmith: {games.get(root, {}).get('name', os.path.basename(root))}")
    return out


def _advice(lib, mapping, rel, names):
    """Base recommendations on recorded compatibility data."""
    fams = rel['families']
    latest_ge = (fams.get('ge') or [None])[0]
    tiers = _protondb_cache()
    failed = _failed_roots()
    out = []
    for root, g in _games(lib).items():
        appid = str(g.get('steam_appid') or '')
        want, why = None, ''
        pinned = mapping.get(appid) if appid else None
        if pinned and not pinned.startswith('proton_') and pinned not in names:
            fam = family_of(pinned)
            exact = next((r for r in fams.get(fam or '', []) if _core(r['tag']) in pinned), None)
            want = exact or (fams.get(fam) or [None])[0]
            why = f'Steam запускает её на {pinned}, а этой сборки нет — игра уйдёт на стандартный Proton или не запустится.'
        chosen = ((lib['games'].get(root) or {}).get('cfg') or {}).get('proton')
        if not want and chosen and not os.path.isdir(chosen):
            want = (fams.get(family_of(os.path.basename(chosen)) or 'ge') or [None])[0]
            why = f'В GameSmith для неё выбран {os.path.basename(chosen)}, а этой папки больше нет.'
        if not want and latest_ge and not _has(latest_ge['tag'], names) and g.get('run') not in ('native',):
            tier = tiers.get(appid, {}).get('tier') if appid else None
            if tier in BAD_TIERS:
                want = latest_ge
                why = (f"ProtonDB: «{ST.TIER_RU.get(tier, tier)}». GE-Proton несёт исправления под отдельные "
                       f"игры (видео, лаунчеры) — свежего {latest_ge['tag']} у тебя нет.")
            elif root in failed:
                want = latest_ge
                why = f"Последние запуски не удались, а свежего {latest_ge['tag']} нет — стоит попробовать его."
        if want and not _has(want['tag'], names):
            fam = family_of(want['asset']) or 'ge'
            out.append({'game': g['name'], 'root': root, 'family': fam, 'tag': want['tag'],
                        'size': want['size'], 'why': why})
    return sorted(out, key=lambda a: a['game'].casefold())


def _protondb_cache():
    try:
        with open(os.path.join(paths.cache_dir(), 'protondb.json'), encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _failed_roots():
    try:
        from gamesmith import sessions
        rows = sessions.history(60)
    except Exception:                                  # noqa: BLE001 - Logging is optional
        return set()
    last = {}
    for r in rows:
        last.setdefault(r.get('root'), r.get('state'))
    return {root for root, state in last.items() if state in ('failed', 'unconfirmed')}


def job():
    data = _read('proton-job.json', {})
    if data.get('state') == 'running':
        pid = int(data.get('pid') or 0)
        alive = pid > 0 and os.path.exists(f'/proc/{pid}')
        if not alive and time.time() - data.get('at', 0) > 10:
            data.update(state='failed', message='Установка прервалась.')
            _write('proton-job.json', data)
    return data


def status(force=False):
    builds = ST.proton_builds()
    lib = L.load()
    mapping = steam_mapping()
    rel = releases(force)
    names = _ids(builds)
    held = holders(builds, lib, mapping)
    newest = {}
    for b in builds:
        fam = family_of(b['name'])
        if fam and _kind(b) == 'custom':
            newest.setdefault(fam, b['name'])
    top = {}
    for b in builds:
        fam = family_of(b['name'])
        if fam:
            top[fam] = max(top.get(fam, ()), _rank(_ids([b])[-1]))
    installed, cleanup = [], []
    for b in builds:
        kind, fam = _kind(b), family_of(b['name'])
        removable = kind == 'custom' and not held[b['name']]
        installed.append({'name': b['name'], 'path': b['path'], 'family': fam or '', 'kind': kind,
                          'held_by': held[b['name']], 'removable': removable})
        if removable and fam and _rank(_ids([b])[-1]) < top.get(fam, ()):
            cleanup.append({'name': b['name'], 'bytes': _size(b['path'])})
    updates = []
    for fam, spec in FAMILIES.items():
        latest = (rel['families'].get(fam) or [None])[0]
        if latest and not _has(latest['tag'], names):
            updates.append({'family': fam, 'label': spec['label'], 'tag': latest['tag'], 'size': latest['size'],
                            'published': latest['published'], 'newest_installed': newest.get(fam, '')})
    return {'installed': installed, 'updates': updates, 'cleanup': cleanup,
            'advice': _advice(lib, mapping, rel, names), 'job': job(),
            'auto': bool(lib['settings'].get('proton_auto')), 'checked': rel.get('at', 0),
            'offline': bool(rel.get('offline')), 'target': _user_compat()}


def _release(family, tag):
    if family not in FAMILIES:
        raise ValueError('Неизвестная семья Proton')
    for force in (False, True):
        found = next((r for r in releases(force)['families'].get(family, []) if r['tag'] == tag), None)
        if found:
            return found
    raise ValueError(f'Релиз {tag} не найден')


def install(family, tag, progress=None):
    """Download and verify the SHA-512 digest before unpacking a compatibility tool."""
    rel = _release(family, tag)
    target = paths.ensure(_user_compat())
    names = _ids(ST.proton_builds())
    if _has(tag, names):
        raise ValueError(f'{tag} уже установлен')
    if not rel['sha_url']:
        raise ValueError('У релиза нет контрольной суммы — ставить не буду')
    want = fetch_text(rel['sha_url']).split()[0].lower()
    dl = paths.ensure(os.path.join(paths.cache_dir(), 'proton-dl'))
    archive = os.path.join(dl, rel['asset'])
    try:
        net.download(rel['url'], archive, progress=progress, timeout=120)
        digest = hashlib.sha512()
        with open(archive, 'rb') as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b''):
                digest.update(chunk)
        if digest.hexdigest() != want:
            raise ValueError('Контрольная сумма не сошлась — архив повреждён или подменён')
        stage = tempfile.mkdtemp(dir=target, prefix='.gamesmith-')
        try:
            net.extract_tar(archive, stage)
            tops = [n for n in os.listdir(stage) if os.path.isdir(os.path.join(stage, n))]
            if len(tops) != 1 or not os.path.isfile(os.path.join(stage, tops[0], 'proton')):
                raise ValueError('В архиве нет сборки Proton')
            final = os.path.join(target, tops[0])
            if os.path.exists(final):
                raise ValueError(f'{tops[0]} уже установлен')
            os.rename(os.path.join(stage, tops[0]), final)
            return tops[0]
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    finally:
        try:
            os.remove(archive)
        except OSError:
            pass


def _trash(path):
    subprocess.run(['gio', 'trash', path], check=True, capture_output=True, timeout=120)


def remove(names):
    builds = ST.proton_builds()
    held = holders(builds, L.load(), steam_mapping())
    by = {b['name']: b for b in builds}
    done = []
    for name in names:
        b = by.get(name)
        if not b:
            raise ValueError(f'Сборки {name} нет')
        if _kind(b) == 'system':
            raise ValueError(f'{name} — системный пакет: его обновляет и убирает менеджер пакетов')
        if _kind(b) != 'custom':
            raise ValueError(f'{name} ставит и убирает сам Steam')
        if held[name]:
            raise ValueError(f"{name} держит {held[name][0]} — сначала переключи игру")
    for name in names:
        _trash(by[name]['path'])
        done.append(name)
    return done


def set_auto(on):
    lib = L.load()
    lib['settings']['proton_auto'] = bool(on)
    L.save(lib)
    return bool(on)


def start_job(family, tag):
    """Start a background installation and report progress without blocking the UI."""
    if job().get('state') == 'running':
        raise ValueError('Уже ставлю сборку Proton — дождись конца')
    rel = _release(family, tag)
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    proc = subprocess.Popen([sys.executable, '-m', 'gamesmith', 'proton', 'install', f'--family={family}',
                             f'--tag={tag}'], cwd=here, start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = {'state': 'running', 'family': family, 'tag': tag, 'pid': proc.pid, 'done': 0,
            'total': rel['size'], 'at': time.time(), 'message': ''}
    _write('proton-job.json', data)
    return data


def run_job(family, tag):
    """Run the installation worker and persist progress for the launcher."""
    data = dict(job(), state='running', family=family, tag=tag, pid=os.getpid(), at=time.time())
    last = [0.0]

    def progress(done, total):
        if time.time() - last[0] > 1:
            last[0] = time.time()
            _write('proton-job.json', dict(data, done=done, total=total or data.get('total', 0)))
    try:
        name = install(family, tag, progress)
    except (net.DownloadError, OSError, ValueError) as fault:
        _write('proton-job.json', dict(data, state='failed', message=str(fault)[:300]))
        raise
    _write('proton-job.json', dict(data, state='done', done=data.get('total', 0), name=name,
                                   message=f'{name} установлен. Перезапусти Steam, чтобы он увидел сборку.'))
    return name


def check(now=None):
    """Check for new releases on the daemon timer and respect update preferences."""
    now = int(now or time.time())
    st = status(force=False)
    seen = _read('proton-alerts.json', {})
    fresh = {}
    for u in st['updates']:
        fresh[f"proton:{u['tag']}"] = f"Вышел {u['tag']} ({u['label']}) — поставить?"
    for a in st['advice']:
        fresh[f"proton:{a['game']}:{a['tag']}"] = f"{a['game']}: нужен {a['tag']} — {a['why']}"
    kept = {k: v for k, v in seen.items() if k in fresh}
    for k, title in fresh.items():
        kept.setdefault(k, {'title': title, 'created': now})
    _write('proton-alerts.json', kept)
    started = None
    if st['auto'] and st['updates'] and st['job'].get('state') != 'running':
        u = st['updates'][0]
        started = start_job(u['family'], u['tag'])
    return {'updates': len(st['updates']), 'advice': len(st['advice']), 'started': bool(started)}


def alerts():
    return [{'id': k, 'title': v['title'], 'created': v['created']}
            for k, v in sorted(_read('proton-alerts.json', {}).items())]
