"""Choose launch settings for the current hardware and desktop session."""
import glob
import json
import os

from gamesmith import paths, sysprobe
from gamesmith import steam as ST
from gamesmith.sysprobe import describe, probe  # noqa: F401 - Preserve the previous public imports

RPGM_WEB = ('rpgmaker-mv', 'rpgmaker-mz')


def installed_protons():
    return [b['path'] for b in ST.proton_builds()]


def pick_proton():
    """Prefer a suitable installed build to an unnecessary runtime download."""
    b = ST.pick_proton()
    return b['path'] if b else None


def umu_ready():
    """Check whether the Steam Linux Runtime container is ready."""
    rt = os.path.join(paths.xdg_data_home(), 'umu')
    return bool(glob.glob(os.path.join(rt, 'steamrt*', '*_platform_*'))
                or glob.glob(os.path.join(rt, '*_platform_*')))


def offload_env(gpu):
    """Select a discrete GPU on hybrid systems through environment settings."""
    if gpu.get('offload') == 'nvidia':
        return {'__NV_PRIME_RENDER_OFFLOAD': '1', '__GLX_VENDOR_LIBRARY_NAME': 'nvidia',
                '__VK_LAYER_NV_optimus': 'NVIDIA_only'}
    if gpu.get('offload') == 'mesa':
        return {'DRI_PRIME': '1'}
    return {}


def dxvk_device(sysinfo):
    """Choose a DXVK device name when automatic selection may be ambiguous."""
    vk = sysinfo.get('vulkan') or []
    real = [d for d in vk if d.get('type') in ('discrete', 'integrated', 'other')]
    soft = [d for d in vk if d.get('type') == 'cpu' or 'llvmpipe' in d.get('name', '').lower()]
    if not real or (len(real) < 2 and not soft):
        return None
    best = next((d for d in real if d['type'] == 'discrete'), real[0])
    return best['name']


ENGINE_RES = {
    'rpgmaker-mv': (816, 624),
    'rpgmaker-mz': (816, 624),
    'rpgmaker-rgss': (640, 480),
    'wolfrpg': (640, 480),
    'kirikiri': (800, 600),
}


def game_resolution(game):
    """Read the game resolution from available metadata."""
    web = game.get('web_root')
    if web:
        p = os.path.join(web, 'data', 'System.json')
        try:
            with open(p, encoding='utf-8-sig') as f:
                adv = (json.load(f).get('advanced') or {})
            w, h = adv.get('screenWidth'), adv.get('screenHeight')
            if w and h:
                return int(w), int(h)
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        pj = os.path.join(game['root'], 'package.json')
        try:
            with open(pj, encoding='utf-8-sig') as f:
                win = (json.load(f).get('window') or {})
            if win.get('width') and win.get('height'):
                return int(win['width']), int(win['height'])
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return ENGINE_RES.get(game.get('engine'), (1280, 720))


def has_fixed_res(game):
    """Identify legacy games designed around a fixed resolution."""
    return game.get('engine') in ENGINE_RES


