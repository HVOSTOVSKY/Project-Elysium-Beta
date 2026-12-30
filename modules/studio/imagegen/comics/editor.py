"""Edit pages and individual layers in Imagine Comics."""
import copy
import logging
import os
import re
import secrets
import stat
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .book import (
    STYLES,
    Store,
    W,
    height,
    item,
    layout,
    legacy_page,
    memory,
    record,
    reframe,
)
from .dialogs import api, button, character, combo, number, pictures, text, title
from .director import LAYOUTS, compose
from .labels import tr
from .paper import Layer, header
from .story import board
from .work import Workshop

KINDS = {"panel": "Панель", "art": "Рисунок", "bubble": "Реплика", "thought": "Мысль",
         "caption": "Автор", "sfx": "Звук", "label": "Текст"}
MODES = {"scene": "Новая сцена · MOSS", "edit": "Персонаж и образцы", "style": "Стиль", "structure": "Поза и глубина",
         "character": "Удержание лица", "none": "Без образцов"}
EFFECTS = {"": "Нет", "speed": "Линии движения", "tone": "Скринтон"}
CSS = """
QWidget { background:#1b1526; color:#f3eafa; font:14px 'Adwaita Sans'; }
QLabel#brand {font: bold 23px 'Alegreya';color:#ffd8eb}
QLabel#section {color:#e7b3de;font-weight:bold;padding:4px 0}
QLineEdit,QComboBox,QPlainTextEdit,QSpinBox,QListWidget {background:#241e30;border:1px solid #493653;
border-radius:6px;padding:5px;selection-background-color:#734377}
QListWidget::item {padding:7px;border-radius:4px}
QListWidget::item:selected {background:#583969;color:#fff}
QPushButton,QTabBar::tab {background:#342742;padding:7px 10px;border:1px solid #493653;border-radius:7px}
QPushButton:hover,QTabBar::tab:selected {background:#553766}
QPushButton#primary {background:#e3aad8;color:#2a132b;font-weight:bold}
QPushButton:disabled {color:#796582;background:#2c2433}
QTabWidget::pane,QScrollArea {border:none}
QGraphicsView {background:#110f18;border:1px solid #382d46;border-radius:10px}
QLabel#status {color:#dac6e7;padding:4px}
QToolTip {background:#241e30;color:white}
"""


def _latest_book(home: Path) -> Path | None:
    latest = None
    for folder in home.iterdir():
        try:
            if not stat.S_ISDIR(folder.stat(follow_symlinks=False).st_mode):
                continue
            info = (folder / "book.json").stat(follow_symlinks=False)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode) and (latest is None or info.st_mtime_ns > latest[0]):
            latest = info.st_mtime_ns, folder
    return latest[1] if latest else None


class Scene(QGraphicsScene):
    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect)
        header(painter, self.parent().book, self.parent().page)


