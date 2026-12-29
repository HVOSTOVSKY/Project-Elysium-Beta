"""Provide the GameSmith launcher window and per-game controls."""
import logging
import logging.handlers
import os
import sys
import threading
import time
import traceback

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from gamesmith import __version__, nwjs, paths
from gamesmith import detect as D
from gamesmith import library as L
from gamesmith import runners as R
from gamesmith import steam as ST
from gamesmith import tuning as T
from gamesmith import uikit as K
from gamesmith.contours import ContourBackground
from gamesmith.language import journal as journal_text
from gamesmith.steam_page import SteamPage
from gamesmith.windowbar import TitleBar

log = logging.getLogger('gamesmith')

RPGM = ('rpgmaker-mv', 'rpgmaker-mz')
MOD_ENGINES = ('unity', 'unreal')
RUN_SHORT = {D.NATIVE: 'без Wine', D.WINE: 'Proton', 'steam': 'Steam'}
RUN_CHIP = {D.NATIVE: ('без Wine', 'chipok'), D.WINE: ('через Proton', 'chip'),
            'steam': ('через Steam', 'chip')}
STUDIO_COPY = {
    'rpgmaker-mv': ('История под твоим управлением',
                    'Разбери события и переменные игры, подготовь точные действия F10 и JS-моды вместе с Элизой.', 'MV'),
    'rpgmaker-mz': ('История под твоим управлением',
                    'Разбери события и переменные игры, подготовь точные действия F10 и JS-моды вместе с Элизой.', 'MZ'),
    'unity': ('Исследуй мир Unity',
              'Проверь Mono или IL2CPP, состояние BepInEx и файлы игры. Элиза поможет подготовить исходник мода.', 'U'),
    'unreal': ('Открой мастерскую Unreal',
               'Изучи PAK, IoStore и UE4SS. Для игры с рабочим загрузчиком Элиза может подготовить Lua-исходник.', 'UE'),
    'godot': ('Разбери ресурсы Godot',
              'Определи версию, формат PCK и способ загрузки дополнительных пакетов до создания мода.', 'G'),
    'gamemaker': ('Найди возможности GameMaker',
                  'Посмотри внешние данные и конфиги. Для data.win Элиза сначала проверит, есть ли путь моддинга.', 'GM'),
    'renpy': ('Перепиши ход истории',
              'Изучи сценарии, метки и порядок init. Элиза подготовит отдельный исходник .rpy.', 'R'),
    'rpgmaker-rgss': ('Исследуй мир RGSS',
                      'Определи версию RPG Maker, архив и доступность исходного проекта перед изменением Ruby-скриптов.', 'RG'),
    'wolfrpg': ('Изучи события WOLF RPG',
                'Проверь Data и BasicData: Элиза поможет составить план модификации доступного проекта.', 'W'),
    'kirikiri': ('Разбери сценарий KiriKiri',
                 'Найди доступные .ks и .tjs, проверь структуру XP3 и способ загрузки патча конкретной игры.', 'K'),
}
STUDIO_STEPS = {
    'rpgmaker-mv': ('События и переменные', 'Черновик JS-плагина', 'Проверка меню F10'),
    'rpgmaker-mz': ('События и переменные', 'Черновик JS-плагина', 'Проверка меню F10'),
    'unity': ('Версия и Mono/IL2CPP', 'Исходник BepInEx', 'Лог и проверка в игре'),
    'unreal': ('PAK, IoStore и UE4SS', 'Lua или проект мода', 'Лог UE4SS и запуск'),
    'godot': ('Версия и загрузка PCK', 'Сцены и исходники', 'Пакет и запуск'),
    'gamemaker': ('Внешние файлы и data.win', 'Путь моддинга игры', 'Проверка изменений'),
    'renpy': ('Сценарии и метки', 'Отдельный .rpy', 'Лог и отключение'),
    'rpgmaker-rgss': ('Версия RGSS и проект', 'План Ruby-скрипта', 'Запуск и откат'),
    'wolfrpg': ('Data и BasicData', 'План события', 'Проверка в игре'),
    'kirikiri': ('Сценарии и XP3', 'План отдельного патча', 'Загрузка и откат'),
}


def _gameplay_locked(game):
    return any(game.get(key) for key in ('anticheat', 'online', 'multiplayer'))


def build_index_job(root, out_path):
    from gamesmith.gamecfg import write_index
    return write_index(root, out_path)


class ProcPoller(QObject):
    """Check for running games periodically outside the UI thread."""
    changed = Signal(dict)

    def __init__(self, games_fn):
        super().__init__()
        self.games_fn = games_fn
        self._stop = threading.Event()
        self._last = None
        threading.Thread(target=self._loop, daemon=True, name='procwatch').start()

    def _loop(self):
        from gamesmith import procwatch as PW
        while not self._stop.is_set():
            try:
                snap = PW.snapshot(self.games_fn())
            except Exception:
                snap = {}
            key = {k: sorted(v) for k, v in snap.items()}
            if key != self._last:
                self._last = key
                self.changed.emit(snap)
            self._stop.wait(2.0)

    def stop(self):
        self._stop.set()


def open_path(path):
    """Open a file or directory with the desktop's default application."""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))


