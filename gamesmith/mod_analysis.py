"""Bounded, read-only evidence about an installed game's modding surface."""
import os
from collections import Counter
from pathlib import Path

MAX_FILES = 12_000
MAX_READ = 64 * 1024
TEXT_EXT = {'.cfg', '.csv', '.gd', '.gml', '.h', '.ini', '.js', '.json', '.lua',
            '.md', '.rpy', '.toml', '.tscn', '.tres', '.txt', '.xml', '.yaml', '.yml'}
PRIVATE_PARTS = {'saves', 'savegames', 'userdata', 'user_data', 'profiles', '.git'}
PRIVATE_NAMES = ('password', 'secret', 'credential', 'token', 'apikey', 'api_key')
INTERESTING = {'.dll', '.pak', '.utoc', '.ucas', '.pck', '.rpa', '.rpy', '.js',
               '.gd', '.gml', '.json', '.ini', '.cfg', '.win'}
STEPS = {
    'unity': [
        'Определи Mono или IL2CPP и версию игры по найденным файлам.',
        'Проверь, установлен ли подходящий BepInEx и читает ли он plugins/ в журнале запуска.',
        'Для кодового мода собери DLL под найденный backend и версии игровых сборок; исходник .cs хранится как черновик.',
        'Для ресурсов собери AssetBundle совместимой версии и обеспечь его загрузку кодом игры или плагина.',
        'Подключи DLL через ModLoader выключенной, проверь файлы и конфликт, затем включи и проверь лог.'
    ],
    'unreal': [
        'Выясни версию движка и формат контейнеров: PAK или IoStore.',
        'Изучи путь загрузки модов конкретной игры; простая папка Content/Paks не гарантирует поддержку.',
        'Для новых ассетов нужен проект и cooking под совместимую версию; сырой .uasset/.cpp не готов к установке.',
        'Подключи готовый пакет через профиль и проверь пересечения файлов и фактическую загрузку.'
    ],
    'godot': [
        'Уточни версию Godot, C# или GDScript и способ загрузки дополнительных пакетов в конкретной игре.',
        'Для ресурса подготовь совместимый проект и экспортируй PCK/ZIP; порядок загрузки пакетов влияет на замены.',
        'Если игра не вызывает load_resource_pack или свой загрузчик, файл рядом с EXE не станет модом.',
        'Подключи пакет по подтверждённому пути и проверь загрузку в игре.'
    ],
    'gamemaker': [
        'Проверь data.win и внешние datafiles; не считай данные архива исходниками GML.',
        'Найди в игре подтверждённый способ чтения внешних файлов или существующий загрузчик модов.',
        'Подготовь исходник или данные под найденный механизм; не изменяй data.win автоматически.',
        'Проверяй изменения на отдельном профиле и сверяй результат в игре.'
    ],
    'renpy': [
        'Изучи .rpy и .rpa, названия меток и init-приоритеты.',
        'Подготовь отдельный .rpy исходник вне игры и проверь синтаксис в подходящей версии Ren\'Py.',
        'При установке учитывай создаваемый движком .rpyc, чтобы отключение действительно убрало код.'
    ],
    'rpgmaker-mv': ['Прочитай индекс переключателей и переменных.', 'Подготовь JS-черновик или действие F10.',
                    'Включи мод после проверки исходника и проверь игру.'],
    'rpgmaker-mz': ['Прочитай индекс переключателей и переменных.', 'Подготовь JS-черновик или действие F10.',
                    'Включи мод после проверки исходника и проверь игру.'],
}
DOCS = {
    'unity': 'https://docs.unity3d.com/Manual/AssetBundles-Workflow.html',
    'unreal': 'https://dev.epicgames.com/documentation/en-us/unreal-engine/packaging-your-project',
    'godot': 'https://docs.godotengine.org/en/stable/tutorials/export/exporting_pcks.html',
    'gamemaker': 'https://manual.gamemaker.io/lts/en/Settings/Included_Files.htm',
    'renpy': 'https://www.renpy.org/doc/html/lifecycle.html',
}


def _root(game):
    root = Path(game['root']).expanduser().resolve()
    if not root.is_dir():
        raise ValueError('Папка игры недоступна')
    return root


def _inside(root, relative):
    candidate = Path(relative)
    if (candidate.is_absolute() or not candidate.parts or
            any(part in ('', '.', '..') or part.startswith('.') for part in candidate.parts)):
        raise ValueError('Укажи относительный путь внутри игры')
    if any(':' in part or part.casefold() in PRIVATE_PARTS or
           any(word in part.casefold() for word in PRIVATE_NAMES) for part in candidate.parts):
        raise ValueError('Личные файлы и ключи не читаются')
    current = root
    for part in candidate.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError('Символические ссылки не читаются')
    resolved = current.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError('Путь выходит из папки игры')
    return resolved


