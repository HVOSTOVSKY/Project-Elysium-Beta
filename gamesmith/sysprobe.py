"""Identify GPUs, displays, session type and installed launch tools."""
import glob
import json
import os
import re
import shutil
import subprocess

from gamesmith import paths

VENDORS = {'0x10de': 'nvidia', '0x1002': 'amd', '0x8086': 'intel'}

TOOLS = {
    'umu-run': ('umu-launcher', 'запуск Windows-игр через Proton вне Steam'),
    'wine': ('wine', 'запасной путь для Windows-игр, если нет umu-run'),
    'gamescope': ('gamescope', 'отдельный слой для игры: лечит смещение курсора и масштаб'),
    'gamemoderun': ('gamemode', 'игровой режим процессора на время игры'),
    'mangohud': ('mangohud', 'счётчик кадров поверх игры'),
    'vulkaninfo': ('vulkan-tools', 'точное определение видеокарт для DirectX-игр'),
    'protontricks': ('protontricks', 'доустановка библиотек в игры Steam'),
    'steam': ('steam', 'игры из библиотеки Steam'),
}

PKG_ALIASES = {
    ('mangohud', 'xbps'): 'MangoHud',
    ('vulkan-tools', 'xbps'): 'Vulkan-Tools',
    ('steam', 'apt'): 'steam-installer',
}
NOT_PACKAGED = {
    ('umu-launcher', 'apt'), ('umu-launcher', 'zypper'), ('umu-launcher', 'xbps'),
    ('umu-launcher', 'unknown'),
}
UMU_URL = 'https://github.com/Open-Wine-Components/umu-launcher/releases'


def _read(path, default=''):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read().strip()
    except OSError:
        return default


def _run(argv, timeout=6):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              errors='replace').stdout
    except (OSError, subprocess.SubprocessError):
        return ''


def running_names():
    """Read process names for the current user from procfs."""
    if not hasattr(os, 'getuid'):
        return set()
    uid = os.getuid()
    out = set()
    try:
        processes = os.listdir('/proc')
    except OSError:
        return out
    for p in processes:
        if not p.isdigit():
            continue
        try:
            if os.stat(f'/proc/{p}').st_uid != uid:
                continue
        except OSError:
            continue
        name = _read(f'/proc/{p}/comm')
        if name:
            out.add(name)
    return out


def is_running(*names):
    have = running_names()
    return next((n for n in names if n[:15] in have), None)


def gpus():
    """List DRM graphics devices, vendors and drivers from sysfs."""
    out, seen = [], set()
    for card in sorted(glob.glob('/sys/class/drm/card[0-9]*')):
        if '-' in os.path.basename(card):
            continue
        dev = os.path.join(card, 'device')
        real = os.path.realpath(dev)
        if real in seen or not os.path.isdir(dev):
            continue
        seen.add(real)
        vendor_id = _read(os.path.join(dev, 'vendor')).lower()
        driver = os.path.basename(os.path.realpath(os.path.join(dev, 'driver'))) \
            if os.path.exists(os.path.join(dev, 'driver')) else ''
        out.append({
            'vendor': VENDORS.get(vendor_id, 'other'),
            'vendor_id': vendor_id,
            'device_id': _read(os.path.join(dev, 'device')).lower(),
            'driver': driver,
            'boot_vga': _read(os.path.join(dev, 'boot_vga')) == '1',
            'pci': os.path.basename(real),
        })
    return out


def vulkan_devices():
    """Parse device names, types and drivers from the vulkaninfo summary."""
    if not shutil.which('vulkaninfo'):
        return []
    txt = _run(['vulkaninfo', '--summary'], timeout=10)
    devs, cur = [], None
    for line in txt.splitlines():
        if re.match(r'^GPU\d+:', line.strip()):
            cur = {}
            devs.append(cur)
            continue
        if cur is None:
            continue
        m = re.match(r'\s*(\w+)\s*=\s*(.+)$', line)
        if m:
            cur[m.group(1)] = m.group(2).strip()
    out = []
    for d in devs:
        if 'deviceName' not in d:
            continue
        kind = d.get('deviceType', '')
        out.append({
            'name': d['deviceName'],
            'type': ('discrete' if 'DISCRETE' in kind else 'integrated' if 'INTEGRATED' in kind
                     else 'cpu' if 'CPU' in kind else 'virtual' if 'VIRTUAL' in kind else 'other'),
            'vendor_id': d.get('vendorID', '').lower(),
            'driver': d.get('driverName', ''),
            'driver_info': d.get('driverInfo', ''),
        })
    return out