class Launcher(QMainWindow):
    _stop_done = Signal(str, int)

    def __init__(self):
        super().__init__()
        self.setWindowFlag(Qt.FramelessWindowHint)
        self.setWindowTitle('GameSmith')
        self.setWindowIcon(K.app_icon())
        self.resize(1240, 800)
        self.setMinimumSize(920, 600)
        self.setStyleSheet(K.QSS)

        self.lib = L.load()
        self.sys = T.probe()
        self.games = []
        self.running = {}
        self._workers = set()
        self._busy = False
        self._loading = False
        self.recipe = None
        self.flt = 'all'
        self._steam_game_root = None

        self.bg = ContourBackground()
        anim = self.lib['settings'].get('animations', True) and not os.environ.get('GAMESMITH_NO_ANIM')
        self.bg.set_animated(anim)
        outer = QVBoxLayout(self.bg)
        outer.setContentsMargins(16, 4, 16, 7)
        outer.setSpacing(5)
        outer.addWidget(TitleBar(self))
        self.sections = QTabBar(objectName='workspaceTabs')
        self.sections.setExpanding(False)
        self.sections.setDrawBase(False)
        self.sections.addTab('Лаунчер')
        self.sections.addTab('Steam')
        outer.addWidget(self.sections)
        self.pages = QStackedWidget()
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        pl, pr = self._panel(self._left()), self._panel(self._right())
        self._local_details = pr.layout()
        self.bg.add_glass(pl)
        self.bg.add_glass(pr)
        split.addWidget(pl)
        split.addWidget(pr)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.splitterMoved.connect(lambda *_: self.bg.update())
        split.splitterMoved.connect(lambda *_: self._adapt_game_layout())
        split.setSizes([346, 894])
        self.pages.addWidget(split)
        self.steam_page = SteamPage(self)
        self.steam_page.open_game.connect(self.open_steam_game)
        self.steam_page.open_mods.connect(self.open_steam_mods)
        self.steam_page.art_changed.connect(self._steam_art)
        self.pages.addWidget(self.steam_page)
        detail = QFrame(objectName='launcherPane')
        outer_detail = QVBoxLayout(detail)
        outer_detail.setContentsMargins(12, 8, 12, 4)
        back = QPushButton('‹  К установленным играм')
        back.clicked.connect(lambda: self._show_workspace(1))
        outer_detail.addWidget(back, 0, Qt.AlignLeft)
        self._steam_details = QVBoxLayout()
        outer_detail.addLayout(self._steam_details, 1)
        self.pages.addWidget(detail)
        self.sections.currentChanged.connect(self._show_workspace)
        self.sections.tabBarClicked.connect(self._workspace_clicked)
        outer.addWidget(self.pages, 1)
        self.setCentralWidget(self.bg)
        self.setStatusBar(QStatusBar())

        self._shortcuts()
        self._reload_from_cache()
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self._show_welcome()

        self.poller = ProcPoller(lambda: list(self.games))
        self.poller.changed.connect(self._on_running)
        self._stop_done.connect(self._after_stop)
        self._age_timer = QTimer(self)
        self._age_timer.timeout.connect(lambda: self.running and self._fill_list())
        self._age_timer.start(60000)
        self._library_timer = QTimer(self)
        self._library_timer.timeout.connect(self._refresh_library)
        self._library_timer.start(120000)
        QTimer.singleShot(0, self._refresh_library)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self._adapt_game_layout)

    def _adapt_game_layout(self):
        if not hasattr(self, 'game_scroll'):
            return
        width = self.game_scroll.viewport().width()
        compact = width < 900
        narrow_hero = width < 650
        if (getattr(self, '_layout_compact', None) == compact
                and getattr(self, '_hero_stacked', None) == narrow_hero):
            self._refresh_game_title()
            return
        self._layout_compact = compact
        self._hero_stacked = narrow_hero
        self.hero_layout.setDirection(QBoxLayout.TopToBottom if narrow_hero else QBoxLayout.LeftToRight)
        self.hero_layout.setContentsMargins(*(18, 12, 18, 12) if narrow_hero else (0, 0, 18, 0))
        self.hero_layout.setSpacing(5 if narrow_hero else 16)
        self.hero_layout.setStretch(1, 0 if narrow_hero else 1)
        margins = (0, 0, 0, 0) if narrow_hero else (0, 16, 0, 16)
        self.hero_title_layout.setContentsMargins(*margins)
        self.hero_action_layout.setContentsMargins(*margins)
        self.hub_layout.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
        self.stage_steps_layout.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
        self.accent.setVisible(not narrow_hero)
        self.stage_art.setVisible(not compact)
        self._refresh_game_title()

    def _refresh_game_title(self):
        name = getattr(self, '_full_game_title', '')
        if not name:
            return
        if getattr(self, '_layout_compact', False):
            room = max(180, self.game_scroll.viewport().width()
                       - (70 if getattr(self, '_hero_stacked', False) else 330))
            name = self.title.fontMetrics().elidedText(name, Qt.ElideRight, room)
        if self.title.text() != name:
            self.title.setText(name)

    @staticmethod
    def _panel(inner):
        f = QFrame(objectName='launcherPane')
        lay = QVBoxLayout(f)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(inner)
        return f

    def _shortcuts(self):
        QShortcut(QKeySequence.Find, self, activated=self._focus_search)
        QShortcut(QKeySequence('F5'), self, activated=self._refresh_workspace)
        QShortcut(QKeySequence('Ctrl+O'), self, activated=self.add_root)
        QShortcut(QKeySequence('Ctrl+Q'), self, activated=self.close)
        QShortcut(QKeySequence('Ctrl+L'), self, activated=self.open_log)
        QShortcut(QKeySequence('Ctrl+1'), self, activated=lambda: self._show_workspace(0))
        QShortcut(QKeySequence('Ctrl+2'), self, activated=lambda: self._show_workspace(1))

    def _workspace_clicked(self, index):
        if index == 1 and self.pages.currentIndex() == 2:
            self._show_workspace(1)

    def _show_workspace(self, index):
        if self.sections.currentIndex() != index:
            self.sections.setCurrentIndex(index)
            return
        if self._steam_game_root is not None:
            self._steam_game_root = None
            self._local_details.addWidget(self.right_stack)
            self.right_stack.show()
        self.pages.setCurrentIndex(index)
        self.bg.set_art(self.steam_page.art() if index else QPixmap())
        if not index:
            if self.current():
                self._on_select()
            elif L.local_games(self.games):
                self.right_stack.setCurrentIndex(2)
            else:
                self._show_welcome()

    def _steam_art(self, art):
        if self.sections.currentIndex() == 1:
            self.bg.set_art(art)

    def _focus_search(self):
        if self.pages.currentIndex() == 2:
            self._show_workspace(1)
        field = self.steam_page.search if self.pages.currentIndex() == 1 else self.search
        field.setFocus()
        field.selectAll()

    def _refresh_workspace(self):
        if self.sections.currentIndex() == 1:
            self.steam_page.refresh(True)
        else:
            self.rescan()

    def open_steam_game(self, appid, play=False):
        if self._busy:
            return
        installed = next((g for g in ST.installed() if g['appid'] == appid), None)
        self._show_workspace(1)
        if not installed:
            self.steam_page.hint.setText('Steam пока не завершил установку игры.')
            self.steam_page.reload()
            return
        self.steam_page.select_installed(appid)
        root = installed['root']
        if not any(g['root'] == root and g.get('steam_appid') == appid for g in self.games):
            self._steam_done([ST.as_library_entry(installed, D.detect)], '')
        self._steam_game_root = root
        self._steam_details.addWidget(self.right_stack)
        self.right_stack.show()
        self.pages.setCurrentIndex(2)
        self._on_select()
        if play:
            self.play()

    def open_steam_mods(self, appid):
        self.open_steam_game(appid)
        if self.current() and self.current().get('steam_appid') == appid:
            self.open_managed_mods()

    def _left(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 14, 14, 12)
        v.setSpacing(9)

        head = QHBoxLayout()
        head.setSpacing(9)
        head.addWidget(K.label('Локальные игры', 'brand'))
        head.addStretch(1)
        self.lib_count = K.label('', 'dim')
        head.addWidget(self.lib_count)
        menu_btn = QPushButton('⋯', objectName='icon')
        menu_btn.setToolTip('Настройки лаунчера')
        menu_btn.setMenu(self._settings_menu())
        head.addWidget(menu_btn)
        v.addLayout(head)

        self.search = QLineEdit(placeholderText='Найти игру или движок…   Ctrl+F')
        self.search.setAccessibleName('Поиск по названию игры или движка')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._fill_list)
        self.search.returnPressed.connect(lambda: self.list.count() and (
            self.list.setCurrentRow(0), self.list.setFocus()))
        v.addWidget(self.search)

        chips, chips2 = QHBoxLayout(), QHBoxLayout()
        chips.setSpacing(5)
        chips2.setSpacing(5)
        self.filter_btns = {}
        for i, (key, text) in enumerate((('all', 'Все'), ('running', 'Запущено'), ('recent', 'Недавние'),
                                         ('native', 'Без Wine'), ('proton', 'Proton'),
                                         ('mods', 'С модами'))):
            b = QPushButton(text, objectName='filter')
            b.setCheckable(True)
            b.setChecked(key == 'all')
            b.clicked.connect(lambda _c, k=key: self._set_filter(k))
            (chips if i < 4 else chips2).addWidget(b)
            self.filter_btns[key] = b
        chips.addStretch(1)
        chips2.addStretch(1)
        v.addLayout(chips)
        v.addLayout(chips2)

        self.list_stack = QStackedWidget()
        self.list = QListWidget()
        self.list.setAccessibleName('Игры в библиотеке')
        self.list.setItemDelegate(K.GameDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self._on_select)
        self.list.itemDoubleClicked.connect(lambda *_: self.play())
        self.list.installEventFilter(self)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._list_menu)
        self.list_stack.addWidget(self.list)
        self.list_empty = K.label('', 'dim', wrap=True)
        self.list_empty.setAlignment(Qt.AlignCenter)
        empty = QWidget()
        empty_box = QVBoxLayout(empty)
        empty_box.addStretch(1)
        empty_box.addWidget(self.list_empty)
        self.reset_search = QPushButton('Сбросить поиск и фильтр')
        self.reset_search.clicked.connect(self._reset_search)
        empty_box.addWidget(self.reset_search, 0, Qt.AlignCenter)
        empty_box.addStretch(1)
        self.list_stack.addWidget(empty)
        v.addWidget(self.list_stack, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        for text, tip, fn in (('+ Папка', 'Каталог, внутри которого лежит много игр — вложенные папки '
                               'обойдутся сами (Ctrl+O)', self.add_root),
                              ('+ Игра', 'Указать папку одной конкретной игры', self.add_single)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b, 1)
        self.btn_rescan = QPushButton('⟳')
        self.btn_rescan.setToolTip('Пересканировать папки (F5)')
        self.btn_rescan.setAccessibleName('Пересканировать папки')
        self.btn_rescan.setFixedWidth(40)
        self.btn_rescan.clicked.connect(self.rescan)
        row.addWidget(self.btn_rescan)
        v.addLayout(row)

        self.sys_card = QFrame(objectName='card')
        sv = QVBoxLayout(self.sys_card)
        sv.setContentsMargins(12, 9, 12, 10)
        sv.setSpacing(4)
        top = QHBoxLayout()
        top.addWidget(K.label('СИСТЕМА', 'h2'))
        top.addStretch(1)
        more = QPushButton('Подробнее', objectName='link')
        more.clicked.connect(self.open_system)
        top.addWidget(more)
        sv.addLayout(top)
        self.sys_label = K.label('', 'dim', wrap=True)
        self.sys_label.setStyleSheet('font-size:11px')
        sv.addWidget(self.sys_label)
        self.sys_tools = QVBoxLayout()
        self.sys_tools.setContentsMargins(0, 0, 0, 0)
        sv.addLayout(self.sys_tools)
        v.addWidget(self.sys_card)
        self._fill_sys_card()
        return w

    def _fill_sys_card(self):
        lines = T.describe(self.sys)
        self.sys_label.setText('\n'.join(lines[:2]))
        self.sys_label.setToolTip('\n'.join(lines))
        while self.sys_tools.count():
            it = self.sys_tools.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.sys_tools.addWidget(K.tool_badges(self.sys))

    def _settings_menu(self):
        m = QMenu(self)
        self.act_anim = QAction('Живой фон', self, checkable=True)
        self.act_anim.setChecked(bool(self.lib['settings'].get('animations', True)))
        self.act_anim.toggled.connect(self._set_animations)
        m.addAction(self.act_anim)
        m.addMenu(self._region_menu(m))
        m.addSeparator()
        m.addAction('Система и недостающие программы…', self.open_system)
        m.addAction('Перепроверить систему', self.reprobe)
        m.addSeparator()
        m.addAction('Открыть папку данных лаунчера', lambda: open_path(paths.ensure(paths.data_dir())))
        m.addAction('Открыть папку логов', lambda: open_path(paths.ensure(paths.logs_dir())))
        m.addAction('Игровые сессии…', self.show_history)
        m.addSeparator()
        m.addAction('О программе', self.about)
        return m

    def show_history(self):
        from gamesmith.sessions import describe, history

        lines = []
        for session in history(15):
            stamp = time.strftime('%d.%m %H:%M', time.localtime(session['started']))
            lines.append(f"{stamp}  {session['name']}  ·  {describe(session)}")
        dialog = QMessageBox(self)
        dialog.setWindowTitle('GameSmith')
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText('Игровые сессии')
        dialog.setInformativeText('\n'.join(lines) or 'Сессий пока нет.')
        dialog.exec()

    def open_journal(self):
        from gamesmith.journal import GameJournal

        if game := self.current():
            dialog = GameJournal(game, self)
            dialog.exec()
            dialog.deleteLater()

    def open_managed_mods(self):
        self._open_mod_dialog(0)

    def open_mod_analysis(self):
        self._open_mod_dialog(-1)

    def _open_mod_dialog(self, tab):
        from gamesmith.mods_dialog import ModsDialog

        if game := self.current():
            dialog = ModsDialog(game, self)
            if tab < 0:
                dialog.tabs.setCurrentIndex(dialog.tabs.count() - 1)
            dialog.exec()
            dialog.deleteLater()

    def _right(self):
        self.right_stack = QStackedWidget()
        self.right_stack.addWidget(self._game_page())
        self.right_stack.addWidget(self._welcome_page())
        self.right_stack.addWidget(self._no_matches_page())
        return self.right_stack

    def _game_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(20, 18, 20, 14)
        v.setSpacing(12)

        hero = QFrame(objectName='hero')
        hl = QHBoxLayout(hero)
        self.hero_layout = hl
        hl.setContentsMargins(0, 0, 18, 0)
        hl.setSpacing(16)
        self.accent = QFrame()
        self.accent.setFixedWidth(5)
        hl.addWidget(self.accent)
        tv = QVBoxLayout()
        self.hero_title_layout = tv
        tv.setContentsMargins(0, 16, 0, 16)
        tv.setSpacing(7)
        self.title = K.label('Выбери игру слева', 'h1', wrap=True)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        tv.addWidget(self.title)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        tv.addLayout(self.chips)
        self.sub = K.label('', 'faint', selectable=True)
        self.sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.sub.setTextFormat(Qt.PlainText)
        tv.addWidget(self.sub)
        hl.addLayout(tv, 1)

        pv = QVBoxLayout()
        self.hero_action_layout = pv
        pv.setContentsMargins(0, 16, 0, 16)
        pv.setSpacing(4)
        self.btn_play = QPushButton('▶  Играть', objectName='play')
        self.btn_play.setFixedWidth(240)
        self.btn_play.clicked.connect(self.play)
        self.btn_play.setEnabled(False)
        self.btn_play.setToolTip('Или двойной клик по игре в списке, или Enter')
        pv.addWidget(self.btn_play, 0, Qt.AlignRight)
        links = QHBoxLayout()
        links.setSpacing(2)
        links.addStretch(1)
        for text, tip, fn in (('Лог', 'Вывод последнего запуска (Ctrl+L)', self.open_log),
                              ('Папка', 'Открыть папку игры', self.open_folder),
                              (journal_text("button"), journal_text("tip"), self.open_journal),
                              ('Моды', 'Архивы модов, конфликты и включение', self.open_managed_mods)):
            b = QPushButton(text, objectName='link')
            b.setToolTip(tip)
            b.clicked.connect(fn)
            links.addWidget(b)
        self.steam_options = QPushButton('⋯', objectName='icon')
        self.steam_options.setAccessibleName('Дополнительные действия с игрой')
        self.steam_options.clicked.connect(self._show_steam_actions)
        links.addWidget(self.steam_options)
        pv.addLayout(links)
        hl.addLayout(pv)
        v.addWidget(hero)

        hub = QHBoxLayout()
        self.hub_layout = hub
        hub.setSpacing(12)

        launch_card = QFrame(objectName='hubCard')
        lv = QVBoxLayout(launch_card)
        lv.setContentsMargins(17, 15, 17, 15)
        lv.setSpacing(9)
        rules = QHBoxLayout()
        rules.addWidget(K.label('КАК ЗАПУСТИТСЯ', 'hubEyebrow'))
        rules.addStretch()
        self.btn_details_more = QPushButton('Показать причины', objectName='link', checkable=True)
        self.btn_details_more.toggled.connect(self._toggle_recipe_details)
        rules.addWidget(self.btn_details_more)
        lv.addLayout(rules)
        self.recipe_caption = K.label('GameSmith подобрал параметры для этой игры', 'dim', wrap=True)
        lv.addWidget(self.recipe_caption)
        self.dec_area = QScrollArea(widgetResizable=True)
        self.dec_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.dec_host = QWidget()
        col = QVBoxLayout(self.dec_host)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(10)
        self.dec_box = QVBoxLayout()
        self.dec_box.setSpacing(7)
        col.addLayout(self.dec_box)
        col.addWidget(self._manual_box())
        col.addStretch(1)
        self.dec_area.setWidget(self.dec_host)
        self.dec_area.setMinimumHeight(126)
        self.dec_area.setMaximumHeight(194)
        lv.addWidget(self.dec_area, 1)
        hub.addWidget(launch_card, 5)

        self.cheat_row = QFrame(objectName='hubCard')
        ch = QVBoxLayout(self.cheat_row)
        ch.setContentsMargins(17, 15, 17, 15)
        ch.setSpacing(8)
        ch.addWidget(K.label('ИНСТРУМЕНТЫ ИГРЫ', 'hubEyebrow'))
        top = QHBoxLayout()
        self.ck_cheats = QCheckBox('Загрузчик модов')
        self.ck_cheats.toggled.connect(self._toggle_cheats)
        self.btn_index = QPushButton('Разобрать игру')
        self.btn_index.setToolTip('Индекс открытых проектов RPG Maker')

        self.btn_index.clicked.connect(self.build_index)
        top.addWidget(self.ck_cheats)
        top.addStretch(1)
        top.addWidget(self.btn_index)
        ch.addLayout(top)
        actions = QHBoxLayout()
        self.btn_prepare = QPushButton('Установить загрузчик')
        self.btn_prepare.clicked.connect(self.prepare_loader)
        actions.addWidget(self.btn_prepare)
        actions.addStretch(1)
        ch.addLayout(actions)
        self.lbl_index = K.label('', 'dim', wrap=True)
        self.lbl_index.setStyleSheet('font-size:12px;line-height:1.3')
        ch.addWidget(self.lbl_index)

        self.ck_eliza = QCheckBox('Оставить модель в памяти')


        self.ck_eliza.toggled.connect(lambda val: self._set_choice('keep_eliza', bool(val)))
        ch.addWidget(self.ck_eliza)
        ch.addStretch(1)
        hub.addWidget(self.cheat_row, 4)
        v.addLayout(hub)

        self.spotlight = QFrame(objectName='spotlight')
        spotlight_layout = QVBoxLayout(self.spotlight)
        spotlight_layout.setContentsMargins(28, 22, 30, 22)
        spotlight_layout.setSpacing(18)
        stage_top = QHBoxLayout()
        spotlight_text = QVBoxLayout()
        spotlight_text.addWidget(K.label('МАСТЕРСКАЯ ИГРЫ', 'hubEyebrow'))
        self.stage_title = K.label('Узнай, как устроена игра', 'stageTitle', wrap=True)
        spotlight_text.addWidget(self.stage_title)
        self.stage_text = K.label('', 'stageText', wrap=True)
        self.stage_text.setMaximumWidth(590)
        spotlight_text.addWidget(self.stage_text)
        spotlight_text.addSpacing(12)
        stage_actions = QHBoxLayout()
        self.stage_primary = QPushButton('Разбор и моды', objectName='primary')
        self.stage_primary.clicked.connect(self.open_mod_analysis)
        stage_actions.addWidget(self.stage_primary)
        self.stage_secondary = QPushButton(journal_text("button"))
        self.stage_secondary.clicked.connect(self.open_journal)
        stage_actions.addWidget(self.stage_secondary)
        stage_actions.addStretch(1)
        spotlight_text.addLayout(stage_actions)
        spotlight_text.addStretch(1)
        stage_top.addLayout(spotlight_text, 1)
        self.stage_art = K.EngineArt()
        stage_top.addWidget(self.stage_art, 0)
        spotlight_layout.addLayout(stage_top, 1)
        spotlight_layout.addWidget(K.separator())
        stage_steps = QHBoxLayout()
        self.stage_steps_layout = stage_steps
        stage_steps.setSpacing(10)
        self.stage_step_labels = []
        for number, name in enumerate(('ИССЛЕДОВАТЬ', 'СОЗДАТЬ', 'ПРОВЕРИТЬ'), 1):
            card = QFrame(objectName='stageStep')
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 9, 12, 9)
            card_layout.addWidget(K.label(f'0{number}  {name}', 'hubEyebrow'))
            detail = K.label('', 'stageStepText', wrap=True)
            card_layout.addWidget(detail)
            self.stage_step_labels.append(detail)
            stage_steps.addWidget(card, 1)
        spotlight_layout.addLayout(stage_steps)
        v.addWidget(self.spotlight, 1)

        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(500)
        self.log.setMaximumHeight(72)
        self.log.setObjectName('launchLog')
        self.log.setPlaceholderText('Здесь появится ход запуска')
        v.addWidget(self.log, 0)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(w)
        self.game_scroll = scroll
        return scroll

    def _no_matches_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(28, 22, 28, 22)
        box.setSpacing(16)
        box.addStretch()
        title = K.label('Нет совпадений', 'h1', wrap=True)
        title.setAlignment(Qt.AlignCenter)
        box.addWidget(title)
        help_text = K.label('Попробуй часть названия или выбери другой фильтр. '
                            'Поиск также работает по названию движка.', 'dim', wrap=True)
        help_text.setAlignment(Qt.AlignCenter)
        box.addWidget(help_text)
        self.edit_search = QPushButton('Изменить запрос', objectName='primary')
        self.edit_search.clicked.connect(self._focus_search)
        box.addWidget(self.edit_search, 0, Qt.AlignCenter)
        box.addStretch()
        return page

    def _welcome_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 24, 24, 24)
        v.setSpacing(14)
        v.addStretch(1)
        logo = QLabel()
        logo.setPixmap(K.app_icon().pixmap(QSize(84, 84)))
        logo.setAlignment(Qt.AlignCenter)
        v.addWidget(logo)
        t = K.label('Библиотека GameSmith', 'h1', wrap=True)
        t.setAlignment(Qt.AlignCenter)
        v.addWidget(t)
        s = K.label('Добавь игры по одной или выбери общую папку. '
                    'GameSmith определит движок, подберёт параметры запуска и объяснит их.', 'dim', wrap=True)
        s.setAlignment(Qt.AlignCenter)
        s.setMaximumWidth(540)
        s.setStyleSheet('font-size:13px')
        s.ensurePolished()
        s.setMinimumHeight(68)
        v.addWidget(s, 0, Qt.AlignHCenter)
        v.addSpacing(8)
        row = QVBoxLayout()
        row.setSpacing(8)
        b1 = QPushButton('Добавить папку с играми', objectName='primary')
        b1.clicked.connect(self.add_root)
        b2 = QPushButton('Добавить одну игру')
        b2.clicked.connect(self.add_single)
        self.btn_welcome_steam = QPushButton('Открыть Steam')
        self.btn_welcome_steam.clicked.connect(lambda: self._show_workspace(1))
        self.btn_welcome_steam.setEnabled(bool(ST.steam_root()))
        for b in (b1, b2, self.btn_welcome_steam):
            b.setMinimumHeight(40)
            b.setMinimumWidth(270)
            row.addWidget(b, 0, Qt.AlignHCenter)
        v.addLayout(row)
        v.addSpacing(10)
        self.welcome_missing = QVBoxLayout()
        self.welcome_missing.setSpacing(7)
        v.addLayout(self.welcome_missing)
        v.addStretch(2)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(w)
        return scroll

    def _manual_box(self):
        """Keep advanced controls hidden until requested."""
        wrap = QWidget()
        wv = QVBoxLayout(wrap)
        wv.setContentsMargins(0, 0, 0, 0)
        wv.setSpacing(6)

        self.btn_manual = QPushButton('Настроить вручную ▾', objectName='link')
        self.btn_manual.clicked.connect(self._toggle_manual)
        wv.addWidget(self.btn_manual, 0, Qt.AlignLeft)

        self.manual = QGroupBox()
        self.manual.setVisible(False)
        fl = QFormLayout(self.manual)
        fl.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        fl.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        fl.setHorizontalSpacing(14)
        fl.setVerticalSpacing(8)

        self.ov = {}
        for key, text in T.OVERRIDE_LABELS.items():
            cb = QComboBox()
            cb.addItem('как решит лаунчер', None)
            cb.addItem('включить', True)
            cb.addItem('выключить', False)
            cb.currentIndexChanged.connect(
                lambda _i, k=key: self._set_override(k, self.ov[k].currentData()))
            self.ov[key] = cb
            fl.addRow(text, cb)

        self.cb_nwjs = QComboBox()
        self.cb_proton = QComboBox()
        self.cb_exe = QComboBox()
        for key, cb in (('nwjs', self.cb_nwjs), ('proton', self.cb_proton), ('exe', self.cb_exe)):
            cb.currentIndexChanged.connect(lambda _i, k=key, c=cb: self._set_choice(k, c.currentData()))
        fl.addRow('Сборка NW.js', self.cb_nwjs)
        fl.addRow('Версия Proton', self.cb_proton)
        fl.addRow('Какой файл запускать', self.cb_exe)

        row = QHBoxLayout()
        b_sys = QPushButton('Перепроверить систему')
        b_sys.clicked.connect(self.reprobe)
        row.addWidget(b_sys)
        row.addStretch(1)
        fl.addRow(row)

        wv.addWidget(self.manual)
        return wrap

    def _toggle_manual(self):
        vis = not self.manual.isVisible()
        self.manual.setVisible(vis)
        self.btn_manual.setText('Настроить вручную ' + ('▴' if vis else '▾'))
        if vis:
            QTimer.singleShot(0, lambda: self.dec_area.ensureWidgetVisible(self.manual, 0, 0))

    def say(self, msg):
        log.info(msg)
        self.log.appendPlainText(msg)
        self.statusBar().showMessage(msg.splitlines()[0] if msg else '', 7000)

    def _error(self, title, err):
        detail = str(err) or err.__class__.__name__
        log.warning('%s: %s', title, detail)
        self.say(f'{title}: {detail}')
        QMessageBox.warning(self, 'GameSmith', f'{title}.\n\n{detail}')

    def _spawn(self, fn, *args, done=None):
        """Retain the background task until it finishes."""
        w = K.Worker(fn, *args, parent=self)
        self._workers.add(w)

        def fin(res, err):
            self._workers.discard(w)
            w.deleteLater()
            if done:
                done(res, err)
        w.done.connect(fin)
        w.start()
        return w

    def _show_welcome(self):
        self.right_stack.setCurrentIndex(1)
        while self.welcome_missing.count():
            it = self.welcome_missing.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        from gamesmith import sysprobe
        miss = [m for m in sysprobe.missing_tools(self.sys)
                if m['tool'] in ('umu-run', 'gamescope', 'gamemoderun')]
        if miss:
            self.welcome_missing.addWidget(K.label('СТОИТ ДОСТАВИТЬ', 'h2'))
            for m in miss:
                self.welcome_missing.addWidget(K.decision_card(
                    f"{m['tool']} — {m['why']}", m['hint'], 'info'))

    STEAM_REGIONS = (('', 'По IP (как решит Steam)'), ('kz', 'Казахстан · ₸'),
                     ('ru', 'Россия · ₽'), ('ua', 'Украина · ₴'), ('tr', 'Турция · $'),
                     ('pl', 'Польша · zł'), ('de', 'Германия · €'), ('us', 'США · $'))

    def _region_menu(self, parent):
        menu = QMenu('Регион цен Steam', parent)
        now = str(self.lib['settings'].get('steam_country') or '')
        for code, label in self.STEAM_REGIONS:
            act = QAction(label, menu, checkable=True)
            act.setChecked(code == now)
            act.triggered.connect(lambda _on=False, code=code: self._set_region(code))
            menu.addAction(act)
        return menu

    def _set_region(self, code):
        self.lib['settings']['steam_country'] = code
        self._save()
        self.say('Регион цен Steam: ' + dict(self.STEAM_REGIONS).get(code, code)
                 + ' — цены обновятся при следующей сверке.')
        if getattr(self, 'steam_page', None) is not None:
            self.steam_page.refresh(True)

    def _set_animations(self, on):
        self.lib['settings']['animations'] = bool(on)
        self._save()
        self.bg.set_animated(on)

    def _save(self):
        try:
            L.save(self.lib)
        except OSError as e:
            self.say(f'Не удалось сохранить библиотеку: {e}')

    def _reload_from_cache(self):
        self.games = L.available(self.lib)
        if self._steam_game_root and not self.current():
            self._show_workspace(1)
        self._fill_list()
        if self.current() and hasattr(self, 'btn_play'):
            self._on_select()

    def _passes(self, g):
        f = self.flt
        entry = self.lib['games'].get(g['root']) or {}
        if f == 'running':
            return g['root'] in self.running
        if f == 'recent':
            return bool(entry.get('last_played'))
        if f == 'native':
            return g['run'] == D.NATIVE
        if f == 'proton':
            return g['run'] == D.WINE
        if f == 'mods':
            return not _gameplay_locked(g) and g['engine'] in MOD_ENGINES
        return True

    def _reset_search(self):
        with QSignalBlocker(self.search):
            self.search.clear()
        self._set_filter('all')
        self.search.setFocus()

    def _set_filter(self, key):
        self.flt = key
        for k, b in self.filter_btns.items():
            b.setChecked(k == key)
        self._fill_list()

    def _card(self, g):
        run = g['root'] in self.running
        sub = [g['label'], RUN_SHORT.get(g['run'], '?')]
        if g.get('anticheat'):
            sub.append('античит')
        card = {'name': g['name'], 'sub': ' · '.join(sub), 'color': K.engine_color(g['engine']),
                'running': run}
        if run:
            card['badge'] = '▶ ' + K.fmt_age(self._run_age(g['root']))
        return card

    def _fill_list(self):
        q = self.search.text().lower().strip()
        keep = self.list.currentItem()
        keep_root = keep.data(K.ROLE_ROOT) if keep else None
        self.list.blockSignals(True)
        self.list.clear()
        games = L.local_games(self.games)
        if self.flt == 'recent':
            games.sort(key=lambda g: -(self.lib['games'].get(g['root'], {}).get('last_played') or 0))
        games.sort(key=lambda g: g['root'] not in self.running)
        sel_row = -1
        for g in games:
            if q and q not in g['name'].lower() and q not in g['label'].lower():
                continue
            if not self._passes(g):
                continue
            it = QListWidgetItem()
            it.setData(K.ROLE_ROOT, g['root'])
            card = self._card(g)
            it.setData(K.ROLE_CARD, card)
            it.setData(Qt.AccessibleTextRole, ' · '.join(
                text for text in (card['name'], card['sub'], card.get('badge')) if text))
            it.setToolTip(g['root'])
            self.list.addItem(it)
            if g['root'] == keep_root:
                sel_row = self.list.count() - 1
        if sel_row >= 0:
            self.list.setCurrentRow(sel_row)
        self.list.blockSignals(False)
        if sel_row < 0 and self.list.count():
            self.list.setCurrentRow(0)
        if self.list.count():
            self.list_stack.setCurrentIndex(0)
        else:
            self.list_empty.setText('Библиотека пуста.\nДобавь папку с играми кнопкой ниже.'
                                    if not games else 'По этим условиям игр нет.')
            self.reset_search.setVisible(bool(games) and bool(q or self.flt != 'all'))
            self.list_stack.setCurrentIndex(1)
            if self.pages.currentIndex() == 0:
                self.right_stack.setCurrentIndex(2 if games else 1)
        self.lib_count.setText(f'{self.list.count()} из {len(games)}' if games else '')
        if self.running:
            names = ', '.join(next((g['name'] for g in self.games if g['root'] == r), r)[:30]
                              for r in self.running)
            self.statusBar().showMessage(f'Сейчас запущено: {names}')

    def _run_age(self, root):
        ages = []
        for p in self.running.get(root) or []:
            try:
                ages.append(time.time() - os.stat(f'/proc/{p}').st_ctime)
            except OSError:
                pass
        return max(ages) if ages else 0

    def _on_running(self, snap):
        before = set(self.running)
        self.running = snap
        for root in set(snap) - before:
            g = next((x for x in self.games if x['root'] == root), None)
            if g:
                self.say(f"Замечена запущенная игра: {g['name']}")
        self._fill_list()
        self._update_play()
        self.filter_btns['running'].setText(f'Запущено · {len(snap)}' if snap else 'Запущено')

    def _update_play(self):
        g = self.current()
        run = bool(g and g['root'] in self.running)
        self.btn_play.setObjectName('stop' if run else 'play')
        self.btn_play.setText('■  Закрыть' if run else '▶  Играть')
        self.btn_play.setToolTip('Завершить игру и все её процессы' if run
                                 else 'Или двойной клик по игре в списке, или Enter')
        self.btn_play.setEnabled(bool(g) and not self._busy)
        K.repolish(self.btn_play)
        if g:
            self._set_chips(g)

    def stop_game(self, g=None):
        g = g or self.current()
        pids = self.running.get(g['root']) if g else None
        if not pids:
            return
        from gamesmith import procwatch as PW
        self.say(f"Закрываю «{g['name']}»…")
        self.btn_play.setEnabled(False)

        def work():
            left = PW.stop(list(pids))
            self._stop_done.emit(g['name'], left)
        threading.Thread(target=work, daemon=True).start()

    def _after_stop(self, name, left):
        self.btn_play.setEnabled(True)
        self.say(f'«{name}» закрыта.' if not left
                 else f'«{name}»: {left} процессов не закрылись даже принудительно.')

    def closeEvent(self, e):
        if self.running:
            names = [next((g['name'] for g in self.games if g['root'] == r), r) for r in self.running]
            ans = QMessageBox.question(
                self, 'GameSmith',
                'Сейчас запущены: ' + ', '.join(names) + '.\n\n'
                'Закрыть их вместе с лаунчером? Иначе они останутся работать в фоне.',
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.No)
            if ans == QMessageBox.Cancel:
                e.ignore()
                return
            if ans == QMessageBox.Yes:
                from gamesmith import procwatch as PW
                PW.stop([p for pids in self.running.values() for p in pids], grace=3.0)
        self.poller.stop()
        self.bg.shutdown()
        self._save()
        super().closeEvent(e)

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.KeyPress and watched is self.list
                and event.key() in (Qt.Key_Return, Qt.Key_Enter)
                and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier)):
            if not event.isAutoRepeat() and self.current():
                self.play()
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, e):
        focus = self.focusWidget()
        if (e.key() in (Qt.Key_Return, Qt.Key_Enter) and isinstance(focus, QPushButton)
                and e.modifiers() in (Qt.NoModifier, Qt.KeypadModifier) and focus.isEnabled()):
            if not e.isAutoRepeat():
                focus.click()
            e.accept()
            return
        super().keyPressEvent(e)

    def _list_menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        self.list.setCurrentItem(it)
        g = self.current()
        m = QMenu(self)
        run = g and g['root'] in self.running
        m.addAction('■ Закрыть игру' if run else '▶ Играть', self.play)
        m.addSeparator()
        m.addAction('Открыть папку игры', self.open_folder)
        m.addAction('Открыть лог запуска', self.open_log)
        self._add_game_actions(m, g)
        m.addSeparator()
        m.addAction('Убрать из библиотеки', self.forget_game)
        m.exec(self.list.mapToGlobal(pos))

    def _show_steam_actions(self):
        m = QMenu(self)
        self._add_game_actions(m, self.current())
        m.exec(self.steam_options.mapToGlobal(self.steam_options.rect().bottomLeft()))
        m.deleteLater()

    def _add_game_actions(self, m, g):
        if g and not _gameplay_locked(g) and g['engine'] in MOD_ENGINES:
            from gamesmith import modloaders as ML
            if ML.installed(g['root']):
                m.addAction('Убрать загрузчик модов', self.remove_mods)
        if g and g.get('steam_appid'):
            m.addAction('Вернуть параметры Steam как были', self.restore_steam)

    def current(self):
        if self._steam_game_root:
            return next((g for g in self.games if g['root'] == self._steam_game_root), None)
        if self.pages.currentIndex() == 1:
            return None
        it = self.list.currentItem() if hasattr(self, 'list') else None
        if not it:
            return None
        root = it.data(K.ROLE_ROOT)
        return next((g for g in self.games if g['root'] == root), None)

    def _clear_decisions(self):
        while self.dec_box.count():
            item = self.dec_box.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()

    def _overrides(self, g):
        return (self.lib['games'].get(g['root']) or {}).get('ov') or {}

    def _set_override(self, key, value):
        g = self.current()
        if not g or self._loading:
            return
        ov = self.lib['games'].setdefault(g['root'], {}).setdefault('ov', {})
        if value is None:
            ov.pop(key, None)
        else:
            ov[key] = value
        self._save()
        self._refresh_recipe()

    def _set_choice(self, key, value):
        """Remember the selected NW.js build, Proton version and executable per game."""
        g = self.current()
        if not g or self._loading:
            return
        L.set_cfg(self.lib, g['root'], key, value)
        self._save()
        self._refresh_recipe()

    def _toggle_cheats(self, val):
        g = self.current()
        if g and not self._loading and not _gameplay_locked(g):
            L.set_cfg(self.lib, g['root'], 'cheats', val)
            self._save()
            self._fill_list()

    def _toggle_recipe_details(self, opened):
        self.btn_details_more.setText('Скрыть причины' if opened else 'Показать причины')
        self._refresh_recipe()

    def _refresh_recipe(self):
        g = self.current()
        if not g or self._loading:
            return
        try:
            self.recipe = T.make_recipe(g, self.sys, self._overrides(g))
        except Exception as e:
            log.exception('рецепт не собрался')
            self.recipe = None
            self._clear_decisions()
            self.dec_box.insertWidget(0, K.decision_card('Не удалось подобрать параметры', str(e), 'warn'))
            self.recipe_caption.setText('Параметры запуска требуют внимания')
            return
        self.recipe_caption.setText(
            f"{K.count(len(self.recipe.decisions), 'решение', 'решения', 'решений')} · "
            f"{K.count(len(self.recipe.warnings), 'предупреждение', 'предупреждения', 'предупреждений')}"
            if self.recipe.warnings else
            f"{K.count(len(self.recipe.decisions), 'решение', 'решения', 'решений')} для запуска · "
            "подобраны автоматически")
        self._clear_decisions()
        i = 0
        for warn in self.recipe.warnings:
            self.dec_box.insertWidget(i, K.decision_card(warn, '', 'warn'))
            i += 1
        for what, why in self.recipe.decisions:
            card = K.decision_card(what, why if self.btn_details_more.isChecked() else '', 'ok')
            card.setToolTip(why)
            self.dec_box.insertWidget(i, card)
            i += 1
        if not self.recipe.decisions and not self.recipe.warnings:
            self.dec_box.insertWidget(0, K.decision_card(
                'Ничего настраивать не нужно', 'Игра запустится как есть.', 'info'))

    def _set_chips(self, g):
        while self.chips.count():
            it = self.chips.takeAt(0)
            wdg = it.widget()
            if wdg:
                wdg.hide()
                wdg.deleteLater()

        def chip(text, kind='chip', tip=''):
            lb = QLabel(text, objectName=kind)
            if tip:
                lb.setToolTip(tip)
            self.chips.addWidget(lb)

        if g['root'] in self.running:
            chip(f"● запущена · {K.fmt_age(self._run_age(g['root']))}", 'chiprun',
                 f"процессов: {len(self.running[g['root']])}")
        chip(g['label'])
        chip(*RUN_CHIP.get(g['run'], ('?', 'chip')))
        gw, gh = T.game_resolution(g)
        if gw and gh and T.has_fixed_res(g):
            chip(f'{gw}×{gh}')
        if g.get('protected'):
            chip('данные зашифрованы', 'chipwarn')
        if g.get('anticheat'):
            chip('античит: ' + g['anticheat'], 'chipwarn',
                 'Внедрять читы в такую игру лаунчер не будет — это прямой путь к бану.')
        tier = g.get('protondb')
        if tier:
            chip('ProtonDB: ' + ST.TIER_RU.get(tier, tier),
                 'chipok' if tier in ('platinum', 'gold', 'native') else
                 'chipwarn' if tier in ('bronze', 'borked') else 'chip')
        entry = self.lib['games'].get(g['root']) or {}
        if entry.get('runs'):
            chip(f"запусков: {entry['runs']}")
        self.chips.addStretch(1)

    def _on_select(self, *_):
        g = self.current()
        if not g:
            return
        self.right_stack.setCurrentIndex(0)
        self._loading = True
        try:
            self._fill_game(g)
        finally:
            self._loading = False
        self._refresh_recipe()
        self._update_play()

    def _fill_game(self, g):
        cfg = L.cfg_for(self.lib, g['root'])
        own = (self.lib['games'].get(g['root']) or {}).get('cfg') or {}
        ov = self._overrides(g)

        self._full_game_title = g['name']
        self.title.setToolTip(g['name'])
        self._refresh_game_title()
        self.accent.setStyleSheet(f"background:{K.engine_color(g['engine'])};"
                                  'border-top-left-radius:14px;border-bottom-left-radius:14px')
        self.sub.setText(g['root'])
        self.sub.setToolTip(g['root'])
        self.steam_options.setVisible(bool(g.get('steam_appid')))
        heading, summary, mark = STUDIO_COPY.get(
            g['engine'], ('Узнай, как устроена игра',
                          'GameSmith покажет файлы и возможный путь моддинга. Элиза подготовит проверяемый исходник.', '◈'))
        self.stage_title.setText(heading)
        self.stage_text.setText(summary)
        self.stage_art.set_engine(g['engine'], mark)
        for label, detail in zip(self.stage_step_labels, STUDIO_STEPS.get(
                g['engine'], ('Файлы и движок', 'Проверяемый исходник', 'Загрузка и откат'))):
            label.setText(detail)

        for key, cb in self.ov.items():
            val = ov.get(key)
            cb.setCurrentIndex(0 if val is None else (1 if val else 2))

        is_rpgm = g['engine'] in RPGM
        self.cb_nwjs.clear()
        self.cb_nwjs.addItem('свежая (скачается сама)' if not nwjs.builds() else 'самая новая из скачанных',
                             None)
        for b in nwjs.builds():
            self.cb_nwjs.addItem(b['version'] + (' (с отладкой)' if b['sdk'] else ''), b['version'])
        self._select_data(self.cb_nwjs, cfg.get('nwjs'))
        self.cb_proton.clear()
        self.cb_proton.addItem('выбрать автоматически', None)
        for b in ST.proton_builds():
            self.cb_proton.addItem(b['name'], b['path'])
        self._select_data(self.cb_proton, cfg.get('proton'))
        self.cb_exe.clear()
        self.cb_exe.addItem('автоматически', None)
        for e in (g.get('exes') or []):
            self.cb_exe.addItem(e, e)
        self._select_data(self.cb_exe, cfg.get('exe'))
        self.cb_nwjs.setEnabled(is_rpgm)
        self.cb_proton.setEnabled(g['run'] == D.WINE)
        self.cb_exe.setEnabled(g['run'] == D.WINE)

        self._fill_cheats(g, own)

    @staticmethod
    def _select_data(cb, value):
        i = cb.findData(value)
        cb.setCurrentIndex(i if i >= 0 else 0)

    def _gameplay_enabled(self, game):
        from gamesmith import gamecfg
        return gamecfg._cheats(game, self.lib["games"].get(game["root"], {}).get("cfg") or {})["on"]

    def _fill_cheats(self, g, own):
        eng = g['engine']
        self.ck_eliza.blockSignals(True)
        self.ck_eliza.setChecked(bool(own.get('keep_eliza', False)))
        self.ck_eliza.blockSignals(False)
        from gamesmith import gamecfg
        from gamesmith.play import CHEAT_ENGINES
        if eng in CHEAT_ENGINES:
            toggle = gamecfg._cheats(g, own)
            self.ck_cheats.blockSignals(True)
            self.ck_cheats.setVisible(True)
            self.ck_cheats.setText(toggle["label"])
            self.ck_cheats.setEnabled(toggle["enabled"])
            self.ck_cheats.setChecked(toggle["on"])
            self.ck_cheats.blockSignals(False)
            self.btn_index.setVisible(eng in RPGM and not _gameplay_locked(g))
            self.btn_index.setEnabled(not g.get("protected"))
            self.btn_prepare.setVisible(False)
            self.cheat_row.setVisible(True)
            self.lbl_index.setText(toggle["note"])
            return
        self.ck_cheats.setText('Загрузчик модов')
        self.ck_cheats.setEnabled(eng in MOD_ENGINES)
        self.ck_cheats.setVisible(eng in MOD_ENGINES)
        self.ck_cheats.blockSignals(True)
        self.ck_cheats.setChecked(False)
        self.ck_cheats.blockSignals(False)
        self.btn_index.setVisible(eng in RPGM and not _gameplay_locked(g))
        self.btn_index.setEnabled(not g.get('protected'))
        self.btn_prepare.setVisible(False)
        self.cheat_row.setVisible(True)

        if _gameplay_locked(g):
            self.ck_cheats.setChecked(False)
            self.ck_cheats.setEnabled(False)
            self.lbl_index.setText('Игровые дополнения отключены для сетевой игры или игры с античитом.')
            return

        if eng in MOD_ENGINES:
            from gamesmith import modloaders as ML
            engine_info = (f"Unity · {ML.unity_kind(g['root']).upper()}"
                           if eng == 'unity' else g['label'])
            self.ck_cheats.setText(f'Одиночная игра · загрузчик модов ({engine_info})')
            self.ck_cheats.setChecked(bool(own.get('cheats', False)))
            if g['run'] == D.NATIVE:
                self.ck_cheats.setEnabled(False)
                self.lbl_index.setText('Нативная Linux-сборка. Игровые параметры и моды зависят от самой игры.')
                return
            state = ML.status(g)
            phase = state['phase']
            self.btn_prepare.setVisible(phase in ('missing', 'broken', 'degraded'))
            self.btn_prepare.setText('Исправить загрузчик' if phase == 'degraded' else 'Установить загрузчик')
            status = {
                'missing': 'Загрузчик ещё не установлен.',
                'broken': 'Загрузчик установлен не полностью: нужных файлов нет.',
                'installed': 'Файлы на месте; первый запуск ещё не подтверждён.',
                'started': 'Загрузчик запускался в этой игре.',
                'degraded': 'UnityExplorer загрузился, но не смог создать меню в этой версии Unity.',
                'unmanaged': 'В папке есть сторонний загрузчик, не установленный GameSmith.',
            }[phase]
            self.lbl_index.setText(status + ' ' + state['name'] + ' · ' + state['hotkeys'])
        else:
            self.lbl_index.setText(g.get('label', eng))

    def _start_dir(self):
        roots = [r for r in self.lib['roots'] if os.path.isdir(r)]
        return roots[-1] if roots else paths.HOME

    def add_root(self):
        d = QFileDialog.getExistingDirectory(self, 'Где лежат игры?', self._start_dir())
        if not d:
            return
        if d not in self.lib['roots']:
            self.lib['roots'].append(d)
            self._save()
        self.rescan()

    def add_single(self):
        """Let the player add one game by selecting its directory."""
        d = QFileDialog.getExistingDirectory(self, 'Папка игры', self._start_dir())
        if not d:
            return
        self.say('Смотрю, что это за игра…')
        self._spawn(D.detect, d, done=self._single_done)

    def _single_done(self, g, err):
        if err or not g:
            self.say('Не получилось разобрать папку:\n' + err)
            return
        if g['engine'] == D.UNKNOWN and not g.get('exes'):
            QMessageBox.warning(self, 'GameSmith',
                                'В этой папке не нашлось ни знакомого движка, '
                                'ни запускаемого файла.\nВыбери папку, где лежит сама игра.')
            return
        self.lib['games'].setdefault(g['root'], {})['detect'] = g
        self.lib['games'][g['root']].pop('missing', None)
        self._save()
        self._reload_from_cache()
        self.say(f"Добавлено вручную: {g['name']} — {g['label']}.")
        self._select_root(g['root'])

    def _select_root(self, root):
        for i in range(self.list.count()):
            if self.list.item(i).data(K.ROLE_ROOT) == root:
                self.list.setCurrentRow(i)
                self.list.scrollToItem(self.list.item(i))
                return

    def _steam_done(self, found, err):
        if err:
            self.say('Не удалось прочитать библиотеку Steam:\n' + err)
            return
        self.lib['settings']['sync_steam'] = True
        for g in found:
            self.lib['games'].setdefault(g['root'], {})['detect'] = g
            self.lib['games'][g['root']].pop('missing', None)
        self._save()
        self._reload_from_cache()
        self.say(f'Из Steam добавлено игр: {len(found)}.')
        if found and not self.list.currentItem():
            self.list.setCurrentRow(0)

    def rescan(self):
        if not self.lib['roots'] and not self._sync_steam() and not self.lib['games']:
            QMessageBox.information(self, 'GameSmith', 'Сначала укажи папку, где лежат игры.')
            return
        self._refresh_library(announce=True)

    def _sync_steam(self):
        from gamesmith import libscan
        return libscan.sync_steam(self.lib)

    def _refresh_library(self, announce=False):
        if not self.btn_rescan.isEnabled():
            return
        roots = list(self.lib['roots'])
        known = [r for r, e in self.lib['games'].items()
                 if e.get('detect') and not e['detect'].get('steam_appid')]
        steam = self._sync_steam()
        if not (roots or known or steam):
            return
        if announce:
            self.say('Обновляю библиотеку…')
        self.btn_rescan.setEnabled(False)
        self._spawn(self._discover, roots, known, steam,
                    done=lambda found, err: self._scan_done(found, err, announce))

    @staticmethod
    def _discover(roots, known, steam):
        from gamesmith import libscan
        return libscan.discover(roots, known, steam)

    def _scan_done(self, found, err, announce=True):
        self.btn_rescan.setEnabled(True)
        if err:
            self.say('Не получилось просканировать:\n' + err)
            return
        from gamesmith import libscan
        changed, _new = libscan.merge(self.lib, found)
        if changed:
            self._save()
        self._reload_from_cache()
        if announce:
            nat = sum(1 for g in self.games if g['run'] == D.NATIVE)
            self.say(f'В библиотеке игр: {len(self.games)}. Из них {nat} запустятся без Wine.')
        if self.games and not self.list.currentItem():
            self.list.setCurrentRow(0)

    def forget_game(self):
        g = self.current()
        if not g:
            return
        self.lib['games'].pop(g['root'], None)
        self._save()
        self._reload_from_cache()
        self.say(f"«{g['name']}» убрана из библиотеки. Файлы игры не тронуты.")
        if not self.games:
            self._show_welcome()

    def open_system(self):
        dlg = K.SystemDialog(self.sys, self)
        dlg.setStyleSheet(K.QSS)
        dlg.exec()

    def reprobe(self):
        try:
            self.sys = K.run_task(self, 'Проверяю систему', lambda rep: T.probe(force=True),
                                  cancellable=False)
        except Exception as e:
            self._error('Не удалось проверить систему', e)
            return
        self._fill_sys_card()
        self._refresh_recipe()
        self.say('Система перепроверена.')

    def about(self):
        QMessageBox.about(
            self, 'О программе',
            f'<h3>GameSmith {__version__}</h3>'
            '<p>Лаунчер игр для Linux: сам определяет движок, подбирает параметры запуска '
            'под систему и добавляет чит-меню в одиночные игры.</p>'
            f'<p style="color:{K.DIM}">Настройки: {paths.config_dir()}<br>'
            f'Данные и движки: {paths.data_dir()}<br>Логи: {paths.logs_dir()}</p>'
            '<p>Лицензия MIT.</p>')

    def build_index(self):
        g = self.current()
        if not g or _gameplay_locked(g):
            return
        self.btn_index.setEnabled(False)
        root = g['root']
        if g.get('protected'):
            self.lbl_index.setText('Нужен открытый проект RPG Maker.')
        else:
            self.lbl_index.setText('разбираю игру…')
            self._spawn(build_index_job, root, L.index_path(root),
                        done=lambda s, e, r=root: self._index_done(r, s, e))

    def _index_done(self, root, stats, err):
        cur = self.current()
        if err:
            self.say('Разбор не удался:\n' + err)
            if cur and cur['root'] == root:
                self.lbl_index.setText('разобрать не вышло — подробности в логе внизу')
                self.btn_index.setEnabled(True)
            return
        self.say(f"Игра разобрана: карт {stats['maps']}, флагов {stats['switches']}, "
                 f"чисел {stats['variables']}, предметов {stats['items']}."
                 + (f" За {stats['sec']} с." if stats.get('sec') else ''))
        if cur and cur['root'] == root:
            self._on_select()

    def remove_mods(self):
        g = self.current()
        if not g or _gameplay_locked(g):
            return
        from gamesmith import modloaders as ML
        try:
            notes = ML.uninstall(g['root'])
        except OSError as e:
            self._error('Не удалось убрать загрузчик модов', e)
            return
        self.say(notes[0] if notes else 'Загрузчик модов не ставился — убирать нечего.')

    def prepare_loader(self):
        g = self.current()
        if not g or g['engine'] not in MOD_ENGINES or _gameplay_locked(g):
            return
        if g['root'] in self.running:
            self.say('Сначала закрой игру: загрузчик нельзя менять во время запуска.')
            return
        from gamesmith import modloaders as ML
        fn = ML.install_ue4ss if g['engine'] == 'unreal' else ML.install_unity
        try:
            _env, notes = K.run_task(self, 'Устанавливаю загрузчик',
                                     lambda rep: fn(g, lambda msg: rep(msg)))
        except K.Cancelled:
            self.say('Установка загрузчика отменена.')
            return
        except Exception as error:
            self.say(f'Загрузчик не установлен: {error}')
            return
        if ML.status(g)['phase'] not in ('installed', 'started'):
            self.say('Файлы загрузчика неполные; установка не подтверждена.')
            return
        L.set_cfg(self.lib, g['root'], 'cheats', True)
        self._save()
        self._fill_cheats(g, (self.lib['games'].get(g['root']) or {}).get('cfg') or {})
        for note in notes:
            self.say(note)

    def open_log(self):
        from gamesmith.sessions import latest_log

        g = self.current()
        if not g:
            return
        lp = latest_log(g['root']) or R.log_path(g)
        if not os.path.isfile(lp):
            self.say('Эта игра ещё не запускалась из лаунчера — лога нет.')
            return
        open_path(lp)

    def open_folder(self):
        g = self.current()
        if g:
            open_path(g['root'])

    def restore_steam(self):
        from gamesmith import steamcfg as SC
        g = self.current()
        if not g or not g.get('steam_appid'):
            return
        if SC.steam_running():
            QMessageBox.information(self, 'GameSmith', 'Закрой Steam — иначе он перезапишет правку.')
            return
        try:
            ok = SC.restore_game(g['steam_appid'])
        except Exception as e:
            self._error('Не удалось вернуть параметры Steam', e)
            return
        self.say('Параметры запуска в Steam возвращены как были.' if ok
                 else 'Лаунчер эти параметры не менял — возвращать нечего.')

    def play(self):
        g = self.current()
        if not g or self._busy:
            return
        if g['root'] in self.running:
            self.stop_game(g)
            return
        if not any(item['root'] == g['root'] for item in L.available(self.lib)):
            self.say('Файлы игры недоступны. Обновляю библиотеку.')
            self._refresh_library()
            return
        self._busy = True
        self.btn_play.setEnabled(False)
        try:
            self._launch(g)
        except Exception as e:
            log.exception('запуск сорвался')
            self._error(f"Не удалось запустить «{g['name']}»", e)
        finally:
            self._busy = False
            self._update_play()

    def _ensure_nwjs(self, version=None):
        if nwjs.pick(version):
            return True
        try:
            K.run_task(self, 'Готовлю движок NW.js',
                       lambda rep: nwjs.ensure(version, progress=rep))
            self.say('NW.js скачан — дальше игры RPG Maker будут стартовать сразу.')
            return True
        except K.Cancelled:
            self.say('Скачивание NW.js отменено.')
        except Exception as e:
            self._error('Не удалось скачать NW.js', e)
        return False

    def _launch(self, g, steam='ask'):
        """Use the same play.start preparation as Game Center."""
        from gamesmith import play
        self.say(f"Готовлю «{g['name']}»…")
        keep = bool(L.cfg_for(self.lib, g['root']).get('keep_eliza'))
        title = 'Запускаю игру' + ('' if keep else ' и освобождаю видеопамять')
        try:
            result = K.run_task(self, title, lambda rep: play.start(
                g, lib=self.lib, sysinfo=self.sys, allow_download=True, steam=steam,
                say=lambda text: rep(text), progress=rep, save=lambda _lib: None))
        except play.Need as need:
            ans = QMessageBox.question(
                self, 'GameSmith',
                need.text + '\n\nЗакрыть Steam и продолжить?\n'
                '«Нет» — запустить игру с тем, что уже стоит в Steam.',
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.Yes)
            if ans == QMessageBox.Cancel:
                return
            self._launch(g, 'close' if ans == QMessageBox.Yes else 'keep')
            return
        except K.Cancelled:
            self.say('Запуск отменён.')
            return
        for note in result['notes']:
            self.say('  ' + note)
        self._save()
        self.say(f"Запускаю «{g['name']}»…")


