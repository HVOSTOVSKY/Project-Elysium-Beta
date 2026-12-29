"""Reversible menu installation for local RPG Maker, Ren'Py and Godot projects."""

import base64
import hashlib
import json
import os
import re
from pathlib import Path

from gamesmith import detect, godot, paths

MANIFEST = 'gamesmith.manifest.json'
COMPAT_NAME = 'gamesmith.compat.js'
MENU_NAME = 'gamesmith.menu.js'
INDEX_NAME = 'gamesmith.index.json'
MARK_OPEN = '<!-- gamesmith:begin -->'
MARK_CLOSE = '<!-- gamesmith:end -->'
LIMIT = 16 * 1024 * 1024


class PatchError(ValueError):
    """The requested game change cannot be completed without losing data."""


def _state(root):
    identity = os.path.normcase(str(Path(root).resolve()))
    key = hashlib.sha256(identity.encode()).hexdigest()
    return Path(paths.state_dir()) / 'overlays' / (key + '.json')


def is_patched(root):
    return _state(root).is_file()


def _read(path):
    if path.resolve() != path:
        raise PatchError(f'Путь содержит ссылку: {path.name}')
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > LIMIT:
        raise PatchError(f'Неожиданный файл: {path.name}')
    return path.read_bytes()


def _digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _write(path, data):
    if data is None:
        path.unlink(missing_ok=True)
    else:
        paths.atomic_write(str(path), data)


def _asset(directory, filename):
    folder = Path(paths.OVERLAY_DIR).resolve()
    if Path(directory).resolve() != folder:
        raise PatchError('Выберите комплектные файлы GameSmith.')
    data = _read(folder / filename)
    if not data:
        raise PatchError(f'Не найден {filename}')
    return data


def _detect(root, engines):
    from gamesmith.play import gameplay_locked
    game = detect.detect(str(root))
    if game['engine'] not in engines or game.get('protected') or gameplay_locked(game):
        raise PatchError('Дополнения доступны только для поддерживаемых локальных игр.')
    return game


