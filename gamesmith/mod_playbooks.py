"""Engine-specific instructions grounded in evidence from the installed game.

These are operational guides for Eliza, not promises that every exported game
accepts new code. A guide separates source drafts, build artifacts and an
observed loader before it suggests installation.
"""
from gamesmith import mod_analysis

COMMON = [
    'Начни с gamesmith(action="inspect", query=game): зафиксируй движок, версию, файлы и состояние загрузчика.',
    'Читай только нужные небольшие текстовые файлы через gamesmith_game_file; архивы и DLL не считай исходниками.',
    'Сверь существующие моды и конфликты через gamesmith(action="mods", query=game).',
    'Покажи человеку точные файлы, назначения и ожидаемый эффект; сохрани исходник отдельно от игры.',
    'Для установки используй профиль GameSmith и проверяй результат по журналу загрузчика и в самой игре.',
]

PLAYBOOKS = {
    'unity': {
        'workflow': [
            'Для Mono ищи *_Data/Managed/Assembly-CSharp.dll; для IL2CPP — GameAssembly.dll и il2cpp_data. Не смешивай их C# шаблоны.',
            'Проверь BepInEx/LogOutput.log: наличие DLL загрузчика ещё не означает, что он стартовал. Уточни версию Unity и BepInEx.',
            'Для Mono собирай BepInEx-плагин с BaseUnityPlugin и ссылками на игровые сборки. Для IL2CPP используй BasePlugin и сгенерированные interop-сборки.',
            'gamesmith_mod_draft может сохранить .cs, но .cs не загружается игрой. Собранную Windows DLL импортируй в BepInEx/plugins через GameSmith выключенной.',
            'AssetBundle собирай под совместимую версию Unity; сама по себе папка StreamingAssets не заставляет игру читать произвольный bundle.',
        ],
        'verify': ['Проверь LogOutput.log на имя плагина и ошибки загрузки.',
                   'Проверь поведение в игре и отключение мода отдельным профилем.'],
        'docs': ['https://docs.bepinex.dev/master/articles/dev_guide/plugin_tutorial/2_plugin_start.html',
                 'https://docs.unity3d.com/Manual/AssetBundles-Workflow.html'],
    },
    'unreal': {
        'workflow': [
            'Определи версию Unreal, PAK/IoStore и путь к фактически запущенному <Project>/Binaries/Win64.',
            'Если UE4SS действительно запускается, начни с Lua: Mods/<ModName>/Scripts/main.lua. Имя мода и код бери из игры и UE4SS API, не выдумывай поля объектов.',
            'Для запуска Lua-мода требуется запись <ModName> : 1 в Mods/mods.txt. Не переписывай чужие строки; сначала проверь существующий порядок.',
            'gamesmith_mod_draft сохраняет .lua вне игры. Перед установкой проверь синтаксис, зависимости и план включения; .cpp требует сборки под ABI UE4SS.',
            'Для PAK/IoStore-ассетов нужны совместимые cooking и правила загрузки конкретной игры; сырой .uasset не готовый мод.',
        ],
        'verify': ['Проверь UE4SS.log на загрузку мода и ошибки Lua.',
                   'Проверь игру и откат с выключенным профилем.'],
        'docs': ['https://docs.ue4ss.com/dev/guides/creating-a-lua-mod',
                 'https://dev.epicgames.com/documentation/en-us/unreal-engine/packaging-your-project'],
    },
    'godot': {
        'workflow': [
            'Установи версию Godot и наличие C#; не смешивай форматы Godot 3 и 4.',
            'Проверь, вызывает ли игра ProjectSettings.load_resource_pack или свой загрузчик. Наличие .pck не подтверждает поддержку дополнительных пакетов.',
            'Для GDScript/сцен подготовь исходники .gd/.tscn в проекте совместимой версии; gamesmith_mod_draft сохраняет только исходник.',
            'Экспортируй PCK/ZIP из совместимого проекта, затем подключи в обнаруженный путь загрузки. Учитывай порядок пакетов и конфликты одинаковых res:// путей.',
            'Для C# дополнительно нужна сборка DLL и подтверждённый способ её загрузки.',
        ],
        'verify': ['Проверь, что игра действительно загрузила пакет до нужной сцены.',
                   'Проверь работу и откат в отдельном профиле.'],
        'docs': ['https://docs.godotengine.org/en/stable/tutorials/export/exporting_pcks.html'],
    },
    'gamemaker': {
        'workflow': [
            'Сначала отличи data.win от внешних datafiles. data.win — упакованные данные, а не каталог редактируемых GML исходников.',
            'Изучи небольшие ini/json/txt файлы и проверь, загружает ли игра внешние данные или имеет свой mod API.',
            'gamesmith_mod_draft может сохранить .gml/.json только как исходник. Не обещай, что игра выполнит GML из папки рядом с EXE.',
            'Если подтверждённого загрузчика нет, предложи проверяемый способ уменьшить гринд через тренер памяти или игровые сохранения, не правь data.win вслепую.',
        ],
        'verify': ['Зафиксируй, какой файл игра прочитала при запуске.',
                   'Проверь изменение в игре и возможность вернуть исходное состояние.'],
        'docs': ['https://manual.gamemaker.io/lts/en/Settings/Included_Files.htm'],
    },
    'renpy': {
        'workflow': [
            'Изучи доступные .rpy, метки, экраны и init-приоритеты; .rpa и .rpyc не считай исходниками.',
            'Подготовь отдельный .rpy через gamesmith_mod_draft, не переписывай исходные сценарии игры.',
            'Проверь синтаксис подходящей версией Ren\'Py. Учитывай созданный движком .rpyc: удаление .rpy может не отключить мод.',
        ],
        'verify': ['Проверь журнал запуска Ren\'Py на ошибки сценария.',
                   'Проверь отсутствие эффекта после полного отключения .rpy и .rpyc.'],
        'docs': ['https://www.renpy.org/doc/html/lifecycle.html'],
    },
    'rpgmaker-mv': {
        'workflow': ['Прочитай индекс переключателей, переменных и предметов через gamesmith inspect.',
                     'Если хватает готового действия F10, используй gamesmith_action с подтверждённым ID.',
                     'Для нового поведения подготовь JS через gamesmith_mod; изучи существующие плагины и места встраивания.',
                     'Черновик выключен до проверки человеком; после включения запусти игру и проверь консоль.'],
        'verify': ['Проверь, что ID цели всё ещё соответствует игровым данным после обновления.',
                   'Проверь отключение мода и повторный запуск.'],
        'docs': [],
    },
    'rpgmaker-mz': {
        'workflow': ['Прочитай индекс переключателей, переменных и предметов через gamesmith inspect.',
                     'Если хватает готового действия F10, используй gamesmith_action с подтверждённым ID.',
                     'Для нового поведения подготовь JS через gamesmith_mod; изучи существующие плагины и места встраивания.',
                     'Черновик выключен до проверки человеком; после включения запусти игру и проверь консоль.'],
        'verify': ['Проверь, что ID цели всё ещё соответствует игровым данным после обновления.',
                   'Проверь отключение мода и повторный запуск.'],
        'docs': [],
    },
    'rpgmaker-rgss': {
        'workflow': [
            'Определи версию RPG Maker по RGSS DLL: скрипты Ruby для XP, VX и VX Ace несовместимы между версиями.',
            'Проверь, есть ли исходный проект и редактор скриптов. Упакованный архив RGSS не является каталогом исходников.',
            'Сначала составь план Ruby-скрипта и точку включения для конкретной версии; GameSmith пока не устанавливает такой скрипт автоматически.',
            'Если проекта нет, предложи проверяемое изменение сохранения или тренер памяти вместо слепой правки архива.',
        ],
        'verify': ['Проверь загрузку скрипта в целевой версии игры.',
                   'Проверь результат и возврат к исходному профилю.'],
        'docs': ['https://dl.degica.com/rpgmakerweb/tutorials/RPGMakerVXAceTutorial1.pdf'],
    },
    'wolfrpg': {
        'workflow': [
            'Различи доступный каталог Data и упакованный Data.wolf; пакет не даёт редактируемого проекта.',
            'Если есть исходный проект, изучи BasicData, базы и общие события в совместимой версии WOLF RPG Editor.',
            'GameSmith пока не внедряет события в Data.wolf. Подготовь описанный план изменения и проверяй его на копии проекта.',
            'Если проекта нет, используй подтверждённые внешние файлы, сохранение или тренер памяти.',
        ],
        'verify': ['Проверь событие и запись сохранения в самой игре.',
                   'Проверь откат к исходной копии.'],
        'docs': ['https://silsec.sakura.ne.jp/WolfRPGEditor/Help/01filelist.html'],
    },
    'kirikiri': {
        'workflow': [
            'Определи, какая версия KiriKiri используется и доступны ли текстовые сценарии .ks или скрипты .tjs.',
            'XP3 — архив; GameSmith не считает его редактируемым текстом и не обещает загрузку произвольного patch.xp3.',
            'При наличии исходного проекта подготовь отдельный сценарий или TJS-исходник и проверь правила загрузки этой игры.',
            'Не копируй патч в папку игры до проверки его структуры, порядка загрузки и обратимого профиля.',
        ],
        'verify': ['Проверь журнал запуска и фактическую сцену.',
                   'Проверь, что выключение профиля убирает изменение.'],
        'docs': ['https://wamsoft.github.io/krkrz_dev/en/guide/Xp3Tool/'],
    },
}

