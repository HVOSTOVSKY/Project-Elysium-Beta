"""Keep mod directories separate and assemble the active profile safely."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path

from ely.core.heavy import open_lock, try_lock

from gamesmith import net, paths

MAX_FILES = 5000
MAX_BYTES = 2 * 1024**3
ROOT_DLLS = {'winhttp.dll', 'version.dll', 'dxgi.dll', 'dinput8.dll', 'opengl32.dll',
             'winmm.dll', 'dsound.dll', 'xinput1_3.dll', 'xinput9_1_0.dll',
             'unityplayer.dll', 'gameassembly.dll', 'baselib.dll'}
DATA_ROOT_APPS = {'22320', '22330', '22370', '22380', '72850', '377160', '489830', '1716740'}


def _base(game):
    tag = hashlib.sha256(os.path.realpath(game['root']).encode('utf-8', 'surrogateescape')).hexdigest()[:20]
    return os.path.join(paths.data_dir(), 'managed_mods', tag)


def _registry(game):
    path = os.path.join(_base(game), 'registry.json')
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {'mods': {}}
    if not isinstance(data, dict) or not isinstance(data.get('mods'), dict):
        raise ValueError('Реестр модов повреждён')
    return data


@contextmanager
def _change(game):
    base = paths.ensure(_base(game))
    with open_lock(Path(base) / '.lock') as fh:
        try_lock(fh, wait=True)
        yield _registry(game)


def _save(game, registry):
    paths.atomic_write(os.path.join(_base(game), 'registry.json'),
                       json.dumps(registry, ensure_ascii=False, indent=2))


def _sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _target(game, rel):
    root = os.path.realpath(game['root'])
    dest = net.safe_join(root, rel)
    if not dest or not os.path.realpath(dest).startswith(root + os.sep):
        raise ValueError('Недопустимый путь мода: ' + rel)
    return dest


def list_mods(game):
    state = _registry(game)
    return [dict(state['mods'][mid], id=mid, priority=position)
            for position, mid in enumerate(_order(state))]


def _order(state):
    mods = state['mods']
    ordered = []
    seen = set()
    for mid in state.get('order', []):
        if mid in mods and mid not in seen:
            ordered.append(mid)
            seen.add(mid)
    return ordered + [mid for mid in mods if mid not in seen]


def conflicts(game):
    """Overlapping paths and occupied targets before a player enables mods."""
    state = _registry(game)
    deployed = state.get('deployed')
    if deployed is None:
        deployed = _winners(state, _order(state),
                            {mid: bool(entry['enabled']) for mid, entry in state['mods'].items()})
    claims = {}
    for mid in _order(state):
        for rel in state['mods'][mid]['files']:
            claims.setdefault(rel.casefold(), []).append((rel, mid))
    rows = []
    for matches in claims.values():
        rel = matches[0][0]
        dest = _target(game, rel)
        owned = deployed.get(rel)
        external = os.path.lexists(dest) and (
            not owned or os.path.islink(dest) or not os.path.isfile(dest)
            or _sha(dest) != owned['digest'])
        if len(matches) < 2 and not external:
            continue
        active = [mid for _rel, mid in matches if state['mods'][mid]['enabled']]
        rows.append({'path': rel, 'mods': [mid for _rel, mid in matches],
                     'winner': active[-1] if active else None,
                     'case_conflict': len({path for path, _mid in matches}) > 1,
                     'external': external})
    return sorted(rows, key=lambda row: row['path'].casefold())


def placement_issue(game, entry):
    if game['engine'] != 'unity':
        return ''
    misplaced = [rel for rel in entry.get('files', {})
                 if '/' not in rel.replace('\\', '/') and rel.lower().endswith('.dll')
                 and rel.lower() not in ROOT_DLLS]
    if not misplaced:
        return ''
    manual = [rel for rel in misplaced if os.path.isfile(
        os.path.join(game['root'], 'BepInEx', 'plugins', os.path.basename(rel)))]
    if manual:
        return ('Запись GameSmith указывает на DLL в корне игры, но BepInEx её там не загрузит. '
                'Рабочая копия уже лежит вручную в BepInEx/plugins; GameSmith не будет её удалять.')
    return ('DLL в корне игры BepInEx не загрузит: ' + ', '.join(misplaced[:5])
            + '. Импортируй отдельную DLL для BepInEx/plugins.')


def external_plugins(game):
    """Identify manually installed BepInEx plugins that must never be removed."""
    if game['engine'] != 'unity':
        return []
    from gamesmith.modloaders import installed

    root = os.path.realpath(game['root'])
    plugdir = os.path.join(root, 'BepInEx', 'plugins')
    if not os.path.isdir(plugdir):
        return []
    managed = {rel for entry in _registry(game)['mods'].values() if entry.get('enabled')
               for rel in entry['files']}
    loader = installed(root) or {}
    managed.update(loader.get('added') or [])
    found = []
    for folder, dirs, files in os.walk(plugdir, followlinks=False):
        dirs[:] = [name for name in dirs if not os.path.islink(os.path.join(folder, name))]
        for name in files:
            path = os.path.join(folder, name)
            if not name.lower().endswith('.dll') or os.path.islink(path):
                continue
            rel = os.path.relpath(path, root).replace(os.sep, '/')
            if rel not in managed:
                found.append(rel)
    return sorted(found)[:100]


def import_dll(game, source, name):

    if game['engine'] != 'unity' or game.get('run') == 'native':
        raise ValueError('Отдельные DLL поддерживаются для Unity через Proton и BepInEx')
    if game.get('online') or game.get('anticheat'):
        raise ValueError('Моды недоступны для сетевой игры или игры с античитом')
    source = os.path.abspath(source)
    filename = os.path.basename(source)
    if (not filename.lower().endswith('.dll') or filename != paths.safe_name(filename)
            or not os.path.isfile(source) or os.path.islink(source)):
        raise ValueError('Выбери обычный файл Windows DLL')
    if not 2 <= os.path.getsize(source) <= 200 * 1024**2:
        raise ValueError('DLL пустая или слишком велика')
    with open(source, 'rb') as fh:
        if fh.read(2) != b'MZ':
            raise ValueError('Файл не похож на Windows DLL')
    rel = 'BepInEx/plugins/' + filename
    target = _target(game, rel)
    if os.path.lexists(target):
        if os.path.isfile(target) and _sha(target) == _sha(source):
            raise ValueError('Этот мод уже лежит в BepInEx/plugins вручную')
        raise ValueError('Путь плагина уже занят: ' + rel)
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, 'plugin.zip')
        with zipfile.ZipFile(archive, 'w') as z:
            z.write(source, rel)
        result = import_archive(game, archive, name)
    with _change(game) as state:
        state['mods'][result['id']]['requires_loader'] = True
        _save(game, state)
        return dict(state['mods'][result['id']], id=result['id'])


def active_scripts(game):
    state = _registry(game)
    return [state['mods'][mid]['script_rel'] for mid in _order(state)
            if state['mods'][mid].get('enabled') and state['mods'][mid].get('script_rel')]


def preview(game, mid):
    entry = _registry(game)['mods'].get(mid)
    if not entry or not entry.get('script_rel'):
        return ''
    rel = ('www/' if game['engine'] == 'rpgmaker-mv' else '') + entry['script_rel']
    path = net.safe_join(os.path.join(_base(game), mid), rel)
    if not path or os.path.getsize(path) > 32_000:
        raise ValueError('Исходник мода недоступен для просмотра')
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def create_script(game, name, code):
    """Save Eliza's JavaScript draft for the player to enable in the mod manager."""
    if game.get('online') or game.get('anticheat') or game['engine'] not in ('rpgmaker-mv', 'rpgmaker-mz'):
        raise ValueError('JS-моды поддерживаются только для одиночных RPG Maker MV/MZ')
    raw = code.encode('utf-8')
    if not raw or len(raw) > 32_000 or b'\x00' in raw:
        raise ValueError('Исходник JS-мода должен быть от 1 до 32 000 байт')
    checker = shutil.which('node')
    if checker:
        for attempt in range(2):
            try:
                check = subprocess.run([checker, '--check', '-'], input=code, text=True,
                                       capture_output=True, timeout=5)
                break
            except subprocess.TimeoutExpired:
                if attempt:
                    raise ValueError('JavaScript syntax check timed out twice. '
                                     'No mod was saved. Try again later.') from None
        if check.returncode:
            raise ValueError('Ошибка синтаксиса JS-мода: ' + check.stderr.strip()[:300])
    safe = paths.safe_name(name, 70)
    rel = f'gamesmith.mods/{safe}.js'
    game_rel = ('www/' if game['engine'] == 'rpgmaker-mv' else '') + rel
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, 'mod.zip')
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr(game_rel, raw)
        result = import_archive(game, archive, name)
    with _change(game) as state:
        state['mods'][result['id']]['script_rel'] = rel
        state['mods'][result['id']]['generated'] = True
        state['mods'][result['id']]['syntax_checked'] = bool(checker)
        _save(game, state)
        return dict(state['mods'][result['id']], id=result['id'])


