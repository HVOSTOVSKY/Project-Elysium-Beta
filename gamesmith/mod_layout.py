"""mod layout."""
import os
import re
import shutil
import subprocess
import tempfile
import zipfile

from gamesmith import managed_mods as MM
from gamesmith import net, paths

ARCHIVES = ('.zip', '.7z', '.rar', '.tar', '.tar.gz', '.tgz', '.tar.xz', '.txz', '.tar.bz2', '.tar.zst')
JUNK = re.compile(r'(^|/)(__MACOSX/|\.DS_Store$|Thumbs\.db$|desktop\.ini$)', re.I)
DOCS = re.compile(r'^((read ?me|changelog|changes|licen[cs]e|credits|install(ation)?|instructions?)'
                  r'([ ._-][^/]*)?\.(txt|md|html?|pdf|rtf)|[^/]*\.url)$', re.I)
UNITY_ROOT = {'bepinex', 'melonloader', 'doorstop_config.ini', '.doorstop_version', 'winhttp.dll', 'version.dll'}
UNITY_BEP = {'plugins', 'config', 'patchers', 'core', 'monomod'}
BETHESDA_EXT = ('.esp', '.esm', '.esl', '.bsa', '.ba2')
BETHESDA_DIRS = {'meshes', 'textures', 'scripts', 'interface', 'sound', 'music', 'skse', 'f4se', 'seq',
                 'strings', 'materials', 'shaders', 'video', 'lodsettings', 'mcm', 'source', 'grass',
                 'netscriptframework', 'calientetools', 'actors', 'tools'}
RPGM_DIRS = {'www', 'js', 'img', 'data', 'audio', 'fonts', 'movies', 'icon', 'css', 'effects'}
PAK_EXT = ('.pak', '.utoc', '.ucas', '.sig')
RENPY_EXT = ('.rpy', '.rpyc', '.rpa', '.rpym', '.rpymc')
LABELS = {
    'bepinex': 'мод BepInEx со своими папками', 'bepinex-plugin': 'плагин BepInEx',
    'ue-pak': 'пак Unreal → Content/Paks/~mods', 'ue4ss-lua': 'Lua-мод UE4SS',
    'bethesda': 'мод Bethesda → Data', 'renpy': "патч Ren'Py → game",
    'rpgm-script': 'JS-плагин RPG Maker (через меню модов GameSmith)',
    'overlay': 'файлы поверх папок игры', 'unknown': 'раскладка не распознана',
}


def _kind_of(path):
    low = path.lower()
    if os.path.isdir(path):
        return 'dir'
    if low.endswith('.zip') and zipfile.is_zipfile(path):
        return 'zip'
    if low.endswith(ARCHIVES):
        return 'archive'
    return 'file'


def _bsdtar_list(path):
    tool = shutil.which('bsdtar')
    if not tool:
        raise ValueError('Для 7z/rar нужен bsdtar (пакет libarchive)')
    out = subprocess.run([tool, '-tvf', path], capture_output=True, text=True, timeout=60,
                         env=dict(os.environ, LC_ALL='C'))
    if out.returncode:
        raise ValueError('Архив не читается: ' + out.stderr.strip()[:200])
    rows = []
    for line in out.stdout.splitlines():
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        if parts[0].startswith('l'):
            raise ValueError('Символические ссылки в моде не поддерживаются')
        if parts[0].startswith('-'):
            rows.append((parts[8], int(parts[4]) if parts[4].isdigit() else 0))
    return rows


