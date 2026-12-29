"""Launch the GameSmith window by default or run diagnostic commands."""
import argparse
import json
import os
import sys

from gamesmith import __version__


def doctor():
    from gamesmith import libscan
    rep = libscan.system(force=True)
    print(f'GameSmith {__version__}\n')
    for line in rep['lines']:
        print('  ' + line)
    print('\nПрограммы:')
    for t in rep['tools']:
        print(f"  {'✓' if t['ok'] else '✕'} {t['tool']:13} {t['why']}" + (f"   → {t['hint']}" if t['hint'] else ''))
    run = rep['runtimes']
    print('\nСреды выполнения:')
    print('  NW.js: ' + (', '.join(run['nwjs']) or 'не скачан (скачается при первом запуске игры RPG Maker MV/MZ)'))
    print('  Proton: ' + (', '.join(run['proton'][:5]) or 'не найден'))
    print('  Steam: ' + (', '.join(run['steam']) or 'не найден'))
    print('\nЯдро:')
    for line in rep['kernel']:
        print('  ' + line)
    print('\nПапки:')
    for f in rep['folders']:
        print(f"  {f['name']:10} {f['path']}")
    return 0


def scan(dirs):
    from gamesmith import detect, sysprobe, tuning
    info = sysprobe.probe()
    found = detect.scan(dirs)
    if not found:
        print('Игр не найдено.')
        return 1
    for g in found:
        rec = tuning.make_recipe(g, info)
        print(f"── {g['name']}  [{g['label']}, запуск: {g['run']}]")
        for w in rec.warnings:
            print(f'   ! {w}')
        for what, _why in rec.decisions:
            print(f'   ✓ {what}')
    return 0


def _journal_filter(query):
    """Select a single installation by absolute path, or search titles as before."""
    if os.path.isabs(query):
        return {"root": os.path.normpath(query)}
    return {"query": query}