def import_archive(game, archive, name):
    name = ' '.join(str(name).split())
    if not 2 <= len(name) <= 100:
        raise ValueError('Название мода — от 2 до 100 символов')
    if not zipfile.is_zipfile(archive):
        raise ValueError('Нужен архив ZIP')
    mid = _sha(archive)[:16]
    with _change(game) as state:
        base = _base(game)
        with zipfile.ZipFile(archive) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            if not infos or len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_BYTES:
                raise ValueError('Архив пуст или слишком велик')
            bare = infos[0].filename.replace('\\', '/') if len(infos) == 1 else ''
            plugin_dll = (game['engine'] == 'unity' and game.get('run') != 'native'
                          and '/' not in bare and bare.lower().endswith('.dll')
                          and bare.lower() not in ROOT_DLLS)
            if plugin_dll and mid in state['mods'] and placement_issue(game, state['mods'][mid]):
                mid = hashlib.sha256((mid + ':bepinex-plugin-v1').encode()).hexdigest()[:16]
            if mid in state['mods']:
                return dict(state['mods'][mid], id=mid)
            with tempfile.TemporaryDirectory(dir=base, prefix='.import-') as tmp:
                files = {}
                for info in infos:
                    rel = info.filename.replace('\\', '/')
                    if plugin_dll:
                        rel = 'BepInEx/plugins/' + rel
                    _target(game, rel)
                    if stat.S_IFMT(info.external_attr >> 16) == stat.S_IFLNK:
                        raise ValueError('Символические ссылки в моде не поддерживаются')
                    if rel in files:
                        raise ValueError('В архиве повторяется путь: ' + rel)
                    dest = net.safe_join(tmp, rel)
                    if not dest:
                        raise ValueError('Недопустимый путь мода: ' + rel)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    with z.open(info) as src, open(dest, 'wb') as out:
                        shutil.copyfileobj(src, out)
                    files[rel] = _sha(dest)
                os.rename(tmp, os.path.join(base, mid))
        entry = {'name': name, 'files': files, 'enabled': False}
        if plugin_dll:
            entry['requires_loader'] = True
        state['mods'][mid] = entry
        state['order'] = _order(state)
        _save(game, state)
        return dict(entry, id=mid)


