"""gamecfg."""
import os

from gamesmith import detect as D
from gamesmith import library as L
from gamesmith import nwjs
from gamesmith import tuning as T
from gamesmith.play import CHEAT_ENGINES, MOD_ENGINES, RPGM, gameplay_locked

LOADER_PHASE = {
    'missing': 'Загрузчик ещё не установлен.',
    'broken': 'Загрузчик установлен не полностью: нужных файлов нет.',
    'installed': 'Файлы на месте; первый запуск ещё не подтверждён.',
    'started': 'Загрузчик запускался в этой игре.',
    'degraded': 'UnityExplorer загрузился, но не смог создать меню в этой версии Unity.',
    'unmanaged': 'В папке есть сторонний загрузчик, не установленный GameSmith.',
}


def _entry(lib, root):
    return lib['games'].setdefault(root, {})


def _cheats(game, own):
    """Return the add-on label, availability and explanation."""
    eng = game['engine']
    on = own.get('cheats') is True
    if gameplay_locked(game):
        return {'label': 'Игровые дополнения', 'on': False, 'enabled': False,
                'note': 'Сетевая игра или античит: дополнения GameSmith выключены.'}
    if eng in CHEAT_ENGINES:
        eligible = not game.get("protected") and (eng != "godot" or str(game.get("godot_version")).startswith("4."))
        return {"label": "Игровое меню · F10", "on": eligible and on, "enabled": eligible,
                "note": ("Включите меню перед запуском. Отключите и запустите снова для отката."
                         if eligible else "Нужна открытая одиночная игра и поддерживаемая версия движка.")}
    if eng in MOD_ENGINES:
        from gamesmith import modloaders as ML
        kind = f'Unity · {ML.unity_kind(game["root"]).upper()}' if eng == 'unity' else 'UE4SS'
        if game.get('run') == D.NATIVE:
            return {'label': f'Загрузчик модов ({kind})', 'on': on, 'enabled': False,
                    'note': 'Нативная Linux-сборка: моды зависят от самой игры.'}
        return {'label': f'Загрузчик модов ({kind})', 'on': on, 'enabled': True,
                'note': 'Ставится перед запуском, если включён; выключенный — убирается.'}
    return {'label':'Моды', 'on':False, 'enabled':False, 'note':'Нет загрузчика для движка.'}


def _choices(game, cfg):
    from gamesmith import steam as ST
    wine = game.get('run') == D.WINE
    out = []
    if game['engine'] in RPGM:
        out.append({'key': 'nwjs', 'label': 'Сборка NW.js', 'current': cfg.get('nwjs'),
                    'options': [{'value': None, 'label': 'самая новая' if nwjs.builds() else 'свежая (скачается сама)'}]
                    + [{'value': b['version'], 'label': b['version'] + (' (с отладкой)' if b['sdk'] else '')}
                       for b in nwjs.builds()]})
    if wine:
        out.append({'key': 'proton', 'label': 'Версия Proton', 'current': cfg.get('proton'),
                    'options': [{'value': None, 'label': 'выбрать автоматически'}]
                    + [{'value': b['path'], 'label': b['name']} for b in ST.proton_builds()]})
        if game.get('exes'):
            out.append({'key': 'exe', 'label': 'Какой файл запускать', 'current': cfg.get('exe'),
                        'options': [{'value': None, 'label': 'автоматически'}]
                        + [{'value': e, 'label': e} for e in game['exes']]})
    return out


CHOICE_LABEL = {'dx11': 'DirectX 11', 'dx12': 'DirectX 12', 'vulkan': 'Vulkan', 'off': 'выкл',
                'afmf': 'AFMF', 'mako': 'MAKO', 'lsfg': 'lsfg-vk', '2': '×2', '3': '×3', '4': '×4',
                'own': 'свой конфиг', 'cas': 'резкость', 'cas_smaa': 'резкость + SMAA', 'vivid': 'резкость + цвет'}


def _gfx_ctx(game, lib, sysinfo=None):
    from gamesmith import graphics as G
    from gamesmith import sysprobe
    root = game['root']
    sysinfo = sysinfo if sysinfo is not None else sysprobe.probe()
    recipe = T.make_recipe(game, sysinfo, (lib['games'].get(root) or {}).get('ov') or {},
                           proton=L.cfg_for(lib, root).get('proton'))
    if recipe.steam is not None:
        path = (G.build_for_tool(recipe.steam.get('tool') or '') or {}).get('path')
    else:
        path = L.cfg_for(lib, root).get('proton') or recipe.env.get('PROTONPATH')
    return G.context(game, sysinfo, path)


