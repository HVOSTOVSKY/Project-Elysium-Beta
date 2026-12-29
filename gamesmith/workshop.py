"""Game selection and mod project metadata."""
import hashlib
import json
import os
import uuid

from gamesmith import paths

RPGM = ('rpgmaker-mv', 'rpgmaker-mz')
KINDS = {'switch_on', 'switch_off', 'variable_set', 'variable_add', 'item_add', 'gold_add'}


def resolve(query):
    from gamesmith import library
    name = query.strip().casefold()
    if not name:
        raise ValueError('Укажи название игры')
    every = library.available(library.load())
    by_root = [g for g in every if g['root'] == query.strip()]
    if not by_root and query.strip().startswith('/'):
        parent = query.strip().rstrip('/') + '/'
        by_root = [g for g in every if g['root'].startswith(parent)]
    games = by_root or [g for g in every if name in g['name'].casefold()]
    exact = by_root or [g for g in games if g['name'].casefold() == name]
    if len(exact) == 1:
        chosen = exact[0]
    elif len(games) == 1:
        chosen = games[0]
    elif not games:
        raise ValueError('Игра не найдена в установленной библиотеке GameSmith')
    else:
        raise ValueError('Несколько игр подходят: ' + ', '.join(g['name'] for g in games[:8]))
    if chosen['engine'] != 'unknown':
        return chosen
    from gamesmith.detect import detect
    fresh = detect(chosen['root'])
    for key in ('name', 'source', 'steam_appid', 'protondb', 'online', 'multiplayer', 'anticheat'):
        if key in chosen:
            fresh[key] = chosen[key]
    if chosen.get('run') == 'steam':
        fresh['run'] = 'steam'
    return fresh


def _file(root):
    tag = hashlib.sha256(os.path.realpath(root).encode('utf-8', 'surrogateescape')).hexdigest()[:20]
    return os.path.join(paths.config_dir(), 'actions', tag + '.json')


def actions(game):
    root = game['root'] if isinstance(game, dict) else game
    try:
        with open(_file(root), encoding='utf-8') as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return []
    if not isinstance(data, list) or any(not isinstance(a, dict) or a.get('kind') not in KINDS
                                         or not isinstance(a.get('label'), str) for a in data):
        raise ValueError('Хранилище игровых действий повреждено')
    return data


def sync_index(root):
    """Refresh controls in the cached index at startup."""
    from gamesmith import library, rpgm_index
    stored = actions(root)
    path = library.index_path(root)
    if not stored and not os.path.isfile(path):
        return None
    rebuilt = False
    changed = False
    try:
        with open(path, encoding='utf-8') as fh:
            index = json.load(fh)
        changed = index.get('source_fingerprint') != rpgm_index.fingerprint(root)
    except (OSError, ValueError):
        rebuilt = True
    if rebuilt or changed:
        index = rpgm_index.build_index(root)
    approved = [a for a in stored if a.get('source_fingerprint') == index['source_fingerprint']
                or _same_target(a, index)]
    if rebuilt or changed or index.get('actions') != approved:
        index['actions'] = approved
        paths.atomic_write(path, json.dumps(index, ensure_ascii=False))
    return path


def _same_target(action, index):
    kind, target = action.get('kind'), action.get('target')
    if kind == 'gold_add':
        return True
    key = ('switches' if kind.startswith('switch') else
           'variables' if kind.startswith('variable') else 'items')
    row = next((r for r in index[key] if r['id'] == target and
                (key != 'items' or r.get('k') == 'i')), None)
    return bool(row and action.get('target_name') and
                action['target_name'] == (row.get('n') or row.get('ctx') or '')[:100])


def inspect(game):
    """Game layout and the verified RPG Maker fields Eliza can work from."""
    from gamesmith import mod_analysis

    result = {'name': game['name'], 'engine': game['engine'],
              'modding': mod_analysis.inspect(game)}
    if game['engine'] not in RPGM:
        if game['engine'] in ('unity', 'unreal'):
            result['loader'] = result['modding']['loader']
        result['exes'] = (game.get('exes') or [])[:10]
        return result
    from gamesmith.rpgm_index import ProtectedData, build_index
    try:
        path = sync_index(game['root'])
        if path:
            with open(path, encoding='utf-8') as fh:
                index = json.load(fh)
        else:
            index = build_index(game['root'])
    except ProtectedData:
        result['protected'] = True
        result['message'] = 'Данные игры зашифрованы; статический разбор недоступен.'
        return result
    result['stats'] = index['stats']
    for key in ('switches', 'variables', 'items'):
        result[key] = sorted(index[key], key=lambda row: -row.get('score', 0))[:40]
    result['actions'] = index['actions']
    return result


def add_action(game, label, kind, target, value):
    if game.get('online') or game.get('anticheat'):
        raise ValueError('Для сетевой игры или игры с античитом новые читы недоступны')
    if game['engine'] not in RPGM:
        raise ValueError('Готовые действия F10 пока поддерживают RPG Maker MV/MZ')
    if kind not in KINDS:
        raise ValueError('Неизвестный тип игрового действия')
    label = ' '.join(str(label).split())
    if not 3 <= len(label) <= 60:
        raise ValueError('Название действия — от 3 до 60 символов')
    from gamesmith import library, rpgm_index
    try:
        index = rpgm_index.build_index(game['root'])
    except rpgm_index.ProtectedData as fault:
        raise ValueError('Данные игры зашифрованы; проверь их в работающей игре') from fault
    group = ('switches' if kind.startswith('switch') else
             'variables' if kind.startswith('variable') else
             'items' if kind == 'item_add' else None)
    candidates = [row for row in index[group] if row.get('k') == 'i'] if kind == 'item_add' else index[group] if group else []
    match = next((row for row in candidates if type(target) is int and row['id'] == target), None)
    if group:
        if match is None:
            raise ValueError({'switches': 'Нет такого переключателя',
                              'variables': 'Нет такой переменной',
                              'items': 'Нет такого предмета'}[group])
    elif target not in (None, 0):
        raise ValueError('Для золота не нужен номер цели')
    if kind.startswith('switch'):
        if value is not None:
            raise ValueError('Переключателю не нужно числовое значение')
    elif type(value) is not int or not (-1_000_000 <= value <= 1_000_000):
        raise ValueError('Число должно быть целым и не больше миллиона по модулю')
    elif kind in ('item_add', 'gold_add') and value <= 0:
        raise ValueError('Добавляемое количество должно быть положительным')
    old = actions(game)
    if len(old) >= 64 or any(a['label'].casefold() == label.casefold() for a in old):
        raise ValueError('Название уже занято или достигнут предел в 64 действия')
    action = {'id': uuid.uuid4().hex[:12], 'label': label, 'kind': kind,
              'target': target, 'value': value,
              'target_name': (match.get('n') or match.get('ctx') or '')[:100] if match else '',
              'source_fingerprint': index['source_fingerprint']}
    updated = old + [action]
    paths.atomic_write(_file(game['root']), json.dumps(updated, ensure_ascii=False))
    index['actions'] = updated
    paths.atomic_write(library.index_path(game['root']), json.dumps(index, ensure_ascii=False))
    return action