def import_tree(game, tree, name, seed, requires_loader=False):
    """Store a game-ready mod directory as a single entry."""
    name = ' '.join(str(name).split())
    if not 2 <= len(name) <= 100:
        raise ValueError('Название мода — от 2 до 100 символов')
    base = os.path.realpath(_base(game))
    tree = os.path.realpath(tree)
    if os.path.dirname(tree) != base:
        raise ValueError('Дерево мода должно лежать в хранилище модов игры')
    files, total = {}, 0
    for folder, dirs, names in os.walk(tree, followlinks=False):
        for entry in dirs + names:
            if os.path.islink(os.path.join(folder, entry)):
                raise ValueError('Символические ссылки в моде не поддерживаются')
        for filename in names:
            path = os.path.join(folder, filename)
            rel = os.path.relpath(path, tree).replace(os.sep, '/')
            _target(game, rel)
            total += os.path.getsize(path)
            if len(files) >= MAX_FILES or total > MAX_BYTES:
                raise ValueError('Мод слишком велик')
            files[rel] = _sha(path)
    if not files:
        raise ValueError('В моде нет файлов для игры')
    mid = hashlib.sha256((seed + json.dumps(files, sort_keys=True)).encode()).hexdigest()[:16]
    with _change(game) as state:
        if mid in state['mods']:
            shutil.rmtree(tree)
            return dict(state['mods'][mid], id=mid)
        os.rename(tree, os.path.join(base, mid))
        entry = {'name': name, 'files': files, 'enabled': False}
        if requires_loader:
            entry['requires_loader'] = True
        state['mods'][mid] = entry
        state['order'] = _order(state)
        _save(game, state)
        return dict(entry, id=mid)