def graphics(game, lib, sysinfo=None):

    from gamesmith import graphics as G
    ov = (lib['games'].get(game['root']) or {}).get('ov') or {}
    out = []
    for f in G.features(_gfx_ctx(game, lib, sysinfo)):
        if f['kind'] == 'bool':
            auto = 'вкл' if f['auto'] else 'выкл'
            labels = [f'авто ({auto})', 'вкл', 'выкл']
        else:
            auto = CHOICE_LABEL.get(f['auto'], 'как в игре') if f['auto'] else 'как в игре'
            labels = [f'авто ({auto})'] + [CHOICE_LABEL.get(o, o) for o in f['options'][1:]]
        note = ' '.join(x for x in (f['why'], f['note'] and f'({f["note"]})') if x)
        out.append({'key': 'gfx:' + f['key'], 'label': f['label'], 'note': note, 'enabled': f['enabled'],
                    'current': ov.get(f['key']),
                    'options': [{'value': v, 'label': lab} for v, lab in zip(f['options'], labels)]})
    return out


def options(game, lib=None):
    """Collect settings shown on the game card."""
    lib = lib if lib is not None else L.load()
    root = game['root']
    entry = lib['games'].get(root) or {}
    own, ov = entry.get('cfg') or {}, entry.get('ov') or {}
    cfg = L.cfg_for(lib, root)
    out = {
        'cheats': _cheats(game, own),
        'keep_eliza': bool(own.get('keep_eliza')),
        'overrides': [],
        'graphics': graphics(game, lib),
        'choices': _choices(game, cfg),
        'loader': None,
        'index': None,
        'steam_changed': False,
        'running': running(game),
    }
    moved = {g['key'][4:] for g in out['graphics']}
    out['overrides'] = [{'key': k, 'label': text, 'value': ov.get(k)} for k, text in T.OVERRIDE_LABELS.items()
                        if k not in moved]
    if game['engine'] in MOD_ENGINES and not gameplay_locked(game) and game.get('run') != D.NATIVE:
        from gamesmith import modloaders as ML
        state = ML.status(game)
        from gamesmith.play import LOADER_SIZE
        kind = 'unreal' if game['engine'] == 'unreal' else ML.unity_kind(root)
        out['loader'] = {'phase': state['phase'], 'note': LOADER_PHASE.get(state['phase'], ''),
                         'download': LOADER_SIZE.get(kind, ''),
                         'hotkeys': f"{state['name']}: {state['hotkeys']}" if state.get('name') else '',
                         'installed': bool(ML.installed(root))}
    if game['engine'] in RPGM and not gameplay_locked(game):
        out['index'] = {'ready':L.has_index(root),'protected':bool(game.get('protected')), 'note':'RPG Maker'}
    if game.get('steam_appid'):
        from gamesmith import steamcfg as SC
        try:
            cur, _tool = SC.read_game(game['steam_appid'])
            out['steam_changed'] = SC.MARK in (cur or '')
        except Exception:     # noqa: BLE001 - Malformed VDF must not prevent the card from loading
            out['steam_changed'] = False
    return out


def set_value(game, key, value, lib=None):
    """Save the player's selection for the launcher or overlay."""
    lib = lib if lib is not None else L.load()
    root = game['root']
    if key == 'cheats':
        if type(value) is not bool:
            raise ValueError('Ожидается логический переключатель.')
        if not _cheats(game, (_entry(lib, root).get('cfg') or {}))['enabled']:
            raise ValueError('Для этой игры дополнения недоступны.')
        L.set_cfg(lib, root, 'cheats', bool(value))
    elif key == 'keep_eliza':
        L.set_cfg(lib, root, 'keep_eliza', bool(value))
    elif key.startswith('ov:') and key[3:] in T.OVERRIDE_LABELS:
        ov = _entry(lib, root).setdefault('ov', {})
        if value is None:
            ov.pop(key[3:], None)
        else:
            ov[key[3:]] = bool(value)
    elif key.startswith('gfx:'):
        from gamesmith import graphics as G
        name = key[4:]
        value = G.validate(G.features(_gfx_ctx(game, lib)), name, value)
        ov = _entry(lib, root).setdefault('ov', {})
        if value is None:
            ov.pop(name, None)
        else:
            ov[name] = value
    elif key in ('nwjs', 'proton', 'exe'):
        allowed = {o['value'] for c in _choices(game, L.cfg_for(lib, root)) if c['key'] == key
                   for o in c['options']}
        if value not in allowed:
            raise ValueError('Такого варианта нет.')
        L.set_cfg(lib, root, key, value)
    else:
        raise ValueError('Неизвестная настройка.')
    L.save(lib)
    return options(game, lib)


