"""Plan compatibility settings for games launched through Steam."""
import glob
import os

from gamesmith import steam as ST
from gamesmith import sysprobe

ANTICHEAT = (('EasyAntiCheat', 'Easy Anti-Cheat', '1826330'),
             ('BattlEye', 'BattlEye', '1161040'))


def find_anticheat(root):
    """Check the top directory levels for anti-cheat components."""
    for depth in ('*', '*/*', '*/*/*'):
        for p in glob.glob(os.path.join(glob.escape(root), depth)):
            base = os.path.basename(p).lower()
            for key, label, runtime in ANTICHEAT:
                if key.lower() in base:
                    return label, runtime
    return None, None


def ime_running():
    return sysprobe.is_running('ibus-daemon', 'fcitx5', 'fcitx')


def has_sdl(root, max_depth=3):
    """Check for bundled SDL libraries without a deep directory scan."""
    base = root.rstrip('/').count('/')
    for dirpath, dirs, files in os.walk(root):
        if dirpath.count('/') - base >= max_depth:
            dirs[:] = []
        if any(f.startswith('libSDL') and '.so' in f for f in files):
            return True
    return False


def runtime_installed(appid):
    """Check whether the required Steam runtime package is installed."""
    return any(os.path.isfile(os.path.join(p, f'appmanifest_{appid}.acf')) for p in ST.library_paths())


def plan(game, sysinfo, current_tool=''):
    """Return environment, wrappers, arguments, compatibility options, decisions and warnings."""
    from gamesmith.tuning import dxvk_device, offload_env
    p = {'env': {}, 'wrap': [], 'args': [], 'compat': None, 'decisions': [], 'warnings': []}

    def dec(what, why):
        p['decisions'].append((what, why))

    warn = p['warnings'].append
    native = game.get('run') == 'native'
    eng = game.get('engine')
    gpu = sysinfo.get('gpu', {})
    tools = sysinfo.get('tools', {})
    root = game['root']

    dec('Игру запускает сам Steam, а лаунчер готовит ей параметры',
        'Сохранения в облаке, достижения и оверлей Steam работают как обычно. '
        'Параметры записываются в свойства игры — туда же, куда их вписывают руками.')

    if not native:
        if current_tool:
            dec(f'Оставлен выбранный тобой Proton: {current_tool}',
                'Ты уже настраивал эту игру — лаунчер не спорит с твоим выбором.')
        else:
            best = ST.pick_proton()
            if best and best.get('steam_name'):
                p['compat'] = best['steam_name']
                dec(f"Выбран Proton: {best['name']}",
                    'В сборках GE и CachyOS есть база исправлений под конкретные игры '
                    '(protonfixes) — нужные подтянутся сами по номеру игры в Steam.')

    if gpu.get('vendor') == 'nvidia' and gpu.get('proprietary'):
        p['env'].update({'__GL_SHADER_DISK_CACHE': '1',
                         '__GL_SHADER_DISK_CACHE_SKIP_CLEANUP': '1'})
        if not native:
            p['env'].update({'PROTON_ENABLE_NVAPI': '1', 'DXVK_ENABLE_NVAPI': '1'})
            dec('Включён NVAPI',
                'Без него игры под Proton не видят в карте NVIDIA — пропадают DLSS и Reflex, '
                'а некоторые игры вовсе жалуются, что «видеокарта не поддерживается».')
        dec('Кэш шейдеров NVIDIA не чистится',
            'Драйвер по умолчанию подрезает кэш — тогда игра заново собирает шейдеры '
            'и подтормаживает первые минуты. Теперь кэш сохраняется целиком.')

    off = offload_env(gpu)
    if off:
        p['env'].update(off)
        dec('Игра принудительно отправлена на дискретную видеокарту',
            'В системе две видеокарты, и без подсказки игра может запуститься на встроенной.')
    dev = dxvk_device(sysinfo)
    if not native and dev:
        p['env']['DXVK_FILTER_DEVICE_NAME'] = dev
        dec(f'Для DirectX выбрано устройство «{dev}»',
            'Видно несколько устройств Vulkan, среди них встроенное или программное. '
            'Некоторые игры хватают не то и потом жалуются, что видеокарты нет.')

    ime = ime_running()
    if ime and eng == 'unity':
        p['env']['XMODIFIERS'] = '@im=none'
        dec('Отключён метод ввода для игры',
            f'Запущен {ime}. Игры на Unity известны тем, что с ним перестают '
            'принимать клавиатуру — отключаем его только для этой игры.')
    if native and sysinfo.get('session', {}).get('wayland') and has_sdl(root):
        dec('Игра на SDL — управление пойдёт через XWayland',
            'Это привычный для таких игр путь; если клавиатура всё же не отвечает, '
            'в ручных настройках можно переключить вывод.')

    if tools.get('gamemoderun'):
        p['wrap'].append('gamemoderun')
        dec('Игровой режим системы', 'На время игры процессор уходит в производительный режим.')


    label, runtime = (game.get('anticheat'), None)
    if label:
        runtime = next((rt for key, lb, rt in ANTICHEAT if lb == label), None)
    else:
        label, runtime = find_anticheat(root)
    if label:
        game['anticheat'] = label
        if not native and runtime and not runtime_installed(runtime):
            warn(f'Игра использует {label}. Для работы под Proton нужен служебный пакет '
                 f'«Proton {label} Runtime» из Steam — без него онлайн не пустит. '
                 f'Установи его через библиотеку Steam (раздел «Инструменты»).')
        else:
            dec(f'Найден античит {label}',
                'Параметры запуска на него не влияют. Чит-меню в такую игру лаунчер не внедряет.')
    return p
