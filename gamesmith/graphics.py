"""graphics."""
import glob
import json
import os
import re
import struct

from gamesmith import paths
from gamesmith import steam as ST

UPSCALER_FILES = {
    'nvngx_dlss.dll': 'dlss', 'nvngx_dlssg.dll': 'dlss_fg', 'nvngx_dlssd.dll': 'dlss_rr',
    'libxess.dll': 'xess', 'libxess_dx11.dll': 'xess', 'libxess_fg.dll': 'xess_fg',
    'ffx_fsr2_api_x64.dll': 'fsr2', 'ffx_fsr2_api_dx12_x64.dll': 'fsr2', 'ffx_fsr2_api_vk_x64.dll': 'fsr2',
    'ffx_fsr2_api_dx11_x64.dll': 'fsr2',
    'amd_fidelityfx_dx12.dll': 'fsr3', 'amd_fidelityfx_vk.dll': 'fsr3', 'amd_fidelityfx_upscaler_dx12.dll': 'fsr3',
    'ffx_fsr3upscaler_x64.dll': 'fsr3', 'ffx_fsr3_x64.dll': 'fsr3',
    'amd_fidelityfx_framegeneration_dx12.dll': 'fsr_fg', 'ffx_frameinterpolation_x64.dll': 'fsr_fg',
}
UPSCALER_DIRS = {'dlss': 'dlss', 'streamline': 'dlss', 'xess': 'xess', 'fsr2': 'fsr2', 'fsr3': 'fsr3',
                 'ffx_fsr3': 'fsr3', 'fsr4': 'fsr3'}
API_DLLS = {'d3d12.dll': 'dx12', 'd3d11.dll': 'dx11', 'd3d10.dll': 'dx10', 'd3d10_1.dll': 'dx10',
            'd3d9.dll': 'dx9', 'd3d8.dll': 'dx8', 'ddraw.dll': 'ddraw', 'vulkan-1.dll': 'vulkan',
            'opengl32.dll': 'opengl'}
API_LABEL = {'dx12': 'DirectX 12', 'dx11': 'DirectX 11', 'dx10': 'DirectX 10', 'dx9': 'DirectX 9',
             'dx8': 'DirectX 8', 'ddraw': 'DirectDraw', 'vulkan': 'Vulkan', 'opengl': 'OpenGL'}
SKIP_EXE = ('unins', 'crash', 'setup', 'redist', 'vc_redist', 'dxsetup', 'eac', 'easyanticheat', 'battleye',
            'launcher', 'prereq', 'dotnet', 'ue4prereq', 'cefprocess', 'unitycrashhandler')

RENDER_ARGS = {
    'unreal': {'dx11': '-dx11', 'dx12': '-dx12', 'vulkan': '-vulkan'},
    'unity': {'dx11': '-force-d3d11', 'dx12': '-force-d3d12', 'vulkan': '-force-vulkan'},
}

LAYERS = {
    'mangohud': ('MangoHud.x86_64.json', 'MANGOHUD'),
    'vkbasalt': ('vkBasalt.json', 'ENABLE_VKBASALT'),
    'lsfg': ('VkLayer_LSFGVK_frame_generation.json', 'ENABLE_LSFGVK'),
    'mako': ('VkLayer_MAKO_render.json', 'ENABLE_MAKO'),
    'afmf': ('afmf-linux.json', 'AFMF_ENABLE'),
}
LAYER_DIRS = ('/usr/share/vulkan/implicit_layer.d', '/etc/vulkan/implicit_layer.d',
              os.path.join(paths.xdg_data_home(), 'vulkan', 'implicit_layer.d'))

BUNDLES = {
    'dlss': ('dlss', 'dlss_d', 'dlss_g'),
    'xess': ('xess', 'xell', 'xess_fg'),
    'optiscaler': ('optiscaler', 'dlss', 'dlss_d', 'dlss_g', 'xess', 'xell', 'xess_fg'),
}
UPSCALER_CACHE = os.path.join(os.path.expanduser('~'), '.cache', 'protonfixes', 'upscalers')


VKBASALT_PRESETS = {'own': 'свой конфиг', 'cas': 'резкость (CAS)', 'cas_smaa': 'резкость + сглаживание SMAA',
                    'vivid': 'резкость + сочные цвета'}
RESHADE = os.path.join(os.path.expanduser('~'), '.config', 'vkBasalt', 'reshade-shaders')


