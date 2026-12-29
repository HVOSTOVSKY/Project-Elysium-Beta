"""Manage mod loaders for Unity and Unreal games."""
import glob
import hashlib
import json
import os
import re
import shutil
import time
import zipfile

from gamesmith import net, paths

MANIFEST = 'gamesmith.mods.json'

BEPINEX5 = 'https://github.com/BepInEx/BepInEx/releases/download/v5.4.23.5/BepInEx_win_x64_5.4.23.5.zip'
BEPINEX6_INDEX = 'https://builds.bepinex.dev/projects/bepinex_be'
UEXPLORER = 'https://github.com/Jettcodey/UnityExplorer/releases/download/v4.15.0/{name}'
UEXPLORER_UNITY6 = ('https://github.com/Jettcodey/UnityExplorer/releases/download/v4.15.0/'
                   'UnityExplorer.BepInEx.Unity.IL2CPP.CoreCLR.zip')
UE4SS_API = 'https://api.github.com/repos/UE4SS-RE/RE-UE4SS/releases/tags/experimental-latest'

PINNED = {
    'BepInEx_win_x64_5.4.23.5.zip': '82f9878551030f54657792c0740d9d51a09500eeae1fba21106b0c441e6732c4',
    'UnityExplorer.BepInEx5.Mono.zip': '8bb8ccb0609d6ba89979c0fe3590f1abc8c573f418bd2421263198b051c839b9',
    'UnityExplorer.BepInEx.Unity.IL2CPP.CoreCLR.zip':
        '1344c600b8a0a88e876ec9f4a35af960f403a33f5d65987832c04ca7451de214',
}


def _download(url, name=None, say=None):
    name = name or url.rsplit('/', 1)[-1].replace('%2B', '+')
    dest = os.path.join(paths.ensure(paths.mods_cache_dir()), paths.safe_name(name, 120))

    def prog(done, total):
        if say:
            say(f'качаю {name}… {done / 2**20:.1f}' + (f' из {total / 2**20:.1f} МБ' if total else ' МБ'))
    try:
        return net.download(url, dest, progress=prog, sha=PINNED.get(name), timeout=60)
    except net.DownloadError as e:
        raise RuntimeError(str(e)) from e


def _bepinex6_url():
    try:
        html = net.fetch(BEPINEX6_INDEX, timeout=30).decode('utf-8', 'replace')
    except net.DownloadError as e:
        raise RuntimeError(f'сайт сборок BepInEx недоступен: {e}') from e
    m = re.search(r'href="(/projects/bepinex_be/\d+/BepInEx-Unity\.IL2CPP-win-x64-[^"]+\.zip)"', html)
    if not m:
        raise RuntimeError('не нашёл сборку BepInEx 6 для IL2CPP')
    return 'https://builds.bepinex.dev' + m.group(1)


def _ue4ss_url():
    try:
        data = net.fetch_json(UE4SS_API, timeout=30)
    except net.DownloadError as e:
        raise RuntimeError(f'GitHub не ответил: {e}') from e
    for a in data.get('assets', []):
        if a['name'].startswith('UE4SS_v') and a['name'].endswith('.zip'):
            return a['browser_download_url'], a['name']
    raise RuntimeError('не нашёл сборку UE4SS')


