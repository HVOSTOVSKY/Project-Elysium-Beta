"""Share launcher styling, cards and background task controls."""
import math
import os
import threading
import traceback

from PySide6.QtCore import QEventLoop, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from gamesmith import paths

ACCENT = '#c9a7ff'
ACCENT_HI = '#dfc5ff'
OK = '#5fd39b'
WARN = '#e8b355'
DANGER = '#c2413b'
TEXT = '#f1ecf9'
DIM = '#b8b0cc'
FAINT = '#857c9e'

ENGINE_COLOR = {
    'rpgmaker-mv': '#d9a13b', 'rpgmaker-mz': '#e8b355', 'rpgmaker-rgss': '#b8863a',
    'renpy': '#d06a9a', 'godot': '#478cbf', 'unity': '#9aa3b8', 'unreal': '#6f7bd8',
    'wolfrpg': '#c8654a', 'kirikiri': '#8b6ad6', 'gamemaker': '#65b88d',
}


def engine_color(engine):
    return ENGINE_COLOR.get(engine, '#5b6478')


QSS = """
QWidget { background: transparent; color: #f4f1fc; font-size: 13px; }
QMainWindow, QStatusBar { background: #100e1a; }
QToolTip { background: #261b3a; color: #f1ecf9; border: 1px solid #4d3b65; padding: 6px;
           border-radius: 6px; }
QLabel { color: #f1ecf9; background: transparent; }
QLabel#dim { color: #cac2d9; }
QLabel#faint { color: #a098b1; font-size: 11px; }
QLabel#h1 { font-size: 28px; font-weight: 650; }
QLabel#brand { font-size: 18px; font-weight: 650; letter-spacing: 0.3px; }
QLabel#sectionTitle { font-size: 14px; font-weight: 650; }
QTabBar#workspaceTabs::tab, QTabBar#sectionTabs::tab {
    padding: 8px 12px; margin-right: 4px; border-radius: 8px;
    color: #c9bfdc; background: rgba(21,18,35,150);
}
QTabBar#workspaceTabs::tab { min-width: 84px; font-weight: 650; padding: 8px 15px; }
QTabBar#workspaceTabs::tab:hover, QTabBar#sectionTabs::tab:hover {
    background: #312743; color: #f1eafb;
}
QTabBar#workspaceTabs::tab:selected, QTabBar#sectionTabs::tab:selected {
    color: #fcf4ff; background: #483665; border: 1px solid #8169a2;
}
QFrame#steamHeader {
    border: 1px solid #453752; border-radius: 14px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(38,29,57,234), stop:0.55 rgba(28,24,45,225), stop:1 rgba(21,19,34,218));
}
QFrame#steamDetail, QFrame#launcherPane {
    border: 1px solid rgba(119,99,153,105); border-radius: 14px;
    background: rgba(22,18,36,205);
}
QFrame#steamSidebar {
    border: 1px solid rgba(119,99,153,95); border-radius: 14px; background: rgba(19,17,31,233);
}
QLabel#steamTitle { font-size: 20px; font-weight: 700; color: #fbf6ff; }
QLabel#steamName { font-size: 30px; font-weight: 700; color: #fffaff; }
QLabel#steamMeta { font-size: 12px; font-weight: 600; color: #d8c2fa; }
QLabel#steamSummary { font-size: 14px; color: #dfd7ea; }
QLabel#h2 { font-size: 11px; color: #7d86a0; letter-spacing: 0.8px; font-weight: 600; }
QLabel#chip { background: rgba(42,53,80,0.85); color: #cfd8f0; border-radius: 9px;
              padding: 3px 10px; font-size: 11px; }
QLabel#chipok { background: rgba(38,110,82,0.85); color: #e9fff6; border-radius: 9px;
                padding: 3px 10px; font-size: 11px; }
QLabel#chipwarn { background: rgba(120,86,28,0.85); color: #fff3dd; border-radius: 9px;
                  padding: 3px 10px; font-size: 11px; }
QLabel#chiprun { background: rgba(194,65,59,0.9); color: #fff; border-radius: 9px;
                 padding: 3px 10px; font-size: 11px; font-weight: 600; }
QLabel#toolok { color: #5fd39b; font-size: 11px; }
QLabel#toolno { color: #857c9e; font-size: 11px; }
QFrame#panel { background: transparent; border: none; border-radius: 14px; }
QFrame#card { background: rgba(43,34,62,0.62); border: 1px solid rgba(129,110,170,0.30);
              border-radius: 11px; }
QFrame#cardwarn { background: rgba(60,46,20,0.45); border: 1px solid rgba(232,179,85,0.35);
                  border-radius: 11px; }
QFrame#hero { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
              stop:0 rgba(61,43,86,224), stop:1 rgba(25,21,42,215));
              border: 1px solid rgba(170,143,212,0.28); border-radius: 14px; }
QFrame#hubCard { background: rgba(31,25,48,0.88); border: 1px solid rgba(159,132,195,0.26);
                 border-radius: 13px; }
QFrame#spotlight { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                   stop:0 rgba(66,42,92,0.92), stop:0.55 rgba(43,30,70,0.94), stop:1 rgba(24,22,47,0.96));
                   border: 1px solid rgba(196,158,240,0.36); border-radius: 15px; }
QLabel#hubEyebrow { color: #bfa7e5; font-size: 11px; font-weight: 750; letter-spacing: 1.3px; }
QLabel#stageTitle { color: #fffaff; font-size: 28px; font-weight: 750; }
QLabel#stageText { color: #ded4ee; font-size: 14px; }
QFrame#stageStep { background: rgba(15,13,35,0.42); border: 1px solid rgba(198,166,235,0.18);
                   border-radius: 9px; }
QLabel#stageStepText { color: #f0e9fa; font-size: 13px; }
QPlainTextEdit#launchLog { border-radius: 10px; background: rgba(10,9,22,0.88); }

QPushButton#windowMinimize, QPushButton#windowMaximize, QPushButton#windowClose {
    padding: 0; border-radius: 16px; font-size: 12px; color: #b8b0cc;
    background: rgba(255,255,255,0.055); border: 1px solid rgba(255,255,255,0.11);
}
QPushButton#windowMaximize { font-size: 13px; }
QPushButton#windowMinimize:hover, QPushButton#windowMaximize:hover {
    background: rgba(255,255,255,0.07); color: #b8b0cc;
}
QPushButton#windowClose:hover { background: #4a2540; color: #f7c3d6; }
QPushButton#windowMinimize:pressed, QPushButton#windowMaximize:pressed {
    background: rgba(255,255,255,0.10);
}
QFrame#sep { background: rgba(120,140,190,0.14); max-height: 1px; min-height: 1px; }
QListView { background: transparent; border: none; outline: none; }
QListWidget#modList { background: rgba(15,12,27,0.75); border: 1px solid rgba(119,99,153,95);
                      border-radius: 10px; outline: none; }
QListWidget#modList::item { padding: 8px 10px; margin: 2px 3px; border-radius: 7px; }
QListWidget#modList::item:hover { background: rgba(201,167,255,0.12); }
QListWidget#modList::item:selected { background: #483665; color: #fffaff; }
QLineEdit { background: rgba(14,10,28,0.85); border: 1px solid rgba(96,73,126,0.7);
            border-radius: 9px; padding: 8px 11px; color: #f1ecf9;
            selection-background-color: #c9a7ff; }
QLineEdit:focus { border-color: #a77bdf; }
QLineEdit[readOnly="true"] { color: #b9c0d0; }
QPushButton { background: rgba(37,28,56,0.9); border: 1px solid rgba(64,76,102,0.8);
              border-radius: 9px; padding: 7px 13px; color: #dde2ee; }
QPushButton:hover { background: rgba(53,39,78,0.95); border-color: #a77bdf; }
QPushButton:pressed { background: rgba(201,167,255,0.25); }
QPushButton:disabled { color: #5c6274; background: rgba(26,30,39,0.8); border-color: #232832; }
QPushButton:focus { border-color: #a77bdf; }
QPushButton#filter { padding: 4px 11px; border-radius: 12px; font-size: 12px;
                     background: rgba(30,36,50,0.8); }
QPushButton#filter:checked { background: #c9a7ff; border-color: #c9a7ff; color: #1a1030; }
QPushButton#primary { background: #c9a7ff; border: none; color: #1a1030;
                      padding: 10px 16px; font-weight: 700; }
QPushButton#primary:hover { background: #dfc5ff; }
QPushButton#play { background: #c9a7ff; border: none; font-size: 16px; font-weight: 650;
                   padding: 14px 30px; color: #1a1030; border-radius: 12px; }
QPushButton#play:hover { background: #dfc5ff; }
QPushButton#play:disabled { background: #2a3040; color: #6b7285; }
QPushButton#stop { background: #c2413b; border: none; font-size: 16px; font-weight: 650;
                   padding: 14px 30px; color: #ffffff; border-radius: 12px; }
QPushButton#stop:hover { background: #d4514a; }
QPushButton#link { background: transparent; border: none; color: #c9a7ff; padding: 2px 4px;
                   text-align: left; }
QPushButton#link:hover { color: #ecdcff; text-decoration: underline; }
QPushButton#link:disabled { color: #4a5268; }
QPushButton#filter:focus, QPushButton#link:focus { color: #fffaff; background: #503d70; border: 1px solid #e5d6ff; }
QPushButton#play:focus, QPushButton#primary:focus, QPushButton#filter:checked:focus {
    background: #efdeff; border: 1px solid white; color: #201532; }
QPushButton#icon { background: transparent; border: 1px solid transparent; border-radius: 8px;
                   padding: 4px 8px; color: #aab3c7; font-size: 15px; }
QPushButton#icon:hover { background: rgba(255,255,255,0.06); border-color: rgba(120,140,190,0.3); }
QPushButton#icon::menu-indicator { image: none; width: 0; }
QGroupBox { background: rgba(16,19,27,0.8); border: 1px solid rgba(60,72,98,0.55);
            border-radius: 12px; margin-top: 6px; padding: 12px; }
QComboBox { background: rgba(14,10,28,0.85); border: 1px solid rgba(96,73,126,0.7);
            border-radius: 8px; padding: 6px 10px; color: #f1ecf9; }
QComboBox:hover { border-color: #a77bdf; }
QComboBox:disabled { color: #5c6274; }
QComboBox QAbstractItemView { background: #1b1430; color: #f1ecf9; border: 1px solid #4d3b65;
                              selection-background-color: #3b284e; outline: none; }
QCheckBox { color: #cdd3e0; padding: 3px; outline: none; spacing: 8px; }
QCheckBox:disabled { color: #5c6274; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 5px;
                       border: 1px solid #3a4256; background: #0f1116; }
QCheckBox::indicator:hover { border-color: #a77bdf; }
QCheckBox::indicator:checked { background: #c9a7ff; border-color: #c9a7ff; }
QPlainTextEdit { background: rgba(10,12,18,0.8); border: 1px solid rgba(60,72,98,0.5);
                 border-radius: 9px; color: #99a1b3; font-family: monospace; font-size: 11px; }
QPlainTextEdit#journalText, QTextEdit#journalText {
    background: rgba(10,12,18,0.8); border: 1px solid rgba(60,72,98,0.5); border-radius: 9px;
    padding: 7px; color: #eee4fa; font-family: "Onest"; font-size: 13px;
    selection-background-color: #70608d;
}
QPlainTextEdit#journalText:focus, QTextEdit#journalText:focus { border-color: #9478bc; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(120,135,170,0.35); border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: rgba(140,160,210,0.6); }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:horizontal { background: rgba(120,135,170,0.35); border-radius: 4px; min-width: 30px; }
QSplitter::handle { background: transparent; width: 9px; }
QSplitter::handle:hover { background: rgba(166,134,215,0.16); border-radius: 4px; }
QStatusBar { color: #b8b0cc; }
QStatusBar::item { border: none; }
QMenu { background: #1b1430; border: 1px solid #4d3b65; padding: 5px; border-radius: 8px; }
QMenu::item { padding: 6px 22px 6px 14px; border-radius: 6px; color: #dde2ee; }
QMenu::item:selected { background: #3b284e; }
QMenu::item:disabled { color: #5c6274; }
QMenu::separator { height: 1px; background: #262d3d; margin: 4px 8px; }
QMenu::indicator { width: 14px; height: 14px; }
QDialog { background: #1b1430; }
QDialog QLabel { color: #cdd3e0; }
QProgressBar { background: rgba(14,10,28,0.85); border: 1px solid rgba(60,72,98,0.6);
               border-radius: 6px; height: 10px; text-align: center; color: transparent; }
QProgressBar::chunk { background: #c9a7ff; border-radius: 5px; }
QTableWidget { background: rgba(14,10,28,0.85); border: 1px solid rgba(60,72,98,0.6);
               border-radius: 9px; gridline-color: #1e2432; color: #f1ecf9;
               selection-background-color: #3b284e; }
QHeaderView::section { background: #171c28; color: #b8b0cc; border: none;
                       border-bottom: 1px solid #242832; padding: 6px; }
QTableCornerButton::section { background: #171c28; border: none; }
"""