def entries(path):
    """List relative file paths and sizes, rejecting links and paths outside the mod."""
    kind = _kind_of(path)
    if kind == 'dir':
        rows = []
        for folder, dirs, names in os.walk(path, followlinks=False):
            for entry in dirs + names:
                if os.path.islink(os.path.join(folder, entry)):
                    raise ValueError('Символические ссылки в моде не поддерживаются')
            rows += [(os.path.relpath(os.path.join(folder, n), path).replace(os.sep, '/'),
                      os.path.getsize(os.path.join(folder, n))) for n in names]
    elif kind == 'zip':
        with zipfile.ZipFile(path) as z:
            rows = []
            for info in z.infolist():
                if info.is_dir():
                    continue
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError('Символические ссылки в моде не поддерживаются')
                rows.append((info.filename, info.file_size))
    elif kind == 'archive':
        rows = _bsdtar_list(path)
    else:
        rows = [(os.path.basename(path), os.path.getsize(path))]
    out, total = [], 0
    for name, size in rows:
        name = name.replace('\\', '/').removeprefix('./')
        if not net.safe_join('/m', name):
            raise ValueError('Недопустимый путь в моде: ' + name)
        total += size
        out.append((name, size))
    if len(out) > MM.MAX_FILES or total > MM.MAX_BYTES:
        raise ValueError('Мод слишком велик')
    return out


def suggest_name(path):
    stem = os.path.basename(os.path.normpath(path))
    for ext in sorted(ARCHIVES + ('.js', '.dll', '.pak', '.esp', '.rpy'), key=len, reverse=True):
        if stem.lower().endswith(ext):
            stem = stem[:-len(ext)]
            break
    stem = re.sub(r'-\d{3,}(-\w+)*$', '', stem)
    name = ' '.join(stem.replace('_', ' ').replace('-', ' ').split())
    return name if len(name) >= 2 else 'Мод'


def _listdir_lower(path):
    try:
        return {n.lower() for n in os.listdir(path)}
    except OSError:
        return set()


def _ue_project(root):
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if name != 'Engine' and os.path.isdir(os.path.join(root, name, 'Content', 'Paks')):
            return name
    return None


def _ue4ss_mods(root):
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        for tail in ('Binaries/Win64/ue4ss/Mods', 'Binaries/Win64/Mods'):
            if os.path.isdir(os.path.join(root, name, tail)):
                return f'{name}/{tail}'
    return None


def _markers(game):
    eng = game['engine']
    out = _listdir_lower(game['root']) | {'fomod', 'bepinex', 'melonloader'}
    if eng == 'unity':
        out |= UNITY_ROOT | UNITY_BEP
    if _bethesda(game):
        out |= {'data'} | BETHESDA_DIRS
    if eng == 'renpy':
        out |= {'game'}
    if eng.startswith('rpgmaker'):
        out |= RPGM_DIRS
    if eng == 'unreal':
        out |= {'content', 'binaries', 'engine', 'scripts', 'mods'}
    return out


def _bethesda(game):
    return str(game.get('steam_appid') or '') in MM.DATA_ROOT_APPS


def _strip(names, markers):
    strip = ''
    rest = list(names)
    while rest and all('/' in n for n in rest):
        top = rest[0].split('/')[0]
        if top.lower() in markers or any(n.split('/')[0] != top for n in rest):
            break
        strip += top + '/'
        rest = [n[len(top) + 1:] for n in rest]
    return strip


def _ue4ss_plan(game, names, path, out):
    mods_dir = _ue4ss_mods(game['root'])
    if not mods_dir:
        out['warnings'].append('UE4SS в игре не найден: Lua-мод некому загрузить. Поставь загрузчик '
                               'в «Настройках» игры и попробуй снова.')
        mods_dir = 'Mods'
    folders = sorted({n[:-len('scripts/main.lua')] for n in names
                      if n.lower().endswith('scripts/main.lua')}, key=len, reverse=True)
    own = paths.safe_name(suggest_name(path).replace(' ', ''), 60)
    for folder in folders:
        mod = folder.rstrip('/').split('/')[-1] if folder else own
        for n in names:
            if n.startswith(folder) and n not in out['files']:
                out['files'][n] = f'{mods_dir}/{mod}/{n[len(folder):]}'
        enabled = f'{mods_dir}/{mod}/enabled.txt'
        if enabled not in out['files'].values():
            out['extra'][enabled] = ''
    out['skip'] += [n for n in names if n not in out['files']]
    out['notes'].append('UE4SS включает мод по файлу enabled.txt в его папке — mods.txt не трогаю.')
    return 'ue4ss-lua', ''


