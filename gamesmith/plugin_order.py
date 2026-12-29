"""Native dependency ordering for Bethesda TES4 plugins.

This is GameSmith's own conservative sorter. It reads plugin headers and
explicit user rules; it never guesses record-level compatibility or silently
rewrites Steam's plugins.txt while a game is running.
"""
import heapq
import os
import struct
import time
from pathlib import Path

from gamesmith import paths

GAMES = {
    '489830': ('Skyrim Special Edition', 24,
               ('Skyrim.esm', 'Update.esm', 'Dawnguard.esm', 'HearthFires.esm', 'Dragonborn.esm')),
    '377160': ('Fallout4', 24,
               ('Fallout4.esm', 'DLCRobot.esm', 'DLCworkshop01.esm', 'DLCCoast.esm',
                'DLCworkshop02.esm', 'DLCworkshop03.esm', 'DLCNukaWorld.esm')),
}
EXTENSIONS = {'.esm', '.esp', '.esl'}
MAX_HEADER = 8 * 1024 * 1024


def supported(game):
    return str(game.get('steam_appid') or '') in GAMES


def _plugin_name(rel):
    path = Path(rel.replace('\\', '/'))
    parts = path.parts
    return path.name if len(parts) == 2 and parts[0].casefold() == 'data' \
        and path.suffix.casefold() in EXTENSIONS else ''


def _decode_name(raw):
    raw = raw.split(b'\0', 1)[0]
    try:
        name = raw.decode('utf-8')
    except UnicodeDecodeError:
        name = raw.decode('cp1252')
    if not name or '/' in name or '\\' in name or name in ('.', '..'):
        raise ValueError('Некорректное имя мастер-файла в заголовке')
    return name


def read_header(path, header_size=24):
    """Read only the TES4 header and MAST subrecords, with bounded allocations."""
    with open(path, 'rb') as file:
        header = file.read(header_size)
        if len(header) != header_size or header[:4] != b'TES4':
            raise ValueError('Не найден заголовок TES4')
        size, flags = struct.unpack_from('<II', header, 4)
        if size < 6 or size > MAX_HEADER:
            raise ValueError('Недопустимый размер заголовка TES4')
        data = file.read(size)
    if len(data) != size:
        raise ValueError('Заголовок TES4 обрезан')
    masters = []
    cursor = 0
    extended = None
    while cursor < len(data):
        if cursor + 6 > len(data):
            raise ValueError('Подзапись TES4 обрезана')
        kind = data[cursor:cursor + 4]
        length = struct.unpack_from('<H', data, cursor + 4)[0]
        cursor += 6
        if kind == b'XXXX':
            if length != 4 or cursor + 4 > len(data):
                raise ValueError('Некорректная длинная подзапись TES4')
            extended = struct.unpack_from('<I', data, cursor)[0]
            cursor += 4
            continue
        length = extended if extended is not None else length
        extended = None
        if cursor + length > len(data):
            raise ValueError('Подзапись TES4 выходит за заголовок')
        if kind == b'MAST':
            masters.append(_decode_name(data[cursor:cursor + length]))
        cursor += length
    return {'masters': masters, 'master': bool(flags & 1)}


def _config_path(game):
    appid = str(game.get('steam_appid') or '')
    if appid not in GAMES:
        return None
    root = Path(game['root']).resolve()
    appdirs = []
    for parent in root.parents:
        if parent.name == 'steamapps':
            appdirs.append(parent)
            break
    from gamesmith import steam

    appdirs.extend(Path(path) for path in steam.library_paths() if Path(path) not in appdirs)
    for apps in appdirs:
        users = apps / 'compatdata' / appid / 'pfx' / 'drive_c' / 'users'
        if not users.is_dir():
            continue
        names = ['steamuser'] + sorted(p.name for p in users.iterdir() if p.is_dir() and p.name != 'steamuser')
        for name in names:
            home = users / name
            if home.is_dir():
                return home / 'AppData' / 'Local' / GAMES[appid][0] / 'plugins.txt'
    return None


def _read_config(path):
    if path is None or not path.is_file():
        return [], []
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    active = [line[1:].strip() for line in lines if line.startswith('*')]
    return lines, active


