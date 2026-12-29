"""Manage per-game mod directories, priorities and conflicts."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
)

from gamesmith import managed_mods, mo2, plugin_order


class PluginOrderDialog(QDialog):
    def __init__(self, game, parent=None):
        super().__init__(parent)
        self.game = game
        self.setWindowTitle('Порядок плагинов — ' + game['name'])
        self.resize(650, 500)
        layout = QVBoxLayout(self)
        self.details = QPlainTextEdit(readOnly=True)
        layout.addWidget(self.details, 1)
        self.apply_button = QPushButton('Применить порядок')
        self.apply_button.clicked.connect(self._apply)
        self.add_rule_button = QPushButton('Добавить правило «после»')
        self.add_rule_button.clicked.connect(self._add_rule)
        self.remove_rule_button = QPushButton('Убрать правило')
        self.remove_rule_button.clicked.connect(self._remove_rule)
        actions = QHBoxLayout()
        actions.addWidget(self.add_rule_button)
        actions.addWidget(self.remove_rule_button)
        actions.addWidget(self.apply_button)
        layout.addLayout(actions)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._refresh()

    def _refresh(self):
        report = plugin_order.plan(self.game)
        lines = ['Порядок загрузки (сверху вниз):']
        lines.extend(f'{i}. {name}' for i, name in enumerate(report['order'], 1))
        if report['errors']:
            lines += ['', 'Ошибки:'] + ['• ' + item for item in report['errors']]
        if report['rules']:
            lines += ['', 'Дополнительные правила:'] + [
                f"• {rule['plugin']} после {rule['after']}: {rule.get('reason', '')}"
                for rule in report['rules']]
        if not report['config_ready']:
            lines += ['', 'Префикс Steam не найден. Запусти игру один раз для создания plugins.txt.']
        self.details.setPlainText('\n'.join(lines))
        self.apply_button.setEnabled(not report['errors'] and report['config_ready'])
        self.remove_rule_button.setEnabled(bool(report['rules']))

    def _add_rule(self):
        from PySide6.QtWidgets import QInputDialog

        report = plugin_order.plan(self.game)
        names = report['order']
        if len(names) < 2:
            self.status.setText('Нужны хотя бы два активных плагина.')
            return
        plugin, ok = QInputDialog.getItem(self, 'Правило порядка', 'Загружать плагин:', names, 0, False)
        if not ok:
            return
        after, ok = QInputDialog.getItem(self, 'Правило порядка', 'После плагина:', names, 0, False)
        if not ok:
            return
        try:
            plugin_order.add_rule(self.game, plugin, after, 'Правило пользователя')
        except (OSError, ValueError) as fault:
            self.status.setText(f'Правило не добавлено: {fault}')
            return
        self.status.setText(f'Правило добавлено: {plugin} после {after}. Примени порядок после проверки.')
        self._refresh()

    def _remove_rule(self):
        from PySide6.QtWidgets import QInputDialog

        rows = plugin_order.rules(self.game)
        labels = [f"{row['plugin']} после {row['after']}" for row in rows]
        label, ok = QInputDialog.getItem(self, 'Убрать правило порядка', 'Правило:', labels, 0, False)
        if not ok:
            return
        row = rows[labels.index(label)]
        try:
            plugin_order.remove_rule(self.game, row['plugin'], row['after'])
        except (OSError, ValueError) as fault:
            self.status.setText(f'Правило не удалено: {fault}')
            return
        self.status.setText('Правило удалено. Примени порядок после проверки.')
        self._refresh()

    def _apply(self):
        try:
            result = plugin_order.apply(self.game)
        except (OSError, ValueError) as fault:
            self.status.setText(f'Порядок не применён: {fault}')
            return
        self.status.setText(('Порядок применён; копия прежнего plugins.txt: ' + result['backup'])
                            if result['changed'] else 'Порядок уже актуален.')
        self._refresh()


class ModsDialog(QDialog):
    def __init__(self, game, parent=None):
        super().__init__(parent)
        self.game = game
        self.rows = []
        self.visible_rows = []
        self.analysis = None
        self.setWindowTitle(f"ModLoader — {game['name']}")
        self.resize(990, 690)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 18, 18, 16)
        v.setSpacing(12)
        header = QFrame(objectName='hero')
        header_layout = QVBoxLayout(header)
        title = QLabel(f"Моды · {game['name']}", objectName='steamTitle')
        header_layout.addWidget(title)
        header_layout.addWidget(QLabel(
            f"{game.get('label') or game.get('engine', 'unknown')}  ·  "
            "Отдельные папки, профили и проверка перед включением", objectName='dim'))
        v.addWidget(header)
        self.tabs = QTabWidget()
        self.tabs.setObjectName('sectionTabs')
        v.addWidget(self.tabs, 1)

        mods_page = QFrame()
        mods_layout = QVBoxLayout(mods_page)
        self.tabs.addTab(mods_page, 'Моды')
        toolbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Найти мод по названию или файлу…')
        self.search.textChanged.connect(self._render_list)
        toolbar.addWidget(self.search, 1)
        self.import_button = QPushButton('+ ZIP')
        self.import_button.clicked.connect(self._import)
        self.import_folder_button = QPushButton('+ Папка')
        self.import_folder_button.clicked.connect(self._import_folder)
        self.import_dll_button = QPushButton('+ DLL')
        self.import_dll_button.setVisible(game['engine'] == 'unity')
        self.import_dll_button.clicked.connect(self._import_dll)
        for button in (self.import_button, self.import_folder_button, self.import_dll_button):
            toolbar.addWidget(button)
        mods_layout.addLayout(toolbar)
        split = QSplitter(Qt.Horizontal)
        self.list = QListWidget()
        self.list.setObjectName('modList')
        self.list.currentRowChanged.connect(self._select)
        split.addWidget(self.list)
        detail = QFrame(objectName='card')
        detail_layout = QVBoxLayout(detail)
        detail_layout.addWidget(QLabel('Файлы и конфликты выбранного мода', objectName='sectionTitle'))
        self.files = QPlainTextEdit(readOnly=True)
        self.files.setPlaceholderText('Выбери мод слева, чтобы увидеть его файлы и возможные конфликты.')
        detail_layout.addWidget(self.files, 1)
        split.addWidget(detail)
        split.setSizes([320, 620])
        mods_layout.addWidget(split, 1)
        actions = QHBoxLayout()
        self.toggle_button = QPushButton('Включить')
        self.toggle_button.setObjectName('primary')
        self.toggle_button.clicked.connect(self._toggle)
        self.up_button = QPushButton('↑ Приоритет')
        self.up_button.clicked.connect(self._move_up)
        self.down_button = QPushButton('↓ Приоритет')
        self.down_button.clicked.connect(self._move_down)
        for button in (self.toggle_button, self.up_button, self.down_button):
            actions.addWidget(button)
        actions.addStretch(1)
        mods_layout.addLayout(actions)
        self.conflict_info = QLabel('')
        self.conflict_info.setTextFormat(Qt.PlainText)
        self.conflict_info.setWordWrap(True)
        mods_layout.addWidget(self.conflict_info)
        self.external = QLabel('')
        self.external.setTextFormat(Qt.PlainText)
        self.external.setWordWrap(True)
        mods_layout.addWidget(self.external)

        profiles_page = QFrame()
        profiles_layout = QVBoxLayout(profiles_page)
        self.tabs.addTab(profiles_page, 'Профили и сборки')
        info = QLabel('Профиль хранит включённые моды и приоритет файлов. При импорте готовой сборки исходные папки остаются на месте.')
        info.setWordWrap(True)
        profiles_layout.addWidget(info)
        profiles = QHBoxLayout()
        profiles.addWidget(QLabel('Профиль:'))
        self.profile_picker = QComboBox()
        profiles.addWidget(self.profile_picker, 1)
        self.profile_save = QPushButton('Сохранить текущий')
        self.profile_save.clicked.connect(self._save_profile)
        profiles.addWidget(self.profile_save)
        self.profile_apply = QPushButton('Применить профиль')
        self.profile_apply.setObjectName('primary')
        self.profile_apply.clicked.connect(self._apply_profile)
        profiles.addWidget(self.profile_apply)
        profiles_layout.addLayout(profiles)
        self.collection_button = QPushButton('Импортировать готовую сборку MO2 в GameSmith')
        self.collection_button.clicked.connect(self._import_collection)
        profiles_layout.addWidget(self.collection_button)
        profiles_layout.addStretch(1)

        if plugin_order.supported(game):
            order_page = QFrame()
            order_layout = QVBoxLayout(order_page)
            self.tabs.addTab(order_page, 'Порядок плагинов')
            order_help = QLabel('ESP/ESM/ESL сортируются отдельно от папок модов. Сначала проверь зависимости и правила, затем примени порядок с резервной копией plugins.txt.')
            order_help.setWordWrap(True)
            order_layout.addWidget(order_help)
            self.plugin_button = QPushButton('Открыть план и правила загрузки')
            self.plugin_button.clicked.connect(self._plugins)
            order_layout.addWidget(self.plugin_button)
            order_layout.addStretch(1)
        else:
            self.plugin_button = None

        analysis_page = QFrame()
        analysis_layout = QVBoxLayout(analysis_page)
        self.tabs.addTab(analysis_page, 'Разбор игры и Элиза')
        self.analysis_text = QPlainTextEdit(readOnly=True)
        analysis_font = self.analysis_text.font()
        analysis_font.setPointSize(11)
        self.analysis_text.setFont(analysis_font)
        self.analysis_text.setPlaceholderText('Открой вкладку, чтобы увидеть структуру игры и способ моддинга.')
        analysis_layout.addWidget(self.analysis_text, 1)
        analysis_actions = QHBoxLayout()
        self.analysis_refresh = QPushButton('Обновить разбор')
        self.analysis_refresh.clicked.connect(self._refresh_analysis)
        analysis_actions.addWidget(self.analysis_refresh)
        self.read_button = QPushButton('Прочитать текстовый файл…')
        self.read_button.clicked.connect(self._read_game_file)
        analysis_actions.addWidget(self.read_button)
        self.ask_eliza = QPushButton('Попросить Элизу подготовить мод')
        self.ask_eliza.clicked.connect(self._ask_eliza)
        self.ask_eliza.setObjectName('primary')
        analysis_actions.addWidget(self.ask_eliza)
        analysis_actions.addStretch(1)
        analysis_layout.addLayout(analysis_actions)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        self._refresh()

    def _refresh(self):
        self.rows = managed_mods.list_mods(self.game)
        self._render_list()
        overlap = managed_mods.conflicts(self.game)
        active = sum(bool(row['enabled']) for row in self.rows)
        self.conflict_info.setText(
            f'{active}/{len(self.rows)} включено · {len(overlap)} пересечений файлов. '
            'Нижний мод в списке выигрывает при одинаковом пути.'
            + (' ESP/ESM/ESL сортируются на отдельной вкладке.' if plugin_order.supported(self.game) else ''))
        self.profile_picker.clear()
        self.profile_picker.addItem('— текущий набор —')
        self.profile_picker.addItems(managed_mods.profiles(self.game))
        name = managed_mods.active_profile(self.game)
        index = self.profile_picker.findText(name)
        if index >= 0:
            self.profile_picker.setCurrentIndex(index)
        external = managed_mods.external_plugins(self.game)
        self.external.setText(('Уже добавлены вручную (GameSmith их не удалит): '
                               + ', '.join(external[:10])) if external else '')

    def _render_list(self, _value=''):
        selected = self.visible_rows[self.list.currentRow()]['id'] \
            if 0 <= self.list.currentRow() < len(self.visible_rows) else ''
        query = self.search.text().strip().casefold()
        self.visible_rows = [row for row in self.rows if not query or query in row['name'].casefold()
                             or any(query in rel.casefold() for rel in row['files'])]
        self.list.clear()
        for row in self.visible_rows:
            issue = managed_mods.placement_issue(self.game, row)
            self.list.addItem((('⚠  ' if issue else '✓  ') if row['enabled'] else '○  ')
                              + f"{row['priority'] + 1}. {row['name']}")
        if not self.visible_rows:
            message = 'Модов пока нет. Добавь ZIP, папку или DLL.' if not query else 'По запросу моды не найдены.'
            self.list.addItem(message)
            self.list.item(0).setFlags(Qt.NoItemFlags)
        if selected:
            for position, row in enumerate(self.visible_rows):
                if row['id'] == selected:
                    self.list.setCurrentRow(position)
                    break
        self._select(self.list.currentRow())

    def _select(self, row):
        entry = self.visible_rows[row] if 0 <= row < len(self.visible_rows) else None
        self.toggle_button.setEnabled(entry is not None and not self.game.get('online')
                                      and not self.game.get('anticheat'))
        self.toggle_button.setText('Отключить' if entry and entry['enabled'] else 'Включить')
        position = entry['priority'] if entry else -1
        self.up_button.setEnabled(entry is not None and not self.search.text() and position > 0)
        self.down_button.setEnabled(entry is not None and not self.search.text() and position < len(self.rows) - 1)
        detail = '\n'.join(entry['files']) if entry else ''
        if entry:
            related = [item for item in managed_mods.conflicts(self.game)
                       if entry['id'] in item['mods']]
            if related:
                names = {mod['id']: mod['name'] for mod in self.rows}
                detail += '\n\n── Конфликты ──\n' + '\n'.join(
                    f"{item['path']}: " + ' → '.join(names[mid] for mid in item['mods'])
                    + ('; занят вне GameSmith' if item['external'] else '')
                    + (f"; активен: {names[item['winner']]}" if item['winner'] else '; все выключены')
                    for item in related)
            issue = managed_mods.placement_issue(self.game, entry)
            if issue:
                detail += '\n\n⚠ ' + issue
        if entry and entry.get('generated'):
            try:
                detail += '\n\n── Исходник Элизы ──\n' + managed_mods.preview(self.game, entry['id'])
            except (OSError, ValueError) as fault:
                detail += f'\n\nИсходник не открылся: {fault}'
        self.files.setPlainText(detail)

    def _import(self):
        from PySide6.QtWidgets import QInputDialog

        from gamesmith import uikit

        path, _filter = QFileDialog.getOpenFileName(self, 'Архив мода', '', 'ZIP (*.zip)')
        if not path:
            return
        name, ok = QInputDialog.getText(self, 'Название мода', 'Название:',
                                        QLineEdit.Normal, path.rsplit('/', 1)[-1].removesuffix('.zip'))
        if not ok:
            return
        try:
            entry = uikit.run_task(self, 'Импортирую ZIP',
                                   lambda report: managed_mods.import_archive(self.game, path, name),
                                   cancellable=False)
            self.search.clear()
            self._refresh()
            self.list.setCurrentRow(next(i for i, row in enumerate(self.rows) if row['id'] == entry['id']))
            self.status.setText('Мод подготовлен. Проверь файлы и нажми «Включить».')
        except (OSError, ValueError) as fault:
            self.status.setText(f'Импорт не удался: {fault}')

    def _import_dll(self):
        from pathlib import Path

        from gamesmith import uikit

        path, _filter = QFileDialog.getOpenFileName(
            self, 'DLL мода Unity', self.game['root'], 'Windows DLL (*.dll)')
        if not path:
            return
        try:
            entry = uikit.run_task(self, 'Импортирую DLL',
                                   lambda report: managed_mods.import_dll(self.game, path, Path(path).stem),
                                   cancellable=False)
            self.search.clear()
            self._refresh()
            self.list.setCurrentRow(next(i for i, row in enumerate(self.rows) if row['id'] == entry['id']))
            self.status.setText('DLL подготовлена для BepInEx/plugins. Нажми «Включить».')
        except (OSError, ValueError) as fault:
            self.status.setText(f'Импорт DLL не удался: {fault}')

    def _import_folder(self):
        from PySide6.QtWidgets import QInputDialog

        from gamesmith import uikit

        directory = QFileDialog.getExistingDirectory(self, 'Папка мода вне игры', self.game['root'])
        if not directory:
            return
        target, ok = QInputDialog.getText(
            self, 'Папка назначения', 'Путь внутри игры (пусто — корень):',
            QLineEdit.Normal, managed_mods.suggest_target(self.game, directory))
        if not ok:
            return
        try:
            entry = uikit.run_task(self, 'Подключаю папку мода',
                                   lambda report: managed_mods.import_directory(
                                       self.game, directory, directory.rstrip('/').rsplit('/', 1)[-1], target),
                                   cancellable=False)
            self.search.clear()
            self._refresh()
            self.list.setCurrentRow(next(i for i, row in enumerate(self.rows) if row['id'] == entry['id']))
            self.status.setText('Папка подключена без перемещения. Проверь файлы и включи мод.')
        except (OSError, ValueError) as fault:
            self.status.setText(f'Не удалось подключить папку: {fault}')

    def _toggle(self):
        row = self.list.currentRow()
        if not 0 <= row < len(self.visible_rows):
            return
        entry = self.visible_rows[row]
        try:
            (managed_mods.disable if entry['enabled'] else managed_mods.enable)(self.game, entry['id'])
        except (OSError, ValueError) as fault:
            self.status.setText(f'Не удалось изменить мод: {fault}')
            return
        self._refresh()
        self.list.setCurrentRow(row)
        self.status.setText('Мод отключён.' if entry['enabled'] else 'Мод включён.')

    def _move(self, offset):
        row = self.list.currentRow()
        if not 0 <= row < len(self.visible_rows) or self.search.text():
            return
        target = self.visible_rows[row]['priority'] + offset
        if not 0 <= target < len(self.rows):
            return
        row = self.visible_rows[row]['priority']
        ids = [entry['id'] for entry in self.rows]
        ids[row], ids[target] = ids[target], ids[row]
        try:
            managed_mods.reorder(self.game, ids)
        except (OSError, ValueError) as fault:
            self.status.setText(f'Не удалось изменить порядок: {fault}')
            return
        self._refresh()
        self.list.setCurrentRow(target)
        self.status.setText('Приоритет модов обновлён.')

    def _move_up(self):
        self._move(-1)

    def _move_down(self):
        self._move(1)

    def _save_profile(self):
        from PySide6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(self, 'Сохранить профиль модов', 'Название профиля:',
                                        QLineEdit.Normal, 'Новый профиль')
        if not ok:
            return
        try:
            managed_mods.save_profile(self.game, name)
        except (OSError, ValueError) as fault:
            self.status.setText(f'Профиль не сохранён: {fault}')
            return
        self._refresh()
        self.status.setText(f'Профиль «{name}» сохранён.')

    def _apply_profile(self):
        name = self.profile_picker.currentText()
        if name not in managed_mods.profiles(self.game):
            return
        try:
            managed_mods.apply_profile(self.game, name)
        except (OSError, ValueError) as fault:
            self.status.setText(f'Профиль не применён: {fault}')
            return
        self._refresh()
        self.status.setText(f'Профиль «{name}» применён.')

    def _plugins(self):
        PluginOrderDialog(self.game, self).exec()

    def _import_collection(self):
        from PySide6.QtWidgets import QInputDialog

        from gamesmith import uikit

        directory = QFileDialog.getExistingDirectory(self, 'Папка сборки с mods и profiles', '')
        if not directory:
            return
        try:
            summary = mo2.inspect_instance(directory)
            choices = [item['name'] for item in summary['profiles']]
            if not choices:
                raise ValueError('В сборке нет профилей с modlist.txt')
            profile, ok = QInputDialog.getItem(self, 'Профиль сборки', 'Импортировать профиль:', choices, 0, False)
            if not ok:
                return
            result = uikit.run_task(self, 'Импортирую сборку в GameSmith',
                                    lambda report: mo2.import_profile(self.game, directory, profile),
                                    cancellable=False)
            self._refresh()
            self.profile_picker.setCurrentText(result['profile'])
            missing = result['missing']
            self.status.setText(f"Профиль «{result['profile']}» создан: {result['imported']} модов. "
                                + (f'Недостающие папки: {", ".join(missing[:5])}. ' if missing else '')
                                + 'Проверь список и нажми «Применить».')
        except (OSError, ValueError) as fault:
            self.status.setText(f'Сборка не импортирована: {fault}')

    def _tab_changed(self, index):
        if self.tabs.tabText(index) != 'Разбор игры и Элиза' or self.analysis is not None:
            return
        from gamesmith import mod_analysis, mod_drafts, uikit

        try:
            self.analysis = uikit.run_task(
                self, 'Читаю структуру игры', lambda report: (report('Обхожу файлы игры'),
                                                              mod_analysis.inspect(self.game))[1],
                cancellable=False)
        except (OSError, ValueError) as fault:
            self.analysis_text.setPlainText(f'Разбор не удался: {fault}')
            return
        data = self.analysis
        lines = [f"Движок: {self.game.get('label') or data['engine']}",
                 f"Просмотрено файлов: {data['files_scanned']}" + (' (лимит достигнут)' if data['truncated'] else ''),
                 '', 'Найденные признаки:']
        lines.extend('• ' + item for item in data['evidence'])
        if data['loader']:
            lines += ['', f"Загрузчик: {data['loader']['name']} · {data['loader']['phase']}",
                      f"Клавиши: {data['loader']['hotkeys']}"]
        lines += ['', 'Путь моддинга:', data['route'], '', 'Шаги:']
        lines.extend(f'{number}. {step}' for number, step in enumerate(data['steps'], 1))
        lines += ['', 'Ограничение:', data['limit'],
                  'Документация: ' + data['documentation'] if data['documentation'] else '',
                  '', 'Типы файлов: ' + ', '.join(f'{key} · {value}' for key, value in data['extensions'].items()),
                  '', 'Примеры файлов:']
        lines.extend('• ' + item for item in data['sample_paths'][:40])
        drafts = mod_drafts.list_drafts(self.game)
        if drafts:
            lines += ['', 'Исходники Элизы вне игры:'] + [
                f"• {item['name']} — {item['file']} ({item['path']})" for item in drafts]
        self.analysis_text.setPlainText('\n'.join(lines))

    def _refresh_analysis(self):
        self.analysis = None
        self._tab_changed(self.tabs.currentIndex())

    def _read_game_file(self):
        from PySide6.QtWidgets import QInputDialog

        from gamesmith.mod_analysis import TEXT_EXT, read_text

        if self.analysis is None:
            self._tab_changed(self.tabs.currentIndex())
        choices = [name for name in (self.analysis or {}).get('sample_paths', [])
                   if Path(name).suffix.casefold() in TEXT_EXT]
        path, ok = QInputDialog.getText(
            self, 'Текстовый файл игры', 'Относительный путь внутри игры:',
            QLineEdit.Normal, choices[0] if choices else '')
        if not ok:
            return
        try:
            data = read_text(self.game, path)
        except (OSError, ValueError) as fault:
            self.status.setText(f'Файл не прочитан: {fault}')
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(path)
        dialog.resize(780, 560)
        layout = QVBoxLayout(dialog)
        preview = QPlainTextEdit(readOnly=True)
        preview.setPlainText(data['content'])
        layout.addWidget(preview)
        dialog.exec()

    def _ask_eliza(self):
        from gamesmith import elysium

        name = self.game['name']
        prompt = (f'Прочитай профиль модов игры «{name}» через gamesmith(action="mods", query="{name}") '
                  'и оцени конфликты и порядок. '
                  f'Разбери файлы и движок через gamesmith(action="inspect", query="{name}") (gamesmith inspect), '
                  'затем прочитай gamesmith(action="mod_guide", query=game). '
                  'Если нужен конкретный текстовый файл, прочитай его через gamesmith_game_file. '
                  'Предложи мод только для подтверждённого механизма загрузки. '
                  'Для RPG Maker MV/MZ можешь подготовить JS через gamesmith_mod; '
                  'для других движков создай исходник через gamesmith_mod_draft и прямо скажи, '
                  'какая сборка или загрузчик ещё нужны. Исходники остаются вне игры. '
                  'Объясни, какие данные игры использовала и как проверить результат.')
        if plugin_order.supported(self.game):
            prompt += (f' Прочитай gamesmith(action="plugins", query="{name}"): '
                       'проверь отсутствующие мастера и предложи правила «после». '
                       'Сортировку применяй только после моего прямого запроса.')
        try:
            elysium.open_draft(prompt)
        except (RuntimeError, OSError, ValueError) as fault:
            QApplication.clipboard().setText(prompt)
            self.status.setText(f'{fault} Запрос Элизе скопирован в буфер обмена.')
        else:
            self.status.setText('Черновик открыт в Элизиуме.')
