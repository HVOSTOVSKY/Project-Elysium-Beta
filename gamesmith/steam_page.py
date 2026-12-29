"""The Steam workspace inside the GameSmith window."""
from datetime import datetime
from time import monotonic

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from gamesmith import elysium
from gamesmith import steam_companion as model
from gamesmith import steam_sources as source
from gamesmith import uikit as K
from gamesmith.contours import ArtFrame

VIEWS = (
    ('installed', 'Установленные'), ('library', 'Мои игры'), ('recommend', 'Подборка'), ('deals', 'Скидки'),
    ('free', 'Раздачи'), ('news', 'Новости'), ('watch', 'Отслеживание'), ('alerts', 'События'),
)
GAME_VIEWS = ('installed', 'library', 'recommend')


def context(view, row):
    if view == 'news':
        codes = ' · '.join(row.get('codes', []))
        return f"{row['title']}\n{row['summary']}" + (f"\nПромокоды: {codes}" if codes else '')
    if view == 'deals':
        price = row.get('formatted_price') or f"{row['price'] / 100:.2f} {row['currency']}"
        return f"−{row['discount']}%   ·   {price}"
    if view == 'free':
        return ('Бесплатно навсегда по акции Steam' if row['confirmed']
                else 'Раздача ключей по данным GamerPower')
    if view == 'alerts':
        return row['title']
    if view == 'watch':
        return 'Сейчас в игре' if row.get('live') else ('Вручную' if row.get('following') else 'Недавно играли')
    played = row.get('minutes', 0)
    return '  ·  '.join(s for s in (
        'Установлена' if row.get('installed') else
        ('Доступна в аккаунте' if row.get('owned') else
         'В библиотеке Steam · может быть семейной' if row.get('client_library') else 'Из кэша Steam'),
        f'{played // 60} ч {played % 60} мин' if played else '',
        row.get('reason'),
    ) if s)