def import_directory(game, directory, name, target_subdir='', skip_mo2_meta=False):
    """Reference an existing mod folder without moving or changing it."""
    name = ' '.join(str(name).split())
    if not 2 <= len(name) <= 100:
        raise ValueError('Название мода — от 2 до 100 символов')
    source = os.path.realpath(os.path.expanduser(directory))
    if not os.path.isdir(source) or os.path.islink(source):
        raise ValueError('Выбери обычную папку мода')
    root = os.path.realpath(game['root'])
    if source == root or source.startswith(root + os.sep):
        raise ValueError('Папка мода должна находиться вне игры')
    target_subdir = target_subdir.strip().strip('/')
    if target_subdir:
        _target(game, target_subdir + '/check')
    files = {}
    source_files = {}
    total = 0
    for folder, dirs, names in os.walk(source, followlinks=False):
        if skip_mo2_meta and folder == source:
            dirs[:] = [dirname for dirname in dirs if dirname.casefold() != 'fomod']
        for dirname in dirs:
            if os.path.islink(os.path.join(folder, dirname)):
                raise ValueError('Символические ссылки в моде не поддерживаются')
        for filename in names:
            if skip_mo2_meta and folder == source and filename.casefold() == 'meta.ini':
                continue
            path = os.path.join(folder, filename)
            if os.path.islink(path) or not os.path.isfile(path):
                raise ValueError('Нужны обычные файлы без символических ссылок')
            source_rel = os.path.relpath(path, source).replace(os.sep, '/')
            rel = target_subdir + '/' + source_rel if target_subdir else source_rel
            _target(game, rel)
            total += os.path.getsize(path)
            if len(files) >= MAX_FILES or total > MAX_BYTES:
                raise ValueError('Папка мода слишком велика')
            files[rel] = _sha(path)
            source_files[rel] = source_rel
    if not files:
        raise ValueError('Папка мода пуста')
    mid = hashlib.sha256((source + json.dumps(files, sort_keys=True)).encode()).hexdigest()[:16]
    with _change(game) as state:
        if mid in state['mods']:
            return dict(state['mods'][mid], id=mid)
        entry = {'name': name, 'files': files, 'enabled': False, 'source': source,
                 'source_files': source_files, 'target_subdir': target_subdir}
        state['mods'][mid] = entry
        state['order'] = _order(state)
        _save(game, state)
        return dict(entry, id=mid)


