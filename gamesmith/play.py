"""Game launch preparation and runtime selection."""

from gamesmith import detect as D
from gamesmith import library as L
from gamesmith import nwjs
from gamesmith import runners as R
from gamesmith import tuning as T

RPGM = ('rpgmaker-mv', 'rpgmaker-mz')
CHEAT_ENGINES = RPGM + ('renpy', 'godot')
MOD_ENGINES = ('unity', 'unreal')

LOADER_SIZE = {'unreal': 'UE4SS (~9 МБ)', 'mono': 'BepInEx 5 + UnityExplorer (~4 МБ)',
               'il2cpp': 'BepInEx 6 + UnityExplorer (~38 МБ)'}


class Need(Exception):


    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind
        self.text = text


def gameplay_locked(game):
    return any(game.get(key) for key in ('anticheat', 'online', 'multiplayer'))


def _own(lib, root):
    return (lib['games'].get(root) or {}).get('cfg') or {}


def overrides(lib, root):
    return (lib['games'].get(root) or {}).get('ov') or {}


def _engine(game, cfg, allow_download, say, progress):
    """Resolve NW.js for RPG Maker or a matching Godot runtime first."""
    eng = game['engine']
    if eng in RPGM and not nwjs.pick(cfg.get('nwjs')):
        if not allow_download:
            raise Need('download', 'движок NW.js для RPG Maker (~120 МБ, один раз на все такие игры)')
        nwjs.ensure(cfg.get('nwjs'), progress=progress)
        say('NW.js скачан — дальше игры RPG Maker будут стартовать сразу.')
    if (eng == 'godot' and game.get('run') == D.NATIVE and not game.get('linux_bin')
            and game.get('godot_version')):
        from gamesmith import godot as GD
        ver = game['godot_version']
        if f'{ver}-stable' not in GD.installed_engines():
            if not allow_download:
                raise Need('download', f'движок Godot {ver} (~70 МБ)')
            try:
                GD.ensure_engine(ver, progress=progress)
                say('Движок Godot готов.')
            except (OSError, RuntimeError, ValueError) as error:
                say(f'Движок Godot скачать не вышло ({error}) — запускаю через Proton.')
                game['run'] = D.WINE


def _loaders(game, own, recipe, allow_download, say):
    """Install or remove BepInEx or UE4SS according to the mod settings."""
    from gamesmith import modloaders as ML
    root = game['root']
    if game['engine'] not in MOD_ENGINES or gameplay_locked(game):
        return
    if 'cheats' not in own:
        if ML.installed(root) and game.get('run') != D.NATIVE and not game.get('anticheat'):
            target = recipe.steam['env'] if recipe.steam is not None else recipe.env
            target.update(ML.launch_env(game))
        return
    want = bool(own.get('cheats')) and not game.get('anticheat')
    if want and game.get('run') != D.NATIVE:
        if ML.status(game)['phase'] in ('missing', 'broken', 'degraded'):
            kind = 'unreal' if game['engine'] == 'unreal' else ML.unity_kind(root)
            if not allow_download:
                raise Need('download', 'загрузчик модов ' + LOADER_SIZE[kind])
            fn = ML.install_ue4ss if game['engine'] == 'unreal' else ML.install_unity
            _env, notes = fn(game, say)
            if ML.status(game)['phase'] not in ('installed', 'started'):
                raise RuntimeError('Файлы загрузчика неполные — запуск остановлен.')
            for note in notes:
                say(note)
        target = recipe.steam['env'] if recipe.steam is not None else recipe.env
        target.update(ML.launch_env(game))
    elif ML.installed(root):
        for note in ML.uninstall(root):
            say(note)


def _steam(game, recipe, steam, say):
    """Apply selected launch settings to the Steam game properties."""
    from gamesmith import steamcfg as SC
    appid = game['steam_appid']
    plan = recipe.steam
    try:
        cur, cur_tool = SC.read_game(appid)
    except Exception as error:    # noqa: BLE001 - Launch even if the VDF is malformed
        say(f'Не удалось прочитать настройки Steam ({error}) — запускаю как есть.')
        return
    base = SC.original_options(appid) if SC.MARK in (cur or '') else cur
    wrap = list(plan['wrap'])
    if recipe.wrap:
        wrap = recipe.wrap + ['--'] + wrap
    want = SC.merge_options(plan['env'], wrap, plan['args'], base)
    tool = plan['compat'] if (plan['compat'] and not cur_tool) else None
    if want == cur and tool is None:
        say('Параметры Steam уже подобраны.')
        return
    if SC.steam_running():
        if steam == 'ask':
            raise Need('steam_close', 'Чтобы вписать подобранные параметры в свойства игры, Steam нужно '
                                      'закрыть: он перезаписывает их при выходе. Он запустится снова '
                                      'вместе с игрой.')
        if steam == 'keep':
            say('Запускаю с параметрами, что уже стоят в Steam.')
            return
        if not SC.shutdown_steam(on_step=say):
            say('Steam не закрылся за 40 секунд — запускаю без правок.')
            return
    try:
        SC.write_game(appid, want, tool)
    except Exception as error:    # noqa: BLE001
        say(f'Не удалось записать параметры Steam: {error}')
        return
    say('В свойства игры в Steam вписано: ' + want)