def _classify(game, rel, out):
    """Infer mod type and destination after removing the wrapper directory."""
    eng, root = game['engine'], game['root']
    tops = {r.split('/')[0].lower() for r in rel}
    top_files = [r.lower() for r in rel if '/' not in r]
    if tops & {'bepinex', 'melonloader'}:
        return 'bepinex', ''
    if eng == 'unity':
        if tops & UNITY_ROOT or any(t.endswith('_data') for t in tops):
            return ('bepinex' if 'bepinex' in tops else 'overlay'), ''
        if all(r.split('/')[0].lower() in UNITY_BEP for r in rel if '/' in r) and len(top_files) < len(rel):
            return 'bepinex', 'BepInEx'
        if len(top_files) == len(rel) and any(r.endswith('.dll') for r in top_files):
            return 'bepinex-plugin', 'BepInEx/plugins'
    if eng == 'unreal':
        if any('content/paks/' in r.lower() for r in rel):
            return 'overlay', ''
        if all(r.lower().endswith(PAK_EXT) for r in rel):
            project = _ue_project(root)
            if not project:
                out['warnings'].append('Не нашёл <Проект>/Content/Paks в папке игры — некуда класть пак.')
                return 'ue-pak', 'Content/Paks/~mods'
            return 'ue-pak', f'{project}/Content/Paks/~mods'
    if _bethesda(game):
        if 'data' in tops:
            return 'bethesda', ''
        if tops & BETHESDA_DIRS or any(r.endswith(BETHESDA_EXT) for r in top_files):
            return 'bethesda', 'Data'
    if eng == 'renpy':
        if 'game' in tops:
            return 'renpy', ''
        if top_files and all(r.endswith(RENPY_EXT) for r in top_files):
            return 'renpy', 'game'
    if eng.startswith('rpgmaker') and tops & RPGM_DIRS:
        mv_www = eng == 'rpgmaker-mv' and 'www' not in tops and os.path.isdir(os.path.join(root, 'www'))
        return 'overlay', 'www' if mv_www else ''
    if tops <= _listdir_lower(root):
        return 'overlay', ''
    out['warnings'].append('Не понял, куда класть эти файлы: папки мода не совпадают с папками игры. '
                           'Укажи, куда класть, или проверь, тот ли это архив.')
    return 'unknown', ''


def plan(game, path, target=None):
    """Describe the proposed installation and map mod files to game paths."""
    path = os.path.realpath(os.path.expanduser(path))
    if not os.path.exists(path):
        raise ValueError('Нет такого файла или папки: ' + path)
    names = [n for n, _size in entries(path) if not JUNK.search(n)]
    if not names:
        raise ValueError('В моде нет файлов')
    out = {'source': path, 'name': suggest_name(path), 'files': {}, 'skip': [], 'extra': {},
           'warnings': [], 'notes': [], 'strip': '', 'target': ''}
    eng = game['engine']
    if eng.startswith('rpgmaker') and len(names) == 1 and names[0].lower().endswith('.js'):
        kind, out['files'] = 'rpgm-script', {names[0]: names[0]}
    elif eng == 'unreal' and any(n.lower().endswith('scripts/main.lua') for n in names):
        kind, _ = _ue4ss_plan(game, names, path, out)
    else:
        strip = _strip(names, _markers(game))
        rel = {n: n[len(strip):] for n in names}
        fomod = [n for n, r in rel.items() if r.split('/')[0].lower() == 'fomod']
        if fomod:
            out['warnings'].append('Внутри FOMOD-установщик с выбором вариантов — сам его не прохожу. '
                                   'Распакуй нужный вариант в папку и поставь его «Из папки».')
        docs = [n for n, r in rel.items() if '/' not in r and DOCS.match(r)]
        body = {n: r for n, r in rel.items() if n not in docs and n not in fomod}
        if not body:
            raise ValueError('В моде только описание, файлов для игры нет')
        kind, auto = _classify(game, list(body.values()), out)
        if target is not None and kind == 'unknown':
            out['warnings'].clear()
        dest = auto if target is None else target.strip().strip('/')
        out.update(strip=strip, target=dest, skip=sorted(docs + fomod),
                   files={n: f'{dest}/{r}' if dest else r for n, r in body.items()})
    for rel_path in list(out['files'].values()) + list(out['extra']):
        MM._target(game, rel_path)
    if out['skip']:
        out['notes'].append(f'Не ставлю {len(out["skip"])} файл(ов) описания/установщика: '
                            + ', '.join(os.path.basename(s) for s in out['skip'][:4]))
    out.update(kind=kind, label=LABELS[kind], count=len(out['files']) + len(out['extra']),
               ok=not out['warnings'])
    return out