def suggest_target(game, directory):
    """MO2 data-root mods for Bethesda normally belong inside the game's Data."""
    if str(game.get('steam_appid') or '') in DATA_ROOT_APPS and not os.path.isdir(
            os.path.join(directory, 'Data')):
        return 'Data'
    return ''


def _not_playing(game):
    from gamesmith.procwatch import snapshot
    if snapshot([game]).get(game['root']):
        raise ValueError('Закрой игру перед изменением модов')


def enable(game, mid):
    if game.get('online') or game.get('anticheat'):
        raise ValueError('Моды через GameSmith недоступны для сетевой игры или игры с античитом')
    _not_playing(game)
    with _change(game) as state:
        entry = state['mods'].get(mid)
        if entry is None:
            raise ValueError('Мод не найден')
        if entry['enabled']:
            return
        issue = placement_issue(game, entry)
        if issue:
            raise ValueError(issue)
        if entry.get('requires_loader'):
            from gamesmith.modloaders import status
            if status(game)['phase'] not in ('installed', 'started'):
                raise ValueError('Сначала установи BepInEx в карточке игры')
        _reconcile(game, state, enabled={mid: True})


def disable(game, mid):
    _not_playing(game)
    with _change(game) as state:
        entry = state['mods'].get(mid)
        if entry is None:
            raise ValueError('Мод не найден')
        if not entry['enabled']:
            return
        _reconcile(game, state, enabled={mid: False})


def reorder(game, ids):
    """Set low-to-high file priority; never overwrite a player-edited file."""
    _not_playing(game)
    with _change(game) as state:
        if len(ids) != len(state['mods']) or set(ids) != set(state['mods']):
            raise ValueError('Укажи каждый мод ровно один раз')
        if len(ids) != len(set(ids)):
            raise ValueError('Порядок содержит повторения')
        if ids != _order(state):
            _reconcile(game, state, order=ids)


def profiles(game):
    return sorted(_registry(game).get('profiles', {}), key=str.casefold)


def active_profile(game):
    return _registry(game).get('active_profile', '')


def save_profile(game, name):
    name = ' '.join(str(name).split())
    if not 2 <= len(name) <= 80 or '/' in name or '\\' in name:
        raise ValueError('Название профиля — от 2 до 80 символов без слешей')
    with _change(game) as state:
        state.setdefault('profiles', {})[name] = {
            'order': _order(state),
            'enabled': [mid for mid in _order(state) if state['mods'][mid]['enabled']],
        }
        state['active_profile'] = name
        _save(game, state)


def store_profile(game, name, order, enabled, plugin_order=None):
    """Store an imported collection for review without deploying its files."""
    name = ' '.join(str(name).split())
    if not 2 <= len(name) <= 80 or '/' in name or '\\' in name:
        raise ValueError('Название профиля — от 2 до 80 символов без слешей')
    with _change(game) as state:
        if len(order) != len(state['mods']) or set(order) != set(state['mods']):
            raise ValueError('Профиль должен содержать все подготовленные моды')
        if not set(enabled) <= set(order):
            raise ValueError('Профиль включает неизвестный мод')
        state.setdefault('profiles', {})[name] = {
            'order': list(order), 'enabled': list(enabled),
            'plugin_order': list(plugin_order or []),
        }
        _save(game, state)


def apply_profile(game, name):
    if game.get('online') or game.get('anticheat'):
        raise ValueError('Моды через GameSmith недоступны для сетевой игры или игры с античитом')
    _not_playing(game)
    with _change(game) as state:
        profile = state.get('profiles', {}).get(name)
        if not isinstance(profile, dict):
            raise ValueError('Профиль модов не найден')
        order = [mid for mid in profile.get('order', []) if mid in state['mods']]
        order += [mid for mid in _order(state) if mid not in order]
        enabled = {mid: mid in profile.get('enabled', []) for mid in state['mods']}
        _reconcile(game, state, order=order, enabled=enabled, profile=name)