def _pretty_gpu_name(gpu, vk):
    """Resolve a readable GPU name using Vulkan or lspci."""
    for d in vk:
        vid = d.get('vendor_id', '')
        if vid and gpu['vendor_id'] and int(vid, 16) == int(gpu['vendor_id'], 16):
            return d['name']
    if shutil.which('lspci') and gpu.get('pci'):
        line = _run(['lspci', '-s', gpu['pci']], timeout=4).strip()
        m = re.search(r'\[([^\[\]]+)\](?:\s*\(rev [0-9a-f]+\))?$', line)
        if m:
            return m.group(1)
        if ': ' in line:
            return line.split(': ', 1)[1][:60]
    return {'nvidia': 'NVIDIA', 'amd': 'AMD', 'intel': 'Intel'}.get(gpu['vendor'], 'Видеокарта') + \
        (f" ({gpu['driver']})" if gpu.get('driver') else '')


def _nvidia_version():
    m = re.search(r'Kernel Module\s+(?:for\s+\S+\s+)?([\d.]+)', _read('/proc/driver/nvidia/version'))
    return m.group(1) if m else _read('/sys/module/nvidia/version')


def gpu_summary(cards=None, vk=None):
    """Identify the preferred gaming GPU and hybrid graphics configuration."""
    cards = gpus() if cards is None else cards
    vk = vulkan_devices() if vk is None else vk
    if not cards:
        return {'vendor': 'unknown', 'name': 'не определилась', 'driver': '',
                'proprietary': False, 'hybrid': False, 'offload': None, 'count': 0}
    def weight(c):
        if c['vendor'] == 'nvidia':
            return 3
        if c['vendor'] == 'amd' and any(x['vendor'] == 'intel' for x in cards):
            return 2
        if c['vendor'] == 'amd' and len(cards) > 1 and not c['boot_vga']:
            return 2
        return 1 if c['vendor'] in ('amd', 'intel') else 0
    main = max(cards, key=weight)
    proprietary = main['vendor'] == 'nvidia' and main['driver'] == 'nvidia'
    driver = ''
    if proprietary:
        driver = _nvidia_version()
    else:
        for d in vk:
            if d['vendor_id'] and main['vendor_id'] and int(d['vendor_id'], 16) == int(main['vendor_id'], 16):
                driver = d['driver_info'] or d['driver']
                break
        driver = driver or main['driver']
    hybrid = len([c for c in cards if c['vendor'] in ('nvidia', 'amd', 'intel')]) > 1
    offload = None
    if hybrid and not main['boot_vga']:
        offload = 'nvidia' if proprietary else ('mesa' if main['vendor'] in ('amd', 'intel', 'nvidia') else None)
    return {'vendor': main['vendor'], 'name': _pretty_gpu_name(main, vk), 'driver': driver,
            'kernel_driver': main['driver'], 'proprietary': proprietary, 'hybrid': hybrid,
            'offload': offload, 'count': len(cards)}


def nvidia_modeset():
    """Check gamescope prerequisites for the proprietary NVIDIA driver."""
    return _read('/sys/module/nvidia_drm/parameters/modeset').upper() in ('Y', '1')


def displays():
    out = []
    for d in sorted(glob.glob('/sys/class/drm/card*-*/')):
        if _read(os.path.join(d, 'status')) != 'connected':
            continue
        modes = _read(os.path.join(d, 'modes')).split()
        if not modes:
            continue
        w, _, h = modes[0].partition('x')
        h = re.match(r'\d+', h)
        if w.isdigit() and h:
            out.append({'name': os.path.basename(d.rstrip('/')), 'w': int(w), 'h': int(h.group())})
    if not out:
        out = _qt_displays()
    return out


def _qt_displays():
    """Account for missing monitor information when NVIDIA modesetting is disabled."""
    try:
        from PySide6.QtGui import QGuiApplication
    except ImportError:
        return []
    app = QGuiApplication.instance()
    if app is None:
        return []
    out = []
    for s in app.screens():
        g, k = s.geometry(), s.devicePixelRatio()
        out.append({'name': s.name(), 'w': round(g.width() * k), 'h': round(g.height() * k)})
    return out