def read_text(game, relative):
    """Return a small text asset, never a save, key, symlink or binary archive."""
    root = _root(game)
    file = _inside(root, relative)
    if file.suffix.casefold() not in TEXT_EXT or not file.is_file():
        raise ValueError('Можно читать только текстовый файл игры')
    if file.stat().st_size > MAX_READ:
        raise ValueError('Файл больше 64 КБ; выбери меньший исходник')
    raw = file.read_bytes()
    if b'\x00' in raw:
        raise ValueError('Файл содержит двоичные данные')
    try:
        content = raw.decode('utf-8-sig')
    except UnicodeDecodeError as fault:
        raise ValueError('Файл не в UTF-8; автоматическое чтение остановлено') from fault
    return {'path': str(file.relative_to(root)), 'size': len(raw), 'content': content}


def inspect(game):
    """Summarize layout without opening large game archives or following links."""
    root = _root(game)
    counts = Counter()
    sample_counts = Counter()
    samples = []
    entries = 0
    truncated = False
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not (Path(folder) / d).is_symlink()
                         and d.casefold() not in PRIVATE_PARTS)
        for name in sorted(names):
            file = Path(folder) / name
            if file.is_symlink() or not file.is_file():
                continue
            entries += 1
            if entries > MAX_FILES:
                truncated = True
                break
            extension = file.suffix.casefold() or '(без расширения)'
            counts[extension] += 1
            if extension in INTERESTING and len(samples) < 100 and sample_counts[extension] < 12:
                samples.append(str(file.relative_to(root)))
                sample_counts[extension] += 1
        if truncated:
            break
    engine = game.get('engine', 'unknown')
    evidence = []
    route = ''
    limit = ''
    if engine == 'unity':
        mono = any(root.glob('*_Data/Managed/Assembly-CSharp.dll'))
        il2cpp = (root / 'GameAssembly.dll').is_file() or bool(list(root.glob('*_Data/il2cpp_data')))
        evidence = (['Assembly-CSharp.dll: Mono'] if mono else []) + (['GameAssembly.dll или il2cpp_data: IL2CPP'] if il2cpp else [])
        route = 'Для кода: BepInEx-плагин DLL под обнаруженный Mono или IL2CPP; для ресурсов: AssetBundle при известной версии Unity и загрузчике.'
        limit = 'Файл .cs сам по себе игрой не загружается. Для DLL нужна сборка и проверка совместимости; AssetBundle должен загружаться кодом игры или плагина.'
    elif engine == 'unreal':
        pak = counts['.pak'] > 0
        iostore = counts['.utoc'] > 0
        evidence = (['Обнаружены PAK-контейнеры'] if pak else []) + (['Обнаружен IoStore'] if iostore else [])
        route = 'Готовые PAK/IoStore-моды устанавливаются в путь, который загружает конкретная игра; порядок и заменяемые файлы проверь отдельно.'
        limit = 'Исходник .cpp или сырой ассет не становится модом без подходящего Unreal-проекта, версии движка и cooking/packaging.'
    elif engine == 'godot':
        evidence = ['Обнаружен PCK'] if game.get('pck') else []
        route = 'PCK/ZIP можно подключить, если игра вызывает load_resource_pack; для новых ресурсов нужен проект совместимой версии Godot.'
        limit = 'Положенный рядом .gd или .pck не подключится автоматически, если игра не реализовала загрузку модов.'
    elif engine == 'gamemaker':
        evidence = ['Обнаружен data.win'] if (root / 'data.win').is_file() else []
        route = 'Сначала выясни, читает ли игра внешние datafiles или имеет собственный загрузчик модов; подготовь текстовые данные только для подтверждённого пути.'
        limit = 'data.win — упакованные данные игры. GameSmith не переписывает их и не обещает универсальную загрузку GML.'
    elif engine == 'renpy':
        evidence = ['Папка game/'] if (root / 'game').is_dir() else []
        route = 'Сценарные моды .rpy читаются из game/; Элиза может подготовить исходник отдельно от игры.'
        limit = 'При установке проверяй имена меток и init-приоритеты. Ren\'Py создаёт .rpyc; его безопасное отключение требует отдельного учёта.'
    elif engine in ('rpgmaker-mv', 'rpgmaker-mz'):
        evidence = ['Найдены JS и data/'] if game.get('web_root') else []
        route = 'GameSmith создаёт черновики JS и проверенные действия F10 по данным игры; включение мода — отдельно.'
        limit = 'Зашифрованные данные и нестандартный загрузчик требуют отдельной проверки.'
    else:
        route = 'Изучи найденные текстовые конфиги, скрипты и содержимое папок; выбери формат мода только после подтверждения механизма загрузки.'
        limit = 'GameSmith не предполагает универсального способа подменить код неизвестного движка.'
    loader = None
    if engine in ('unity', 'unreal'):
        from gamesmith.modloaders import status
        loader = status(game)
    return {'name': game.get('name', root.name), 'engine': engine, 'root': str(root),
            'files_scanned': min(entries, MAX_FILES), 'truncated': truncated,
            'extensions': dict(counts.most_common(16)), 'sample_paths': samples,
            'evidence': evidence, 'route': route, 'limit': limit,
            'steps': STEPS.get(engine, ['Найди подтверждённый способ загрузки модов в этой игре.',
                                        'Подготовь исходник вне игры и проверь формат перед установкой.']),
            'documentation': DOCS.get(engine, ''), 'loader': loader}
