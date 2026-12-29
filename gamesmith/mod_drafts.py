"""Eliza's source drafts stay outside the game until a loader path is proven."""
import hashlib
import json
from pathlib import Path

from gamesmith import paths

ALLOWED = {
    'unity': {'.cs', '.json', '.cfg'},
    'unreal': {'.cpp', '.h', '.ini', '.json', '.lua', '.uplugin'},
    'godot': {'.gd', '.tscn', '.tres', '.json'},
    'gamemaker': {'.gml', '.json', '.txt'},
    'unknown': {'.lua', '.json', '.ini', '.cfg', '.txt'},
    'renpy': {'.rpy'},
}
MAX_SOURCE = 64 * 1024


def _base(game):
    key = hashlib.sha256(str(Path(game['root']).resolve()).encode()).hexdigest()[:20]
    return Path(paths.data_dir()) / 'mod_drafts' / key


def list_drafts(game):
    base = _base(game)
    rows = []
    if base.is_dir():
        for manifest in sorted(base.glob('*/manifest.json')):
            if manifest.is_symlink() or manifest.parent.is_symlink():
                continue
            try:
                data = json.loads(manifest.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                rows.append({key: data.get(key) for key in ('name', 'engine', 'file', 'path', 'status')})
    return rows[:100]


def create(game, name, filename, content):
    """Store one immutable source file; a draft is never presented as a working mod."""
    if game.get('online') or game.get('anticheat'):
        raise ValueError('Черновики модов для сетевой игры или игры с античитом недоступны')
    engine = game.get('engine', 'unknown')
    if engine not in ALLOWED:
        raise ValueError('Для движка пока нет шаблона исходника')
    name = ' '.join(str(name).split())
    if not 2 <= len(name) <= 80:
        raise ValueError('Название черновика — от 2 до 80 символов')
    filename = str(filename).strip()
    if filename != Path(filename).name or filename != paths.safe_name(filename) \
            or filename in ('', '.', '..') or filename.startswith('.') \
            or '/' in filename or '\\' in filename or Path(filename).suffix.casefold() not in ALLOWED[engine]:
        raise ValueError('Недопустимое имя исходника для этого движка')
    raw = content.encode('utf-8')
    if not raw or len(raw) > MAX_SOURCE or b'\x00' in raw:
        raise ValueError('Исходник должен быть текстом от 1 до 64 КБ')
    digest = hashlib.sha256((name + '\0' + filename).encode() + raw).hexdigest()[:16]
    folder = _base(game) / digest
    if folder.is_symlink():
        raise ValueError('Папка черновика не может быть ссылкой')
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / filename
    if source.is_symlink() or (folder / 'manifest.json').is_symlink():
        raise ValueError('Файлы черновика не могут быть ссылками')
    if source.exists() and source.read_bytes() != raw:
        raise ValueError('Черновик с этим именем уже отличается')
    paths.atomic_write(str(source), content)
    manifest = {'name': name, 'engine': engine, 'file': filename, 'path': str(source),
                'status': 'исходник; требуется сборка или подтверждённый загрузчик'}
    paths.atomic_write(str(folder / 'manifest.json'), json.dumps(manifest, ensure_ascii=False))
    return manifest
