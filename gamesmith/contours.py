"""Render animated topographic contours and frosted panel backgrounds."""
import math
import threading

import numpy as np
from PySide6.QtCore import QLineF, QObject, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

BG_TOP = QColor('#1b1033')
BG_BOTTOM = QColor('#0e0a1c')
LINE = QColor(150, 102, 200, 48)
LINE_MAJOR = QColor(201, 167, 255, 90)
GLASS_TINT = QColor(27, 20, 48, 150)
GLASS_EDGE = QColor(201, 167, 255, 56)
STEP = 7
PERIOD_MS = 4200
FPS = 16

CASES = {1: [(3, 2)], 2: [(2, 1)], 3: [(3, 1)], 4: [(0, 1)], 5: [(3, 0), (2, 1)],
         6: [(0, 2)], 7: [(3, 0)], 8: [(3, 0)], 9: [(0, 2)], 10: [(0, 1), (3, 2)],
         11: [(0, 1)], 12: [(3, 1)], 13: [(2, 1)], 14: [(3, 2)]}

_rng = np.random.default_rng(7)
BLOBS = [dict(cx=_rng.uniform(-0.1, 1.1), cy=_rng.uniform(-0.1, 1.1),
              r=_rng.uniform(0.13, 0.34), amp=_rng.uniform(0.6, 1.4) * _rng.choice([-1, 1]),
              ax=_rng.uniform(0.03, 0.09), ay=_rng.uniform(0.03, 0.09),
              wx=_rng.uniform(0.25, 0.6), wy=_rng.uniform(0.25, 0.6),
              ph=_rng.uniform(0, 6.28)) for _ in range(9)]


def _field(w, h, phase):
    ys, xs = np.mgrid[0:h:STEP, 0:w:STEP].astype(np.float32)
    x, y = xs / max(w, 1), ys / max(h, 1)
    z = np.zeros_like(x)
    for b in BLOBS:
        cx = b['cx'] + b['ax'] * math.sin(phase * b['wx'] + b['ph'])
        cy = b['cy'] + b['ay'] * math.cos(phase * b['wy'] + b['ph'])
        z += b['amp'] * np.exp(-((x - cx) ** 2 + ((y - cy) * 1.25) ** 2) / (2 * b['r'] ** 2))
    z += 0.22 * np.sin(x * 5.1 + 1.3 + phase * 0.15) * np.cos(y * 3.7 - 0.4)
    z += 0.12 * np.sin((x + y) * 9.0 - phase * 0.2)
    return z


def _segments(z, level):
    tl, tr, bl, br = z[:-1, :-1], z[:-1, 1:], z[1:, :-1], z[1:, 1:]
    case = (tl > level) * 8 + (tr > level) * 4 + (br > level) * 2 + (bl > level) * 1
    rows, cols = np.mgrid[0:tl.shape[0], 0:tl.shape[1]].astype(np.float32)

    def t(a, b):
        d = np.where(np.abs(b - a) < 1e-9, 1e-9, b - a)
        return np.clip((level - a) / d, 0, 1)

    edge = {0: (cols + t(tl, tr), rows), 1: (cols + 1, rows + t(tr, br)),
            2: (cols + t(bl, br), rows + 1), 3: (cols, rows + t(tl, bl))}
    out = []
    for c, pairs in CASES.items():
        m = case == c
        if m.any():
            for a, b in pairs:
                out.append(np.stack([edge[a][0][m], edge[a][1][m],
                                     edge[b][0][m], edge[b][1][m]], axis=1) * STEP)
    return np.concatenate(out) if out else np.empty((0, 4))


def render(w, h, phase, levels=26, dpr=1.0):
    """Render a sharp frame and a blurred copy for translucent panels."""
    w, h = max(int(w * dpr), 1), max(int(h * dpr), 1)
    img = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, BG_TOP)
    g.setColorAt(1, BG_BOTTOM)
    p.fillRect(0, 0, w, h, QBrush(g))
    z = _field(w + STEP, h + STEP, phase)
    lo, hi = float(z.min()), float(z.max())
    for i in range(1, levels):
        major = i % 5 == 0
        p.setPen(QPen(LINE_MAJOR if major else LINE, 1.25 if major else 1.0))
        segs = _segments(z, lo + (hi - lo) * i / levels)
        if len(segs):
            p.drawLines([QLineF(a, b, c, d) for a, b, c, d in segs.tolist()])
    rg = QRadialGradient(w * 0.5, h * 0.45, max(w, h) * 0.75)
    rg.setColorAt(0, QColor(0, 0, 0, 0))
    rg.setColorAt(1, QColor(0, 0, 0, 120))
    p.fillRect(0, 0, w, h, QBrush(rg))
    p.end()
    small = img.scaled(max(w // 10, 1), max(h // 10, 1), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    small = small.scaled(max(w // 5, 1), max(h // 5, 1), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    blur = small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    img.setDevicePixelRatio(dpr)
    blur.setDevicePixelRatio(dpr)
    return img, blur


class _Renderer(QObject):
    ready = Signal(int, float, object, object)

    def __init__(self):
        super().__init__()
        self._thread = None
        self._closed = threading.Event()

    def request(self, gen, w, h, phase, dpr=1.0):
        if self._closed.is_set():
            return

        def work():
            try:
                img, blur = render(w, h, phase, dpr=dpr)
            except Exception:
                return
            if not self._closed.is_set():
                self.ready.emit(gen, phase, img, blur)
        self._thread = threading.Thread(target=work, daemon=True, name='contours')
        self._thread.start()

    def shutdown(self, timeout=3.0):
        """Wait for rendering to finish before Qt shuts down."""
        self._closed.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout)


def draw_art(painter, rect, art, *, position=.46):
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    scale = max(rect.width() / art.width(), rect.height() / art.height())
    width, height = rect.width() / scale, rect.height() / scale
    crop = QRectF((art.width() - width) * .5, (art.height() - height) * position, width, height)
    painter.drawPixmap(rect, art, crop)


class ArtFrame(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.art = QPixmap()

    def set_art(self, art):
        self.art = art
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 16, 16)
        p.setClipPath(path)
        if not self.art.isNull():
            draw_art(p, rect, self.art, position=.35)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0, QColor(32, 25, 53, 225 if self.art.isNull() else 15))
        gradient.setColorAt(.47, QColor(23, 18, 37, 235 if self.art.isNull() else 34))
        gradient.setColorAt(.78, QColor(18, 15, 31, 184))
        gradient.setColorAt(1, QColor('#151123'))
        p.fillPath(path, gradient)
        p.setClipping(False)
        p.setPen(QPen(QColor(190, 167, 226, 55), 1))
        p.drawPath(path)
        p.end()