class Editor(QMainWindow, Workshop):
    def __init__(self, home):
        super().__init__()
        self.home = Path(home)
        self.home.mkdir(exist_ok=True, parents=True)
        self.setWindowTitle("Imagine Comics   ·   Elysium")
        self.resize(1370, 890)
        self.setStyleSheet(CSS)
        self.prepare()
        self.locked = True
        shell = QWidget()
        self.setCentralWidget(shell)
        outer = QVBoxLayout(shell)
        self.top = QWidget()
        top = QHBoxLayout(self.top)
        top.setContentsMargins(0, 0, 0, 2)
        brand = QLabel("Imagine Comics")
        brand.setObjectName("brand")
        top.addWidget(brand)
        top.addStretch()
        self.buttons(top, [("Новая", self.new_book), ("Открыть", self.choose_project),
                     ("Сохранить", self.apply), ("Назад", self.undo), ("Вернуть", lambda: self.undo(True)),
                     ("Версии", self.history), ("Папка", lambda: self.open_dir(self.db.root)),
                     ("Экспорт", self.publish)], True)
        outer.addWidget(self.top)
        row = QHBoxLayout()
        outer.addLayout(row, 1)
        self.side = QWidget()
        self.side.setFixedWidth(224)
        left = QVBoxLayout(self.side)
        left.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.side)
        left.addWidget(title("СТРАНИЦЫ"))
        self.pages = QListWidget()
        left.addWidget(self.pages, 2)
        self.pages.currentRowChanged.connect(self.goto)
        self.bar(left, [("+ Лист", self.add_page), ("Копия", self.copy_page), ("−", self.drop_page)])
        self.bar(left, [("Раньше", lambda: self.shift(-1, True)), ("Позже", lambda: self.shift(1, True))])
        left.addWidget(title("СЛОИ   /   порядок чтения"))
        self.layers = QListWidget()
        self.layers.currentRowChanged.connect(self.pick)
        left.addWidget(self.layers, 3)
        self.bar(left, [("Выше", lambda: self.shift(-1)), ("Ниже", lambda: self.shift(1)), ("−", self.drop)])
        self.kind = combo(KINDS.values())
        bar = QHBoxLayout()
        bar.addWidget(self.kind, 1)
        bar.addWidget(button("Добавить", lambda: self.guard(self.add)))
        left.addLayout(bar)
        self.bar(left, [("Разложить панели", self.arrange)])
        self.view = QGraphicsView()
        self.scene = Scene(self)
        self.view.setScene(self.scene)
        self.view.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.scene.selectionChanged.connect(self.clicked)
        row.addWidget(self.view, 1)
        self.tabs = QTabWidget()
        self.tabs.setFixedWidth(362)
        row.addWidget(self.tabs)
        self.inspector()
        self.setup_story()
        self.setup_jobs()
        bottom = QHBoxLayout()
        outer.addLayout(bottom)
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setMinimumWidth(0)
        self.status.setWordWrap(True)
        self.status.setMaximumHeight(56)
        bottom.addWidget(self.status, 1)
        self.stop = button("Остановить", lambda: self.guard(self.cancel))
        self.stop.setEnabled(False)
        bottom.addWidget(self.stop)
        for key, fn in [("Ctrl+S", self.apply), ("Ctrl+Z", self.undo), ("Ctrl+Shift+Z", lambda: self.undo(True))]:
            QShortcut(QKeySequence(key), self, activated=lambda f=fn: self.guard(f) if not self.waiting else None)
        self.page = 0
        selected = os.environ.get("ELY_COMIC_BOOK", "")
        if re.fullmatch("[0-9a-f]{14}", selected):
            recent = self.home / selected
            if recent.is_symlink() or (recent / "book.json").is_symlink():
                raise ValueError("Недоступная книга")
        else:
            recent = _latest_book(self.home)
        self.db = Store(self.home / secrets.token_hex(7))
        self.book = board({"title": tr("Новая глава"), "panels": [{"shot": ""} for _ in range(3)]})
        self.selected = self.first()
        self.render()
        if recent is not None:
            self.guard(lambda: self.load(Store(recent)))
        else:
            self.status.setText(tr("«Новая» — история по идее или сценарию. Можно сразу заполнить панель справа."))
        QTimer.singleShot(0, self.fit)

    def guard(self, fn):
        try:
            if not self.locked and fn != self.flush and not self.waiting:
                self.flush()
            fn()
        except Exception as exc:
            logging.getLogger(__name__).error("Сбой операции редактора", exc_info=True)
            self.locked = False
            self.status.setText(tr("Ошибка") + " · " + str(exc)[:190])

    def buttons(self, bar, actions, highlight=False):
        for i, (label, fn) in enumerate(actions):
            bar.addWidget(button(label, lambda f=fn: self.guard(f), highlight and i == len(actions)-1))

    def bar(self, parent, actions, highlight=False):
        bar = QHBoxLayout()
        self.buttons(bar, actions, highlight)
        parent.addLayout(bar)

    def tab(self, name):
        a = QScrollArea()
        a.setWidgetResizable(True)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 10, 8, 8)
        a.setWidget(w)
        self.tabs.addTab(a, tr(name))
        return v

    def inspector(self):
        v = self.tab("Слой")
        self.fields = {}
        self.label = title("ПАНЕЛЬ")
        v.addWidget(self.label)
        self.words = text("", 4)
        v.addWidget(self.words)
        self.actors = QLineEdit()
        self.actors.setPlaceholderText(tr("Имена героев через запятую"))
        v.addWidget(self.actors)
        self.change = text("", 2)
        self.change.setPlaceholderText(tr("Изменения мира, по строке на факт\nчашка=разбита"))
        v.addWidget(self.change)
        self.mode = combo(MODES.values())
        v.addWidget(self.mode)
        self.bar(v, [("Образец", lambda: self.ref("refs")), ("Вставить рисунок", self.import_art)])
        self.bar(v, [("Применить", self.apply), ("Рисовать кадр", lambda: self.go("one"))], True)
        self.bar(v, [("Маска", self.fix), ("Проверить", self.check_one), ("Варианты", self.versions)])
        self.note = QLabel()
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        v.addWidget(title("КОМПОЗИЦИЯ"))
        for a, b in [(("x", "X", -1800, 2300), ("y", "Y", -2800, 3700)),
                     (("w", "Ширина", 38, 2600), ("h", "Высота", 35, 4000)),
                     (("angle", "Угол", -180, 180), ("skew", "Скос", -540, 540)),
                     (("zoom", "Масштаб %", 20, 500), ("font", "Шрифт", 12, 225)),
                     (("dx", "Сдвиг X", -2400, 2400), ("dy", "Сдвиг Y", -3200, 3200))]:
            row = QHBoxLayout()
            for k, lab, low, high in (a, b):
                row.addWidget(QLabel(tr(lab)))
                w = number(low, low, high)
                w.setMinimumWidth(80)
                row.addWidget(w, 1)
                self.fields[k] = w
            v.addLayout(row)
        self.family = combo(["Balsamiq Sans", "Adwaita Sans", "Alegreya", "Comic Relief", "Advent Pro"])
        self.effect = combo(EFFECTS.values())
        self.hide = QCheckBox(tr("Скрыть слой"))
        self.flip = QCheckBox(tr("Хвост реплики слева"))
        for w in (self.effect, self.family, self.flip, self.hide):
            v.addWidget(w)
        self.bar(v, [("Применить к слою", self.apply)], True)
        v.addStretch()

    def setup_story(self):
        v = self.tab("Книга")
        self.name = QLineEdit()
        self.style = combo(STYLES)
        self.layout_mode = combo(LAYOUTS.values())
        self.show_title = QCheckBox(tr("Название на страницах"))
        self.show_numbers = QCheckBox(tr("Номера страниц"))
        for option in (self.show_title, self.show_numbers):
            option.clicked.connect(lambda: self.guard(self.set_print_options))
        self.rtl = QCheckBox(tr("Чтение справа налево"))
        self.place = text()
        self.look = text()
        self.synopsis = text("", 4)
        for lab, w in [("НАЗВАНИЕ", self.name), ("", self.show_title), ("", self.show_numbers),
                       ("ФОРМАТ", self.style), ("КОМПОЗИЦИЯ", self.layout_mode), ("", self.rtl),
                       ("СЦЕНАРИЙ", self.synopsis), ("МЕСТО И СВЕТ", self.place), ("МАНЕРА РИСУНКА", self.look)]:
            if lab:
                v.addWidget(title(lab))
            v.addWidget(w)
        self.bar(v, [("Фон", lambda: self.ref("location_ref")), ("Стиль", lambda: self.ref("style_ref"))])
        self.bar(v, [("Применить к книге", self.apply_book)], True)
        v.addWidget(title("ГЕРОИ"))
        self.cast = QListWidget()
        self.cast.setMinimumHeight(95)
        v.addWidget(self.cast)
        self.cast.itemDoubleClicked.connect(lambda _: self.guard(lambda: self.card(True)))
        self.bar(v, [("Новый", self.card), ("Изменить", lambda: self.card(True)), ("LoRA", self.train)])
        v.addStretch()

    def setup_jobs(self):
        v = self.tab("Генерация")
        self.model = combo(["Авто"])
        self.model.setEditable(True)
        self.loras = QLineEdit()
        self.loras.setPlaceholderText("LoRA:0.7, LoRA2:0.4")
        v.addWidget(title("МОДЕЛЬ IMAGINE"))
        v.addWidget(self.model)
        self.bar(v, [("Загрузить список", self.catalog)])
        v.addWidget(title("АДАПТЕРЫ LoRA"))
        v.addWidget(self.loras)
        self.bar(v, [("Применить настройки", self.apply_book)])
        self.influence = number(74, 10, 100)
        v.addWidget(title("ВЛИЯНИЕ ОБРАЗЦОВ MOSS · %"))
        v.addWidget(self.influence)
        self.bar(v, [("Режим для всей главы", self.set_modes)])
        self.confirm = QCheckBox(tr("Утверждать по одному кадру"))
        self.review = QCheckBox(tr("Проверка зрением и одна доработка"))
        v.addWidget(self.confirm)
        v.addWidget(self.review)
        self.bar(v, [("Дорисовать страницу", lambda: self.go("page"))])
        self.bar(v, [("Дорисовать всю главу", lambda: self.go("all"))], True)
        hint = QLabel(tr("Очередь пропускает готовые и скрытые панели. Остановка действует после текущей. "
                      "Правка с образцами может выбрать Qwen Image 2.1 вместо указанной модели. "
                      "Для проверки нужна языковая модель со зрением."))
        hint.setWordWrap(True)
        v.addWidget(hint)
        v.addWidget(title("ПАМЯТЬ И ЗАДАНИЕ КАДРА"))
        self.state = text("", 10)
        self.state.setReadOnly(True)
        v.addWidget(self.state)
        v.addStretch()

    def catalog(self):
        def ready(data):
            current = self.model.currentText()
            self.model.clear()
            self.model_bases = {m["name"]: m["base"] for m in data["models"]}
            self.model.addItems([tr("Авто"), *self.model_bases])
            self.model.setCurrentText(current)
            self.status.setText(tr("Модели загружены"))
        self.async_call(tr("Читаю каталог…"), lambda: api("catalog"), ready)

    def ref(self, key):
        if key == "refs":
            self.apply()
        else:
            self.apply_book()
        p = self.current() if key == "refs" else self.book
        path = pictures(self)
        if not path and (not p[key] or QMessageBox.question(
                self, tr("Образец"), tr("Убрать закреплённый образец?")) != QMessageBox.Yes):
            return
        self.remember()
        rel = self.db.keep(path) if path else ""
        p[key] = ([rel] if rel else []) if key == "refs" else rel
        self.changed()

    def card(self, edit=False):
        old = self.cast.currentItem().data(Qt.UserRole) if edit and self.cast.currentItem() else ""
        result = character(self, self.db, old, self.book["cast"].get(old, {}))
        if result:
            name, d = result
            if name != old and name in self.book["cast"]:
                raise ValueError("Это имя уже занято")
            self.remember()
            if old and old != name:
                del self.book["cast"][old]
                for p in (p for row in self.book["pages"] for p in row if p["kind"] == "panel"):
                    p["actors"] = ", ".join(name if a.strip() == old else a.strip() for a in p["actors"].split(","))
            self.book["cast"][name] = d
            self.changed()

    def fit(self):
        self.view.fitInView(self.scene.sceneRect().adjusted(-20, -20, 20, 20), Qt.KeepAspectRatio)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "view"):
            self.fit()

    def rows(self):
        return self.book["pages"][self.page]

    def first(self):
        return self.rows()[0]["id"] if self.rows() else ""

    def current(self):
        return next((p for p in self.rows() if p["id"] == self.selected), self.rows()[0])

    def changed(self):
        self.save()
        self.render()

    def render(self):
        self.locked = True
        self.pages.clear()
        for i, row in enumerate(self.book["pages"]):
            ps = [p for p in row if p["kind"] == "panel"]
            self.pages.addItem(f"{i+1:02}    {tr('Страница')}     {sum(bool(p['src']) for p in ps)} / {len(ps)}")
        self.pages.setCurrentRow(self.page)
        self.layers.clear()
        self.scene.clear()
        self.scene.setSceneRect(0, 0, W, height(self.book))
        self.selected = self.current()["id"]
        self.items = {}
        for i, d in enumerate(self.rows()):
            layer = Layer(d, self.db, self.book["style"] == "Манга", self.move_layer)
            self.scene.addItem(layer)
            self.items[d["id"]] = layer
            name = (d["text"] or d["shot"]).replace("\n", " ")[:14]
            role = tr("Фигура") if d.get("cutout") else "Фон" if d.get("backdrop") else tr(KINDS[d["kind"]])
            self.layers.addItem(("· " if d["hidden"] else "") + role + "   " + name)
            if d["id"] == self.selected:
                self.layers.setCurrentRow(i)
                layer.setSelected(True)
        self.name.setText(self.book["title"])
        self.show_title.setChecked(self.book.get("show_title", legacy_page(self.book)))
        self.show_numbers.setChecked(self.book.get("show_numbers", legacy_page(self.book)))
        self.style.setCurrentText(tr(self.book["style"]))
        self.layout_mode.setCurrentText(tr(LAYOUTS[self.book.get("layout", "grid")]))
        self.influence.setValue(self.book.get("influence", 74))
        self.rtl.setChecked(self.book["direction"] == "rtl")
        self.place.setPlainText(self.book["place"])
        self.look.setPlainText(self.book["look"])
        self.synopsis.setPlainText(self.book["idea"])
        self.loras.setText(self.book["loras"])
        self.model.setCurrentText(self.book["model"] or tr("Авто"))
        self.cast.clear()
        for name, card in self.book["cast"].items():
            self.cast.addItem(f"{name}   ·   {len(card['refs'])} фото")
            self.cast.item(self.cast.count()-1).setData(Qt.UserRole, name)
        self.cast.setCurrentRow(0)
        self.locked = False
        self.inspect()
        self.fit()

    def inspect(self):
        p = self.current()
        k = p["kind"]
        self.label.setText(tr(KINDS[k]).upper() + ("   ·   " + tr("с образцом") if p["refs"] else ""))
        self.words.setPlainText(p["shot"] if k == "panel" else p["text"])
        self.words.setPlaceholderText(tr("Что нарисовать в кадре" if k == "panel" else "Текст"))
        self.actors.setText(p["actors"])
        self.change.setPlainText(p["change"])
        self.mode.setCurrentText(tr(MODES[p.get("mode", "edit")]))
        self.effect.setCurrentText(tr(EFFECTS[p["effect"]]))
        self.family.setCurrentText(p.get("family", "Balsamiq Sans"))
        self.flip.setChecked(p.get("tail", .8) < .5)
        self.hide.setChecked(p["hidden"])
        self.note.setText(p.get("note") or (p["history"][-1]["model"] if p["history"] else ""))
        for w in (self.actors, self.change, self.mode):
            w.setVisible(k == "panel")
        self.state.setPlainText((memory(self.book, p) + "\n\n" + p["shot"]) if k == "panel" else "")
        for key, w in self.fields.items():
            w.setValue(round(p[key]*(100 if key == "zoom" else 1)))

        self.initial = self.values()

    def values(self):
        p = {}
        p.update({k: w.value()/100 if k == "zoom" else w.value() for k, w in self.fields.items()})
        p["shot" if self.current()["kind"] == "panel" else "text"] = self.words.toPlainText()
        p.update(actors=self.actors.text(), change=self.change.toPlainText(), hidden=self.hide.isChecked(),
                 tail=.2 if self.flip.isChecked() else .8, family=self.family.currentText(),
                 mode=list(MODES)[self.mode.currentIndex()], effect=list(EFFECTS)[self.effect.currentIndex()])
        model = self.model.currentText()
        settings = {"title": self.name.text(), "place": self.place.toPlainText(), "style": self.style.currentData(),
                         "look": self.look.toPlainText(), "idea": self.synopsis.toPlainText(), "loras": self.loras.text(),
                         "model": "" if model == tr("Авто") else model, "direction": "rtl" if self.rtl.isChecked() else "ltr"}
        settings.update(layout=list(LAYOUTS)[self.layout_mode.currentIndex()], influence=self.influence.value())
        return p, settings

    def flush(self):
        if self.locked or self.pending or self.waiting:
            return
        values = self.values()
        if values != self.initial:
            self.remember()
            self.current().update(values[0])
            self.book.update(values[1])
            self.save()
            self.initial = values
            self.scene.update()

    def closeEvent(self, event):
        try:
            self.flush()
        except (ValueError, OSError) as error:
            if QMessageBox.question(self, "Закрыть без сохранения?", str(error)) != QMessageBox.Yes:
                event.ignore()
                return
        event.accept()

    def apply(self):
        self.flush()
        if not self.db.path.exists():
            self.save()
        self.render()

    def apply_book(self):
        self.apply()

    def set_print_options(self):
        self.remember()
        reframe(self.book, self.show_title.isChecked(), self.show_numbers.isChecked())
        self.changed()

    def set_modes(self):
        options = [tr(v) for v in MODES.values()]
        choice, ok = QInputDialog.getItem(self, tr("Рисование"), tr("Способ для всех панелей"), options, 0, False)
        if ok:
            self.remember()
            for page in self.book["pages"]:
                for p in page:
                    if p["kind"] == "panel":
                        p["mode"] = list(MODES)[options.index(choice)]
            self.changed()

    def clicked(self):
        if self.locked or self.waiting or not self.scene.selectedItems():
            return
        self.guard(self.flush)
        d = self.scene.selectedItems()[0].d
        self.locked = True
        self.layers.setCurrentRow(self.rows().index(d))
        self.locked = False
        self.selected = d["id"]
        self.inspect()

    def goto(self, i):
        if i >= 0 and not self.locked:
            self.guard(self.flush)
            self.page = i
            self.selected = self.first()
            self.render()

    def pick(self, i):
        if i >= 0 and not self.locked:
            self.guard(self.flush)
            self.selected = self.rows()[i]["id"]
            self.scene.clearSelection()
            self.items[self.selected].setSelected(True)
            self.inspect()

    def move_layer(self, d, x, y):
        self.guard(self.flush)
        self.remember()
        d.update(x=x, y=y)
        self.guard(self.save)
        self.inspect()

    def shift(self, delta, page=False):
        rows = self.book["pages"] if page else self.rows()
        i = self.page if page else rows.index(self.current())
        if 0 <= i+delta < len(rows):
            self.remember()
            rows.insert(i+delta, rows.pop(i))
            if page:
                self.page += delta
            self.changed()

    def add_page(self):
        self.remember()
        self.page += 1
        self.book["pages"].insert(self.page, [item("panel", *next(layout(self.book, 1)))])
        self.selected = self.first()
        self.changed()

    def copy_page(self):
        self.remember()
        rows = copy.deepcopy(self.rows())
        ids = {p["id"]: secrets.token_hex(7) for p in rows}
        for p in rows:
            p.update(id=ids[p["id"]], owner=ids.get(p.get("owner")))
        self.page += 1
        self.book["pages"].insert(self.page, rows)
        self.selected = self.first()
        self.changed()

    def drop_page(self):
        if len(self.book["pages"]) > 1:
            self.remember()
            self.book["pages"].pop(self.page)
            self.page = max(0, self.page-1)
            self.selected = self.first()
            self.changed()

    def drop(self):
        if len(self.rows()) > 1:
            self.remember()
            self.rows().remove(self.current())
            self.selected = self.first()
            self.changed()

    def add(self):
        k = list(KINDS)[self.kind.currentIndex()]
        d = item(k, 98, 185, 545, 470 if k in ("panel", "art") else 174)
        if k == "art":
            name = pictures(self)
            if not name:
                return
            d["src"] = self.db.keep(name)
        if k == "sfx":
            d.update(text="ШУХ", font=109, angle=-9)
        self.remember()
        self.rows().append(d)
        self.selected = d["id"]
        self.changed()

    def import_art(self):
        if self.current()["kind"] not in ("panel", "art"):
            raise ValueError("Выбери панель или слой рисунка")
        name = pictures(self)
        if name:
            self.remember()
            record(self.db, self.current(), name, {"model": "Импорт"})
            self.changed()

    def arrange(self):
        self.remember()
        compose(self.book, self.rows())
        self.changed()

    def versions(self):
        p = self.current()
        choices = {}
        for i, v in enumerate(p["history"]):
            label = f"{i+1} · {v['model']} · {v['seed']}"
            choices[label] = v["src"]
            if v.get("original") and v["original"] != v["src"]:
                choices[label + " · оригинал"] = v["original"]
        names = list(choices)
        if not names:
            return self.status.setText(tr("Пока нет вариантов"))
        choice, ok = QInputDialog.getItem(self, tr("Варианты"), tr("Рисунок"), names, len(names)-1, False)
        if ok:
            self.remember()
            p["src"] = choices[choice]
            self.changed()
        return None

    def go(self, group):
        if not self.pending:
            if group == "one":
                self.apply()
            else:
                self.apply_book()
        self.generate(group)

    def check_one(self):
        self.judge(self.current())

    @staticmethod
    def open_dir(path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