class SteamPage(QWidget):
    open_game = Signal(str, bool)
    open_mods = Signal(str)
    art_changed = Signal(QPixmap)

    def __init__(self, parent):
        super().__init__(parent)
        self._worker = None
        self._action_worker = None
        self._cover_worker = None
        self._cover_id = ''
        self._covers = {}
        self._opened = False
        self._selected = None
        self._verification = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 4, 0, 4)
        outer.setSpacing(10)

        header = QFrame(objectName='steamHeader')
        nav = QVBoxLayout(header)
        nav.setContentsMargins(16, 12, 16, 8)
        nav.setSpacing(8)
        hero = QHBoxLayout()
        text = QVBoxLayout()
        text.addWidget(K.label('Библиотека Steam', 'steamTitle'))
        self.state = K.label('', 'dim', wrap=True)
        self.state.setTextFormat(Qt.PlainText)
        text.addWidget(self.state)
        hero.addLayout(text, 1)
        self.sync = QPushButton('Обновить')
        self.sync.setToolTip('Обновить данные Steam (F5)')
        self.sync.clicked.connect(lambda: self.refresh(True))
        hero.addWidget(self.sync)
        nav.addLayout(hero)
        self.tabs = QTabBar(objectName='sectionTabs')
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        for _, label in VIEWS:
            self.tabs.addTab(label)
        self.tabs.setUsesScrollButtons(True)
        nav.addWidget(self.tabs)
        outer.addWidget(header)

        content = QSplitter(Qt.Horizontal)
        content.setChildrenCollapsible(False)
        sidebar = QFrame(objectName='steamSidebar')
        left = QVBoxLayout(sidebar)
        left.setContentsMargins(14, 12, 14, 14)
        left.setSpacing(9)
        self.search = QLineEdit(placeholderText='Название игры, объявление или Steam App ID')
        self.search.setClearButtonEnabled(True)
        left.addWidget(self.search)
        self.list = QListWidget(objectName='steamResults')
        self.list.setItemDelegate(K.GameDelegate(self.list))
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left.addWidget(self.list, 1)
        self.empty = K.label('', 'dim', wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        left.addWidget(self.empty, 1)
        foot = QHBoxLayout()
        self.count = K.label('', 'dim')
        foot.addWidget(self.count, 1)
        self.track = QPushButton('Отслеживать по App ID')
        self.track.clicked.connect(self._track)
        foot.addWidget(self.track)
        left.addLayout(foot)

        detail = QFrame(objectName='steamDetail')
        self.detail_panel = detail
        detail.setMinimumWidth(335)
        right = QVBoxLayout(detail)
        right.setContentsMargins(12, 12, 12, 12)
        right.setSpacing(10)
        self.hero = ArtFrame()
        self.hero.setMinimumHeight(128)
        self.hero.setMaximumHeight(410)
        hero_details = QVBoxLayout(self.hero)
        hero_details.setContentsMargins(22, 14, 22, 18)
        hero_details.setSpacing(5)
        hero_details.addStretch()
        self.detail_tag = K.label('', 'steamMeta')
        self.detail_name = K.label('', 'steamName', wrap=True)
        right.addWidget(self.hero, 4)
        for label in (self.detail_tag, self.detail_name):
            label.setTextFormat(Qt.PlainText)
            hero_details.addWidget(label)

        text_scroll = QScrollArea(widgetResizable=True)
        text_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        text_scroll.setMinimumHeight(52)
        text_scroll.setFrameShape(QFrame.NoFrame)
        self.description = K.label('', 'steamSummary', wrap=True)
        self.description.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.description.setMargin(6)
        self.description.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.description.setTextFormat(Qt.PlainText)
        text_scroll.setWidget(self.description)
        right.addWidget(text_scroll, 1)
        self.offer_status = K.label('', 'steamSummary', wrap=True)
        self.offer_status.setTextFormat(Qt.PlainText)
        right.addWidget(self.offer_status)
        primary = QHBoxLayout()
        self.main_action = QPushButton('', objectName='primary')
        self.main_action.clicked.connect(self._act)
        primary.addWidget(self.main_action, 1)
        self.configure = QPushButton('Настроить запуск')
        self.configure.clicked.connect(lambda: self._open_game(False))
        primary.addWidget(self.configure)
        self.mods = QPushButton('Моды')
        self.mods.clicked.connect(self._open_mods)
        primary.addWidget(self.mods)
        self.claim = QPushButton('Открыть страницу и забрать', objectName='primary')
        self.claim.clicked.connect(self._open_verified)
        primary.addWidget(self.claim, 1)
        right.addLayout(primary)
        links = QHBoxLayout()
        self.follow = QPushButton('')
        self.follow.clicked.connect(self._toggle)
        links.addWidget(self.follow)
        self.link = QPushButton('Открыть источник')
        self.link.clicked.connect(self._open_link)
        links.addWidget(self.link)
        self.chat = QPushButton('Обсудить с Элизой')
        self.chat.clicked.connect(self._chat)
        links.addWidget(self.chat)
        links.addStretch()
        right.addLayout(links)
        self.hint = QLabel(objectName='dim')
        self.hint.setTextFormat(Qt.PlainText)
        self.hint.setWordWrap(True)
        outer.addWidget(content, 1)
        outer.addWidget(self.hint)
        content.addWidget(sidebar)
        content.addWidget(detail)
        content.setSizes([430, 790])
        content.setStretchFactor(0, 1)
        content.setStretchFactor(1, 2)

        self._filter = QTimer(self, interval=160, singleShot=True)
        self._filter.timeout.connect(self.reload)
        self._cover_timer = QTimer(self, interval=350, singleShot=True)
        self._cover_timer.timeout.connect(self._load_cover)
        self._refresh_timer = QTimer(self, interval=90_000)
        self._refresh_timer.timeout.connect(lambda: self.isVisible() and self.refresh())
        self._refresh_timer.start()
        self.tabs.currentChanged.connect(lambda *_: self.reload())
        self.search.textChanged.connect(lambda *_: self._filter.start())
        self.list.currentItemChanged.connect(self._detail)
        self.list.itemDoubleClicked.connect(lambda *_: self._act())
        self._detail(None)

    @property
    def view(self):
        return VIEWS[self.tabs.currentIndex()][0]

    def art(self):
        return self._covers.get(self._cover_id, QPixmap())

    def select_installed(self, appid):
        self.tabs.setCurrentIndex(0)
        if self.search.text():
            self.search.clear()
        self.reload()
        for index in range(self.list.count()):
            item = self.list.item(index)
            if item.data(Qt.UserRole)['appid'] == appid:
                self.list.setCurrentItem(item)
                self.list.scrollToItem(item)
                break

    def showEvent(self, event):
        super().showEvent(event)
        self.reload()
        if not self._opened:
            self._opened = True
            self.refresh()

    def refresh(self, force=False):
        if self._worker:
            return
        self.sync.setEnabled(False)
        self.hint.setText('Синхронизация со Steam…')
        self._worker = K.Worker(model.refresh, force, parent=self)
        self._worker.done.connect(self._done)
        self._worker.start()

    def _done(self, _result, error):
        self._worker.deleteLater()
        self._worker = None
        self.sync.setEnabled(True)
        self.hint.setText('Не удалось обновить данные Steam.' if error else '')
        self.reload()

    def reload(self):
        data = model.snapshot(self.view, self.search.text(), 5000)
        self.track.setEnabled(data['connected'])
        if not data['connected']:
            self.state.setText('Войди в Steam, чтобы синхронизировать аккаунт.')
        else:
            scope = ('Библиотека Steam, включая семейные игры' if data.get('client_library') else
                     'Библиотека аккаунта' if data['full_library'] else 'Библиотека из кэша клиента')
            info = [data['account'] or 'Локальный Steam', scope]
            if data['wishlist_count']:
                info.append(f"Желаемое: {data['wishlist_count']}")
            if data['current']:
                info.append(f"В игре: {data['current']}")
            if data['updated']:
                info.append(datetime.fromtimestamp(data['updated']).strftime('Обновлено %H:%M'))
            self.state.setText(' · '.join(info))
            if data['errors'] and not self._worker and not self.hint.text():
                self.hint.setText('Часть источников не ответила. Где возможно, показаны последние данные.')
        key = self._key(self._selected)
        self.list.blockSignals(True)
        self.list.clear()
        selected = None
        for row in data['rows']:
            title = row['title'] if self.view in ('news', 'alerts') else row['name']
            info = row['name'] if self.view == 'news' else context(self.view, row)
            item = QListWidgetItem(title)
            item.setData(Qt.UserRole, row)
            badge = badge_color = ''
            if self.view == 'deals':
                badge, badge_color = f"−{row['discount']}%", '#395a4e'
            elif self.view == 'free' and row.get('confirmed'):
                badge, badge_color = '100%', '#395a4e'
            elif self.view == 'news' and row.get('codes'):
                badge, badge_color = 'Код', '#6b4b8b'
            item.setData(K.ROLE_CARD, {'name': title, 'sub': info if info != title else row['name'],
                                       'color': '#9877c2', 'badge': badge, 'badge_color': badge_color})
            self.list.addItem(item)
            if key == self._key(row):
                selected = item
        count = self.list.count()
        if count:
            self.list.setCurrentItem(selected or self.list.item(0))
        self.list.blockSignals(False)
        self.list.setVisible(bool(count))
        self.empty.setVisible(not count)
        self.empty.setText('По этому запросу ничего нет.' if self.search.text() else {
            'installed': 'На диске пока нет установленных игр Steam.',
            'free': 'Подтверждённых раздач пока нет.',
            'news': 'Нет свежих объявлений. Можно добавить интересующую игру в отслеживание.',
            'alerts': 'Скидки, раздачи и промокоды появятся здесь после синхронизации.',
        }.get(self.view, 'В этом разделе пока ничего нет.'))
        self.count.setText(f'Показано {count}' if count else '')
        self._detail(self.list.currentItem())

    @staticmethod
    def _key(row):
        return (row.get('id') or row.get('appid')) if row else None

    def _detail(self, item, *_):
        self._selected = row = item.data(Qt.UserRole) if item else None
        self.detail_panel.setVisible(bool(row))
        appid = row and row.get('appid')
        provenance = ''
        if row:
            if self.view == 'news':
                provenance = 'Новости Steam' if 'steampowered.com/' in row['url'] else 'Сайт издателя'
            elif self.view == 'free':
                provenance = row.get('source', '')
            elif appid:
                provenance = f'Steam App ID {appid}'
        self.detail_tag.setText(provenance)
        self.detail_name.setText(row['name'] if row else '')
        self.description.setText(context(self.view, row) if row else '')
        result = self._verified_offer()
        art_id = appid or (result or {}).get('appid') or ''
        self.hero.setMaximumHeight(410 if art_id else 150)
        if art_id != self._cover_id:
            self._cover_id = art_id
            self._show_art()
            self._cover_timer.start()
        offer = row and row.get('offer_ref')
        game = bool(appid and self.view in GAME_VIEWS)
        self.main_action.setVisible(bool(game or offer))
        self.main_action.setText('Проверить в Steam' if offer else
                                 'Играть' if game and row.get('installed') else 'Установить через Steam')
        self.configure.setVisible(bool(game and row.get('installed')))
        self.mods.setVisible(bool(game and row.get('installed')))
        key_giveaway = bool(offer and offer.startswith('keys:'))
        self.link.setVisible(bool(row and (not offer or key_giveaway) and source.allowed_url(row.get('url'))))
        self.link.setText('Условия раздачи' if key_giveaway else 'Страница в Steam' if game else 'Открыть источник')
        self.follow.setVisible(bool(appid and not offer))
        self.follow.setText('Не отслеживать вручную' if row and row.get('following') else 'Отслеживать')
        self.chat.setVisible(bool(row and not offer))
        self.offer_status.setVisible(bool(result and result.get('message')))
        self.offer_status.setText(result.get('message', '') if result else '')
        self.claim.setVisible(bool(result and result['status'] == 'confirmed' and result.get('url')))

    def _verified_offer(self):
        if self._selected and self._verification:
            ref, result, _ = self._verification
            if ref == self._selected.get('offer_ref'):
                return result
        return None

    def _load_cover(self):
        if not self._cover_id or self._cover_worker:
            return
        if self._cover_id in self._covers:
            self._show_art()
            return
        self._cover_worker = K.Worker(source.cover, self._cover_id, parent=self)
        self._cover_worker.done.connect(self._cover_done)
        self._cover_worker.start()

    def _cover_done(self, image, _error):
        aid = self._cover_worker.args[0]
        self._cover_worker.deleteLater()
        self._cover_worker = None
        pixmap = QPixmap()
        if image:
            pixmap.loadFromData(image, 'JPEG')
        if len(self._covers) >= 64:
            self._covers.pop(next(iter(self._covers)))
        self._covers[aid] = pixmap
        self._load_cover()

    def _show_art(self):
        art = self.art()
        self.hero.set_art(art)
        self.art_changed.emit(art)

    def _act(self):
        row = self._selected
        if not row:
            return
        if ref := row.get('offer_ref'):
            self._perform('verify', ref)
        elif self.view not in GAME_VIEWS:
            self._open_link()
        elif row.get('installed'):
            self._open_game(True)
        else:
            self._perform('install', row['appid'])

    def _open_game(self, play):
        if self._selected and self._selected.get('installed'):
            self.open_game.emit(self._selected['appid'], play)

    def _open_mods(self):
        if self._selected and self._selected.get('installed'):
            self.open_mods.emit(self._selected['appid'])

    def _perform(self, action, appid):
        if self._action_worker:
            return
        if action == 'verify':
            self._verification = appid, {'status': 'checking', 'message': 'Проверяю цену в Steam…'}, monotonic()
            self._detail(self.list.currentItem())
            self._action_worker = K.Worker(model.verify_offer, appid, parent=self)
        else:
            self._action_worker = K.Worker(model.perform, action, appid, parent=self)
        self._pending_action = action, appid
        self._action_worker.done.connect(self._action_done)
        self._action_worker.start()

    def _action_done(self, message, error):
        action, appid = self._pending_action
        self._action_worker.deleteLater()
        self._action_worker = None
        if action == 'verify':
            self._verification = appid, message if not error else {
                'status': 'unavailable', 'message': error.splitlines()[0],
            }, monotonic()
            self._detail(self.list.currentItem())
            return
        self.hint.setText(error.splitlines()[0] if error else message)
        if not error and action in ('follow', 'unfollow'):
            self.reload()
            self.refresh()

    def _open_verified(self):
        result = self._verified_offer()
        if result and result['status'] == 'confirmed':
            ref, _, checked = self._verification
            if monotonic() - checked > 120:
                self._perform('verify', ref)
                return
            if url := source.allowed_url(result.get('url')):
                if not QDesktopServices.openUrl(QUrl(url)):
                    self.hint.setText('Не удалось открыть страницу игры.')

    def _toggle(self):
        row = self._selected
        if row and (appid := row.get('appid')):
            self._perform('unfollow' if row.get('following') else 'follow', appid)

    def _track(self):
        value, ok = QInputDialog.getText(self, 'Отслеживать игру', 'Число после /app/ в ссылке Steam')
        if ok:
            self._perform('follow', value.strip())

    def _open_link(self):
        if self._selected and (url := source.allowed_url(self._selected.get('url'))):
            if not QDesktopServices.openUrl(QUrl(url)):
                self.hint.setText('Не удалось открыть источник.')

    def _chat(self):
        row = self._selected
        if not row:
            return
        url = source.allowed_url(row.get('url'))
        prompt = f"Давай обсудим игру «{row['name']}». Сначала без спойлеров."
        if url:
            prompt += f' Источник — {url}'
        try:
            elysium.open_draft(prompt)
        except (OSError, RuntimeError, ValueError) as error:
            self.hint.setText(str(error))