class Installer:
    """Record which files the installer adds to the game directory."""

    def __init__(self, root):
        self.root = root
        self.mpath = os.path.join(root, MANIFEST)
        self.preserved = set()
        try:
            with open(self.mpath, encoding='utf-8') as f:
                self.m = json.load(f)
        except (OSError, ValueError):
            self.m = {'added': [], 'backed_up': [], 'loaders': []}
        self.m.setdefault('hashes', {})

    def unzip(self, zpath, dest_rel='', strip_top=False):
        dest = os.path.join(self.root, dest_rel)
        with zipfile.ZipFile(zpath) as z:
            names = [n for n in z.namelist() if not n.endswith('/')]
            top = os.path.commonprefix(names).split('/')[0] + '/' if strip_top else ''
            for n in names:
                rel = n[len(top):] if top and n.startswith(top) else n
                out = net.safe_join(dest, rel) if rel else None
                if not out:
                    continue
                if not os.path.realpath(out).startswith(os.path.realpath(self.root) + os.sep):
                    raise RuntimeError('Архив содержит путь за пределы папки игры')
                relroot = os.path.relpath(out, self.root)
                if relroot in self.m['added'] and os.path.isfile(out):
                    expected = self.m['hashes'].get(relroot)
                    if not expected or hashlib.sha256(open(out, 'rb').read()).hexdigest() != expected:
                        self.preserved.add(relroot)
                        continue
                if os.path.exists(out) and relroot not in self.m['added']:
                    if not os.path.exists(out + '.gsbak'):
                        shutil.copy2(out, out + '.gsbak')
                        self.m['backed_up'].append(relroot)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with z.open(n) as src, open(out, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
                if relroot not in self.m['added']:
                    self.m['added'].append(relroot)

    def save(self, loader, **extra):
        self.m['loaders'] = sorted(set(self.m['loaders']) | {loader})
        dirs = set(self.m.get('created_dirs', [])) | set(extra.pop('created_dirs', []))
        self.m['created_dirs'] = sorted(dirs)
        self.m.update(extra)
        old_hashes = self.m['hashes']
        self.m['hashes'] = {rel: (old_hashes.get(rel) if rel in self.preserved else
                                  hashlib.sha256(open(os.path.join(self.root, rel), 'rb').read()).hexdigest())
                            for rel in self.m['added'] if os.path.isfile(os.path.join(self.root, rel))
                            and (rel not in self.preserved or rel in old_hashes)}
        paths.atomic_write(self.mpath, json.dumps(self.m, ensure_ascii=False, indent=2))


def installed(root):
    try:
        with open(os.path.join(root, MANIFEST), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _observed(log, marker):
    try:
        with open(log, 'rb') as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 128 * 1024))
            return marker in f.read()
    except OSError:
        return False


def _fresh_log(root, log):
    try:
        return os.stat(log).st_mtime_ns >= os.stat(os.path.join(root, MANIFEST)).st_mtime_ns
    except FileNotFoundError:
        return True
    except OSError:
        return False


def _unity_explorer_failed(root):
    """The loader can start while UnityExplorer itself never creates its UI."""
    log = os.path.join(root, 'BepInEx', 'LogOutput.log')
    try:
        if not _fresh_log(root, log):
            return False
        with open(log, 'rb') as file:
            file.seek(max(0, os.fstat(file.fileno()).st_size - 128 * 1024))
            tail = file.read()
    except OSError:
        return False
    return ((b'Chainloader startup complete' in tail and b'UnityExplorer' not in tail) or
            b'UnityExplorer' in tail and
            (b'Exception invoking onInitialized callback' in tail or
             b'ExplorerCore.LateInit' in tail and b'Method unstripping failed' in tail or
             b'Error loading [UnityExplorer' in tail))


def status(game):

    root = game['root']
    engine = game['engine']
    if engine == 'unity':
        kind = unity_kind(root)
        name = 'BepInEx 6 + UnityExplorer' if kind == 'il2cpp' else 'BepInEx 5 + UnityExplorer'
        core = ('BepInEx.Unity.IL2CPP.dll' if kind == 'il2cpp' else 'BepInEx.dll')
        base = [os.path.join(root, 'winhttp.dll'), os.path.join(root, 'BepInEx', 'core', core)]
        explorer = glob.glob(os.path.join(glob.escape(root), 'BepInEx', 'plugins',
                                          '**', '*UnityExplorer*.dll'), recursive=True)
        ready = all(os.path.isfile(p) for p in base) and bool(explorer)
        log = os.path.join(root, 'BepInEx', 'LogOutput.log')
        marker = b'UnityExplorer'
        hotkeys = 'F7 — UnityExplorer'
    elif engine == 'unreal':
        bindir = os.path.join(root, os.path.dirname(game.get('ue_exe') or ''))
        name = 'UE4SS'
        ready = all(os.path.isfile(os.path.join(bindir, p)) for p in
                    ('dwmapi.dll', os.path.join('ue4ss', 'UE4SS.dll')))
        log = os.path.join(bindir, 'ue4ss', 'UE4SS.log')
        marker = b'Event loop start'
        hotkeys = 'Ctrl+O — окно UE4SS; F10 — консоль игры'
    else:
        raise ValueError('Для движка нет поддерживаемого загрузчика')
    manifest = installed(root)
    if not manifest:
        phase = 'unmanaged' if ready else 'missing'
    elif not ready:
        phase = 'broken'
    elif engine == 'unity' and _unity_explorer_failed(root):
        phase = 'degraded'
    elif _fresh_log(root, log) and _observed(log, marker):
        phase = 'started'
    else:
        phase = 'installed'
    return {'phase': phase, 'name': name, 'hotkeys': hotkeys}