COMPOSITORS = (('kwin_wayland', 'KWin (Wayland)'), ('kwin_x11', 'KWin (X11)'),
               ('gnome-shell', 'GNOME Shell'), ('Hyprland', 'Hyprland'), ('sway', 'Sway'),
               ('niri', 'niri'), ('river', 'river'), ('wayfire', 'Wayfire'), ('labwc', 'labwc'),
               ('cosmic-comp', 'COSMIC'), ('weston', 'Weston'), ('gamescope', 'gamescope'),
               ('xfwm4', 'Xfwm'), ('marco', 'Marco'), ('muffin', 'Muffin'),
               ('openbox', 'Openbox'), ('i3', 'i3'), ('Xorg', 'Xorg'))


def session():
    kind = os.environ.get('XDG_SESSION_TYPE', '').lower()
    if kind not in ('wayland', 'x11'):
        kind = 'wayland' if os.environ.get('WAYLAND_DISPLAY') else ('x11' if os.environ.get('DISPLAY') else '')
    have = running_names()
    comp = next((label for name, label in COMPOSITORS if name[:15] in have), '')
    desktop = os.environ.get('XDG_CURRENT_DESKTOP', '') or os.environ.get('DESKTOP_SESSION', '')
    return {'wayland': kind == 'wayland', 'type': kind or 'неизвестно',
            'compositor': comp or desktop or 'неизвестен', 'desktop': desktop}


def distro():
    info = {}
    for line in _read('/etc/os-release').splitlines():
        k, _, v = line.partition('=')
        info[k.strip()] = v.strip().strip('"')
    ids = {info.get('ID', '').lower()} | set(info.get('ID_LIKE', '').lower().split())
    variant = info.get('VARIANT_ID', '').lower()
    immutable = os.path.exists('/run/ostree-booted') or info.get('ID') in ('steamos', 'nixos') \
        or variant in ('silverblue', 'kinoite', 'sericea', 'onyx')
    if os.path.exists('/run/ostree-booted'):
        pm = 'rpm-ostree'
    elif 'nixos' in ids:
        pm = 'nix'
    elif ids & {'debian', 'ubuntu'}:
        pm = 'apt'
    elif ids & {'fedora', 'rhel', 'centos'}:
        pm = 'dnf'
    elif ids & {'arch', 'steamos'}:
        pm = 'pacman'
    elif any(i.startswith('opensuse') or i == 'suse' for i in ids):
        pm = 'zypper'
    elif 'void' in ids:
        pm = 'xbps'
    elif 'gentoo' in ids:
        pm = 'emerge'
    else:
        pm = next((p for p, b in (('apt', 'apt-get'), ('dnf', 'dnf'), ('pacman', 'pacman'),
                                   ('zypper', 'zypper'), ('xbps', 'xbps-install')) if shutil.which(b)),
                  'unknown')
    return {'name': info.get('PRETTY_NAME') or info.get('NAME') or 'Linux', 'id': info.get('ID', ''),
            'pm': pm, 'immutable': immutable}


def install_hint(tool, dist):
    """Find the distribution-specific installation command for a program."""
    pkg = TOOLS.get(tool, (tool, ''))[0]
    pm = dist.get('pm', 'unknown')
    if (pkg, pm) in NOT_PACKAGED or (pkg == 'umu-launcher' and pm not in ('pacman', 'dnf', 'nix')):
        return f'скачай с {UMU_URL}'
    pkg = PKG_ALIASES.get((pkg, pm), pkg)
    if dist.get('id') == 'steamos':
        return 'в SteamOS ставится через Discover или уже есть в системе'
    return {
        'apt': f'sudo apt install {pkg}',
        'dnf': f'sudo dnf install {pkg}',
        'pacman': f'sudo pacman -S {pkg}',
        'zypper': f'sudo zypper install {pkg}',
        'xbps': f'sudo xbps-install {pkg}',
        'emerge': f'sudo emerge {pkg}',
        'rpm-ostree': f'rpm-ostree install {pkg}  (и перезагрузка)',
        'nix': f'добавь pkgs.{pkg} в configuration.nix',
    }.get(pm, f'установи пакет {pkg} менеджером пакетов своего дистрибутива')


def userns_restricted():
    """Check whether Chromium and NW.js can start their sandbox."""
    return (_read('/proc/sys/kernel/apparmor_restrict_unprivileged_userns') == '1'
            or _read('/proc/sys/kernel/unprivileged_userns_clone') == '0'
            or _read('/proc/sys/user/max_user_namespaces') == '0')


def ptrace_scope():
    v = _read('/proc/sys/kernel/yama/ptrace_scope')
    return int(v) if v.isdigit() else 0


