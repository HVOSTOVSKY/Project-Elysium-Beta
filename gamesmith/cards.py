"""Library cards, launch options and play history."""
import glob
import os

_ART = {
    'capsule': ('library_capsule.jpg', 'library_600x900.jpg', 'library_600x900_2x.jpg'),
    'hero': ('library_hero.jpg',),
    'logo': ('logo.png',),
    'header': ('library_header.jpg', 'header.jpg'),
}

_ICONS = ('www/icon/icon.png', 'icon/icon.png', 'game/gui/window_icon.png',
          'game/gui/main_menu.png', 'icon.png', '*_Data/Resources/UnityPlayer.png')


def steam_art(appid, roots):
    """Map cover types to cached Steam artwork paths, or return an empty mapping."""
    appid = str(appid or '').strip()
    if not appid.isdecimal():
        return {}
    found = {}
    for root in roots:
        cache = os.path.join(root, 'appcache', 'librarycache')
        own = os.path.join(cache, appid)
        for kind, names in _ART.items():
            if kind in found:
                continue
            for name in names:
                hits = sorted(glob.glob(os.path.join(glob.escape(own), name))
                              + glob.glob(os.path.join(glob.escape(own), '*', name))
                              + glob.glob(os.path.join(glob.escape(cache), f'{appid}_{name}')))
                if hits:
                    found[kind] = hits[0]
                    break
    return found


def local_icon(root):
    """Look for a local game icon in the game directory."""
    for pattern in _ICONS:
        hits = sorted(glob.glob(os.path.join(glob.escape(root), pattern)))
        if hits and os.path.isfile(hits[0]):
            return hits[0]
    return ''


def card(game, entry, sessions, notes, mods, steam_roots):
    """Combine library metadata with sessions, notes and mods for one game card."""
    root = game['root']
    seconds = sum(s.get('duration_seconds') or 0 for s in sessions
                  if s.get('root') == root and s.get('state') == 'ended')
    own_notes = sorted((n for n in notes if n.get('root') == root),
                       key=lambda n: n.get('created') or 0, reverse=True)
    art = steam_art(game.get('steam_appid'), steam_roots)
    return {
        'key': root, 'name': game['name'], 'engine': game.get('label') or game.get('engine') or '',
        'run': game.get('run') or '', 'source': game.get('source') or '',
        'appid': str(game.get('steam_appid') or ''), 'protected': bool(game.get('protected')),
        'capsule': art.get('capsule', ''), 'hero': art.get('hero', ''), 'logo': art.get('logo', ''),
        'header': art.get('header', ''), 'icon': '' if art else local_icon(root),
        'launches': int(entry.get('runs') or 0), 'last_played': entry.get('last_played'),
        'minutes': round(seconds / 60), 'notes': len(own_notes),
        'last_note': (own_notes[0].get('text') or '')[:200] if own_notes else '',
        'mods': len(mods), 'mods_on': sum(1 for m in mods if m.get('enabled')),
    }


def cards(query=''):

    from gamesmith import managed_mods, steam
    from gamesmith.library import available, load
    from gamesmith.sessions import activity, library_stats

    lib = load()
    stats = library_stats()
    roots = steam.steam_roots()
    needle = query.strip().casefold()
    out = []
    for game in available(lib):
        if needle and needle not in f"{game['name']} {game.get('label', '')}".casefold():
            continue
        try:
            mods = managed_mods.list_mods(game)
        except (OSError, ValueError):
            mods = []
        root = game['root']
        row = card(game, lib['games'].get(root) or {}, [], [], mods, roots)
        summary = stats.get(root, {})
        row.update(notes=summary.get('notes', 0), last_note=summary.get('last_note', '')[:200],
                   minutes=round(summary.get('seconds', 0) / 60))
        row['launches'], row['last_played'] = activity(lib['games'][root], summary)
        out.append(row)
    out.sort(key=lambda c: (-(c['last_played'] or 0), c['name'].casefold()))
    return out


def detail_of(game, recipe, mods, conflicts, history, notes):

    clash, partners = {}, {}
    for row in conflicts:
        owners = row.get('mods') or []
        for mid in owners:
            clash[mid] = clash.get(mid, 0) + 1
            partners.setdefault(mid, set()).update(o for o in owners if o != mid)
    names = {m['id']: m.get('name') or m['id'] for m in mods}
    return {
        'key': game['root'],
        'launch': [{'what': what, 'why': why} for what, why in recipe.decisions],
        'warnings': list(recipe.warnings),
        'mods': [{'id': m['id'], 'name': m.get('name') or m['id'], 'enabled': bool(m.get('enabled')),
                  'files': len(m.get('files') or []), 'conflicts': clash.get(m['id'], 0),
                 'paths': sorted(m.get('files') or [])[:8], 'issue': m.get('issue') or '',
                 'clash_with': sorted(names.get(o, o) for o in partners.get(m['id'], ()))}
                 for m in mods],
        'sessions': [{'started': s.get('started'), 'state': s.get('state') or '',
                      'minutes': round((s.get('duration_seconds') or 0) / 60)} for s in history],
        'notes': [{'created': n.get('created'), 'text': n.get('text') or ''} for n in notes],
    }


def detail(root):
    """Load Game Center details for a game directory."""
    from gamesmith import managed_mods, sessions, sysprobe, tuning, workshop
    from gamesmith.library import load

    game = workshop.resolve(root)
    if game['root'] != root:
        raise ValueError('Игра не найдена в установленной библиотеке GameSmith')
    from gamesmith.library import cfg_for
    lib = load()
    overrides = (lib['games'].get(root) or {}).get('ov') or {}
    recipe = tuning.make_recipe(game, sysprobe.probe(), overrides, proton=cfg_for(lib, root).get('proton'))
    from gamesmith import plugin_order
    try:
        mods, clashes = managed_mods.list_mods(game), managed_mods.conflicts(game)
        for m in mods:
            m['issue'] = managed_mods.placement_issue(game, m)
        profiles = {'active': managed_mods.active_profile(game), 'list': managed_mods.profiles(game)}
    except (OSError, ValueError):
        mods, clashes = [], []
        profiles = {'active': '', 'list': []}
    out = detail_of(game, recipe, mods, clashes,
                    sessions.history(8, root=root), sessions.notes(12, root=root))
    out['profiles'] = profiles
    out['plugin_order'] = plugin_order.supported(game)
    out['locked'] = bool(game.get('online') or game.get('anticheat'))
    return out