def launch_env(game):
    dll = {'unity': 'winhttp', 'unreal': 'dwmapi'}.get(game['engine'])
    if not dll:
        raise ValueError('Для движка нет поддерживаемого загрузчика')
    return {'WINEDLLOVERRIDES': f'{dll}=n,b'}


def uninstall(root):
    m = installed(root)
    if not m:
        return []
    notes = []
    remaining = []
    removed = []
    for rel in m.get('added', []):
        p = net.safe_join(root, rel)
        if not p:
            remaining.append(rel)
            continue
        expected = (m.get('hashes') or {}).get(rel)
        if not expected or (os.path.isfile(p) and hashlib.sha256(open(p, 'rb').read()).hexdigest() != expected):
            remaining.append(rel)
            notes.append('сохранил изменённый или старый файл: ' + rel)
            continue
        if rel in m.get('backed_up', []):
            if not os.path.isfile(p + '.gsbak'):
                remaining.append(rel)
                notes.append('нет копии оригинала, сохранил: ' + rel)
                continue
            shutil.move(p + '.gsbak', p)
        elif os.path.isfile(p):
            os.remove(p)
        removed.append(rel)
    dirs = {os.path.dirname(rel) for rel in removed}
    dirs.update(m.get('created_dirs', []))
    for rel in sorted(dirs, key=lambda x: -x.count(os.sep)):
        p = net.safe_join(root, rel)
        while p and p != os.path.normpath(root):
            try:
                os.rmdir(p)
            except OSError:
                break
            p = os.path.dirname(p)
    if remaining:
        m['added'] = remaining
        m['backed_up'] = [r for r in m.get('backed_up', []) if r in remaining]
        m['hashes'] = {r: h for r, h in (m.get('hashes') or {}).items() if r in remaining}
        paths.atomic_write(os.path.join(root, MANIFEST), json.dumps(m, ensure_ascii=False, indent=2))
    else:
        os.remove(os.path.join(root, MANIFEST))
        notes.append('загрузчик модов удалён: ' + ', '.join(m.get('loaders', [])))
    return notes


def unity_kind(root):
    return 'il2cpp' if glob.glob(os.path.join(glob.escape(root), 'GameAssembly.*')) else 'mono'