def _reshade(name):
    return os.path.join(RESHADE, 'Shaders', name)


def vkbasalt_config(preset):
    """Write a GameSmith vkBasalt preset for VKBASALT_CONFIG_FILE."""
    lines = ['toggleKey = Home', 'enableOnLaunch = True', 'casSharpness = 0.6']
    if preset == 'cas':
        lines.append('effects = cas')
    elif preset == 'cas_smaa':
        lines.append('effects = smaa:cas')
    elif preset == 'vivid':
        lines += ['effects = cas:vibrance', f"vibrance = {_reshade('Vibrance.fx')}",
                  f"reshadeIncludePath = {os.path.join(RESHADE, 'Shaders')}",
                  f"reshadeTexturePath = {os.path.join(RESHADE, 'Textures')}"]
    path = os.path.join(paths.data_dir(), 'vkbasalt', f'{preset}.conf')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    paths.atomic_write(path, '\n'.join(lines) + '\n')
    return path


def pe_imports(path):
    """List lowercase DLL names from regular and delayed imports."""
    out = set()
    try:
        with open(path, 'rb') as fh:
            head = fh.read(4096)
            if head[:2] != b'MZ':
                return out
            pe = struct.unpack_from('<I', head, 0x3C)[0]
            fh.seek(pe)
            hdr = fh.read(24 + 240)
            if hdr[:4] != b'PE\0\0':
                return out
            nsec, opt_size = struct.unpack_from('<H', hdr, 6)[0], struct.unpack_from('<H', hdr, 20)[0]
            opt = pe + 24
            fh.seek(opt)
            optional = fh.read(opt_size)
            magic = struct.unpack_from('<H', optional, 0)[0]
            dd = 112 if magic == 0x20B else 96
            def directory(i):
                if dd + 8 * i + 8 > len(optional):
                    return 0, 0
                return struct.unpack_from('<II', optional, dd + 8 * i)
            fh.seek(opt + opt_size)
            secs = []
            for _ in range(min(nsec, 96)):
                s = fh.read(40)
                vsize, va, rsize, raw = struct.unpack_from('<IIII', s, 8)
                secs.append((va, max(vsize, rsize), raw))

            def off(rva):
                for va, size, raw in secs:
                    if va <= rva < va + size:
                        return rva - va + raw
                return None

            def name_at(rva):
                o = off(rva)
                if o is None:
                    return ''
                fh.seek(o)
                return fh.read(64).split(b'\0', 1)[0].decode('ascii', 'replace').lower()

            for index, step, name_field in ((1, 20, 12), (13, 32, 4)):
                rva, size = directory(index)
                o = off(rva) if rva else None
                if o is None:
                    continue
                for n in range(512):
                    fh.seek(o + n * step)
                    entry = fh.read(step)
                    if len(entry) < step or not any(entry):
                        break
                    name_rva = struct.unpack_from('<I', entry, name_field)[0]
                    if name_rva:
                        out.add(name_at(name_rva))
    except (OSError, struct.error):
        pass
    return out


def _exe_candidates(game, found):
    """Prefer Unreal shipping builds, detected executables, then the largest candidates."""
    root = game['root']
    shipping = [p for p in found if p.lower().endswith('-shipping.exe')]
    if shipping:
        return shipping[:2]
    named = [os.path.join(root, e) for e in game.get('exes') or []
             if not os.path.basename(e).lower().startswith(SKIP_EXE)]
    named = [p for p in named if os.path.isfile(p)]
    if named:
        return named[:2]
    good = [p for p in found if not os.path.basename(p).lower().startswith(SKIP_EXE)]
    return sorted(good, key=lambda p: -_size(p))[:2]


