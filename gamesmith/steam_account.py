"""Read-only view of the selected Steam client account and its app catalogue."""
import os
import struct
from functools import lru_cache
from pathlib import Path

from gamesmith import steam, steamcfg


def account():
    available = []
    for candidate in steam.steam_roots():
        if account32 := steamcfg._active_account(candidate):
            root = Path(candidate)
            try:
                stamp = (root / 'config' / 'loginusers.vdf').stat().st_mtime_ns
            except OSError:
                continue
            available.append((stamp, root, str(steamcfg.STEAMID64_BASE + int(account32))))
    return max(available)[1:] if available else None


def local_current(selected):
    from gamesmith import procwatch

    installed = steam.installed()
    if not installed:
        return None
    running = procwatch.snapshot([{'root': g['root'], 'steam_appid': g['appid']} for g in installed])
    active = [g for g in installed if g['root'] in running]
    if not active:
        return None
    times = activity(*selected)
    return max(active, key=lambda g: times.get(g['appid'], (0, 0))[0])


def _uint(value):
    return int(value) if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 12 else 0


def activity(root, steamid):
    account32 = str(int(steamid) - steamcfg.STEAMID64_BASE)
    path = root / 'userdata' / account32 / 'config' / 'localconfig.vdf'
    try:
        data = steamcfg._load(path)
    except OSError:
        return {}
    apps = steamcfg._ci(data, 'UserLocalConfigStore', 'Software', 'Valve', 'Steam', 'apps')
    if not isinstance(apps, dict):
        return {}
    return {
        aid: (_uint(steamcfg._ci(values, 'lastplayed')), _uint(steamcfg._ci(values, 'playtime')))
        for key, values in apps.items() if (aid := steam.app_id(key)) and isinstance(values, dict)
    }


def client_library_ids(root):
    """The Steam client's merged library includes eligible Family games.

    These IDs are a local snapshot, not proof of a permanent license.
    """
    cache = root / 'appcache' / 'librarycache'
    try:
        return {entry.name for entry in cache.iterdir()
                if entry.is_dir() and entry.name.isascii() and entry.name.isdecimal()}
    except OSError:
        return set()


def _kv(data, offset, end, strings, depth=0):
    if depth >= 24:
        raise ValueError('appinfo nesting')
    obj = {}
    while offset < end:
        kind = data[offset]
        offset += 1
        if kind == 8:
            return obj, offset
        if strings is None:
            stop = data.index(0, offset, end)
            key = data[offset:stop].decode('utf-8', 'replace').lower()
            offset = stop + 1
        else:
            if offset + 4 > end:
                raise ValueError('appinfo key')
            key = strings[struct.unpack_from('<I', data, offset)[0]]
            offset += 4
        if kind == 0:
            obj[key], offset = _kv(data, offset, end, strings, depth + 1)
        elif kind == 1:
            stop = data.index(0, offset, end)
            obj[key] = data[offset:stop].decode('utf-8', 'replace')
            offset = stop + 1
        elif width := {2: 4, 3: 4, 4: 4, 6: 4, 7: 8, 10: 8}.get(kind):
            if offset + width > end:
                raise ValueError('appinfo value')
            obj[key] = int.from_bytes(data[offset:offset + width], 'little')
            offset += width
        else:
            raise ValueError('unknown appinfo field')
    raise ValueError('short appinfo object')


def metadata(root, ids):
    if not ids:
        return {}
    path = root / 'appcache' / 'appinfo.vdf'
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return {}
    return _metadata(path, mtime, frozenset(ids))


@lru_cache(maxsize=8)
def _metadata(path, _mtime, ids):
    try:
        with path.open('rb') as file:
            data = file.read(96 * 1024 * 1024 + 1)
        if len(data) > 96 * 1024 * 1024:
            return {}
        version, = struct.unpack_from('<I', data)
        strings = None
        offset, end = 8, len(data)
        if version == 0x07564429:
            end, = struct.unpack_from('<Q', data, 8)
            if not 16 <= end <= len(data) - 4:
                return {}
            count, = struct.unpack_from('<I', data, end)
            if count > 100_000:
                return {}
            table = data[end + 4:].split(b'\x00', count)
            if len(table) != count + 1:
                return {}
            strings = [key.decode('utf-8', 'replace').lower() for key in table[:-1]]
            offset = 16
        elif version not in (0x07564427, 0x07564428):
            return {}
    except (OSError, struct.error):
        return {}
    header = 40 if version == 0x07564427 else 60
    found = {}
    while offset + 8 <= end:
        aid, size = struct.unpack_from('<II', data, offset)
        start = offset + 8 + header
        offset += 8 + size
        if not aid or start >= offset or offset > end:
            break
        aid = str(aid)
        if aid not in ids:
            continue
        try:
            obj, _ = _kv(data, start, offset, strings)
        except (ValueError, IndexError, struct.error):
            continue
        app = obj.get('appinfo', obj)
        common = app.get('common', {}) if isinstance(app, dict) else {}
        if not isinstance(common, dict):
            continue
        name = common.get('name')
        if not isinstance(name, str) or not name.strip():
            continue
        raw_tags = common.get('store_tags')
        tags = list(dict.fromkeys(n for value in raw_tags.values() if (n := steam.app_id(value))))[:12] \
            if isinstance(raw_tags, dict) else []
        hero = steamcfg._ci(common, 'library_assets_full', 'library_hero', 'image', 'english')
        found[aid] = {'name': name.strip()[:160], 'type': str(common.get('type', '')).lower(), 'tags': tags,
                      'hero': hero if isinstance(hero, str) else ''}
    return found


def account_games(selected, owned=()):
    root, steamid = selected
    played = activity(root, steamid)
    installed = {g['appid']: g['name'] for g in steam.installed()}
    owned = {g['appid']: g for g in owned}
    client = client_library_ids(root)
    meta = metadata(root, set(played) | owned.keys() | installed.keys() | client)
    rows = []
    for aid in set(played) | installed.keys() | owned.keys() | client:
        details = meta.get(aid, {})
        name = (owned.get(aid, {}).get('name') or details.get('name') or installed.get(aid) or '').strip()
        if not name or steam.is_tool(aid, name):
            continue
        if details.get('type') in {'application', 'tool', 'config', 'dlc'}:
            continue
        if aid not in installed and aid not in owned and details.get('type') != 'game':
            continue
        last_played, minutes = played.get(aid, (0, 0))
        minutes = max(minutes, owned.get(aid, {}).get('minutes', 0))
        rows.append({'appid': aid, 'name': name, 'installed': aid in installed,
                     'owned': aid in owned, 'client_library': aid in client,
                     'minutes': minutes, 'last_played': last_played,
                     'tags': details.get('tags', [])})
    return sorted(rows, key=lambda g: (-g['last_played'], g['name'].casefold(), g['appid']))


def owned_url(steamid):
    """The optional official Web API uses an explicitly configured key."""
    from urllib.parse import urlencode
    key = os.environ.get('GAMESMITH_STEAM_API_KEY', '').strip()
    if not key:
        return None
    args = urlencode({'key': key, 'steamid': steamid, 'include_appinfo': 1,
                      'include_played_free_games': 1, 'skip_unvetted_apps': 0})
    return 'https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/?' + args
