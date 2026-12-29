"""Build character sheets, storyboards and masks for local edits."""
import base64
import json
import os
import urllib.request
from pathlib import Path

from PySide6.QtCore import QBuffer, Qt
from PySide6.QtGui import QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ely.core.portrait import LOOK

from .book import STYLES
from .labels import tr


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api(action, **kw):
    port = os.environ.get("ELY_WORKSTATION_PORT", "")
    key = os.environ.get("ELY_WORKSTATION_KEY")
    if not key or not port.isascii() or not port.isdigit() or not 0 < int(port) <= 65535:
        raise ValueError("Open Imagine Comics from the workstation to use the local API.")
    url = "http://127.0.0.1:" + port
    req = urllib.request.Request(url + "/api/imagine", json.dumps(dict(action=action, **kw)).encode(),
                                 {"Origin": url, "Content-Type": "application/json", "X-Elysium-Key": key})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(req, timeout=330 if action.startswith("comic_") else 30) as r:
        data = json.load(r)
    if data.get("error"):
        raise ValueError(data["error"])
    return data


def small(path):
    img = QImage(str(path)).scaled(448, 448, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    buf = QBuffer()
    buf.open(QBuffer.WriteOnly)
    if not img.save(buf, "JPEG", 84):
        raise ValueError("Не прочитана картинка")
    return "data:image/jpeg;base64," + base64.b64encode(bytes(buf.data())).decode()


def combo(items, value=""):
    w = QComboBox()
    for label in items:
        w.addItem(tr(label), label)
    if value:
        w.setCurrentText(value)
    return w


def number(value, low, high):
    w = QSpinBox()
    w.setRange(low, high)
    w.setValue(int(value))
    return w


def button(text, fn, main=False):
    b = QPushButton(tr(text))
    b.setAutoDefault(False)
    b.clicked.connect(lambda _=False: fn())
    if main:
        b.setObjectName("primary")
    return b


def pictures(parent, many=False):
    fn = QFileDialog.getOpenFileNames if many else QFileDialog.getOpenFileName
    return fn(parent, tr("Выбери образец"), str(Path.home()), tr("Рисунки") + " (*.png *.jpeg *.jpg *.webp)")[0]


def title(text):
    w = QLabel(tr(text))
    w.setObjectName("section")
    return w


def text(value="", rows=3):
    w = QPlainTextEdit(value)
    w.setFixedHeight(22*rows + 15)
    return w


def accept(dialog, form, label):
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    box.button(QDialogButtonBox.Ok).setText(tr(label))
    box.button(QDialogButtonBox.Ok).setObjectName("primary")
    box.button(QDialogButtonBox.Cancel).setText(tr("Отмена"))
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    form.addRow(box)
    return dialog.exec()


ELIZA = "Eliza, " + LOOK


def creation(parent):
    from .director import DIGITAL, MODERN
    d = QDialog(parent)
    d.setWindowTitle(tr("Новая история"))
    d.setMinimumWidth(580)
    form = QFormLayout(d)
    mode = combo(["Идея", "Сценарий", "Покадровый план"])
    idea = text("", 5)
    fmt = combo(STYLES)
    count, per = number(9, 1, 24), number(3, 1, 8)
    auto = QCheckBox(tr("Сразу рисовать после раскадровки"))
    direct = QCheckBox(tr("Элиза выбирает планы и вёрстку · CottonMoss"))
    floating = QCheckBox(tr("Фигура поверх панелей · ещё один рисунок на страницу"))
    direct.toggled.connect(floating.setEnabled)
    hero = QLineEdit()
    hero.setPlaceholderText(tr("Имя героя из сценария"))
    desc = QLineEdit()
    desc.setPlaceholderText(tr("Внешность и одежда, желательно по-английски"))
    ref = QLineEdit()
    ref.setPlaceholderText(tr("Образец героя"))
    look = QLineEdit()
    look.setPlaceholderText(tr("Образец манеры"))
    def choose(field):
        if name := pictures(d):
            field.setText(name)
    def eliza():
        hero.setText(tr("Элиза"))
        desc.setText(ELIZA)
        path = Path(os.environ["ELY_HOME"]) / "comics" / "eliza" / "design.png"
        ref.setText(str(path) if path.is_file() else "")
    def format_changed():
        direct.setChecked(fmt.currentData() in MODERN)
        floating.setEnabled(direct.isChecked())
        floating.setChecked(fmt.currentData() == DIGITAL)
    fmt.currentIndexChanged.connect(format_changed)
    format_changed()
    def guide():
        manual = mode.currentIndex() == 2
        count.setEnabled(not manual)
        idea.setPlaceholderText(tr("Каждая строка — кадр. Формат: сцена | реплика | герои | изменение") if manual
                                else tr("Опиши историю, героев и финал. Раскадровку напишет локальная модель Элизы."))
    mode.currentIndexChanged.connect(guide)
    guide()
    for k, v in [("Исходник", mode), ("Стиль", fmt), ("История", idea), ("Кадров", count),
                 ("На странице", per), ("", direct), ("", floating),
                 (button("Наша Элиза", eliza), hero), ("Внешность", desc),
                 (button("Портрет", lambda: choose(ref)), ref), (button("Стиль", lambda: choose(look)), look),
                 ("", auto)]:
        form.addRow(tr(k) if isinstance(k, str) else k, v)
    if not accept(d, form, "Создать"):
        return None
    raw = idea.toPlainText().strip()
    if not raw:
        raise ValueError("Введи идею или сценарий")
    if (desc.text().strip() or ref.text()) and not hero.text().strip():
        raise ValueError("Укажи имя героя для карточки")
    return (raw, mode.currentIndex(), fmt.currentData(), count.value(), per.value(), auto.isChecked(),
            direct.isChecked(), direct.isChecked() and floating.isChecked(), hero.text().strip(),
            desc.text().strip(), ref.text().strip(), look.text().strip())


def manual(raw):
    panels = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        shot, line, actors, change = ([x.strip() for x in line.split("|")] + [""]*3)[:4]
        panels.append({"shot": shot, "line": line, "actors": actors, "change": change})
    names = dict.fromkeys(n.strip() for p in panels for n in p["actors"].split(",") if n.strip())
    return {"title": tr("Новая глава"), "cast": "\n".join(names), "panels": panels}


def character(parent, store, name, card):
    d = QDialog(parent)
    d.setWindowTitle(tr("Паспорт персонажа"))
    d.setMinimumWidth(540)
    form = QFormLayout(d)
    field = QLineEdit(name)
    desc = text(card.get("desc", ""), 6)
    desc.setPlaceholderText(tr("Лицо, волосы, одежда, рост, украшения и привычки"))
    lora = QLineEdit(card.get("lora", ""))
    lora.setPlaceholderText("LoRA:0.7")
    paths = list(card.get("refs", []))
    preview = QLabel()
    def refresh():
        preview.setText(str(len(paths)) + " " + tr("образцов · первые два участвуют в генерации"))
    def choose():
        files = pictures(d, True)
        if files:
            paths[:] = [store.keep(f) for f in files]
            refresh()
    def clear():
        paths.clear()
        refresh()
    refresh()
    form.addRow(tr("Имя"), field)
    form.addRow(tr("Внешность"), desc)
    form.addRow("LoRA", lora)
    form.addRow(preview)
    form.addRow(button("Выбрать образцы", choose), button("Очистить", clear))
    if accept(d, form, "Сохранить"):
        if not field.text().strip() or "," in field.text():
            raise ValueError("Укажи имя без запятых")
        return field.text().strip(), {"desc": desc.toPlainText(), "refs": paths, "lora": lora.text().strip()}
    return None


class Brush(QWidget):
    def __init__(self, path):
        super().__init__()
        self.img = QImage(str(path)).scaled(670, 440, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.setFixedSize(self.img.size())
        self.mask = QImage(self.img.size(), QImage.Format_RGB32)
        self.mask.fill(Qt.black)
        self.radius = 36

    def paintEvent(self, event):
        q = QPainter(self)
        q.drawImage(0, 0, self.img)
        q.setOpacity(.4)
        q.drawImage(0, 0, self.mask)
        q.end()

    def mousePressEvent(self, event):
        self.last = event.position()
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        q = QPainter(self.mask)
        q.setPen(QPen(Qt.white if event.buttons() & Qt.LeftButton else Qt.black,
                      self.radius, Qt.SolidLine, Qt.RoundCap))
        q.drawLine(self.last, event.position())
        q.end()
        self.last = event.position()
        self.update()


def repair(parent, path, prompt, dest):
    d = QDialog(parent)
    d.setWindowTitle(tr("Белой кистью отметь область правки. Правая кнопка стирает"))
    layout = QVBoxLayout(d)
    brush = Brush(path)
    layout.addWidget(brush, alignment=Qt.AlignCenter)
    row = QHBoxLayout()
    size = number(36, 4, 160)
    size.valueChanged.connect(lambda n: setattr(brush, "radius", n))
    row.addWidget(QLabel(tr("Диаметр кисти")))
    row.addWidget(size)
    layout.addLayout(row)
    field = text(prompt)
    layout.addWidget(field)
    form = QFormLayout()
    layout.addLayout(form)
    if accept(d, form, "Перерисовать выделенное"):
        if brush.mask.allGray() and not any(bytes(brush.mask.constBits())[::4]):
            raise ValueError("Не выделена область")
        if not brush.mask.scaled(QImage(str(path)).size()).save(str(dest)):
            raise OSError("Маска не сохранена")
        return field.toPlainText()
    return None