def write_index(root, out_path):
    """Share RPG Maker analysis between background jobs and game cards."""
    import json

    from gamesmith import paths
    from gamesmith import rpgm_index as IDX
    idx = IDX.build_index(root)
    paths.atomic_write(out_path, json.dumps(idx, ensure_ascii=False, separators=(',', ':')))
    return idx['stats']


def running(game):
    from gamesmith import procwatch as PW
    try:
        return sorted(PW.snapshot([game]).get(game['root'], []))
    except OSError:
        return []


def act(game, op, lib=None, say=None):
    """Run a game card action and describe its outcome."""
    lib = lib if lib is not None else L.load()
    root = game['root']
    say = say or (lambda _t: None)
    if op == 'stop':
        from gamesmith import procwatch as PW
        pids = running(game)
        if not pids:
            return 'Игра не запущена.'
        left = PW.stop(pids)
        return f"«{game['name']}» закрыта." if not left else f'{left} процессов не закрылись даже принудительно.'
    if op == 'forget':
        lib['games'].pop(root, None)
        L.save(lib)
        return f"«{game['name']}» убрана из библиотеки. Файлы игры не тронуты."
    if op == 'log':
        from gamesmith import runners as R
        from gamesmith.sessions import latest_log
        path = latest_log(root) or R.log_path(game)
        if not os.path.isfile(path):
            raise ValueError('Эта игра ещё не запускалась — лога нет.')
        return path
    if op == "revert_patch" and game["engine"] in CHEAT_ENGINES:
        from gamesmith import patcher
        if running(game) or not patcher.is_patched(root):
            raise ValueError("Закройте игру и выберите установленное меню.")
        patcher.revert(root)
        L.set_cfg(lib, root, "cheats", False)
        L.save(lib)
        return "Меню GameSmith снято."
    if gameplay_locked(game):
        raise ValueError('Сетевая игра или античит: дополнения GameSmith выключены.')
    if running(game) and op in ('loader_install', 'loader_remove', 'revert_patch'):
        raise ValueError('Сначала закрой игру: её файлы сейчас заняты.')
    if op == 'loader_install':
        from gamesmith import modloaders as ML
        if game['engine'] not in MOD_ENGINES:
            raise ValueError('Загрузчик модов — только для Unity и Unreal.')
        fn = ML.install_ue4ss if game['engine'] == 'unreal' else ML.install_unity
        _env, notes = fn(game, say)
        if ML.status(game)['phase'] not in ('installed', 'started'):
            raise RuntimeError('Файлы загрузчика неполные; установка не подтверждена.')
        L.set_cfg(lib, root, 'cheats', True)
        L.save(lib)
        return '; '.join(notes) or 'Загрузчик установлен.'
    if op == 'loader_remove':
        from gamesmith import modloaders as ML
        notes = ML.uninstall(root)
        return notes[0] if notes else 'Загрузчик модов не ставился — убирать нечего.'
    if op == 'restore_steam':
        from gamesmith import steamcfg as SC
        if not game.get('steam_appid'):
            raise ValueError('Это не игра Steam.')
        if SC.steam_running():
            raise ValueError('Закрой Steam — иначе он перезапишет правку при выходе.')
        return ('Параметры запуска в Steam возвращены как были.' if SC.restore_game(game['steam_appid'])
                else 'Лаунчер эти параметры не менял — возвращать нечего.')
    if op == 'index':
        if game['engine'] not in RPGM:
            raise ValueError('Разбор — только для RPG Maker.')
        if game.get('protected'):
            raise ValueError('Нужен открытый проект RPG Maker.')
        stats = write_index(root, L.index_path(root))
        return f'Игра разобрана. Индекс RPG Maker сохранён. {stats}'
    raise ValueError('Неизвестное действие.')