def main(argv=None):
    ap = argparse.ArgumentParser(prog='gamesmith', description='GameSmith '
                                 'и автоподбором параметров запуска.')
    ap.add_argument('--version', action='version', version=f'GameSmith {__version__}')
    sub = ap.add_subparsers(dest='cmd')
    ui = sub.add_parser('ui', help='открыть окно (по умолчанию)')
    ui.add_argument('--select', default='', help='выделить установленную игру по имени')
    ui.add_argument('--steam-appid', default='', help='выделить установленную игру Steam по App ID')
    ui.add_argument('--play', action='store_true', help='сразу запустить выделенную игру (только при точном имени)')
    sub.add_parser('doctor', help='проверить систему')
    libp = sub.add_parser('lib', help='библиотека без окна: папки, одна игра, пересканировать, система (JSON)')
    libp.add_argument('action', choices=('rescan', 'add-root', 'remove-root', 'add-game', 'system'))
    libp.add_argument('--path', default='', help='папка с играми или папка одной игры')
    libp.add_argument('--force', action='store_true', help='system: перепроверить, а не из кэша')
    prot = sub.add_parser('proton', help='сборки Proton: что стоит, что вышло, установка и уборка (JSON)')
    prot.add_argument('action', choices=('status', 'install', 'start', 'remove', 'auto', 'check', 'alerts'))
    prot.add_argument('--family', default='ge', help='ge или cachyos')
    prot.add_argument('--tag', default='', help='релиз, например GE-Proton11-17')
    prot.add_argument('--names', nargs='*', default=[], help='remove: папки сборок')
    prot.add_argument('--on', action='store_true', help='auto: обновлять самому')
    prot.add_argument('--force', action='store_true', help='status: спросить GitHub, а не кэш')
    sp = sub.add_parser('scan', help='найти игры в папках и показать, как они запустятся')
    sp.add_argument('dirs', nargs='+')
    cat = sub.add_parser('library', help='актуальные игры в JSON')
    cat.add_argument('--query', default='')
    cat.add_argument('--recommend', action='store_true')
    cat.add_argument('--limit', type=int, default=20)
    cat.add_argument('--local', action='store_true', help='показать только игры вне Steam')
    cat.add_argument('--detail', default='', help='папка игры: моды, как запустится, журнал')
    cat.add_argument('--cards', action='store_true',
                     help='полные карточки для окна (Игровой центр Элизиума): обложки, моды, время')
    cat.add_argument('--suggest', action='store_true', help='что поиграть: проходимое, время, настроение')
    cat.add_argument('--minutes', type=int, default=0, help='сколько есть свободного времени, мин')
    cat.add_argument('--mood', default='', help='настроение словами: «спокойное», «драйв»')
    hist = sub.add_parser('history', help='недавние игровые сессии в JSON')
    hist.add_argument('--limit', type=int, default=20)
    hist.add_argument('--query', default='', help='часть названия или полный путь к папке игры')
    hist.add_argument('--active', action='store_true', help='только запущенные сессии')
    progress = sub.add_parser('progress', help='заметки игрока в JSON')
    progress.add_argument('--limit', type=int, default=20)
    progress.add_argument('--query', default='', help='часть названия или полный путь к папке игры')
    progress.add_argument('--add', default=None, help='записать заметку к игре из --query')
    work = sub.add_parser('workshop', help='Разбор игры и черновики модов')
    work.add_argument('action', choices=('inspect', 'guide', 'list', 'add', 'script', 'read', 'draft'))
    work.add_argument('--query', required=True, help='название игры из библиотеки')
    work.add_argument('--label', default='')
    work.add_argument('--kind', default='')
    work.add_argument('--target', type=int)
    work.add_argument('--value', type=int)
    work.add_argument('--name', default='', help='название JS-мода для черновика')
    work.add_argument('--file', default='', help='относительный путь файла игры или имя исходника')
    mod = sub.add_parser('mods', help='локальные архивы модов и их установка')
    mod.add_argument('action', choices=('list', 'inspect', 'import', 'enable', 'disable', 'reorder',
                                        'conflicts', 'profile-list', 'profile-save', 'profile-apply',
                                        'plugin-plan', 'plugin-apply', 'plugin-rules', 'plugin-rule', 'plugin-unrule',
                                        'mo2-link', 'mo2-inspect', 'mo2-import'))
    mod.add_argument('--query', required=True, help='название игры из библиотеки')
    mod.add_argument('--file', default='', help='архив (zip/7z/rar), папка, DLL или файл мода')
    mod.add_argument('--name', default='', help='название мода')
    mod.add_argument('--id', default='', help='ID мода из списка')
    mod.add_argument('--order', default='', help='ID модов через запятую, от низкого приоритета к высокому')
    mod.add_argument('--target', default=None, help='куда класть внутри игры (например Data); пусто — корень')
    mod.add_argument('--profile', default='', help='название профиля модов')
    mod.add_argument('--plugin', default='', help='имя Bethesda-плагина для правила')
    mod.add_argument('--after', default='', help='загружать после этого плагина')
    mod.add_argument('--reason', default='', help='основание правила порядка')
    run = sub.add_parser('play', help='подготовить и запустить игру без окна (Игровой центр, Элиза)')
    run.add_argument('--query', required=True, help='название или папка игры')
    run.add_argument('--allow-download', action='store_true', help='можно скачать движок или загрузчик модов')
    run.add_argument('--steam', default='ask', choices=('ask', 'close', 'keep'),
                     help='Steam открыт и параметры надо вписать: спросить, закрыть или запустить как есть')
    gcfg = sub.add_parser('settings', help='настройки одной игры: показать, изменить, действие')
    gcfg.add_argument('action', choices=('show', 'set', 'do'))
    gcfg.add_argument('--query', required=True, help='название или папка игры')
    gcfg.add_argument('--key', default='', help='cheats | keep_eliza | ov:<ключ> | nwjs | proton | exe')
    gcfg.add_argument('--value', default='null', help='значение JSON: true / false / null / "строка"')
    gcfg.add_argument('--op', default='', help='stop | forget | log | loader_install | loader_remove | '
                                                 'restore_steam | index')
    companion = sub.add_parser('steam', help='библиотека аккаунта и события Steam')
    from gamesmith import steam_companion
    companion.add_argument('view', choices=(*steam_companion.VIEWS, 'refresh', 'install', 'follow', 'unfollow', 'verify'))
    companion.add_argument('--query', default='')
    companion.add_argument('--limit', type=int, default=500)
    companion.add_argument('--appid', default='')
    companion.add_argument('--force', action='store_true')
    args = ap.parse_args(argv)
    if args.cmd == 'doctor':
        return doctor()
    if args.cmd == 'lib':
        from gamesmith import libscan
        try:
            result = {'rescan': lambda: libscan.rescan(), 'add-root': lambda: libscan.add_root(args.path),
                      'remove-root': lambda: libscan.remove_root(args.path),
                      'add-game': lambda: libscan.add_game(args.path),
                      'system': lambda: libscan.system(args.force)}[args.action]()
        except (OSError, ValueError) as fault:
            print(str(fault), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.cmd == 'proton':
        from gamesmith import net, protonman
        try:
            result = {'status': lambda: protonman.status(args.force),
                      'install': lambda: {'name': protonman.run_job(args.family, args.tag)},
                      'start': lambda: protonman.start_job(args.family, args.tag),
                      'remove': lambda: {'removed': protonman.remove(args.names)},
                      'auto': lambda: {'auto': protonman.set_auto(args.on)},
                      'check': lambda: protonman.check(),
                      'alerts': lambda: protonman.alerts()}[args.action]()
        except (net.DownloadError, OSError, ValueError) as fault:
            print(str(fault), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.cmd == 'scan':
        return scan(args.dirs)
    if args.cmd == 'library' and args.detail:
        from gamesmith.cards import detail
        try:
            print(json.dumps(detail(args.detail), ensure_ascii=False))
        except (OSError, ValueError) as fault:
            print(str(fault), file=sys.stderr)
            return 2
        return 0
    if args.cmd == 'library' and args.cards:
        from gamesmith.cards import cards
        print(json.dumps(cards(args.query), ensure_ascii=False))
        return 0
    if args.cmd == 'library' and args.suggest:
        from gamesmith.suggest import from_library
        print(json.dumps(from_library(args.minutes or None, args.mood[:200], args.limit), ensure_ascii=False))
        return 0
    if args.cmd == 'library':
        from gamesmith.library import catalog
        print(json.dumps(catalog(args.query, args.recommend, args.limit, local_only=args.local), ensure_ascii=False))
        return 0
    if args.cmd == 'history':
        from gamesmith.sessions import history
        print(json.dumps(history(args.limit, active=args.active, **_journal_filter(args.query)), ensure_ascii=False))
        return 0
    if args.cmd == 'progress' and args.add is not None:
        from gamesmith import sessions, workshop
        try:
            game = workshop.resolve(args.query)
            sessions.add_note(game, args.add)
        except (OSError, ValueError) as fault:
            print(str(fault), file=sys.stderr)
            return 2
        print(json.dumps(sessions.notes(1, root=game['root'])[0], ensure_ascii=False))
        return 0
    if args.cmd == 'progress':
        from gamesmith.sessions import notes
        print(json.dumps(notes(args.limit, **_journal_filter(args.query)), ensure_ascii=False))
        return 0
    if args.cmd == 'workshop':
        from gamesmith import workshop
        try:
            game = workshop.resolve(args.query)
            if args.action == 'inspect':
                result = workshop.inspect(game)
            elif args.action == 'guide':
                from gamesmith.mod_playbooks import guide
                result = guide(game)
            elif args.action == 'read':
                from gamesmith.mod_analysis import read_text
                result = read_text(game, args.file)
            elif args.action == 'draft':
                from gamesmith.mod_drafts import create
                result = create(game, args.name, args.file, sys.stdin.read(65_537))
            elif args.action == 'list':
                result = workshop.actions(game)
            elif args.action == 'script':
                from gamesmith.managed_mods import create_script
                result = create_script(game, args.name, sys.stdin.read(32_001))
            else:
                result = workshop.add_action(game, args.label, args.kind, args.target, args.value)
        except (OSError, ValueError) as fault:
            print(str(fault), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.cmd == 'mods':
        from gamesmith import managed_mods, workshop
        args.target_set = args.target is not None
        args.target = args.target or ''
        try:
            game = workshop.resolve(args.query)
            if args.action == 'mo2-link':
                from gamesmith import mo2
                result = mo2.link_instance(game, args.file)
            elif args.action == 'mo2-inspect':
                from gamesmith import mo2
                result = mo2.linked_instance(game, include_order=True)
                if result is None:
                    raise ValueError('К игре не привязана портативная сборка MO2')
            elif args.action == 'mo2-import':
                from gamesmith import mo2
                result = mo2.import_profile(game, args.file, args.profile)
            elif args.action == 'list':
                result = managed_mods.list_mods(game)
            elif args.action == 'conflicts':
                result = managed_mods.conflicts(game)
            elif args.action == 'reorder':
                managed_mods.reorder(game, args.order.split(','))
                result = managed_mods.list_mods(game)
            elif args.action == 'profile-list':
                result = {'active': managed_mods.active_profile(game),
                          'profiles': managed_mods.profiles(game)}
            elif args.action == 'profile-save':
                managed_mods.save_profile(game, args.profile)
                result = {'active': args.profile, 'profiles': managed_mods.profiles(game)}
            elif args.action == 'profile-apply':
                managed_mods.apply_profile(game, args.profile)
                result = managed_mods.list_mods(game)
            elif args.action.startswith('plugin-'):
                from gamesmith import plugin_order
                if args.action == 'plugin-plan':
                    result = plugin_order.plan(game)
                elif args.action == 'plugin-apply':
                    result = plugin_order.apply(game)
                elif args.action == 'plugin-rules':
                    result = plugin_order.rules(game)
                elif args.action == 'plugin-unrule':
                    result = plugin_order.remove_rule(game, args.plugin, args.after)
                else:
                    result = plugin_order.add_rule(game, args.plugin, args.after, args.reason)
            elif args.action == 'inspect':
                from gamesmith import mod_layout
                result = mod_layout.plan(game, args.file, args.target if args.target_set else None)
            elif args.action == 'import':
                from gamesmith import mod_layout
                result = (managed_mods.import_dll(game, args.file, args.name)
                          if args.file.lower().endswith('.dll') and os.path.isfile(args.file) else
                          mod_layout.install(game, args.file, args.name, args.target if args.target_set else None))
            else:
                (managed_mods.enable if args.action == 'enable' else managed_mods.disable)(game, args.id)
                result = {'id': args.id, 'enabled': args.action == 'enable'}
        except (OSError, ValueError) as fault:
            print(str(fault), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.cmd == 'play':
        from gamesmith import play
        try:
            game = play.find(args.query)
            result = play.start(game, allow_download=args.allow_download, steam=args.steam)
        except play.Need as need:
            print(json.dumps({'need': need.kind, 'text': need.text}, ensure_ascii=False))
            return 3
        except (OSError, ValueError, RuntimeError) as fault:
            print(str(fault), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.cmd == 'settings':
        from gamesmith import gamecfg, play
        try:
            game = play.find(args.query)
            if args.action == 'show':
                result = gamecfg.options(game)
            elif args.action == 'set':
                result = gamecfg.set_value(game, args.key, json.loads(args.value))
            else:
                result = {'message': gamecfg.act(game, args.op)}
        except (OSError, ValueError, RuntimeError) as fault:
            print(str(fault), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.cmd == 'steam':
        try:
            if args.view == 'refresh':
                result = steam_companion.refresh(force=args.force)
            elif args.view == 'verify':
                result = steam_companion.verify_offer(args.appid)
            elif args.view in ('install', 'follow', 'unfollow'):
                result = {'message': steam_companion.perform(args.view, args.appid)}
            else:
                result = steam_companion.snapshot(args.view, args.query[:160], max(1, min(5000, args.limit)))
        except (OSError, ValueError) as fault:
            print(str(fault), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 0
    try:
        from gamesmith.ui import main as ui_main
    except ImportError as e:
        print(f'Не удалось загрузить интерфейс: {e}\n'
              'Нужен PySide6 (Qt 6 для Python) и numpy. Проще всего запустить install.sh '
              'из папки с программой — он поставит всё в отдельное окружение.', file=sys.stderr)
        return 2
    return ui_main([ap.prog], selection=getattr(args, 'select', ''),
                   steam_appid=getattr(args, 'steam_appid', ''), play=bool(getattr(args, 'play', False)))


if __name__ == '__main__':
    sys.exit(main())
