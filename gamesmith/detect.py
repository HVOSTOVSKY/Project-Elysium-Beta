"""Detect game engines and launch options from directory contents."""
import glob
import json
import os
import re

NATIVE = 'native'
WINE = 'proton'
UNKNOWN = 'unknown'


def _has(root, *parts):
    return os.path.exists(os.path.join(root, *parts))


def _first(pattern):
    hits = glob.glob(pattern)
    return hits[0] if hits else None


def _exes(root):
    return [os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(root), '*.exe'))]


def _rpgm(root):
    """Distinguish RPG Maker MV and MZ by their core scripts and layout."""
    for base in (os.path.join(root, 'www'), root):
        js = os.path.join(base, 'js')
        if not os.path.isdir(js):
            continue
        if os.path.isfile(os.path.join(js, 'rmmz_core.js')):
            return {'engine': 'rpgmaker-mz', 'label': 'RPG Maker MZ', 'web_root': base, 'run': NATIVE}
        if os.path.isfile(os.path.join(js, 'rpg_core.js')):
            return {'engine': 'rpgmaker-mv', 'label': 'RPG Maker MV', 'web_root': base, 'run': NATIVE}
    return None


def _rgss(root):
    """Find RPG Maker VX Ace, XP and VX libraries in the root or System directory."""
    if not (_has(root, 'Game.ini') and os.path.isdir(os.path.join(root, 'Data'))):
        return None
    dll = _first(os.path.join(glob.escape(root), 'RGSS[0-9]*.dll')) or \
        _first(os.path.join(glob.escape(root), 'System', 'RGSS[0-9]*.dll'))
    if not dll:
        return None
    name = os.path.basename(dll)
    m = re.search(r'RGSS(\d)', name)
    ver = {'1': 'XP', '2': 'VX', '3': 'VX Ace'}.get(m.group(1) if m else '', '')
    return {'engine': 'rpgmaker-rgss', 'label': f'RPG Maker {ver}'.strip(), 'rgss': name,
            'run': WINE, 'native_hint': 'mkxp-z запускает такие игры нативно'}


def _renpy(root):
    if not os.path.isdir(os.path.join(root, 'game')):
        return None
    if not (os.path.isdir(os.path.join(root, 'renpy'))
            or glob.glob(os.path.join(glob.escape(root), 'game', '*.rpa'))
            or glob.glob(os.path.join(glob.escape(root), 'game', '*.rpyc'))):
        return None
    sh = [os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(root), '*.sh'))]
    linux_lib = bool(glob.glob(os.path.join(glob.escape(root), 'lib', '*linux*'))
                     or glob.glob(os.path.join(glob.escape(root), 'lib', 'py*-linux-*')))
    return {'engine': 'renpy', 'label': "Ren'Py", 'run': NATIVE if (sh and linux_lib) else WINE,
            'sh': sh[0] if sh else None, 'has_linux_lib': linux_lib,
            'native_hint': None if linux_lib else 'подложить Linux-часть из Ren\'Py SDK'}


def _unity(root):
    data = _first(os.path.join(glob.escape(root), '*_Data'))
    if not data and not _has(root, 'UnityPlayer.dll'):
        return None
    linux_bin = [os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(root), '*.x86_64'))]
    ver = ''
    ggv = os.path.join(data or '', 'globalgamemanagers')
    if os.path.isfile(ggv):
        try:
            with open(ggv, 'rb') as f:
                m = re.search(rb'(\d+\.\d+\.\d+[a-z]\d+)', f.read(4096))
                ver = m.group(1).decode() if m else ''
        except OSError:
            pass
    return {'engine': 'unity', 'label': 'Unity' + (f' {ver}' if ver else ''),
            'run': NATIVE if linux_bin else WINE, 'linux_bin': linux_bin[0] if linux_bin else None,
            'mod_loader': 'BepInEx'}