class ContourBackground(QWidget):
    """Draw animated contours and glass behind registered panels."""

    PHASE_STEP = 0.35

    def __init__(self, parent=None):
        super().__init__(parent)
        self.glass = []
        self.art = QPixmap()
        self.radius = 14
        self._a = None
        self._b = None
        self._t = 0.0
        self._phase = 0.0
        self._gen = 0
        self._pending = False
        self._r = _Renderer()
        self._r.ready.connect(self._on_frame)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.animated = True
        self._timer.start(1000 // FPS)

    def set_animated(self, on):
        """Allow users to disable motion for accessibility or performance."""
        self.animated = bool(on)
        if self.animated:
            self._timer.start(1000 // FPS)
            if self._a is not None and self._b is None:
                self._request(self._phase + self.PHASE_STEP)
        else:
            self._timer.stop()
            if self._b is not None:
                self._a, self._b, self._t = self._b, None, 0.0
            self.update()

    def shutdown(self):
        self._timer.stop()
        self._r.shutdown()

    def add_glass(self, w):
        self.glass.append(w)

    def set_art(self, art):
        self.art = art
        self.update()

    def _request(self, phase):
        if self._pending or self.width() < 10:
            return
        self._pending = True
        self._r.request(self._gen, self.width(), self.height(), phase, self.devicePixelRatioF())

    def _on_frame(self, gen, phase, img, blur):
        self._pending = False
        if gen != self._gen:
            self._request(self._phase)
            return
        if self._a is None or not self.animated:
            self._a, self._phase = (img, blur), phase
            if self.animated:
                self._request(self._phase + self.PHASE_STEP)
        else:
            self._b, self._t = (img, blur), 0.0
        self.update()

    def resizeEvent(self, e):
        self._gen += 1
        self._b = None
        self._pending = False
        self._request(self._phase)
        super().resizeEvent(e)

    def _tick(self):
        win = self.window()
        if win.isMinimized() or not win.isVisible() or not self.art.isNull():
            return
        if self._b is None:
            return
        speed = 1.0 if win.isActiveWindow() else 0.25
        self._t += speed * (1000 / FPS) / PERIOD_MS
        if self._t >= 1.0:
            self._a, self._b, self._t = self._b, None, 0.0
            self._phase += self.PHASE_STEP
            self._request(self._phase + self.PHASE_STEP)
        self.update()

    def _draw_pair(self, p, idx, target):
        r = QRectF(self.rect())
        if self._a:
            p.drawImage(r, self._a[idx])
        if self._b and self._t > 0:
            p.setOpacity(self._t)
            p.drawImage(r, self._b[idx])
            p.setOpacity(1.0)

    def paintEvent(self, e):
        p = QPainter(self)
        if not self.art.isNull():
            rect = QRectF(self.rect())
            draw_art(p, rect, self.art)
            veil = QLinearGradient(rect.topLeft(), rect.bottomRight())
            veil.setColorAt(0, QColor(19, 14, 34, 216))
            veil.setColorAt(.6, QColor(17, 12, 30, 173))
            veil.setColorAt(1, QColor(13, 10, 24, 234))
            p.fillRect(rect, veil)
            p.end()
            return
        if self._a is None:
            p.fillRect(self.rect(), BG_BOTTOM)
            p.end()
            return
        self._draw_pair(p, 0, None)
        p.setRenderHint(QPainter.Antialiasing, True)
        for w in self.glass:
            if not w.isVisible():
                continue
            top_left = w.mapTo(self, QPoint(0, 0))
            rect = QRectF(top_left.x(), top_left.y(), w.width(), w.height())
            path = QPainterPath()
            path.addRoundedRect(rect, self.radius, self.radius)
            p.save()
            p.setClipPath(path)
            self._draw_pair(p, 1, rect)
            p.fillPath(path, GLASS_TINT)
            hl = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            hl.setColorAt(0, QColor(255, 255, 255, 14))
            hl.setColorAt(0.25, QColor(255, 255, 255, 0))
            p.fillPath(path, QBrush(hl))
            p.restore()
            p.setPen(QPen(GLASS_EDGE, 1))
            p.drawPath(path)
        p.end()