def gamescope_features():
    """Detect supported command-line flags in the installed gamescope version."""
    exe = shutil.which('gamescope')
    if not exe:
        return []
    txt = _run([exe, '--help'], timeout=5)
    if not txt:
        try:
            txt = subprocess.run([exe, '--help'], capture_output=True, text=True, timeout=5,
                                 errors='replace').stderr
        except (OSError, subprocess.SubprocessError):
            txt = ''
    return sorted(set(re.findall(r'(--[a-z][a-z0-9-]+)', txt)))


CACHE_VERSION = 3


def _cache_path():
    return os.path.join(paths.cache_dir(), 'system.json')


def _boot_id():
    return _read('/proc/sys/kernel/random/boot_id')


def _tools():
    return {t: bool(shutil.which(t)) for t in TOOLS}


def probe(force=False):
    """Build a tuning snapshot using cached hardware information."""
    hw = None
    cp = _cache_path()
    if not force:
        try:
            with open(cp, encoding='utf-8') as f:
                cached = json.load(f)
            if cached.get('v') == CACHE_VERSION and cached.get('boot_id') == _boot_id() \
                    and cached.get('gamescope_mtime') == _mtime(shutil.which('gamescope')):
                hw = cached
        except (OSError, ValueError):
            hw = None
    if hw is None:
        cards = gpus()
        vk = vulkan_devices()
        disp = displays()
        hw = {
            'v': CACHE_VERSION, 'boot_id': _boot_id(),
            'gpu': gpu_summary(cards, vk), 'gpus': cards, 'vulkan': vk,
            'displays': disp,
            'distro': distro(),
            'gamescope_features': gamescope_features(),
            'gamescope_mtime': _mtime(shutil.which('gamescope')),
            'nvidia_modeset': nvidia_modeset(),
        }
        try:
            paths.atomic_write(cp, json.dumps(hw, ensure_ascii=False, indent=2))
        except OSError:
            pass
    info = dict(hw)
    disp = info.get('displays') or []
    if not disp:
        disp = _qt_displays()
        info['displays'] = disp
    info.update({
        'session': session(),
        'tools': _tools(),
        'mixed_dpi': len({(d['w'], d['h']) for d in disp}) > 1,
        'primary': max(disp, key=lambda d: d['w'] * d['h']) if disp else {'w': 1920, 'h': 1080},
        'cpu': os.cpu_count() or 4,
        'ram_gb': _ram_gb(),
        'userns_restricted': userns_restricted(),
        'ptrace_scope': ptrace_scope(),
    })
    return info


def _mtime(p):
    try:
        return int(os.path.getmtime(p)) if p else 0
    except OSError:
        return 0


def _ram_gb():
    m = re.search(r'MemTotal:\s+(\d+)', _read('/proc/meminfo'))
    return round(int(m.group(1)) / 1048576) if m else 0


def describe(info):
    """Describe the system for the launcher card."""
    g, s = info.get('gpu', {}), info.get('session', {})
    lines = [f"Видеокарта: {g.get('name', '?')}" + (f", драйвер {g['driver']}" if g.get('driver') else '')
             + (' (проприетарный)' if g.get('proprietary') else '')
             + (' · гибридная графика' if g.get('hybrid') else '')]
    kind = {'wayland': 'Wayland', 'x11': 'X11'}.get(s.get('type'), '')
    lines.append(f"Сессия: {s.get('compositor', '?')}" + (f' · {kind}' if kind else ''))
    disp = info.get('displays') or []
    if disp:
        lines.append('Экраны: ' + ', '.join(f"{d['w']}×{d['h']}" for d in disp)
                     + (' — разное разрешение' if info.get('mixed_dpi') else ''))
    dist = info.get('distro') or {}
    if dist.get('name'):
        lines.append(f"Система: {dist['name']}")
    return lines


def missing_tools(info):
    """Explain missing dependencies and how to install them."""
    dist = info.get('distro') or {}
    out = []
    for tool, (pkg, why) in TOOLS.items():
        if not info.get('tools', {}).get(tool):
            out.append({'tool': tool, 'package': pkg, 'why': why, 'hint': install_hint(tool, dist)})
    return out


if __name__ == '__main__':
    data = probe(force=True)
    for line in describe(data):
        print(line)
    print(json.dumps({k: v for k, v in data.items() if k not in ('boot_id',)},
                     ensure_ascii=False, indent=2))