def _godot(root):
    from gamesmith import godot as GD
    pck = _first(os.path.join(glob.escape(root), '*.pck'))
    embedded = False
    if not pck:
        for exe in glob.glob(os.path.join(glob.escape(root), '*.exe')):
            try:
                with open(exe, 'rb') as f:
                    f.seek(-4, os.SEEK_END)
                    if f.read(4) == b'GDPC':
                        pck, embedded = exe, True
                        break
            except OSError:
                pass
        if not pck:
            return None
    x86 = [os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(root), '*.x86_64'))]
    ver = None
    try:
        exes = glob.glob(os.path.join(glob.escape(root), '*.exe')) + \
            glob.glob(os.path.join(glob.escape(root), '*.x86_64'))
        got = GD.detect_version(pck if embedded else (exes[0] if exes else pck))
        ver = got[0] if got else None
    except Exception:
        ver = None
    csharp = GD.is_csharp(root)
    native = bool(x86) or (bool(ver) and not csharp)
    res = {'engine': 'godot',
           'label': 'Godot' + (f' {ver}' if ver else '') + (' (C#)' if csharp else ''),
           'pck': os.path.basename(pck), 'pck_embedded': embedded, 'godot_version': ver,
           'godot_csharp': csharp,
           'run': NATIVE if native else WINE, 'linux_bin': x86[0] if x86 else None}
    if not native:
        res['native_hint'] = ('игра на C# — родной движок её не потянет, придётся через Proton'
                              if csharp else 'версия движка не определилась — придётся через Proton')
    return res


def _unreal(root):
    """Detect Unreal projects by their platform binaries and Content/Paks."""
    paks = glob.glob(os.path.join(glob.escape(root), '*', 'Content', 'Paks', '*.pak'))
    if not paks and not os.path.isdir(os.path.join(root, 'Engine', 'Binaries')):
        return None
    proj = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(paks[0])))) if paks else None
    linux = glob.glob(os.path.join(glob.escape(root), '*', 'Binaries', 'Linux', '*'))
    win = glob.glob(os.path.join(glob.escape(root), '*', 'Binaries', 'Win64', '*-Shipping.exe')) \
        or glob.glob(os.path.join(glob.escape(root), '*', 'Binaries', 'Win64', '*.exe'))
    ver = ''
    if win:
        try:
            pat = re.compile(rb'\+\x00\+\x00U\x00E\x00([45])\x00\+\x00R\x00e\x00l\x00e\x00a\x00s\x00e\x00-\x00'
                             rb'(\d)\x00\.\x00(\d{1,2})\x00')
            with open(win[0], 'rb') as f:
                tail = b''
                while True:
                    chunk = f.read(16 * 1024 * 1024)
                    if not chunk:
                        break
                    m = pat.search(tail + chunk)
                    if m:
                        ver = f'{m.group(2).decode()}.{m.group(3).decode()}'
                        break
                    tail = chunk[-96:]
        except OSError:
            pass
    res = {'engine': 'unreal', 'label': 'Unreal Engine' + (f' {ver}' if ver else ''),
           'ue_version': ver, 'ue_project': proj,
           'ue_exe': os.path.relpath(win[0], root) if win else None,
           'run': NATIVE if linux else WINE}
    if os.path.basename(root.rstrip('/')) in ('Windows', 'WindowsNoEditor', 'Linux', 'LinuxNoEditor'):
        res['name'] = os.path.basename(os.path.dirname(root.rstrip('/')))
    return res


def _wolf(root):
    """Identify Wolf RPG Editor games."""
    executables = {exe.lower(): exe for exe in _exes(root)}
    exe = executables.get('gamepro.exe') or executables.get('game.exe')
    data_dir = os.path.join(root, 'Data')
    try:
        with os.scandir(data_dir) as entries:
            split_archive = any(e.is_file() and e.name.lower().endswith('.wolf') for e in entries)
    except OSError:
        split_archive = False
    unpacked = _has(root, 'Data', 'BasicData', 'Game.dat')
    archive = _has(root, 'Data.wolf')
    older = _has(root, 'GuruGuruSMF4.dll')
    if (exe and (unpacked or archive)) or split_archive or older:
        return {'engine': 'wolfrpg', 'label': 'WOLF RPG Editor', 'run': WINE, 'wolf_exe': exe,
                'wolf_layout': 'packed' if archive or split_archive else 'unpacked'}
    return None