def setup_logging():
    fmt = logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s')
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    try:
        fh = logging.handlers.RotatingFileHandler(
            os.path.join(paths.ensure(paths.state_dir()), 'gamesmith.log'),
            maxBytes=1_000_000, backupCount=2, encoding='utf-8')
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass
    if os.environ.get('GAMESMITH_DEBUG'):
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
        root.setLevel(logging.DEBUG)


def _install_excepthook():
    """Report uncaught window errors and record diagnostic information."""
    showing = []

    def hook(etype, value, tb):
        text = ''.join(traceback.format_exception(etype, value, tb))
        log.error('необработанная ошибка:\n%s', text)
        sys.__stderr__.write(text)
        if showing or not QApplication.instance():
            return
        showing.append(1)
        try:
            QMessageBox.critical(None, 'GameSmith',
                                 f'Что-то пошло не так: {value}\n\nПодробности записаны в '
                                 f'{os.path.join(paths.state_dir(), "gamesmith.log")}')
        finally:
            showing.clear()
    sys.excepthook = hook


def pick_to_play(games, selection):

    want = selection.strip().casefold()
    if not want:
        return None
    exact = [g for g in games if g['name'].casefold() == want]
    if len(exact) == 1:
        return exact[0]
    near = [g for g in games if want in g['name'].casefold()]
    return near[0] if len(near) == 1 else None