FALLBACK = {
    'workflow': ['Найди реальные скрипты, конфиги и механизм загрузки модов конкретной игры.',
                 'Не переноси инструкции Unity/Unreal на самописный или неопознанный движок.',
                 'Подготовь исходник отдельно; добавляй файл в игру лишь после подтверждения пути загрузки.'],
    'verify': ['Проверь загрузку в игре и откат отдельным профилем.'],
    'docs': [],
}


def guide(game):
    """Return the relevant playbook with evidence from this installation."""
    evidence = mod_analysis.inspect(game)
    engine = evidence['engine']
    selected = PLAYBOOKS.get(engine, FALLBACK)
    workflow = list(selected['workflow'])
    if engine == 'unity':
        backend = 'IL2CPP' if any('IL2CPP' in item for item in evidence['evidence']) else (
            'Mono' if any('Mono' in item for item in evidence['evidence']) else 'не определён')
        workflow.insert(0, f'В этой установке обнаружен backend: {backend}.')
    if engine in ('unity', 'unreal') and evidence['loader']:
        loader = evidence['loader']
        workflow.insert(0, f"Загрузчик {loader['name']}: {loader['phase']}; клавиши {loader['hotkeys']}.")
    locked = bool(game.get('online') or game.get('anticheat') or game.get('multiplayer'))
    if locked:
        workflow.insert(0, 'Ограничься чтением и объяснением файлов; не создавай и не включай моды для этой игры.')
    return {'game': evidence['name'], 'engine': engine, 'evidence': evidence['evidence'],
            'common': COMMON[:3] if locked else COMMON, 'workflow': workflow, 'verify': selected['verify'],
            'docs': selected['docs'], 'sample_paths': evidence['sample_paths'][:40],
            'locked': locked,
            'status': ('Только чтение: для сетевой игры или игры с античитом GameSmith не создаёт и не включает моды.'
                       if locked else 'Исходник, собранный мод и работа в игре — разные состояния; проверяй каждое.')}