class _Plan:
    """The profile journal is written before game files and survives an interrupted write."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.file = _state(self.root)
        self.current = {}
        self.original = {}
        self.desired = {}
        self.rows = {}
        if self.file.exists():
            saved = json.loads(self.file.read_text(encoding='utf-8'))
            if saved['root'] != str(self.root):
                raise PatchError('Другой каталог игры.')
            self.rows = saved['files']
            for name, row in self.rows.items():
                path = Path(name)
                if not path.is_absolute() or '..' in path.parts or not (
                    path.is_relative_to(self.root) or path.name == 'gamesmith.gd'
                ):
                    raise PatchError('Некорректный путь в журнале.')
                original = row['before']
                self.original[path] = None if original is None else base64.b64decode(original, validate=True)
                now = self.current[path] = _read(path)
                if _digest(now) not in row['accepted']:
                    raise PatchError(f'{path.name} изменён после установки. Сохраните изменения отдельно.')
                self.desired[path] = self.original[path]

    def source(self, path):
        if path not in self.current:
            self.current[path] = self.original[path] = _read(path)
        return self.original[path]

    def set(self, path, data, *, replace=False):
        if self.source(path) is not None and not replace:
            raise PatchError(f'{path.name} уже существует. Файл оставлен без изменений.')
        self.desired[path] = data

    def _save(self, rows):
        if rows:
            paths.atomic_write(str(self.file), json.dumps({'root': str(self.root), 'files': rows}))
        else:
            self.file.unlink(missing_ok=True)

    def commit(self):
        pending, final = {}, {}
        for path, data in self.desired.items():
            original = self.original[path]
            if data == original and self.current[path] == original:
                continue
            before = None if original is None else base64.b64encode(original).decode()
            pending[str(path)] = dict(before=before, accepted=[_digest(self.current[path]), _digest(data)])
            if data != original:
                final[str(path)] = dict(before=before, accepted=[_digest(data)])
        if not pending and not self.rows:
            return
        self._save(pending)
        done = []
        try:
            for path, data in self.desired.items():
                if self.current[path] == data:
                    continue
                if _read(path) != self.current[path]:
                    raise PatchError(f'Файл изменился во время установки: {path.name}')
                _write(path, data)
                done.append(path)
            self._save(final)
        except (ValueError, OSError) as error:
            for path in reversed(done):
                if _read(path) != self.desired[path]:
                    raise PatchError('Изменения в файлах игры прервали откат.') from error
                _write(path, self.current[path])
            self._save(self.rows)
            raise PatchError(f'Установка прервана: {error}') from error


def revert(root):
    if is_patched(root):
        plan = _Plan(root)
        script = plan.root / 'game/gamesmith.rpy'
        if str(script) in plan.rows and plan.current[script] is not None:
            cache = script.with_suffix('.rpyc')
            compiled = _read(cache)
            if compiled is not None:
                if not compiled.startswith(b'RENPY RPC2'):
                    raise PatchError('Неизвестный gamesmith.rpyc. Сохраните файл отдельно.')
                archive = plan.file.parent / 'renpy' / (_digest(compiled) + '.rpyc')
                if _read(archive) != compiled:
                    paths.atomic_write(str(archive), compiled)
                if _read(archive) != compiled:
                    raise PatchError('Не удалось сохранить копию gamesmith.rpyc.')
                plan.current[cache] = compiled
                plan.original[cache] = plan.desired[cache] = None
        plan.commit()


def game_layout(root):
    for folder in (Path(root).resolve() / 'www', Path(root).resolve()):
        index = folder / 'index.html'
        if index.is_file() and index.resolve() == index:
            return str(folder), str(index)
    raise PatchError('Не найден локальный index.html')


def apply(root, overlay_dir, index_src=None, with_menu=True):
    from gamesmith.play import script_index

    plan = _Plan(root)
    game = _detect(plan.root, ('rpgmaker-mv', 'rpgmaker-mz'))
    base = Path(game['web_root'])
    index = base / 'index.html'
    raw = plan.source(index)
    if not raw or MARK_OPEN.encode() in raw or MARK_CLOSE.encode() in raw:
        raise PatchError('Отсутствует index.html или уже установлено стороннее меню.')
    html = script_index(game, base, raw)
    match = re.search(rb'</body\s*>', html, re.I)
    if not match:
        raise PatchError('Не найден конец body в index.html.')
    scripts = [COMPAT_NAME]
    plan.set(base / COMPAT_NAME, _asset(overlay_dir, 'compat.js'))
    if with_menu:
        plan.set(base / MENU_NAME, _asset(overlay_dir, 'menu.js'))
        scripts.append(MENU_NAME)
        if index_src:
            info = _read(Path(index_src).absolute())
            if info and isinstance(json.loads(info), dict):
                plan.set(base / INDEX_NAME, info)
    section = MARK_OPEN + ''.join(f'<script src="{s}"></script>' for s in scripts) + MARK_CLOSE
    pos = match.start()
    plan.set(index, html[:pos] + section.encode() + html[pos:], replace=True)
    package = plan.root / 'package.json'
    if body := plan.source(package):
        cfg = json.loads(body.decode('utf-8-sig'))
        if not isinstance(cfg, dict):
            raise PatchError('Некорректный package.json')
        changed = False
        args = cfg.get("chromium-args")
        if isinstance(args, str) and "--disable-devtools" in args.split():
            cfg["chromium-args"] = re.sub(r"(?<!\S)--disable-devtools(?!\S)", "", args).strip()
            changed = True
        if not str(cfg.get('name') or '').strip():
            slug = re.sub('[^a-z0-9]+', '-', plan.root.name.lower()).strip('-')[:40]
            cfg['name'] = 'gs-' + (slug or _state(plan.root).stem[:12])
            changed = True
        if changed:
            plan.set(package, json.dumps(cfg, ensure_ascii=False, indent=2).encode(), replace=True)
    plan.commit()
    return ['Установлено чит-меню GameSmith (F10).' if with_menu else 'Включена совместимость NW.js.']


def apply_renpy(root, overlay_dir):
    plan = _Plan(root)
    _detect(plan.root, ('renpy',))
    script = plan.root / 'game/gamesmith.rpy'
    if _read(script.with_suffix('.rpyc')) is not None and str(script) not in plan.rows:
        raise PatchError('Обнаружена чужая скомпилированная версия меню.')
    plan.set(script, _asset(overlay_dir, 'gamesmith.rpy'))
    plan.commit()
    return ['Установлено меню Ren’Py (F10).']


def godot_user_dir(game):
    pck = Path(game['root']) / game['pck']
    if pck.is_symlink() or pck.parent != Path(game['root']):
        raise PatchError('Некорректный путь к проекту.')
    settings = godot.project_settings(str(pck))
    if not settings:
        raise PatchError('Сначала укажите каталог данных проекта Godot.')
    home = Path(paths.xdg_data_home()).resolve()
    engine = 'godot'
    if game.get('run') != detect.NATIVE:
        from gamesmith.runners import prefix_for
        home = Path(godot.wine_appdata(prefix_for(game))).resolve()
        engine = 'Godot'
    folder = godot.user_dir(settings, str(home), engine)
    if not folder or not Path(folder).resolve().is_relative_to(home) or Path(folder).resolve() == home:
        raise PatchError('Некорректное расположение данных Godot.')
    return Path(folder)


def apply_godot(root, overlay_dir, user_dir=None, game=None):
    plan = _Plan(root)
    detected = _detect(plan.root, ('godot',))
    if not str(detected.get('godot_version') or '').startswith('4.'):
        raise PatchError('Нужен Godot 4.')
    folder = godot_user_dir(detected)
    if user_dir is not None and Path(user_dir).resolve() != folder:
        raise PatchError('Каталог не совпадает с настройками Godot.')
    cfg = plan.root / 'override.cfg'
    source = plan.source(cfg) or b''
    if re.search(rb'(?mi)^\s*GameSmith\s*=', source):
        raise PatchError('В проекте уже есть автозагрузка GameSmith.')
    section = re.search(rb'(?mi)^[ \t]*\[autoload\][^\r\n]*$', source.replace(b'\r\n', b'\n'))
    content = source.replace(b'\r\n', b'\n')
    if not section:
        content = content.rstrip() + b'\n[autoload]'
    pos = section.end() if section else len(content)
    updated = content[:pos] + b'\nGameSmith="*user://gamesmith.gd"\n' + content[pos:]
    plan.set(folder / 'gamesmith.gd', _asset(overlay_dir, 'gamesmith.gd'))
    plan.set(cfg, updated, replace=True)
    plan.commit()
    return ['Установлено меню Godot (F10).']