def _kirikiri(root):
    if _first(os.path.join(glob.escape(root), '*.xp3')):
        return {'engine': 'kirikiri', 'label': 'KiriKiri', 'run': WINE}
    return None


def _gamemaker(root):
    data = os.path.join(root, 'data.win')
    if not os.path.isfile(data) or not _exes(root):
        return None
    try:
        with open(data, 'rb') as f:
            head = f.read(12)
    except OSError:
        return None
    if head[:4] != b'FORM' or head[8:12] != b'GEN8':
        return None
    return {'engine': 'gamemaker', 'label': 'GameMaker', 'run': WINE}


PROBES = (_rpgm, _rgss, _renpy, _unreal, _unity, _godot, _wolf, _kirikiri, _gamemaker)


def detect(root):
    """Describe the detected engine, launch method and executable."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        return {'engine': UNKNOWN, 'label': 'папка не найдена', 'run': UNKNOWN, 'root': root}

    for probe in PROBES:
        try:
            res = probe(root)
        except Exception:
            res = None
        if res:
            res['root'] = root
            res.setdefault('name', os.path.basename(root))
            res['exes'] = _exes(root)
            res.setdefault('protected', _protected(res))
            try:
                from gamesmith.steamrules import find_anticheat
                ac = find_anticheat(root)[0]
                if ac:
                    res['anticheat'] = ac
            except Exception:
                pass
            return res

    exes = _exes(root)
    return {'engine': UNKNOWN, 'label': 'неизвестный движок' + (' (есть .exe)' if exes else ''),
            'run': WINE if exes else UNKNOWN, 'root': root,
            'name': os.path.basename(root), 'exes': exes, 'protected': False}


def _protected(res):
    """Report packaged RPG Maker data unavailable for static indexing."""
    web = res.get('web_root')
    if not web:
        return False
    sysfile = os.path.join(web, 'data', 'System.json')
    if not os.path.isfile(sysfile):
        return False
    try:
        with open(sysfile, encoding='utf-8-sig') as f:
            head = json.load(f)
        return isinstance(head, dict) and {'uid', 'bid', 'data'} <= set(head)
    except (OSError, ValueError):
        return False


SKIP_DIRS = {'node_modules', '__pycache__', 'compatdata', 'shadercache', 'steamrt',
             'proc', 'sys', 'dev', 'lost+found', 'Trash', '$RECYCLE.BIN',
             'System Volume Information', 'drive_c', 'pfx'}


def scan(paths, max_depth=3, on_dir=None):
    """Discover games without descending into detected game directories."""
    found, seen = [], set()

    def walk(d, depth):
        if depth > max_depth:
            return
        real = os.path.realpath(d)
        if real in seen:
            return
        seen.add(real)
        if on_dir:
            on_dir(d)
        res = detect(d)
        if res['engine'] != UNKNOWN:
            found.append(res)
            return
        try:
            subs = [os.path.join(d, x) for x in os.listdir(d)]
        except OSError:
            return
        for s in sorted(subs):
            base = os.path.basename(s)
            if base.startswith('.') or base in SKIP_DIRS:
                continue
            if os.path.isdir(s):
                walk(s, depth + 1)

    for p in paths:
        if os.path.isdir(p):
            walk(os.path.abspath(p), 0)
    return found


if __name__ == '__main__':
    import sys
    for g in scan(sys.argv[1:] or ['.']):
        flags = []
        if g.get('protected'):
            flags.append('данные защищены')
        if g.get('native_hint'):
            flags.append(g['native_hint'])
        tail = ('  [' + '; '.join(flags) + ']') if flags else ''
        print(f"{g['run']:7} {g['label']:22} {g['name']}{tail}")