def _fill(game, path, files, stage):
    kind = _kind_of(path)
    unpack = None
    try:
        if kind == 'archive':
            unpack = tempfile.mkdtemp(dir=MM._base(game), prefix='.unpack-')
            done = subprocess.run([shutil.which('bsdtar') or 'bsdtar', '-xf', path, '-C', unpack,
                                   '--no-same-owner', '--no-same-permissions'],
                                  capture_output=True, text=True, timeout=1800)
            if done.returncode:
                raise ValueError('Архив не распаковался: ' + done.stderr.strip()[:200])
        zf = zipfile.ZipFile(path) if kind == 'zip' else None
        try:
            for src, rel in files.items():
                dest = net.safe_join(stage, rel)
                if not dest:
                    raise ValueError('Недопустимый путь мода: ' + rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if zf:
                    with zf.open(src) as fin, open(dest, 'wb') as fout:
                        shutil.copyfileobj(fin, fout)
                    continue
                origin = (path if kind == 'file' else net.safe_join(unpack or path, src))
                if not origin or os.path.islink(origin) or not os.path.isfile(origin):
                    raise ValueError('Файл мода не найден или это ссылка: ' + src)
                shutil.copyfile(origin, dest)
        finally:
            if zf:
                zf.close()
    finally:
        if unpack:
            shutil.rmtree(unpack, ignore_errors=True)


def install(game, path, name='', target=None):
    """Store the planned mod disabled until the player enables it."""
    if game.get('online') or game.get('anticheat'):
        raise ValueError('Моды недоступны для сетевой игры или игры с античитом')
    p = plan(game, path, target)
    if not p['ok']:
        raise ValueError(' '.join(p['warnings']))
    name = name.strip() or p['name']
    if p['kind'] == 'rpgm-script':
        src = next(iter(p['files']))
        if _kind_of(p['source']) == 'zip':
            with zipfile.ZipFile(p['source']) as z:
                code = z.read(src).decode('utf-8')
        else:
            with open(p['source'] if _kind_of(p['source']) == 'file' else os.path.join(p['source'], src),
                      encoding='utf-8') as fh:
                code = fh.read()
        return MM.create_script(game, name, code)
    stage = tempfile.mkdtemp(dir=paths.ensure(MM._base(game)), prefix='.stage-')
    try:
        _fill(game, p['source'], p['files'], stage)
        for rel, text in p['extra'].items():
            dest = net.safe_join(stage, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, 'w', encoding='utf-8') as fh:
                fh.write(text)
        dests = list(p['files'].values())
        loader = (game['engine'] == 'unity' and any(d.startswith('BepInEx/plugins/') for d in dests)
                  and not any(d.lower().startswith('bepinex/core/') for d in dests))
        seed = 'layout:' + (MM._sha(p['source']) if os.path.isfile(p['source']) else p['source'])
        return MM.import_tree(game, stage, name, seed, requires_loader=loader)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
