"""Import existing MO2 folder layouts into GameSmith without moving files.

MO2 is only a data format here. GameSmith owns deployment and ordering.
"""
import hashlib
import json
import os
from pathlib import Path

from gamesmith import paths


def _link_file(game):
    key = hashlib.sha256(os.path.realpath(game['root']).encode()).hexdigest()[:20]
    return Path(paths.data_dir(), 'modorganizer_links', key + '.json')


def inspect_instance(directory, include_order=False):
    """Describe a portable MO2 collection without changing a single file."""
    root = Path(directory).expanduser().resolve()
    if not (root / 'ModOrganizer.ini').is_file():
        raise ValueError('В папке сборки нет ModOrganizer.ini')
    mods, profiles = root / 'mods', root / 'profiles'
    if not mods.is_dir() or not profiles.is_dir():
        raise ValueError('Нужна портативная сборка с папками mods и profiles рядом с ModOrganizer.ini')
    mod_names = {p.name for p in mods.iterdir() if p.is_dir() and not p.is_symlink()}
    summaries = []
    for profile in sorted(profiles.iterdir(), key=lambda p: p.name.casefold()):
        if not profile.is_dir() or profile.is_symlink():
            continue
        modlist = profile / 'modlist.txt'
        if not modlist.is_file():
            continue
        lines = modlist.read_text(encoding='utf-8-sig', errors='replace').splitlines()
        enabled = [line[1:] for line in lines if line.startswith('+')]
        missing = [name for name in enabled if name not in mod_names]
        plugins = profile / 'plugins.txt'
        plugin_order = [line[1:] for line in
                        plugins.read_text(encoding='utf-8-sig', errors='replace').splitlines()
                        if line.startswith('*')] if plugins.is_file() else []
        summary = {'name': profile.name, 'enabled': len(enabled),
                   'plugins': len(plugin_order), 'missing': missing[:10]}
        if include_order:
            summary['modlist'] = str(modlist)
            summary['plugin_list'] = str(plugins) if plugins.is_file() else ''
            summary['enabled_mods'] = enabled[:2000]
            summary['plugin_order'] = plugin_order[:2000]
        summaries.append(summary)
    return {'path': str(root), 'mods': len(mod_names), 'profiles': summaries}


def link_instance(game, directory):
    summary = inspect_instance(directory)
    file = _link_file(game)
    paths.ensure(str(file.parent))
    paths.atomic_write(str(file), json.dumps({'path': summary['path']}, ensure_ascii=False))
    return summary


def linked_instance(game, include_order=False):
    try:
        with _link_file(game).open(encoding='utf-8') as file:
            path = json.load(file)['path']
        return inspect_instance(path, include_order)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def has_link(game):
    return linked_instance(game) is not None


def import_profile(game, directory, profile_name):
    """Stage folders from modlist.txt in reverse (MO2 high-to-low) order."""
    from gamesmith import managed_mods

    if not profile_name or profile_name in ('.', '..') or '/' in profile_name or '\\' in profile_name:
        raise ValueError('Некорректное имя профиля сборки')
    native_name = 'Сборка ' + profile_name
    if len(native_name) > 80:
        raise ValueError('Название профиля сборки слишком длинное')
    summary = inspect_instance(directory, include_order=True)
    root = Path(summary['path'])
    profile = root / 'profiles' / profile_name
    if not profile.is_dir() or profile.is_symlink():
        raise ValueError('Профиль сборки не найден')
    modlist = profile / 'modlist.txt'
    if not modlist.is_file():
        raise ValueError('У профиля нет modlist.txt')
    lines = modlist.read_text(encoding='utf-8-sig', errors='replace').splitlines()
    rows = [(line[1:].strip(), line[0] == '+') for line in lines if line and line[0] in '+-']
    if len(rows) > 2000:
        raise ValueError('В сборке слишком много модов для одного импорта')
    imported = []
    enabled = []
    missing = []
    for name, active in reversed(rows):
        folder = root / 'mods' / name
        if (not name or name in ('.', '..') or '/' in name or '\\' in name
                or not folder.is_dir() or folder.is_symlink()):
            missing.append(name)
            continue
        target = managed_mods.suggest_target(game, str(folder))
        try:
            row = managed_mods.import_directory(game, str(folder), name, target,
                                                skip_mo2_meta=True)
        except ValueError as fault:
            missing.append(f'{name}: {fault}')
            continue
        imported.append(row['id'])
        if active:
            enabled.append(row['id'])
    if not imported:
        raise ValueError('В профиле нет доступных папок модов')
    current = [row['id'] for row in managed_mods.list_mods(game)]
    order = [mid for mid in current if mid not in imported] + imported
    plugins = profile / 'plugins.txt'
    plugin_order = ([line[1:].strip() for line in
                     plugins.read_text(encoding='utf-8-sig', errors='replace').splitlines()
                     if line.startswith('*')] if plugins.is_file() else [])
    managed_mods.store_profile(game, native_name, order, enabled, plugin_order)
    link_instance(game, directory)
    return {'profile': native_name, 'imported': len(imported), 'enabled': len(enabled),
            'missing': missing, 'source': str(root)}