def _integer_scale(gw, gh, sw, sh):
    """Calculate the largest integer scale that fits the display."""
    if not gw or not gh:
        return 1
    return max(1, min(sw // gw, sh // gh))


class Recipe:
    """Describe launch wrappers, environment choices and their reasons."""

    def __init__(self):
        self.env = {}
        self.pre = []
        self.gs = None
        self.extra_args = []
        self.steam = None
        self.decisions = []
        self.warnings = []
        self.features = []

    def decide(self, what, why):
        self.decisions.append((what, why))

    def warn(self, text):
        self.warnings.append(text)

    @property
    def wrap(self):
        """Build the gamescope command without its final separator."""
        if not self.gs:
            return []
        g, feats = self.gs, set(self.features)
        cmd = ['gamescope', '-w', str(g['w']), '-h', str(g['h']),
               '-W', str(g['W']), '-H', str(g['H'])]
        if g.get('fullscreen'):
            cmd.append('-f')
        if g.get('grab') and (not feats or '--force-grab-cursor' in feats):
            cmd.append('--force-grab-cursor')
        if g.get('integer'):
            if not feats or '--scaler' in feats:
                cmd += ['-S', 'integer', '-F', 'nearest']
            elif '--integer-scale' in feats:
                cmd += ['-i', '-n']
        if g.get('mangoapp'):
            cmd.append('--mangoapp')
        return cmd


def make_recipe(game, sysinfo, overrides=None, proton=None):
    """Build launch settings with the player's manual overrides."""
    ov = dict(overrides or {})
    r = Recipe()
    r.features = list(sysinfo.get('gamescope_features') or [])
    native = game.get('run') == 'native'
    gw, gh = game_resolution(game)
    scr = sysinfo.get('primary') or {'w': 1920, 'h': 1080}

    if game.get('steam_appid') and game.get('engine') not in RPGM_WEB:
        _steam_rules(r, game, sysinfo)
    elif native:
        _native_rules(r, game, sysinfo, gw, gh)
    else:
        _proton_rules(r, game, sysinfo, gw, gh, scr)

    if not game.get('steam_appid') or game.get('engine') in RPGM_WEB:
        _shared_rules(r, game, sysinfo, gw, gh, scr, native)
    _apply_overrides(r, ov, game, sysinfo, gw, gh, scr)
    _graphics(r, game, sysinfo, ov, proton)
    return r


def _graphics(r, game, sysinfo, ov, proton):

    from gamesmith import graphics as G
    if r.steam is not None:
        path = (G.build_for_tool(r.steam.get('tool') or r.steam.get('compat') or '') or {}).get('path')
        ctx = G.context(game, sysinfo, path)
        G.apply(ctx, ov, r.steam['env'], r.steam['wrap'], r.steam['args'], r.decide, steam=True)
    else:
        ctx = G.context(game, sysinfo, proton or r.env.get('PROTONPATH'))
        G.apply(ctx, ov, r.env, r.pre, r.extra_args, r.decide)


def _steam_rules(r, game, sysinfo):
    """Convert tuning choices to options for Steam."""
    from gamesmith import steamcfg as SC
    from gamesmith import steamrules as SR
    try:
        _opts, tool = SC.read_game(game['steam_appid'])
    except Exception:
        tool = ''
    plan = SR.plan(game, sysinfo, tool)
    tool = tool or plan.get('compat') or ''
    if not tool:
        from gamesmith import protonman
        try:
            tool = protonman.steam_mapping().get('0', '')
        except Exception:     # noqa: BLE001 - Ignore malformed config.vdf during launch
            tool = ''
    plan['tool'] = tool
    r.steam = plan
    for what, why in plan['decisions']:
        r.decide(what, why)
    for w in plan['warnings']:
        r.warn(w)


def _native_rules(r, game, sysinfo, gw, gh):
    eng = game['engine']
    r.decide('Запуск без Wine',
             'Игра работает на Linux напрямую — прослойка не нужна, '
             'а вместе с ней уходят и её болячки: съехавший курсор, белые окна, '
             'непрожимающиеся триггеры.')

    if eng in RPGM_WEB:
        from gamesmith import nwjs
        if not nwjs.builds():
            if nwjs.supported():
                r.decide('Движок NW.js скачается при первом запуске',
                         'Это браузерный движок, на котором работают RPG Maker MV и MZ. '
                         'Около 150 МБ, один раз на все такие игры.')
            else:
                r.warn('NW.js выпускается только для x86_64 — на этом процессоре '
                       'игры RPG Maker MV/MZ нативно не запустятся.')
        r.extra_args.append('--force-device-scale-factor=1')
        r.decide('Масштаб интерфейса игры зафиксирован 1:1',
                 'Иначе движок может растянуть картинку под масштаб рабочего стола, '
                 'и клики начнут попадать мимо того, что видно.')
        if sysinfo.get('mixed_dpi'):
            r.decide('Учтено, что экраны разного размера',
                     'У тебя мониторы с разным разрешением — самая частая причина '
                     'того, что курсор «в одном месте, а игра думает, что в другом».')
        if sysinfo.get('userns_restricted'):
            r.extra_args.append('--no-sandbox')
            r.decide('Песочница Chromium отключена',
                     'Система запрещает программам создавать изолированные окружения '
                     '(так настроены, например, Ubuntu 24.04+), и NW.js с песочницей '
                     'просто не стартует. Игре это ничем не грозит: код RPG Maker и так '
                     'имеет доступ к файлам.')
        if sysinfo.get('gpu', {}).get('proprietary'):
            r.env['__GL_SHADER_DISK_CACHE'] = '1'
            r.decide('Кэш шейдеров NVIDIA включён',
                     'Вторая и последующие загрузки будут заметно быстрее.')

    if eng == 'renpy':
        r.decide('Взята Linux-часть из комплекта игры',
                 'В архиве уже лежала родная сборка — её и запускаем.')
    if eng in ('unity', 'godot') and game.get('linux_bin'):
        r.decide('Взята нативная сборка для Linux',
                 'Автор выложил её вместе с Windows-версией.')
    elif eng == 'godot':
        r.decide(f"Архив игры запускается родным движком Godot {game.get('godot_version') or ''}".strip(),
                 'Игра на Godot — это движок плюс архив ресурсов. Windows-движок подменяется '
                 'линуксовым той же версии, и Wine не нужен вовсе. Движок скачивается один раз.')


def _proton_rules(r, game, sysinfo, gw, gh, scr):
    eng = game['engine']
    gpu = sysinfo.get('gpu', {})
    tools = sysinfo.get('tools', {})

    if tools.get('umu-run'):
        b = ST.pick_proton()
        if b:
            r.env['PROTONPATH'] = b['path']
            r.decide(f"Взята уже установленная сборка Proton: {b['name']}",
                     'Иначе запускалка полезла бы скачивать собственную копию — '
                     'сотни мегабайт молча в фоне, а игра всё это время не появляется.')
        else:
            r.warn('Не найдено ни одной установленной сборки Proton. '
                   'Первый запуск скачает её сам, это займёт несколько минут.')
        if not umu_ready():
            r.warn('Не готово разовое окружение для Windows-игр (около гигабайта). '
                   'Первый запуск уйдёт на его загрузку — окно игры появится не сразу.')
        r.decide('Запуск через Proton, а не через обычный Wine',
                 'Proton — это Wine с набором заплаток от Valve, собранный ради игр. '
                 'Совместимость заметно выше, и у каждой игры свой отдельный «диск C», '
                 'так что игры не портят настройки друг другу.')
    elif tools.get('wine'):
        r.warn('umu-run не найден — игра пойдёт через системный wine, совместимость будет хуже. '
               'Установить: ' + sysprobe.install_hint('umu-run', sysinfo.get('distro') or {}))
    else:
        r.warn('Для Windows-игр нужен umu-run (или хотя бы wine). Установить: '
               + sysprobe.install_hint('umu-run', sysinfo.get('distro') or {}))

    if gpu.get('vendor') == 'nvidia' and gpu.get('proprietary'):
        r.env.update({'PROTON_ENABLE_NVAPI': '1', '__GL_SHADER_DISK_CACHE': '1',
                      '__GL_SHADER_DISK_CACHE_SKIP_CLEANUP': '1'})
        r.decide('Включены возможности NVIDIA',
                 'Игра сможет пользоваться фирменными функциями карты (DLSS), '
                 'а шейдеры сохранятся на диск и не будут собираться каждый запуск.')

    dev = dxvk_device(sysinfo)
    if dev:
        r.env['DXVK_FILTER_DEVICE_NAME'] = dev
        r.decide(f'Для DirectX выбрано устройство «{dev}»',
                 'Видно несколько устройств Vulkan. Некоторые игры хватают первое попавшееся '
                 '(встроенную карту или программный рендер) и тормозят или не стартуют.')

    if eng == 'rpgmaker-rgss':
        r.decide('Старый RPG Maker распознан',
                 'Такие игры рисуют картинку по-старому, через DirectDraw. '
                 'Они не любят растягивание — поэтому включается целочисленное увеличение.')
        if game.get('native_hint'):
            r.warn('Эту игру можно запустить вообще без Wine через mkxp-z — '
                   'будет быстрее и без странностей с мышью. Пока не настроено.')

    if eng == 'unity':
        root = game['root']
        if any(os.path.exists(os.path.join(root, n)) for n in
               ('BepInEx', 'winhttp.dll', 'doorstop_config.ini', 'version.dll')):
            r.env['WINEDLLOVERRIDES'] = 'winhttp=n,b'
            r.decide('Найден загрузчик модов BepInEx',
                     'Настроено так, чтобы моды подхватились при запуске.')

    if eng == 'godot' and game.get('native_hint'):
        r.warn('Версию движка Godot определить не удалось, поэтому игра пойдёт через Proton.')


def _gamescope_blocker(sysinfo):
    """Return a reason to avoid gamescope, or None."""
    gpu = sysinfo.get('gpu', {})
    if gpu.get('proprietary') and not sysinfo.get('nvidia_modeset'):
        return ('gamescope на драйвере NVIDIA требует параметр ядра nvidia-drm.modeset=1 — '
                'без него игра не появится. Слой не включён.')
    return None


def _shared_rules(r, game, sysinfo, gw, gh, scr, native):
    tools = sysinfo.get('tools', {})
    wayland = sysinfo.get('session', {}).get('wayland')
    gpu = sysinfo.get('gpu', {})

    blocker = _gamescope_blocker(sysinfo)
    need_gs = (not native) and wayland and tools.get('gamescope') and not blocker
    if need_gs:
        fixed = has_fixed_res(game)
        iw, ih = (gw, gh) if fixed else (scr['w'], scr['h'])
        mult = _integer_scale(gw, gh, scr['w'], scr['h']) if fixed else 1
        r.gs = {'w': iw, 'h': ih, 'W': scr['w'], 'H': scr['h'], 'fullscreen': True,
                'grab': True, 'integer': False, 'mangoapp': False}
        why = ('Игра получает отдельное окружение вместо того, чтобы договариваться '
               'с рабочим столом напрямую. Это и лечит смещение курсора.')
        if sysinfo.get('mixed_dpi'):
            why += ' У тебя экраны разного размера, без этого промахи по кнопкам почти гарантированы.'
        r.decide('Игра запускается в собственном слое (gamescope)', why)

        if fixed and mult >= 2 and gw <= 1024:
            r.gs['integer'] = True
            r.decide(f'Картинка увеличена ровно в {mult} раза без размытия',
                     f'Игра нарисована под {gw}×{gh}, экран {scr["w"]}×{scr["h"]}. '
                     'Обычное растягивание превратило бы пиксельную графику в мыло.')
        elif not fixed:
            r.decide(f'Игре отдан весь экран, {scr["w"]}×{scr["h"]}',
                     'Этот движок сам подстраивается под монитор, ограничивать его незачем.')
        r.decide('Курсор удерживается в окне игры',
                 'Мышь не будет уезжать на второй монитор посреди боя.')
    elif (not native) and wayland and tools.get('gamescope') and blocker:
        r.warn(blocker)
    elif (not native) and wayland and not tools.get('gamescope'):
        r.warn('Не установлен gamescope — именно он лечит смещение курсора у игр под Wine. '
               'Установить: ' + sysprobe.install_hint('gamescope', sysinfo.get('distro') or {}))

    off = offload_env(gpu)
    if off:
        r.env.update(off)
        r.decide('Игра отправлена на дискретную видеокарту',
                 'В системе две видеокарты, и без подсказки игра запустилась бы '
                 'на встроенной — медленной.')

    if tools.get('gamemoderun') and not native:
        r.pre = ['gamemoderun']
        r.decide('Включён игровой режим системы',
                 'На время игры процессор переходит в производительный режим.')


OVERRIDE_LABELS = {
    'gamescope': 'Отдельный слой для игры (gamescope)',
    'fullscreen': 'Во весь экран',
    'grab_cursor': 'Удерживать курсор в окне',
    'gamemode': 'Игровой режим системы',
    'mangohud': 'Показывать счётчик кадров',
    'integer_scale': 'Увеличение без размытия',
}


def _apply_overrides(r, ov, game, sysinfo, gw, gh, scr):
    """Apply explicit settings ahead of automatic recommendations."""
    tools = sysinfo.get('tools', {})
    scr = scr or {'w': 1920, 'h': 1080}

    gs = ov.get('gamescope')
    if gs is True and not r.gs:
        if tools.get('gamescope'):
            r.gs = {'w': gw, 'h': gh, 'W': scr['w'], 'H': scr['h'], 'fullscreen': False,
                    'grab': True, 'integer': False, 'mangoapp': False}
            r.decide('Отдельный слой включён вручную', 'Ты попросил — включили.')
        else:
            r.warn('Отдельный слой включён вручную, но gamescope не установлен. Установить: '
                   + sysprobe.install_hint('gamescope', sysinfo.get('distro') or {}))
    elif gs is False and r.gs:
        r.gs = None
        r.decide('Отдельный слой выключен вручную',
                 'Если курсор начнёт промахиваться — это первое, что стоит вернуть.')

    if r.gs:
        if ov.get('fullscreen') is not None:
            r.gs['fullscreen'] = bool(ov['fullscreen'])
        if ov.get('grab_cursor') is not None:
            r.gs['grab'] = bool(ov['grab_cursor'])
        if ov.get('integer_scale') is not None:
            r.gs['integer'] = bool(ov['integer_scale'])
        if ov.get('mangohud') and tools.get('mangohud'):
            r.gs['mangoapp'] = True

    if ov.get('gamemode') is True and tools.get('gamemoderun'):
        if 'gamemoderun' not in r.pre:
            r.pre.insert(0, 'gamemoderun')
    elif ov.get('gamemode') is False:
        r.pre = [p for p in r.pre if p != 'gamemoderun']

    if ov.get('mangohud') and not r.gs and tools.get('mangohud') and 'mangohud' not in r.pre:
        r.pre.append('mangohud')


if __name__ == '__main__':
    import sys

    from gamesmith.detect import detect

    info = probe(force=True)
    print('╔═ СИСТЕМА')
    for line in describe(info):
        print('║ ' + line)
    print('╚═\n')

    for path in sys.argv[1:]:
        g = detect(path)
        rec = make_recipe(g, info)
        gw, gh = game_resolution(g)
        print(f"── {g['name']}  ({g['label']}, {gw}×{gh})")
        for what, why in rec.decisions:
            print(f"   ✓ {what}")
            print(f"     {why}")
        for w in rec.warnings:
            print(f"   ! {w}")
        if rec.env:
            print('   переменные:', ', '.join(f'{k}={v}' for k, v in rec.env.items()))
        if rec.wrap or rec.pre:
            print('   обёртка:', ' '.join(rec.wrap + (['--'] if rec.wrap else []) + rec.pre))
        print()