def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def scan(game, max_depth=6, limit=40000):
    """Cache graphics APIs, upscalers and Unity DX12 support by directory mtime."""
    root = game['root']
    try:
        stamp = os.stat(root).st_mtime
    except OSError:
        return {'upscalers': [], 'api': [], 'exe': ''}
    cache_file = os.path.join(paths.cache_dir(), 'graphics-scan.json')
    try:
        with open(cache_file, encoding='utf-8') as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        cache = {}
    hit = cache.get(root)
    if hit and hit.get('stamp') == stamp and hit.get('v') == 2:
        return hit['result']
    ups, exes, unity_dx12 = set(), [], False
    base = root.rstrip('/').count('/')
    seen = 0
    for dirpath, dirs, files in os.walk(root):
        depth = dirpath.count('/') - base
        if depth >= max_depth:
            dirs[:] = []
        low = os.path.basename(dirpath).lower()
        if depth and low in UPSCALER_DIRS and '/plugins/' in dirpath.lower() + '/':
            ups.add(UPSCALER_DIRS[low])
        for f in files:
            seen += 1
            lf = f.lower()
            if lf in UPSCALER_FILES:
                ups.add(UPSCALER_FILES[lf])
            elif lf.endswith('.exe'):
                exes.append(os.path.join(dirpath, f))
            elif lf == 'd3d12core.dll' and low == 'd3d12':
                unity_dx12 = True
        if seen > limit:
            break
    main = _exe_candidates(game, exes)
    api = set()
    for p in main:
        api |= {API_DLLS[d] for d in pe_imports(p) if d in API_DLLS}
    if game.get('engine') == 'unity':
        api = {'dx11', 'dx12'} if unity_dx12 else {'dx11'}
    if api & {'dx12', 'dx11', 'vulkan'}:
        api &= {'dx12', 'dx11', 'vulkan'}
    order = ['dx12', 'dx11', 'vulkan', 'dx10', 'dx9', 'dx8', 'ddraw', 'opengl']
    result = {'upscalers': sorted(ups), 'api': [a for a in order if a in api],
              'exe': os.path.relpath(main[0], root) if main else ''}
    cache[root] = {'stamp': stamp, 'v': 2, 'result': result}
    try:
        paths.atomic_write(cache_file, json.dumps(cache, ensure_ascii=False))
    except OSError:
        pass
    return result


def layers():
    """Map installed Vulkan layer identifiers to manifest paths."""
    out = {}
    for key, (name, _env) in LAYERS.items():
        for d in LAYER_DIRS:
            if os.path.isfile(os.path.join(d, name)):
                out[key] = os.path.join(d, name)
                break
    return out


def lossless_dll():
    """Locate the Steam Lossless Scaling DLL required by lsfg-vk."""
    env = os.environ.get('LSFGVK_DLL_PATH', '')
    if env and os.path.isfile(env):
        return env
    for lib in ST.library_paths():
        hits = glob.glob(os.path.join(glob.escape(lib), 'common', 'Lossless Scaling', 'Lossless.dll'))
        if hits:
            return hits[0]
    return ''


_FLAGS: dict[str, tuple[float, frozenset]] = {}


def proton_flags(path):
    """Read supported PROTON_* flags from the Proton launcher script."""
    script = os.path.join(path or '', 'proton')
    try:
        stamp = os.stat(script).st_mtime
    except OSError:
        return frozenset()
    hit = _FLAGS.get(script)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        with open(script, encoding='utf-8', errors='replace') as fh:
            names = frozenset(re.findall(r'PROTON_[A-Z0-9_]+', fh.read()))
    except OSError:
        names = frozenset()
    _FLAGS[script] = (stamp, names)
    return names


def build_for_tool(tool):
    """Resolve a Proton build by its Steam compatibility tool name."""
    if not tool:
        return None
    builds = ST.proton_builds()
    for b in builds:
        if tool in (b.get('steam_name'), b['name']):
            return b
    want = tool.lower().replace('proton_', '').replace('_', ' ')
    for b in builds:
        if b['kind'] == 'valve' and want and want in b['name'].lower():
            return b
    return None


def gpu_series(gpu):
    """Return the RTX series number, or zero for other devices."""
    m = re.search(r'RTX\s*A?(\d{2})\d{2}', str(gpu.get('name') or ''), re.I)
    return int(m.group(1)) if m else 0