def _files(game, state, order, enabled):
    from gamesmith import managed_mods

    current_enabled = {mid: bool(entry['enabled']) for mid, entry in state['mods'].items()}
    current = state.get('deployed') or managed_mods._winners(state, managed_mods._order(state), current_enabled)
    desired = managed_mods._winners(state, order, enabled)
    managed_names = {_plugin_name(rel).casefold() for rel in current.keys() | desired.keys()
                     if _plugin_name(rel)}
    deployed_paths = {rel.casefold() for rel in current}
    files = {}
    errors = []
    data = Path(game['root']) / 'Data'
    if data.is_dir():
        for path in data.iterdir():
            if path.suffix.casefold() not in EXTENSIONS or not path.is_file() or path.is_symlink():
                continue
            if ('Data/' + path.name).casefold() in deployed_paths:
                continue
            key = path.name.casefold()
            if key in files:
                errors.append('Два плагина с одним именем: ' + path.name)
            files[key] = {'name': path.name, 'path': path, 'mod': None}
    active_mods = set()
    for rel, winner in desired.items():
        if not (name := _plugin_name(rel)):
            continue
        key = name.casefold()
        source = managed_mods._source(game, state, winner['id'], rel)
        if not source or not os.path.isfile(source) or os.path.islink(source):
            errors.append('Файл плагина недоступен: ' + name)
            continue
        files[key] = {'name': name, 'path': Path(source), 'mod': winner['id']}
        active_mods.add(key)
    return files, managed_names, active_mods, errors


def plan(game, *, state=None, order=None, enabled=None):
    """Return a reviewable order; missing masters and cycles are hard errors."""
    if not supported(game):
        raise ValueError('Сортировка плагинов пока поддерживает Skyrim SE и Fallout 4 в Steam')
    from gamesmith import managed_mods

    state = state if state is not None else managed_mods._registry(game)
    order = order if order is not None else managed_mods._order(state)
    enabled = enabled if enabled is not None else {
        mid: bool(entry['enabled']) for mid, entry in state['mods'].items()}
    files, managed_names, active_mods, errors = _files(game, state, order, enabled)
    config = _config_path(game)
    try:
        lines, existing = _read_config(config)
    except UnicodeDecodeError:
        lines, existing = [], []
        errors.append('plugins.txt не в UTF-8; порядок не будет записан, пока кодировка не исправлена')
    forced = [name for name in GAMES[str(game['steam_appid'])][2] if name.casefold() in files]
    active_keys = {name.casefold() for name in forced}
    active_keys |= {name.casefold() for name in existing if name.casefold() not in managed_names}
    active_keys |= active_mods
    for name in existing:
        if name.casefold() not in files and name.casefold() not in managed_names:
            errors.append('Активный плагин не найден: ' + name)
    parsed = {}
    for key in active_keys:
        if key not in files:
            continue
        try:
            parsed[key] = read_header(files[key]['path'], GAMES[str(game['steam_appid'])][1])
        except (OSError, ValueError) as fault:
            errors.append(f"Не прочитан {files[key]['name']}: {fault}")
    dependencies = {key: set() for key in parsed}
    for key, info in parsed.items():
        for name in info['masters']:
            other = name.casefold()
            if other not in files:
                errors.append(f"{files[key]['name']}: нет мастер-файла {name}")
            elif other not in active_keys:
                errors.append(f"{files[key]['name']}: мастер-файл {name} выключен")
            elif other in parsed:
                dependencies[key].add(other)
    for rule in state.get('plugin_rules', []):
        plugin = str(rule.get('plugin', '')).casefold()
        after = str(rule.get('after', '')).casefold()
        if plugin in dependencies and after in dependencies:
            dependencies[plugin].add(after)
    masters = {key for key, info in parsed.items()
               if info['master'] or Path(files[key]['name']).suffix.casefold() in ('.esm', '.esl')}
    for key in dependencies:
        if key not in masters:
            dependencies[key].update(masters - {key})
    for first, second in zip(forced, forced[1:]):
        if first.casefold() in dependencies and second.casefold() in dependencies:
            dependencies[second.casefold()].add(first.casefold())
    current_index = {name.casefold(): i for i, name in enumerate(existing)}
    profile = state.get('profiles', {}).get(state.get('active_profile'), {})
    preferred = {name.casefold(): i for i, name in enumerate(profile.get('plugin_order', []))}
    mod_priority = {mid: i for i, mid in enumerate(order)}

    def rank(key):
        item = files[key]
        return (0 if key in masters else 1,
                preferred.get(key, 1_000_000 + current_index.get(
                    key, 1_000_000 + mod_priority.get(item['mod'], 0))),
                item['name'].casefold())

    children = {key: set() for key in dependencies}
    incoming = {key: len(values) for key, values in dependencies.items()}
    for key, values in dependencies.items():
        for before in values:
            children[before].add(key)
    ready = [(rank(key), key) for key, count in incoming.items() if not count]
    heapq.heapify(ready)
    sorted_keys = []
    while ready:
        _rank, key = heapq.heappop(ready)
        sorted_keys.append(key)
        for child in children[key]:
            incoming[child] -= 1
            if not incoming[child]:
                heapq.heappush(ready, (rank(child), child))
    if len(sorted_keys) != len(dependencies):
        stuck = ', '.join(files[key]['name'] for key, count in incoming.items() if count)
        errors.append('Обнаружен цикл зависимостей: ' + stuck)
    return {'order': [files[key]['name'] for key in sorted_keys],
            'errors': errors, 'plugins': [
                {'name': files[key]['name'], 'masters': parsed[key]['masters'],
                 'mod': files[key]['mod'], 'master': key in masters}
                for key in sorted_keys],
            'config': str(config) if config else '', 'config_ready': config is not None,
            'rules': list(state.get('plugin_rules', [])), 'existing_lines': lines,
            'managed_names': sorted(managed_names), 'forced': forced}


