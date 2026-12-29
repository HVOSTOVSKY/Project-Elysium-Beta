"""Provide a client-side frame with native drag and resize behavior."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from gamesmith import uikit as K


class TitleBar(QFrame):
    def __init__(self, window):
        super().__init__(window, objectName='windowTitleBar')
        self.window_owner = window
        self.setFixedHeight(46)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 0, 16, 0)
        row.setSpacing(7)
        logo = QLabel()
        logo.setPixmap(K.app_icon().pixmap(24, 24))
        name = K.label('GameSmith', 'brand')
        for item in (logo, name):
            item.setAttribute(Qt.WA_TransparentForMouseEvents)
            row.addWidget(item)
        row.addStretch()
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        row.addLayout(buttons)
        self.minimize = self._button(buttons, '—', 'Свернуть окно', 'windowMinimize', window.showMinimized)
        self.maximize = self._button(buttons, '▢', 'Развернуть окно', 'windowMaximize', self.toggle_maximized)
        self.close_button = self._button(buttons, '✕', 'Закрыть GameSmith', 'windowClose', window.close)
        window.installEventFilter(self)
        self.grips = _ResizeEdges(window)

    def _button(self, row, glyph, title, role, trigger):
        button = _WindowButton(glyph, role)
        button.setFixedSize(32, 32)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.clicked.connect(trigger)
        row.addWidget(button)
        return button

    def mousePressEvent(self, event):
        handle = self.window_owner.windowHandle()
        if event.button() == Qt.LeftButton and handle and handle.startSystemMove():
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def toggle_maximized(self):
        window = self.window_owner
        window.showNormal() if window.isMaximized() else window.showMaximized()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.WindowStateChange:
            restore = self.window_owner.isMaximized()
            title = 'Восстановить окно' if restore else 'Развернуть окно'
            self.maximize.setToolTip(title)
            self.maximize.setAccessibleName(title)
        return super().eventFilter(obj, event)


class _WindowButton(QPushButton):
    """Draw a window control symbol within a QSS-styled frame."""

    INK = QColor('#b8b0cc')
    INK_CLOSE = QColor('#f7c3d6')

    def __init__(self, glyph, role):
        super().__init__('', objectName=role)
        self.glyph = glyph
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        close_hot = self.glyph == '✕' and self.underMouse()
        pen = QPen(self.INK_CLOSE if close_hot else self.INK, 1.3)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        c = QPointF(self.width() // 2 + 0.5, self.height() // 2 + 0.5)
        if self.glyph == '—':
            p.drawLine(QPointF(c.x() - 4.5, c.y()), QPointF(c.x() + 4.5, c.y()))
        elif self.glyph == '▢':
            p.drawRect(QRectF(c.x() - 4, c.y() - 4, 8, 8))
        else:
            p.drawLine(QPointF(c.x() - 4.5, c.y() - 4.5), QPointF(c.x() + 4.5, c.y() + 4.5))
            p.drawLine(QPointF(c.x() + 4.5, c.y() - 4.5), QPointF(c.x() - 4.5, c.y() + 4.5))
        p.end()


class _Grip(QWidget):
    def __init__(self, window, edges, cursor):
        super().__init__(window)
        self.edges = edges
        self.setCursor(cursor)

    def mousePressEvent(self, event):
        handle = self.window().windowHandle()
        if event.button() == Qt.LeftButton and handle and handle.startSystemResize(self.edges):
            event.accept()
            return
        super().mousePressEvent(event)


class _ResizeEdges(QWidget):
    def __init__(self, window):
        super().__init__(window)
        side = Qt.Edge
        self.grips = [
            _Grip(window, side.LeftEdge, Qt.SizeHorCursor),
            _Grip(window, side.RightEdge, Qt.SizeHorCursor),
            _Grip(window, side.TopEdge, Qt.SizeVerCursor),
            _Grip(window, side.BottomEdge, Qt.SizeVerCursor),
            _Grip(window, side.TopEdge | side.LeftEdge, Qt.SizeFDiagCursor),
            _Grip(window, side.TopEdge | side.RightEdge, Qt.SizeBDiagCursor),
            _Grip(window, side.BottomEdge | side.LeftEdge, Qt.SizeBDiagCursor),
            _Grip(window, side.BottomEdge | side.RightEdge, Qt.SizeFDiagCursor),
        ]
        self.hide()
        window.installEventFilter(self)

    def eventFilter(self, window, event):
        if event.type() in (QEvent.Resize, QEvent.Show, QEvent.WindowStateChange):
            w, h = window.width(), window.height()
            d = 5
            bounds = [(0, d, d, h - 2*d), (w - d, d, d, h - 2*d),
                      (d, 0, w - 2*d, d), (d, h - d, w - 2*d, d),
                      (0, 0, d, d), (w - d, 0, d, d),
                      (0, h - d, d, d), (w - d, h - d, d, d)]
            visible = not (window.isMaximized() or window.isFullScreen())
            for grip, rect in zip(self.grips, bounds):
                grip.setGeometry(*rect)
                grip.setVisible(visible)
                if visible:
                    grip.raise_()
        return super().eventFilter(window, event)
