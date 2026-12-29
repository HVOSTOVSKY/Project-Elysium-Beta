"""Shared Steam snapshot for GameSmith, the Elysium desktop and Eliza."""
import json
import math
import re
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Thread

from ely.core.heavy import open_lock, try_lock
from gamesmith import paths, steam
from gamesmith import steam_account as account
from gamesmith import steam_sources as source
from gamesmith.steam_sources import free_to_keep as free_to_keep
from gamesmith.steam_sources import promo_codes as promo_codes

VIEWS = ('library', 'installed', 'recommend', 'deals', 'free', 'news', 'watch', 'alerts')
INTERVAL = 20 * 60
NEWS_AGE = 30 * 86400
PRICE_AGE = 2 * 86400
_ALERT_LIMIT = 250
_WATCH_LIMIT = 30


def _file(steamid):
    return Path(paths.state_dir(), 'steam', steamid + '.json')


def _load(steamid):
    try:
        value = json.loads(_file(steamid).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(steamid, state):
    paths.atomic_write(_file(steamid), json.dumps(state, ensure_ascii=False, separators=(',', ':')))


@contextmanager
def _lock(steamid, *, sync=False):
    file = _file(steamid)
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open_lock(file.with_suffix('.sync.lock' if sync else '.lock')) as handle:
        try:
            try_lock(handle, wait=not sync)
        except BlockingIOError:
            if not sync:
                raise
            yield False
        else:
            yield True


def _ranked(games):
    tastes = Counter()
    for game in games:
        for tag in game['tags'][:7]:
            tastes[tag] += min(math.log1p(game['minutes']), 9)
    ready = [g for g in games if g['minutes'] < 180]
    for game in ready:
        game['score'] = sum(tastes[tag] / (i + 1) for i, tag in enumerate(game['tags'][:7]))
        game['reason'] = ('Общие теги с играми, в которых вы проводите время' if game['score'] > 0
                          else 'Мало наигранного времени')
    return sorted(ready, key=lambda g: (-g['score'], not g['installed'], g['minutes'], g['name'].casefold()))


def _targets(state, games, now):
    profile = state.get('profile', {})
    recent = {g['appid']: g['name'] for g in games if g['last_played'] >= now - 45 * 86400}
    current, title = profile.get('current'), profile.get('current_name')
    tracking = {aid: name for aid, name in [(current, title)] if aid}
    tracking.update((aid, '') for aid in state.get('watch', []) if aid not in tracking)
    tracking.update((aid, name) for aid, name in recent.items() if aid not in tracking)
    names = {g['appid']: g['name'] for g in games} | state.get('names', {})
    return {aid: names.get(aid) or name or f'Steam App #{aid}' for aid, name in tracking.items()}


def _notices(state, now):
    events = state.setdefault('alerts', [])
    seen = {e['id'] for e in events}
    initialized = state.get('updated', 0)
    for row in [*state.get('deals', []), *state.get('free', []), *state.get('news', [])]:
        aid, name = row.get('appid', ''), row['name']
        items = []
        if row.get('confirmed'):
            items.append((f'free:{aid}', f'{name} — Steam: бесплатно навсегда при получении по акции'))
        elif row.get('source') == 'GamerPower':
            items.append((f"keys:{row['id']}", f'{name} — раздача ключей Steam по данным GamerPower'))
        elif row.get('priority') and row.get('discount', 0) < 100:
            period = f":{row['deadline']}" if row.get('deadline') else ''
            origin = 'из списка желаемого' if row['wishlist'] else 'из отслеживаемых'
            items.append((f"sale:{aid}:{row['currency']}:{row['price']}{period}",
                          f"{name} {origin} — скидка {row['discount']}%"))
        elif row.get('published', 0) >= now - NEWS_AGE:
            article_key = sha256(row['title'].casefold().encode()).hexdigest()[:16]
            for code in row.get('codes', []):
                items.append((f'code:{aid}:{code}', f'{name} — в объявлении указан промокод {code}'))
            if row.get('bonus') and not row.get('codes') and row['published'] >= now - 10 * 86400:
                items.append((f"bonus:{aid}:{article_key}", f"{name} — событие с наградами: {row['title']}"))
            elif initialized and row.get('new') and not row.get('codes'):
                items.append((f"news:{aid}:{article_key}", f"{name} — {row['title']}"))
        for key, title in items:
            if key not in seen:
                events.append({'id': key, 'appid': aid, 'name': name, 'title': title,
                               'url': row['url'], 'created': now})
                seen.add(key)
    state['alerts'] = events[-_ALERT_LIMIT:]


def _get(future, name, errors):
    try:
        value = future.result()
    except (OSError, ValueError, TypeError):
        value = None
    if value is None:
        errors.add(name)
    return value


def refresh(force=False):
    selected = account.account()
    if selected is None:
        return snapshot('alerts')
    _, steamid = selected
    with _lock(steamid, sync=True) as acquired:
        state = _load(steamid)
        now = int(time.time())
        if acquired:
            playing = account.local_current(selected)
            current = playing['appid'] if playing else ''
            store = source.region()
            if state.get('region', '') != store:
                state['deals'] = []
                state['region'] = store
                force = True
            if (force or state.get('sync_needed') or now - state.get('updated', 0) >= INTERVAL
                    or current != state.get('local_current', '')):
                _update(selected, state, now, playing)
                state['local_current'] = current
                state.pop('sync_needed', None)
                with _lock(steamid):
                    edited = _load(steamid).get('watch', [])
                    if edited != state.get('watch', []):
                        state['watch'] = edited
                        state['sync_needed'] = True
                    _save(steamid, state)
    return snapshot('alerts')


def _update(selected, state, now, playing=None):
    root, steamid = selected
    errors = set()
    with ThreadPoolExecutor(max_workers=8) as pool:
        feeds = {key: pool.submit(fn, *args) for key, fn, args in (
            ('profile', source.profile, (steamid,)), ('owned', source.owned, (steamid,)),
            ('wishlist', source.wishlist, (steamid,)), ('specials', source.specials, ()),
            ('free_search', source.free_candidates, ()), ('giveaways', source.giveaways, ()),
        )}
        for key in ('profile', 'owned', 'wishlist'):
            value = _get(feeds[key], key, errors)
            if value is not None:
                state[key] = value
            if key == 'profile' and value is None:
                state.pop('profile', None)
        if playing and not state.get('profile', {}).get('current'):
            state.setdefault('profile', {}).update(current=playing['appid'], current_name=playing['name'])
        wish = set(state.get('wishlist', [])[:500])
        watched = set(state.get('watch', []))
        requested = sorted(wish | watched)
        batches = [requested[i:i+48] for i in range(0, len(requested), 48)]
        pricing = [(batch, pool.submit(source.prices, batch)) for batch in batches]
        games = account.account_games(selected, state.get('owned', []))
        targets = _targets(state, games, now)
        relevant = list(targets.items())
        urgent = state.get('profile', {}).get('current')
        rotating = [(aid, name) for aid, name in relevant if aid != urgent]
        cursor = state.get('news_cursor', 0) % max(1, len(rotating))
        selected_news = (rotating[cursor:] + rotating[:cursor])[:7]
        state['news_cursor'] = cursor + len(selected_news)
        if urgent:
            selected_news.insert(0, (urgent, targets[urgent]))
        news = {aid: pool.submit(source.news, aid, name) for aid, name in selected_news}
        endfield = pool.submit(source.endfield_ids) if source.ENDFIELD_ID in news else None

        deals = {}
        promos = _get(feeds['specials'], 'specials', errors)
        give = _get(feeds['giveaways'], 'giveaways', errors)
        search = _get(feeds['free_search'], 'free_search', errors)
        if promos is None:
            deals.update((r['appid'], r) for r in state.get('deals', []) if r.get('featured'))
        else:
            deals.update((r['appid'], dict(r, featured=True, checked=now)) for r in promos)
        previous = {r['appid']: r for r in state.get('deals', [])}
        for batch, future in pricing:
            result = _get(future, 'prices', errors)
            if result is None:
                offers = {aid: previous[aid] for aid in batch if aid in previous}
            else:
                offers = {aid: dict(price, checked=now) for aid, price in result.items()}
            for aid, price in offers.items():
                deals[aid] = dict(deals.get(aid, {}), **price)
        local = account.metadata(root, set(deals) | watched)
        names = state.setdefault('names', {})
        names.update({aid: row['name'] for aid, row in local.items()})
        to_resolve = [aid for aid in dict.fromkeys([*watched, *deals])
                      if aid not in names and not deals.get(aid, {}).get('name')][:12]
        name_jobs = [pool.submit(source.names, [aid]) for aid in to_resolve]
        for future in name_jobs:
            for aid, title in (_get(future, 'names', errors) or {}).items():
                if title:
                    names[aid] = title
        state['deals'] = [
            dict(r, appid=aid, name=names.get(aid) or r.get('name') or f'Steam App #{aid}',
                 wishlist=aid in wish, priority=aid in wish or aid in watched, url=source.store_url(aid))
            for aid, r in deals.items() if now - r.get('checked', 0) < PRICE_AGE
            and (not r.get('deadline') or r['deadline'] >= now)
        ]
        state['deals'].sort(key=lambda r: (not r['priority'], -r['discount'], r['name'].casefold()))
        verified = [r for r in state.get('free', []) if r.get('confirmed')]
        candidates = list(dict.fromkeys([*(search or []),
                                         *(r['appid'] for r in state['deals'] if r['discount'] == 100),
                                         *(r['appid'] for r in verified)]))[:16]
        free = []
        verify = {aid: pool.submit(source.verify_free, aid) for aid in candidates}
        prior = {r['appid']: r for r in verified}
        for aid, future in verify.items():
            row = _get(future, 'free_offer', errors)
            if row:
                free.append(dict(row, checked=now))
            elif row is None and (old := prior.get(aid)) and now - old['checked'] < INTERVAL * 3:
                free.append(old)
        if give is None:
            give = [r for r in state.get('free', []) if not r.get('confirmed')
                    and now - r.get('checked', 0) < INTERVAL * 6]
        else:
            give = [dict(r, checked=now) for r in give]
        state['free'] = [*free, *give]
        checked_news = state.setdefault('news_checked', {})
        saved_news = {(r['appid'], r['title'].casefold()): dict(r, new=False) for r in state.get('news', [])
                      if r['appid'] in targets and now - r['published'] < NEWS_AGE}
        if endfield:
            ids = _get(endfield, 'publisher', errors) or []
            articles = [pool.submit(source.endfield_news, cid) for cid in ids]
            official = [r for f in articles if (r := _get(f, 'publisher', errors))]
        else:
            official = []
        for aid, future in news.items():
            items = _get(future, 'news', errors)
            publisher = official if aid == source.ENDFIELD_ID else []
            if items is None and not publisher:
                continue
            for row in [*(items or []), *publisher]:
                if 0 <= now - row['published'] < NEWS_AGE:
                    title = names.get(aid) or row['name']
                    seen_at = checked_news.get(aid, now)
                    key = (aid, row['title'].casefold())
                    prior = saved_news.get(key, {})
                    codes = list(dict.fromkeys(prior.get('codes', []) + row['codes']))
                    if prior.get('id', '').startswith('gryphline:') and not row['id'].startswith('gryphline:'):
                        row = prior
                    saved_news[key] = dict(row, name=title, codes=codes, new=row['published'] >= seen_at - 120)
            checked_news[aid] = now
        state['news_checked'] = {aid: t for aid, t in checked_news.items() if aid in targets}
        state['news'] = sorted(saved_news.values(), key=lambda r: -r['published'])[:150]
    _notices(state, now)
    state['updated'] = now
    state['errors'] = sorted(errors - {'owned'})


def snapshot(view='library', query='', limit=500):
    selected = account.account()
    if selected is None and view != 'installed':
        return {'connected': False, 'rows': []}
    s = _load(selected[1]) if selected else {}
    state = {
        'connected': selected is not None, 'account': s.get('profile', {}).get('name', ''),
        'current': s.get('profile', {}).get('current_name', ''), 'updated': s.get('updated', 0),
        'full_library': 'owned' in s,
        'client_library': bool(selected and account.client_library_ids(selected[0])),
        'wishlist_count': len(s.get('wishlist', [])),
        'errors': s.get('errors', []),
    }
    if view in ('library', 'installed', 'recommend', 'watch'):
        if selected:
            games = account.account_games(selected, s.get('owned', []))
        else:
            games = [dict(appid=g['appid'], name=g['name'], installed=True, minutes=0) for g in steam.installed()]
        if view == 'installed':
            games = sorted((g for g in games if g['installed']), key=lambda g: g['name'].casefold())
        if view == 'recommend':
            games = _ranked(games)
        if view == 'watch':
            targets = _targets(s, games, int(time.time()))
            games = [{'appid': aid, 'name': name, 'following': aid in s.get('watch', []),
                      'live': aid == s.get('profile', {}).get('current')} for aid, name in targets.items()]
        state['rows'] = [dict(row, url=source.store_url(row['appid']),
                              following=row['appid'] in s.get('watch', [])) for row in games]
    elif view == 'alerts':
        state['rows'] = list(reversed(s.get('alerts', [])))
    else:
        state['rows'] = [dict(row, following=row.get('appid') in s.get('watch', [])) for row in s.get(view, [])]
    now = int(time.time())
    if view == 'deals':
        state['rows'] = [r for r in state['rows'] if r['discount'] < 100 and now - r['checked'] < PRICE_AGE
                         and (not r.get('deadline') or r['deadline'] >= now)]
    if view == 'free':
        state['rows'] = [dict(r, offer_ref=(f"free:{r['appid']}" if r['confirmed'] else f"keys:{r['id']}"))
                         for r in state['rows'] if now - r['checked'] < INTERVAL * (3 if r['confirmed'] else 6)]
    if view == 'alerts':
        state['rows'] = [dict(r, offer_ref=r['id']) if r['id'].startswith(('free:', 'keys:')) else r
                         for r in state['rows']]
    if view == 'news':
        state['rows'] = [r for r in state['rows'] if now - r['published'] < NEWS_AGE]
    needle = query.strip().casefold()
    state['rows'] = [r for r in state['rows'] if not needle or any(
        needle in str(r.get(key, '')).casefold() for key in ('name', 'title', 'appid', 'summary'))][:limit]
    return state


def verify_offer(ref):
    """Check current availability in the Steam store."""
    kind, sep, identifier = ref.partition(':')
    aid = steam.app_id(identifier if sep else ref)
    fallback = f'Steam App #{aid}'
    if kind == 'keys':
        selected = account.account()
        state = _load(selected[1]) if selected else {}
        listed = next((row for row in state.get('free', []) if row.get('source') == 'GamerPower'
                       and row.get('id') == identifier), None)
        event = next((row for row in state.get('alerts', []) if row.get('id') == ref), None)
        row = listed or event
        if not row:
            return {'status': 'unresolved', 'message': 'Этой раздачи больше нет в списке GameSmith.'}
        fallback = row['name']
        title = re.sub(r'\s*(?:[–—:\-]\s*)?(?:(?:\(Steam\)|Steam)\s*)?'
                       r'(?:Key\s+)?Giveaway\s*$', '', fallback, flags=re.I).strip()
        aid = source.app_from_url(row.get('url')) or source.exact_app(title)
        if not aid:
            return {'status': 'unresolved', 'name': fallback,
                    'message': 'Это раздача ключей. Точную игру в магазине Steam подтвердить не удалось.'}
    elif not aid or (sep and kind != 'free'):
        raise ValueError('Нужен Steam App ID или номер раздачи из GameSmith.')
    match = source.verify_free(aid)
    if match:
        return {'status': 'confirmed', 'name': match['name'], 'appid': aid, 'url': source.store_url(aid),
                'message': 'Steam подтвердил скидку 100% с получением игры навсегда.'}
    if match is None:
        return {'status': 'unavailable', 'name': fallback,
                'message': 'Steam не показал карточку игры. Попробуй проверить позже.'}
    if kind == 'keys':
        return {'status': 'external_keys', 'name': fallback, 'appid': aid,
                'message': 'В магазине Steam скидки 100% сейчас нет. Это отдельная раздача ключей.'}
    return {'status': 'inactive', 'name': fallback, 'message': 'В Steam сейчас нет акции «забрать навсегда».'}


def perform(action, appid):
    aid = steam.app_id(appid)
    selected = account.account()
    if not aid:
        raise ValueError('Введите числовой Steam App ID.')
    if not selected:
        raise ValueError('Сначала войдите в аккаунт в клиенте Steam.')
    root, steamid = selected
    if action in ('follow', 'unfollow'):
        with _lock(steamid):
            state = _load(steamid)
            watch = state.get('watch', [])
            if action == 'follow' and aid not in watch:
                if len(watch) >= _WATCH_LIMIT:
                    raise ValueError('Можно вручную отслеживать до 30 игр Steam.')
                watch.append(aid)
            if action == 'unfollow' and aid in watch:
                watch.remove(aid)
            state['watch'] = watch
            state['sync_needed'] = True
            _save(steamid, state)
        return 'Игра добавлена в отслеживание.' if action == 'follow' else 'Ручное отслеживание выключено.'
    if action != 'install':
        raise ValueError('Неизвестное действие Steam.')
    cmd = steam.action_argv(action, aid, root=str(root))
    if not cmd:
        raise ValueError('На компьютере нет обработчика ссылок Steam.')
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        if proc.wait(timeout=0.25):
            raise ValueError('Steam не принял команду. Проверьте клиент Steam.')
    except subprocess.TimeoutExpired:
        Thread(target=proc.wait, daemon=True).start()
    return 'Открываю окно установки Steam.'