def validate_candidate(game, state, order, enabled):
    if not supported(game):
        return
    report = plan(game, state=state, order=order, enabled=enabled)
    if report['errors']:
        raise ValueError('Порядок плагинов: ' + '; '.join(report['errors'][:3]))


def rules(game):
    from gamesmith import managed_mods

    return list(managed_mods._registry(game).get('plugin_rules', []))


def add_rule(game, plugin, after, reason=''):
    if not supported(game):
        raise ValueError('Правила плагинов поддерживаются для Skyrim SE и Fallout 4')
    from gamesmith import managed_mods

    plugin, after = plugin.strip(), after.strip()
    if not _plugin_name('Data/' + plugin) or not _plugin_name('Data/' + after):
        raise ValueError('Укажи имена .esm, .esp или .esl')
    if plugin.casefold() == after.casefold():
        raise ValueError('Плагин не может загружаться после себя')
    managed_mods._not_playing(game)
    with managed_mods._change(game) as state:
        report = plan(game, state=state)
        known = {row['name'].casefold() for row in report['plugins']}
        if plugin.casefold() not in known or after.casefold() not in known:
            raise ValueError('Оба плагина должны быть активны и доступны')
        candidate = {'plugin': plugin, 'after': after, 'reason': reason.strip()[:200]}
        existing = state.setdefault('plugin_rules', [])
        if len(existing) >= 500:
            raise ValueError('Слишком много правил порядка')
        if any(row['plugin'].casefold() == plugin.casefold() and
               row['after'].casefold() == after.casefold() for row in existing):
            return candidate
        existing.append(candidate)
        report = plan(game, state=state)
        if report['errors']:
            existing.pop()
            raise ValueError('; '.join(report['errors'][:3]))
        managed_mods._save(game, state)
        return candidate


def remove_rule(game, plugin, after):
    """Remove a manual ordering edge without touching the game's plugins.txt."""
    from gamesmith import managed_mods

    managed_mods._not_playing(game)
    with managed_mods._change(game) as state:
        existing = state.get('plugin_rules', [])
        kept = [row for row in existing if not (
            row['plugin'].casefold() == plugin.casefold() and
            row['after'].casefold() == after.casefold())]
        if len(kept) == len(existing):
            raise ValueError('Правило не найдено')
        state['plugin_rules'] = kept
        managed_mods._save(game, state)
    return {'plugin': plugin, 'after': after, 'removed': True}


def apply(game):
    """Write Steam's plugins.txt only after a backup and explicit user action."""
    if not supported(game):
        raise ValueError('Для этой игры нет поддерживаемого порядка плагинов')
    from gamesmith import managed_mods

    managed_mods._not_playing(game)
    with managed_mods._change(game) as state:
        report = plan(game, state=state)
        if report['errors']:
            raise ValueError('; '.join(report['errors'][:3]))
        if not report['config_ready']:
            raise ValueError('Префикс Steam не создан: сначала запусти игру один раз')
        config = Path(report['config'])
        if config.is_symlink():
            raise ValueError('Файл plugins.txt является ссылкой; сохранил его')
        forced = {name.casefold() for name in report['forced']}
        managed = set(report['managed_names'])
        kept = [line for line in report['existing_lines'] if line.startswith('#') or
                (line and not line.startswith('*') and line.lstrip('-').casefold() not in managed)]
        output = '\n'.join(kept + ['*' + name for name in report['order']
                                    if name.casefold() not in forced]) + '\n'
        old = config.read_bytes() if config.exists() else b''
        if old == output.encode('utf-8'):
            return {'changed': False, 'backup': '', 'order': report['order']}
        backup_dir = Path(paths.ensure(str(Path(managed_mods._base(game)) / 'plugin_backups')))
        backup = backup_dir / f'plugins-{time.time_ns()}.txt'
        backup.write_bytes(old)
        config.parent.mkdir(parents=True, exist_ok=True)
        paths.atomic_write(str(config), output)
        return {'changed': True, 'backup': str(backup), 'order': report['order']}