def _auto_play(win, selection):
    game = pick_to_play(win.games, selection)
    if game is None:
        win.say(f'«{selection}» — не нашла однозначно. Выбери игру и нажми «Играть».')
        return
    if (win.current() or {}).get('root') != game['root']:
        win.search.setText(game['name'])
        if win.list.count():
            win.list.setCurrentRow(0)
    if (win.current() or {}).get('root') == game['root']:
        win.play()


def main(argv=None, selection='', steam_appid='', play=False):
    setup_logging()
    log.info('GameSmith %s, Python %s', __version__, sys.version.split()[0])
    QApplication.setApplicationName('GameSmith')
    QApplication.setApplicationVersion(__version__)
    QApplication.setDesktopFileName('gamesmith')
    app = QApplication(sys.argv if argv is None else argv)
    app.setWindowIcon(K.app_icon())
    _install_excepthook()
    win = Launcher()
    steam_play = False
    if selection:
        win.search.setText(selection)
        if win.list.count():
            win.list.setCurrentRow(0)
        else:
            match = next((g for g in ST.installed() if g['name'].casefold() == selection.casefold()), None)
            if match:
                win.open_steam_game(match['appid'], play=play)
                steam_play = True
    if ST.app_id(steam_appid):
        win.open_steam_game(steam_appid, play=play)
    elif play and selection and not steam_play:
        QTimer.singleShot(1500, lambda: _auto_play(win, selection))
    app.aboutToQuit.connect(win.bg.shutdown)
    win.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