def app_icon():
    p = os.path.join(paths.ASSETS_DIR, 'gamesmith.svg')
    return QIcon(p) if os.path.isfile(p) else QIcon()


def label(text='', name=None, wrap=False, rich=False, selectable=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    if wrap:
        lb.setWordWrap(True)
    if rich:
        lb.setTextFormat(Qt.RichText)
    if selectable:
        lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lb


def separator():
    f = QFrame(objectName='sep')
    f.setFrameShape(QFrame.HLine)
    return f


def repolish(w):
    w.style().unpolish(w)
    w.style().polish(w)


def decision_card(what, why, kind='ok'):
    """Explain a decision and its reason in plain language."""
    f = QFrame(objectName='cardwarn' if kind == 'warn' else 'card')
    v = QVBoxLayout(f)
    v.setContentsMargins(13, 10, 13, 11)
    v.setSpacing(3)
    mark = {'ok': '✓', 'warn': '!', 'info': '•'}[kind]
    color = {'ok': OK, 'warn': WARN, 'info': '#c9a7ff'}[kind]
    head = QLabel(f'<span style="color:{color};font-weight:700">{mark}</span>&nbsp;&nbsp;{_esc(what)}')
    head.setWordWrap(True)
    head.setTextFormat(Qt.RichText)
    head.setTextInteractionFlags(Qt.TextSelectableByMouse)
    v.addWidget(head)
    if why:
        sub = QLabel(why, objectName='dim')
        sub.setWordWrap(True)
        sub.setStyleSheet('font-size:12px;margin-left:19px')
        v.addWidget(sub)
    return f


def _esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def count(n, one, few, many):
    """Choose the Russian noun form for the number of decisions."""
    tail = n % 100
    word = many if 11 <= tail <= 14 else one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many
    return f'{n} {word}'


def fmt_age(seconds):
    s = int(seconds)
    if s < 60:
        return 'только что'
    if s < 3600:
        return f'{s // 60} мин'
    if s < 86400:
        return f'{s // 3600} ч {s % 3600 // 60} мин'
    return f'{s // 86400} д {s % 86400 // 3600} ч'


class EngineArt(QWidget):
    """Lightweight vector artwork for the selected engine, with no image downloads."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mark = '◈'
        self._color = QColor(ACCENT)
        self.setMinimumSize(280, 220)
        self.setMaximumWidth(360)

    def set_engine(self, engine, mark):
        self._mark = mark
        self._color = QColor(engine_color(engine))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height())
        cx, cy = self.width() / 2, self.height() / 2
        radius = min(side * 0.43, 175)
        color = QColor(self._color)

        for scale, alpha, width in ((1.0, 60, 2), (0.78, 115, 2), (0.60, 42, 1)):
            ring = QColor(color)
            ring.setAlpha(alpha)
            p.setPen(QPen(ring, width))
            p.setBrush(Qt.NoBrush)
            r = radius * scale
            p.drawEllipse(QPointF(cx, cy), r, r)

        for start, span in ((18, 68), (133, 59), (251, 43)):
            arc = QColor(color)
            arc.setAlpha(205)
            p.setPen(QPen(arc, 4, Qt.SolidLine, Qt.RoundCap))
            r = radius * 0.89
            p.drawArc(QRectF(cx-r, cy-r, 2*r, 2*r), start * 16, span * 16)

        p.setPen(Qt.NoPen)
        fill = QColor(color)
        fill.setAlpha(28)
        p.setBrush(fill)
        core = QPainterPath()
        for point in range(6):
            angle = math.radians(30 + point * 60)
            x = cx + radius * 0.56 * math.cos(angle)
            y = cy + radius * 0.56 * math.sin(angle)
            if point == 0:
                core.moveTo(x, y)
            else:
                core.lineTo(x, y)
        core.closeSubpath()
        p.drawPath(core)
        outline = QColor(color)
        outline.setAlpha(145)
        p.setPen(QPen(outline, 2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(core)

        p.setPen(QColor('#faf4ff'))
        font = QFont(self.font())
        font.setPixelSize(max(46, min(94, int(radius * 0.60))))
        font.setWeight(QFont.Bold)
        p.setFont(font)
        p.drawText(self.rect(), Qt.AlignCenter, self._mark)


ROLE_ROOT = Qt.UserRole
ROLE_CARD = Qt.UserRole + 1


class GameDelegate(QStyledItemDelegate):
    """Display the engine badge, title and launch information for a game."""

    HEIGHT = 54

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.HEIGHT)

    def paint(self, p, option, index):
        card = index.data(ROLE_CARD) or {}
        r = QRectF(option.rect).adjusted(2, 2, -4, -2)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        running = bool(card.get('running'))
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)

        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        if selected:
            p.fillPath(path, QColor(201, 167, 255, 35))
            p.setPen(QPen(QColor(201, 167, 255, 100), 1))
            p.drawPath(path)
        elif running:
            p.fillPath(path, QColor(194, 65, 59, 42))
        elif hover:
            p.fillPath(path, QColor(255, 255, 255, 13))

        if option.state & QStyle.State_HasFocus:
            p.setPen(QPen(QColor('#d8bdff'), 2))
            p.drawPath(path)

        stripe = QRectF(r.left() + 8, r.top() + 11, 4, r.height() - 22)
        sp = QPainterPath()
        sp.addRoundedRect(stripe, 2, 2)
        p.fillPath(sp, QColor(card.get('color', '#5b6478')))

        badge = card.get('badge')
        right = r.right() - 10
        if badge:
            bf = QFont(option.font)
            bf.setPixelSize(11)
            bf.setBold(True)
            fm = QFontMetrics(bf)
            bw = fm.horizontalAdvance(badge) + 16
            br = QRectF(right - bw, r.center().y() - 10, bw, 20)
            bp = QPainterPath()
            bp.addRoundedRect(br, 10, 10)
            p.fillPath(bp, QColor(card.get('badge_color', DANGER)))
            p.setFont(bf)
            p.setPen(QColor('#ffffff'))
            p.drawText(br, Qt.AlignCenter, badge)
            right = br.left() - 8

        left = stripe.right() + 12
        width = max(10, right - left)
        nf = QFont(option.font)
        nf.setPixelSize(13)
        nf.setWeight(QFont.DemiBold)
        p.setFont(nf)
        p.setPen(QColor('#ffffff' if selected else ('#ffd9d6' if running else '#dfe4ef')))
        name = QFontMetrics(nf).elidedText(card.get('name', ''), Qt.ElideRight, int(width))
        p.drawText(QRectF(left, r.top() + 8, width, 20), Qt.AlignLeft | Qt.AlignVCenter, name)

        sf = QFont(option.font)
        sf.setPixelSize(11)
        p.setFont(sf)
        p.setPen(QColor('#aab3c7' if selected else DIM))
        sub = QFontMetrics(sf).elidedText(card.get('sub', ''), Qt.ElideRight, int(width))
        p.drawText(QRectF(left, r.top() + 27, width, 18), Qt.AlignLeft | Qt.AlignVCenter, sub)
        p.restore()


class Worker(QObject):
    """Run a background task and signal completion without a progress window."""
    done = Signal(object, str)

    def __init__(self, fn, *args, parent=None):
        super().__init__(parent)
        self.fn, self.args = fn, args

    def start(self):
        threading.Thread(target=self._run, daemon=True, name='worker').start()

    def _run(self):
        try:
            res = self.fn(*self.args)
        except Exception as e:
            self.done.emit(None, f'{e}\n\n' + traceback.format_exc(limit=4))
            return
        self.done.emit(res, '')


class Cancelled(Exception):
    pass


class _Bridge(QObject):
    progress = Signal(str, float)
    finished = Signal()


class ProgressDialog(QDialog):
    def __init__(self, parent, title, cancellable=True):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModal)
        self.setMinimumWidth(460)
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(10)
        head = QLabel(title)
        head.setStyleSheet('font-size:15px;font-weight:600')
        v.addWidget(head)
        self.text = QLabel('…', objectName='dim')
        self.text.setWordWrap(True)
        v.addWidget(self.text)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        v.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel = QPushButton('Отменить')
        self.cancel.setVisible(cancellable)
        row.addWidget(self.cancel)
        v.addLayout(row)
        self.cancelled = threading.Event()
        self.cancel.clicked.connect(self._on_cancel)

    def _on_cancel(self):
        self.cancelled.set()
        self.cancel.setEnabled(False)
        self.text.setText('Отменяю…')

    def update_progress(self, text, frac):
        if not self.cancelled.is_set():
            self.text.setText(text)
        if frac < 0:
            self.bar.setRange(0, 0)
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(max(0.0, min(1.0, frac)) * 1000))

    def reject(self):
        if self.cancel.isVisible():
            self._on_cancel()


def run_task(parent, title, fn, *args, cancellable=True, delay_ms=250):
    """Run fn(report, *args) in a worker thread and display progress."""
    dlg = ProgressDialog(parent, title, cancellable)
    bridge = _Bridge()
    bridge.progress.connect(dlg.update_progress)
    out = {}

    def report(text, frac=None):
        if dlg.cancelled.is_set():
            raise Cancelled()
        bridge.progress.emit(str(text), -1.0 if frac is None else float(frac))

    def work():
        try:
            out['value'] = fn(report, *args)
        except BaseException as e:           # noqa: B036 - Propagate to the main thread
            out['error'] = e
        bridge.finished.emit()

    loop = QEventLoop()
    bridge.finished.connect(loop.quit)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(dlg.show)
    timer.start(delay_ms)
    threading.Thread(target=work, daemon=True, name=f'task:{title}').start()
    loop.exec()
    timer.stop()
    dlg.hide()
    dlg.deleteLater()
    if 'error' in out:
        err = out['error']
        if dlg.cancelled.is_set() and not isinstance(err, Cancelled):
            raise Cancelled() from err
        raise err
    return out.get('value')


class SystemDialog(QDialog):
    """Show system capabilities and installation commands for missing tools."""

    def __init__(self, info, parent=None):
        super().__init__(parent)
        from gamesmith import sysprobe
        self.setWindowTitle('Система')
        self.setMinimumWidth(860)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(10)
        head = QLabel('Что лаунчер знает о системе')
        head.setStyleSheet('font-size:17px;font-weight:600')
        v.addWidget(head)
        for line in sysprobe.describe(info):
            v.addWidget(label(line, 'dim', wrap=True, selectable=True))

        v.addSpacing(6)
        v.addWidget(label('ПРОГРАММЫ', 'h2'))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        dist = info.get('distro') or {}
        for row, (tool, (_pkg, why)) in enumerate(sysprobe.TOOLS.items()):
            ok = info.get('tools', {}).get(tool)
            mark = QLabel('✓' if ok else '—')
            mark.setStyleSheet(f"color:{OK if ok else FAINT};font-weight:700")
            grid.addWidget(mark, row, 0)
            name = QLabel(f'<b>{tool}</b><br><span style="color:{DIM};font-size:11px">{_esc(why)}</span>')
            name.setTextFormat(Qt.RichText)
            grid.addWidget(name, row, 1)
            if ok:
                grid.addWidget(label('установлено', 'dim'), row, 2)
            else:
                cmd = QLineEdit(sysprobe.install_hint(tool, dist))
                cmd.setReadOnly(True)
                cmd.setMinimumWidth(300)
                cmd.setCursorPosition(0)
                grid.addWidget(cmd, row, 2)
                b = QPushButton('Копировать')
                b.clicked.connect(lambda _c=False, t=cmd.text(): QApplication.clipboard().setText(t))
                grid.addWidget(b, row, 3)
        grid.setColumnStretch(2, 1)
        v.addLayout(grid)

        notes = []
        g = info.get('gpu', {})
        if g.get('proprietary') and not info.get('nvidia_modeset'):
            notes.append('Драйвер NVIDIA работает без nvidia-drm.modeset=1 — gamescope в таком '
                         'режиме не запустится. Включается параметром ядра nvidia-drm.modeset=1.')
        if info.get('userns_restricted'):
            notes.append('Система запрещает непривилегированные user namespaces (как в Ubuntu 24.04+). '
                         'Лаунчер учитывает это сам: NW.js запускается без песочницы.')
        scope = info.get('ptrace_scope', 0)
        if scope >= 2:
            notes.append(f'kernel.yama.ptrace_scope = {scope}: сканер памяти не сможет читать игры. '
                         'Временно: sudo sysctl kernel.yama.ptrace_scope=1')
        if notes:
            v.addSpacing(6)
            v.addWidget(label('ОСОБЕННОСТИ', 'h2'))
            for n in notes:
                v.addWidget(decision_card(n, '', 'warn'))

        v.addSpacing(4)
        row = QHBoxLayout()
        row.addWidget(label(f'Кэш данных о системе: {paths.cache_dir()}', 'faint', selectable=True), 1)
        close = QPushButton('Закрыть', objectName='primary')
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)


def tool_badges(info):
    """Summarize availability of the main launcher programs."""
    w = QFrame()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(10)
    for tool in ('umu-run', 'gamescope', 'gamemoderun', 'mangohud'):
        ok = info.get('tools', {}).get(tool)
        lb = QLabel(('✓ ' if ok else '✕ ') + tool, objectName='toolok' if ok else 'toolno')
        lb.setToolTip('установлено' if ok else 'не установлено — подробности в окне «Система»')
        h.addWidget(lb)
    h.addStretch(1)
    return w


def brush(color):
    return QBrush(QColor(color))