def find(query, lib=None):
    """Resolve a Game Center request by Steam app ID, directory or game name."""
    query = query.strip()
    if not query.startswith('steam:'):
        from gamesmith import workshop
        return workshop.resolve(query)
    from gamesmith import steam as ST
    appid = query.removeprefix('steam:')
    lib = lib if lib is not None else L.load()
    for game in L.available(lib):
        if game.get('steam_appid') == appid:
            return game
    entry = next((g for g in ST.installed() if g['appid'] == appid), None)
    if entry is None:
        raise ValueError('Steam пока не завершил установку этой игры.')
    game = ST.as_library_entry(entry, D.detect)
    lib['games'].setdefault(game['root'], {})['detect'] = game
    lib['games'][game['root']].pop('missing', None)
    lib['settings']['sync_steam'] = True
    L.save(lib)
    return game


def start(game, *, lib=None, sysinfo=None, allow_download=False, steam='ask', say=None, save=None,
          progress=None):
    """Prepare and launch the game, returning its PID and notes."""
    notes = []

    def tell(text):
        notes.append(str(text))
        if say:
            say(str(text))
    lib = lib if lib is not None else L.load()
    root = game['root']
    if not any(item['root'] == root for item in L.available(lib)):
        raise ValueError('Файлы игры недоступны — обнови библиотеку.')
    cfg = L.cfg_for(lib, root)
    game = dict(game)
    own = _own(lib, root)
    if sysinfo is None:
        from gamesmith import sysprobe
        sysinfo = sysprobe.probe()
    _engine(game, cfg, allow_download, tell, progress or (lambda *_a: None))
    recipe = T.make_recipe(game, sysinfo, overrides(lib, root), proton=cfg.get('proton'))
    if game.get('steam_appid') and recipe.steam is not None and steam == 'ask':
        from gamesmith import steamcfg as SC
        if SC.steam_running():
            _steam(game, recipe, steam, tell)
            steam = 'keep'
    if game["engine"] in CHEAT_ENGINES:
        from gamesmith import patcher
        enabled = own.get("cheats") is True
        if gameplay_locked(game) or game.get("protected"):
            if patcher.is_patched(root):
                raise ValueError("Перед запуском этой игры снимите локальное меню GameSmith.")
        else:
            for text in patch_cheats(game, enabled):
                tell(text)
            game["overlay"] = enabled
    _loaders(game, own, recipe, allow_download, tell)
    if game.get('steam_appid') and recipe.steam is not None and steam != 'keep':
        _steam(game, recipe, steam, tell)
    game['keep_eliza'] = bool(cfg.get('keep_eliza'))
    proc, launch_notes = R.launch(game, cfg, recipe, tracked=True)
    for note in launch_notes:
        tell(note)
    if not proc:
        raise RuntimeError('Запустить не получилось: ' + '; '.join(launch_notes))
    L.mark_played(lib, root)
    (save or L.save)(lib)
    pid = proc if isinstance(proc, int) else getattr(proc, 'pid', 0)
    return {'pid': pid, 'notes': notes, 'name': game['name']}


def patch_cheats(game, enabled):
    from gamesmith import patcher, paths

    root = game["root"]
    if not enabled:
        patcher.revert(root)
        sync_scripts(game)
        return []
    if gameplay_locked(game) or game.get("protected"):
        raise ValueError("Дополнения недоступны для этой игры.")
    if game["engine"] in RPGM:
        index = L.index_path(root) if L.has_index(root) else None
        return patcher.apply(root, paths.OVERLAY_DIR, index, with_menu=True)
    if game["engine"] == "renpy":
        return patcher.apply_renpy(root, paths.OVERLAY_DIR)
    if game["engine"] == "godot":
        return patcher.apply_godot(root, paths.OVERLAY_DIR, game=game)
    raise ValueError("Нет игрового меню для этого движка.")


def sync_scripts(game):
    """Link only scripts enabled by the player in an open, offline RPG Maker project."""
    from pathlib import Path

    from gamesmith import paths

    if gameplay_locked(game) or game.get("protected") or game["engine"] not in RPGM:
        return
    root = Path(game["root"]).resolve()
    folder = root / "www" if game["engine"] == "rpgmaker-mv" else root
    index = folder / "index.html"
    if not index.is_file():
        return
    if folder.is_symlink() or index.is_symlink() or index.stat().st_size > 2**20:
        raise ValueError("Invalid game index")
    raw = index.read_bytes()
    result = script_index(game, folder, raw)
    if raw != result:
        paths.atomic_write(str(index), result)


def script_index(game, folder, raw):
    import re
    from urllib.parse import quote

    from gamesmith import managed_mods

    base = folder / "gamesmith.mods"
    entries = []
    for rel in managed_mods.active_scripts(game):
        script = folder / rel
        if (not re.fullmatch(r"gamesmith\.mods/[^/\\]+\.js", rel)
                or not script.is_file() or script.resolve() != script or base.is_symlink()):
            raise ValueError("Invalid script path")
        url = rel if re.fullmatch(r"gamesmith\.mods/[\w .~-]+\.js", rel) else quote(rel)
        entries.append(f'<script src="{url}"></script>')
    start, end = b"<!-- GameSmith scripts -->", b"<!-- /GameSmith scripts -->"
    if raw.count(start) != raw.count(end) or raw.count(start) > 1 or raw.find(start) > raw.find(end):
        raise ValueError("Ambiguous GameSmith markers")
    result = raw
    if start in raw:
        before, _, right = raw.partition(start)
        block, _, after = right.partition(end)
        if not re.fullmatch(r'(?:<script src="gamesmith\.mods/[\w .%~-]+\.js"></script>)+', block.decode("utf-8")):
            raise ValueError("Edited mod section, preserve local changes")
        result = before + after
    if entries:
        match = re.search(rb"</body\s*>", result, re.I)
        if not match:
            raise ValueError("Missing body in game index")
        pos = match.start()
        result = result[:pos] + start + "".join(entries).encode() + end + result[pos:]
    return result