def _manifest():
    try:
        with open(os.path.join(UPSCALER_CACHE, 'manifest.json'), encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def download_need(bundle, manifest=None):
    """Estimate the Proton download in MB, using zero for cached files and None if unknown."""
    manifest = _manifest() if manifest is None else manifest
    if not manifest:
        return None
    total = 0
    for comp in BUNDLES[bundle]:
        items = [i for i in manifest.get(comp) or [] if isinstance(i, dict) and not i.get('is_dev_file')]
        if not items:
            continue
        last = max(items, key=lambda i: i.get('version_number') or 0) if any(
            i.get('version_number') for i in items) else items[-1]
        name = os.path.basename(str(last.get('download_url') or ''))
        if name and os.path.isfile(os.path.join(UPSCALER_CACHE, name)):
            continue
        total += int(last.get('zip_file_size') or last.get('file_size') or 0)
    return round(total / 1e6)


def context(game, sysinfo, proton_path=None):
    """Collect inputs for graphics decisions in one mapping."""
    native = game.get('run') == 'native'
    from gamesmith.play import gameplay_locked
    return {
        'game': game,
        'native': native,
        'locked': bool(gameplay_locked(game)),
        'scan': scan(game),
        'gpu': sysinfo.get('gpu') or {},
        'series': gpu_series(sysinfo.get('gpu') or {}),
        'wayland': bool((sysinfo.get('session') or {}).get('wayland')),
        'layers': layers(),
        'lossless': lossless_dll(),
        'flags': frozenset() if native else proton_flags(proton_path),
        'proton': os.path.basename(proton_path or ''),
        'manifest': _manifest(),
    }


def _bool(key, label, on, why, enabled=True, note=''):
    return {'key': key, 'label': label, 'kind': 'bool', 'auto': bool(on), 'why': why, 'enabled': enabled,
            'note': note, 'options': [None, True, False]}


def _size_note(ctx, bundle):
    mb = download_need(bundle, ctx['manifest'])
    if mb is None:
        return 'при первом запуске Proton докачает нужные файлы', None
    if mb == 0:
        return 'файлы уже скачаны', 0
    return f'при первом запуске Proton докачает около {mb} МБ', mb


def features(ctx):
    """Report available features and automatic graphics choices for this game."""
    g, ups, api = ctx['game'], set(ctx['scan']['upscalers']), ctx['scan']['api']
    flags, nvidia = ctx['flags'], ctx['gpu'].get('vendor') == 'nvidia'
    rtx = ctx['series'] >= 20
    out = []
    no_proton = 'нативная игра — без Proton' if ctx['native'] else (
        f"сборка {ctx['proton'] or 'Proton'} этот флаг не знает")

    has = 'PROTON_DLSS_UPGRADE' in flags
    size, mb = _size_note(ctx, 'dlss')
    if 'dlss' not in ups:
        out.append(_bool('dlss_upgrade', 'DLSS поновее', False, 'в игре нет DLSS', enabled=False))
    elif not (nvidia and rtx):
        out.append(_bool('dlss_upgrade', 'DLSS поновее', False, 'DLSS работает только на картах RTX', enabled=False))
    else:
        fresh = ctx['series'] >= 30
        on = has and fresh and mb == 0
        why = ('Игра везёт свой DLSS — Proton подменит его свежей версией: картинка чище, меньше «мыла» '
               'в движении.')
        if not fresh:
            why += (' На 20-й серии новая модель DLSS стоит нескольких кадров — советую, если кадров '
                    'хватает с запасом.')
        elif mb:
            why += ' Советую включить.'
        out.append(_bool('dlss_upgrade', 'DLSS поновее', on, why, enabled=has,
                         note=size if has else no_proton))

    has = 'PROTON_USE_OPTISCALER' in flags
    size, mb = _size_note(ctx, 'optiscaler')
    inputs = ups & {'fsr2', 'fsr3', 'xess', 'dlss'}
    if ctx['locked']:
        out.append(_bool('optiscaler', 'OptiScaler', False,
                         'сетевая игра или античит: подмена DLL может стоить бана', enabled=False))
    elif not inputs:
        out.append(_bool('optiscaler', 'OptiScaler', False,
                         'в игре нет ни DLSS, ни FSR 2/3, ни XeSS — подменять нечего', enabled=False))
    else:
        want = nvidia and rtx and 'dlss' not in ups
        on = has and want and mb == 0
        if want:
            why = ('В игре нет DLSS, только ' + ' и '.join(sorted({'fsr2': 'FSR 2', 'fsr3': 'FSR 3', 'xess': 'XeSS'}
                                                                 .get(u, u) for u in inputs - {'dlss'}))
                   + '. OptiScaler подставит вместо них DLSS: в игре выбираешь FSR/XeSS, а работает DLSS. '
                   'Меню OptiScaler — клавиша Insert. Советую.')
        else:
            why = ('Меню апскейлеров поверх игры (Insert): можно сменить апскейлер, его качество и резкость. '
                   'Нужно, если встроенный выбор игры не устраивает.')
        out.append(_bool('optiscaler', 'OptiScaler', on, why, enabled=has, note=size if has else no_proton))

    if 'xess' in ups and not ctx['native']:
        has = 'PROTON_XESS_UPGRADE' in flags
        size, _mb = _size_note(ctx, 'xess')
        out.append(_bool('xess_upgrade', 'XeSS поновее', False,
                         'Свежая XeSS чище старой; полезно, если в игре выбираешь XeSS.', enabled=has,
                         note=size if has else no_proton))

    eng = g.get('engine')
    if eng in RENDER_ARGS and not ctx['native']:
        auto = None
        why = 'Игра сама выбирает DirectX.'
        if eng == 'unreal' and g.get('steam_appid'):
            auto = 'dx12' if str(g.get('ue_version') or '').startswith('5') else 'dx11'
            why = ('Unreal иногда сам выбирает неудачный режим и падает на старте под Proton — '
                   f"задаём проверенный: {API_LABEL[auto]}.")
        opts = [None] + [k for k in ('dx11', 'dx12', 'vulkan') if eng == 'unreal' or k != 'dx12' or 'dx12' in api]
        out.append({'key': 'render', 'label': 'Режим отрисовки', 'kind': 'choice', 'auto': auto, 'why': why,
                    'enabled': True, 'note': ('в игре: ' + ', '.join(API_LABEL[a] for a in api)) if api else '',
                    'options': opts})

    lay = ctx['layers']
    fg = []
    if 'afmf' in lay:
        fg.append('afmf')
    if 'mako' in lay:
        fg.append('mako')
    if 'lsfg' in lay and ctx['lossless']:
        fg.append('lsfg')
    note = ''
    if 'lsfg' in lay and not ctx['lossless']:
        note = 'lsfg-vk стоит, но без Lossless.dll (Lossless Scaling из Steam) он не работает'
    if fg:
        out.append({'key': 'framegen', 'label': 'Генерация кадров', 'kind': 'choice', 'auto': 'off',
                    'why': ('Дорисовывает кадр между настоящими: плавнее на быстром мониторе, но задержка '
                            'чуть растёт. Включай, если игра держит хотя бы 50–60 кадров. Сама не включаю.'),
                    'enabled': True, 'note': note, 'options': [None, 'off'] + fg})
        if {'mako', 'lsfg'} & set(fg):
            out.append({'key': 'fg_mult', 'label': 'Сколько кадров дорисовывать', 'kind': 'choice', 'auto': '2',
                        'why': ('Для MAKO и lsfg-vk: ×2 — один дорисованный на каждый настоящий, ×3–×4 — для '
                                'мониторов 144+ Гц, артефактов больше. AFMF всегда ×2.'),
                        'enabled': True, 'note': '', 'options': [None, '2', '3', '4']})

    if 'vkbasalt' in lay:
        presets = [p for p in VKBASALT_PRESETS if p != 'vivid' or os.path.isfile(_reshade('Vibrance.fx'))]
        out.append({'key': 'vkbasalt', 'label': 'vkBasalt (резкость, ReShade-шейдеры)', 'kind': 'choice',
                    'auto': 'off', 'enabled': True, 'note': '',
                    'why': ('Фильтры поверх картинки, Home — вкл/выкл в игре. «Свой конфиг» — '
                            '~/.config/vkBasalt/vkBasalt.conf (Goverlay); остальное GameSmith пишет сам.'),
                    'options': [None, 'off'] + presets})
    if 'mangohud' in lay:
        out.append(_bool('mangohud', 'Показывать счётчик кадров (MangoHud)', False,
                         'Кадры, загрузка карты и процессора поверх игры; Shift+F12 прячет.'))

    if not ctx['native']:
        if ctx['wayland']:
            has = bool(flags & {'PROTON_ENABLE_WAYLAND', 'PROTON_USE_WAYLAND'})
            out.append(_bool('wayland', 'Wayland без XWayland', False,
                             'Игра рисует прямо в Wayland: бывает плавнее и с меньшей задержкой, но у части игр '
                             'ломается курсор или полноэкранный режим. Сама не включаю.', enabled=has,
                             note='' if has else no_proton))
            if 'PROTON_ENABLE_HDR' in flags:
                out.append(_bool('hdr', 'HDR', False, 'Только с HDR-монитором и включённым HDR в KDE; '
                                 'работает вместе с Wayland.', enabled=True))
        low = 'PROTON_VKD3D_LOWLATENCY' if 'dx12' in api else 'PROTON_DXVK_LOWLATENCY'
        if low in flags and (api and api[0] in ('dx12', 'dx11', 'dx10', 'dx9')):
            out.append(_bool('lowlatency', 'Низкая задержка (low-latency DXVK/VKD3D)', False,
                             'Сборка CachyOS умеет версию DXVK/VKD3D с упором на отклик. Для динамичных игр; '
                             'изредка ломает картинку.'))
    return out


def effective(feat, ov):
    """Apply manual settings before automatic defaults."""
    if not feat['enabled']:
        return False if feat['kind'] == 'bool' else feat['auto']
    v = ov.get(feat['key'])
    return feat['auto'] if v is None else v


def apply(ctx, ov, env, wrap, args, decide, steam=False):
    """Convert enabled features to environment variables, wrappers, arguments and reasons."""
    for f in features(ctx):
        v = effective(f, ov)
        manual = ov.get(f['key']) is not None
        tag = ' (вручную)' if manual else ''
        k = f['key']
        if k == 'dlss_upgrade' and v:
            env['PROTON_DLSS_UPGRADE'] = '1'
            decide('DLSS поновее' + tag, f['why'])
        elif k == 'optiscaler' and v:
            env['PROTON_USE_OPTISCALER'] = '1'
            decide('OptiScaler' + tag, f['why'])
        elif k == 'xess_upgrade' and v:
            env['PROTON_XESS_UPGRADE'] = '1'
            decide('XeSS поновее' + tag, f['why'])
        elif k == 'render' and v:
            flag = RENDER_ARGS[ctx['game']['engine']].get(v)
            if flag:
                for other in RENDER_ARGS[ctx['game']['engine']].values():
                    while other in args:
                        args.remove(other)
                args.append(flag)
                decide(f'Режим отрисовки: {API_LABEL[v]}{tag}', f['why'] if not manual else 'Ты выбрал сам.')
        elif k == 'framegen' and v and v != 'off':
            env[LAYERS[v][1]] = '1'
            mult = str(ov.get('fg_mult') or '2')
            if v == 'lsfg':
                env.setdefault('LSFGVK_MULTIPLIER', mult)
                env.setdefault('LSFGVK_DLL_PATH', ctx['lossless'])
            elif v == 'mako':
                env.setdefault('MAKO_MULTIPLIER', mult)
            label = {'afmf': 'AFMF', 'mako': 'MAKO', 'lsfg': 'lsfg-vk (Lossless Scaling)'}[v]
            decide(f'Генерация кадров: {label}{tag}', f['why'])
        elif k == 'vkbasalt' and v and v != 'off':
            env['ENABLE_VKBASALT'] = '1'
            preset = 'own' if v is True else v
            if preset != 'own':
                env['VKBASALT_CONFIG_FILE'] = vkbasalt_config(preset)
            decide(f'vkBasalt: {VKBASALT_PRESETS[preset]}{tag}', f['why'])
        elif k == 'mangohud' and v and steam:
            env['MANGOHUD'] = '1'
            decide('Счётчик кадров MangoHud' + tag, f['why'])
        elif k == 'wayland' and v:
            env['PROTON_ENABLE_WAYLAND'] = '1'
            decide('Wayland без XWayland' + tag, f['why'])
        elif k == 'hdr' and v:
            env.update({'PROTON_ENABLE_HDR': '1', 'DXVK_HDR': '1'})
            decide('HDR' + tag, f['why'])
        elif k == 'lowlatency' and v:
            env['PROTON_VKD3D_LOWLATENCY' if 'dx12' in ctx['scan']['api'] else 'PROTON_DXVK_LOWLATENCY'] = '1'
            decide('Низкая задержка' + tag, f['why'])
    return env


def validate(feats, key, value):
    """Accept only values offered for this feature on the game card."""
    feat = next((f for f in feats if f['key'] == key), None)
    if feat is None:
        raise ValueError('Такой графической настройки у игры нет.')
    if not feat['enabled'] and value is not None:
        raise ValueError(feat['note'] or feat['why'])
    if value not in feat['options']:
        raise ValueError('Такого варианта нет.')
    return value