def _backup_explorer(inst):
    """Keep the old managed Explorer DLLs before replacing a failed build."""
    tracked = [rel for rel in inst.m.get('added', [])
               if rel.startswith('BepInEx/plugins/sinai-dev-UnityExplorer/')
               and rel.lower().endswith('.dll')]
    if not tracked:
        return ''
    for rel in tracked:
        path = net.safe_join(inst.root, rel)
        expected = inst.m.get('hashes', {}).get(rel)
        if not path or not expected or not os.path.isfile(path) or net.sha256(path) != expected:
            raise RuntimeError('UnityExplorer изменён вручную; обновление остановлено: ' + rel)
    base = paths.ensure(os.path.join(paths.data_dir(), 'loader_backups',
                                     hashlib.sha256(os.path.realpath(inst.root).encode()).hexdigest()[:16]))
    backup = os.path.join(base, time.strftime('%Y%m%d-%H%M%S') + '-' + str(time.time_ns() % 1_000_000_000))
    os.makedirs(backup, exist_ok=False)
    for rel in tracked:
        dest = os.path.join(backup, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(os.path.join(inst.root, rel), dest)
    return backup


def install_unity(game, on_step=None):
    """Install BepInEx and UnityExplorer and return environment settings and notes."""
    say = on_step or (lambda m: None)
    root = game['root']
    if game.get('run') == 'native':
        raise RuntimeError('у игры родная Linux-сборка — загрузчик для неё подключается иначе, '
                           'это следующий шаг; сейчас поддержан запуск через Proton')
    kind = unity_kind(root)
    repair = status(game)['phase'] == 'degraded'
    if kind == 'mono':
        core_zip = None
        if not repair:
            say('качаю BepInEx 5…')
            core_zip = _download(BEPINEX5, say=say)
        say('качаю UnityExplorer…')
        explorer_zip = _download(UEXPLORER.format(name='UnityExplorer.BepInEx5.Mono.zip'), say=say)
        label = 'BepInEx 5 + UnityExplorer (Mono)'
    else:
        core_zip = None
        if not repair:
            say('качаю BepInEx 6 для IL2CPP…')
            core_zip = _download(_bepinex6_url(), say=say)
        say('качаю UnityExplorer с поддержкой Unity 6.3…')
        explorer_zip = _download(UEXPLORER_UNITY6, say=say)
        label = 'BepInEx 6 + UnityExplorer (IL2CPP)'
    inst = Installer(root)
    had_bepinex = os.path.isdir(os.path.join(root, 'BepInEx'))
    backup = _backup_explorer(inst) if repair else ''
    if core_zip:
        inst.unzip(core_zip)
    inst.unzip(explorer_zip, 'BepInEx')
    inst.save('unity-' + kind, created_dirs=[] if had_bepinex else ['BepInEx'])
    env = {'WINEDLLOVERRIDES': 'winhttp=n,b'}
    notes = [f'обновлён UnityExplorer для {label}' if repair else f'установлен {label}',
             'для обозревателя назначена F7; проверь открытие после запуска игры']
    if backup:
        notes.append('старая версия UnityExplorer сохранена: ' + backup)
    if kind == 'il2cpp':
        notes.append('первый запуск долгий: загрузчик разбирает код игры и готовит '
                     'обёртки — это одна-две минуты, дальше быстро')
    return env, notes


def _set_ini(path, pairs):
    with open(path, encoding='utf-8', errors='replace') as f:
        text = f.read()
    for key, val in pairs.items():
        text, n = re.subn(rf'(?m)^(\s*{re.escape(key)}\s*=\s*).*$', rf'\g<1>{val}', text)
        if not n:
            text += f'\n{key} = {val}\n'
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def install_ue4ss(game, on_step=None):
    say = on_step or (lambda m: None)
    root = game['root']
    exe = game.get('ue_exe')
    if not exe:
        raise RuntimeError('не нашёл исполняемый файл Unreal (Binaries/Win64)')
    if game.get('run') == 'native':
        raise RuntimeError('UE4SS существует только для Windows-сборок — '
                           'игру придётся запускать через Proton')
    bindir = os.path.dirname(exe)
    say('качаю UE4SS…')
    url, name = _ue4ss_url()
    inst = Installer(root)
    had = os.path.isdir(os.path.join(root, bindir, 'ue4ss'))
    inst.unzip(_download(url, name, say=say), bindir)

    b = os.path.join(glob.escape(root), glob.escape(bindir))
    ini = (glob.glob(os.path.join(b, 'ue4ss', 'UE4SS-settings.ini'))
           or glob.glob(os.path.join(b, 'UE4SS-settings.ini')))
    if ini and os.path.relpath(ini[0], root) not in inst.preserved:
        _set_ini(ini[0], {'GuiConsoleEnabled': '1', 'GuiConsoleVisible': '1',
                          'GraphicsAPI': 'dx11', 'ConsoleEnabled': '0'})
    mods = (glob.glob(os.path.join(b, 'ue4ss', 'Mods', 'mods.txt'))
            or glob.glob(os.path.join(b, 'Mods', 'mods.txt')))
    if mods and os.path.relpath(mods[0], root) not in inst.preserved:
        with open(mods[0], encoding='utf-8', errors='replace') as f:
            text = f.read()
        for mod in ('ConsoleEnablerMod', 'CheatManagerEnablerMod', 'BPModLoaderMod'):
            text, n = re.subn(rf'(?m)^{mod}\s*:\s*\d', f'{mod} : 1', text)
            if not n:
                text = f'{mod} : 1\n' + text
        with open(mods[0], 'w', encoding='utf-8') as f:
            f.write(text)
    inst.save('ue4ss', created_dirs=[] if had else [os.path.join(bindir, 'ue4ss')])
    return {'WINEDLLOVERRIDES': 'dwmapi=n,b'}, [
        'установлен UE4SS',
        'рядом с игрой откроется окно Live View: все объекты игры, поиск и правка полей',
        'в самой игре включена консоль (клавиша ~) и CheatManager — работают god, fly, '
        'ghost, slomo 2, teleport']