def _winners(state, order, enabled):
    chosen = {}
    folded = {}
    for mid in order:
        if not enabled[mid]:
            continue
        for rel, digest in state['mods'][mid]['files'].items():
            key = rel.casefold()
            if key in folded and folded[key] != rel:
                raise ValueError('Моды используют разный регистр одного пути: '
                                 + folded[key] + ' / ' + rel)
            folded[key] = rel
            chosen[rel] = {'id': mid, 'digest': digest}
    return chosen


def _source(game, state, mid, rel):
    entry = state['mods'][mid]
    base = entry.get('source') or os.path.join(_base(game), mid)
    return net.safe_join(base, entry.get('source_files', {}).get(rel, rel))


def _reconcile(game, state, *, enabled=None, order=None, profile=''):
    """Swap changed winners as one rollbackable operation; keep unknown files."""
    order = order if order is not None else _order(state)
    current_enabled = {mid: bool(entry['enabled']) for mid, entry in state['mods'].items()}
    current = state.get('deployed')
    if current is None:
        current = _winners(state, _order(state), current_enabled)
    next_enabled = dict(current_enabled)
    next_enabled.update(enabled or {})
    desired = _winners(state, order, next_enabled)
    if {rel: value for rel, value in current.items() if rel.lower().endswith(('.esm', '.esp', '.esl'))} != \
            {rel: value for rel, value in desired.items() if rel.lower().endswith(('.esm', '.esp', '.esl'))}:
        from gamesmith import plugin_order
        plugin_order.validate_candidate(game, state, order, next_enabled)
    for mid, active in next_enabled.items():
        if not active or current_enabled[mid]:
            continue
        for rel, digest in state['mods'][mid]['files'].items():
            source = _source(game, state, mid, rel)
            if not source or os.path.islink(source) or not os.path.isfile(source) or _sha(source) != digest:
                raise ValueError('Файл мода изменён после импорта: ' + rel)
    changed = [rel for rel in current.keys() | desired.keys()
               if current.get(rel) != desired.get(rel)]
    for rel in changed:
        dest = _target(game, rel)
        old = current.get(rel)
        if old:
            if os.path.islink(dest) or not os.path.isfile(dest) or _sha(dest) != old['digest']:
                raise ValueError('Файл мода изменён или пропал; сохранил его: ' + rel)
        elif os.path.lexists(dest):
            raise ValueError('Путь уже занят другим файлом или модом: ' + rel)
        new = desired.get(rel)
        if new:
            source = _source(game, state, new['id'], rel)
            if not source or os.path.islink(source) or not os.path.isfile(source) or _sha(source) != new['digest']:
                raise ValueError('Файл мода изменён после импорта: ' + rel)
    with tempfile.TemporaryDirectory(dir=_base(game), prefix='.deploy-') as backup:
        touched = []
        try:
            for position, rel in enumerate(changed):
                dest = _target(game, rel)
                old = current.get(rel)
                if old:
                    shutil.copy2(dest, os.path.join(backup, str(position)))
                touched.append((dest, os.path.join(backup, str(position)) if old else None))
                new = desired.get(rel)
                if new:
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    shutil.copy2(_source(game, state, new['id'], rel), dest)
                else:
                    os.remove(dest)
            previous = (state.get('order'), state.get('deployed'), state.get('active_profile'),
                        {mid: state['mods'][mid]['enabled'] for mid in (enabled or {})})
            state['order'] = list(order)
            state['deployed'] = desired
            state['active_profile'] = profile
            for mid, value in (enabled or {}).items():
                state['mods'][mid]['enabled'] = value
            try:
                _save(game, state)
            except Exception:
                state['order'], state['deployed'], state['active_profile'] = previous[:3]
                for mid, value in previous[3].items():
                    state['mods'][mid]['enabled'] = value
                raise
        except Exception:
            for dest, old in reversed(touched):
                if old:
                    shutil.copy2(old, dest)
                elif os.path.isfile(dest):
                    os.remove(dest)
            raise
