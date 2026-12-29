"""Render layers and export chapters."""
import json
import shutil
import tempfile
from contextlib import closing
from math import cos, sin, tau
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PySide6.QtCore import QBuffer, QFile, QIODevice, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPageSize,
    QPainter,
    QPainterPath,
    QPdfWriter,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QGraphicsItem

from ely.core.studio_store import write_guard

from .book import W, height, legacy_page

BLACK = QColor("#15131a")
WHITE = QColor("#ffffff")
CENTER = Qt.AlignmentFlag.AlignCenter.value | Qt.TextFlag.TextWordWrap.value


def font(size, family="Adwaita Sans", bold=False):
    f = QFont(family)
    f.setPixelSize(int(size))
    f.setBold(bold)
    return f


def letters(q, area, text, style, size, minimum=11):
    for n in range(int(size), minimum-1, -1):
        style.setPixelSize(n)
        bounds = QFontMetricsF(style).boundingRect(area, CENTER, text)
        if bounds.width() <= area.width() and bounds.height() <= area.height():
            break
    q.setFont(style)
    q.drawText(area, CENTER, text)


def header(q, book, i):
    h = height(book)
    q.fillRect(0, 0, W, h, WHITE)
    q.setPen(BLACK)
    legacy = legacy_page(book)
    if book.get("show_title", legacy):
        q.setFont(font(38, "Alegreya", True))
        width = 830 if legacy else W-104
        q.drawText(52, 69, QFontMetricsF(q.font()).elidedText(book["title"], Qt.ElideRight, width))
    if not book.get("show_numbers", legacy):
        return
    q.setFont(font(22, bold=True))
    if legacy:
        q.drawText(QRectF(890, 24, 258, 61), Qt.AlignRight | Qt.AlignVCenter, f"{i+1:02d}   /   {len(book['pages']):02d}")
    q.setPen(QPen(BLACK, 2))
    q.drawLine(52, h-47, 1148, h-47)
    q.fillRect(536, h-59, 128, 29, WHITE)
    q.drawText(QRectF(536, h-65, 128, 36), Qt.AlignCenter, f"—  {i+1}  —")


class Layer(QGraphicsItem):
    def __init__(self, data, store, manga, notify=None):
        super().__init__()
        self.d = data
        self.notify = notify
        self.setPos(data["x"], data["y"])
        self.setTransformOriginPoint(self.rect().center())
        self.setRotation(data["angle"])
        self.setVisible(not data.get("hidden"))
        if notify:
            self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable)
        self.im = QImage(str(store.asset(data["src"]))) if data["src"] else QImage()
        if data["src"] and self.im.isNull():
            raise ValueError("Не удалось открыть " + data["src"])
        if manga and data["kind"] == "panel" and not self.im.isNull():
            original = self.im
            self.im = original.convertToFormat(QImage.Format_Grayscale8)
            if data.get("cutout") and original.hasAlphaChannel():
                self.im.setAlphaChannel(original.convertToFormat(QImage.Format_Alpha8))

    def rect(self):
        return QRectF(0, 0, self.d["w"], self.d["h"])

    def boundingRect(self):
        return self.rect().adjusted(-5, -5, 5, 5)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        x, y = round(self.x()), round(self.y())
        if (x, y) != (self.d["x"], self.d["y"]):
            self.notify(self.d, x, y)

    def paint(self, q, option, widget=None):
        q.save()
        q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        d, r = self.d, self.rect()
        w, h, k = r.width(), r.height(), d["kind"]
        q.setPen(QPen(BLACK, 4))
        q.setBrush(WHITE)
        if k in ("panel", "art"):
            edge = min(abs(d["skew"]), w*.41)
            a, b = (edge, 0) if d["skew"] > 0 else (0, edge)
            path = QPainterPath()
            path.addPolygon(QPolygonF([QPointF(a, 0), QPointF(w-b, 0), QPointF(w-a, h), QPointF(b, h)]))
            path.closeSubpath()
            q.save()
            q.setClipPath(path)
            if self.im.isNull():
                q.fillRect(r, QColor(240, 235, 242, 100 if d.get("cutout") else 255))
                q.setPen(QColor("#5c4562"))
                letters(q, r.adjusted(36, 24, -36, -24), d["shot"] or "Новый кадр", font(34), 34)
            else:
                iw, ih = self.im.width(), self.im.height()
                fit = min if d.get("cutout") else max
                scale = fit(w/iw, h/ih)*d["zoom"]
                dw, dh = iw*scale, ih*scale
                top = h-dh if d.get("cutout") else (h-dh)/2
                q.drawImage(QRectF((w-dw)/2+d["dx"], top+d["dy"], dw, dh), self.im)
            if d["effect"] == "tone":
                q.setPen(Qt.NoPen)
                q.setBrush(QColor(0, 0, 0, 61))
                for x in range(0, int(w), 10):
                    for y in range(0, int(h), 10):
                        q.drawEllipse(x, y + x % 20//2, 3, 3)
            if d["effect"] == "speed":
                q.setPen(QPen(BLACK, 2))
                for i in range(113):
                    t = tau*i/113
                    f = .27 + (i*31 % 23)/135
                    q.drawLine(QPointF(w*(.5+f*cos(t)), h*(.5+f*sin(t))),
                               QPointF(w*(.5+cos(t)), h*(.5+sin(t))))
            q.restore()
            if k == "panel" and not d.get("cutout"):
                q.setBrush(Qt.NoBrush)
                q.drawPath(path)
        else:
            area = r.adjusted(14, 9, -14, -9)
            if k == "bubble":
                up = d.get("up")
                oval = r.adjusted(0, h*.14, 0, 0) if up else r.adjusted(0, 0, 0, -h*.14)
                outline = QPainterPath()
                outline.addEllipse(oval)
                tail = QPainterPath()
                tail.addPolygon(QPolygonF([QPointF(w*.51, h*(.28 if up else .72)),
                                           QPointF(w*.7, h*(.29 if up else .71)),
                                           QPointF(w*d.get("tail", .8), 0 if up else h)]))
                tail.closeSubpath()
                q.drawPath(outline.united(tail))
                area = oval.adjusted(w*.115, h*.1, -w*.115, -h*.1)
            elif k == "caption":
                q.drawRect(r)
            elif k == "thought":
                q.drawEllipse(r.adjusted(0, 0, 0, -h*.18))
                q.drawEllipse(QPointF(w*.68, h*.85), 10., 10.)
                q.drawEllipse(QPointF(w*.73, h*.96), 5., 5.)
                area = r.adjusted(w*.14, h*.1, -w*.14, -h*.3)
            if k == "sfx":
                f = font(d["font"], "Advent Pro", True)
                f.setItalic(True)
                q.setPen(QPen(WHITE, 7))
                t = QPainterPath()
                t.addText(0, 0, f, d["text"])
                box = t.boundingRect()
                if not box.isEmpty():
                    q.translate(r.center())
                    factor = min(1., w/box.width(), h/box.height())
                    q.scale(factor, factor)
                    q.translate(-box.center())
                    q.setBrush(BLACK)
                    q.drawPath(t)
                    q.fillPath(t, BLACK)
            else:
                letters(q, area, d["text"], font(d["font"], d.get("family", "Adwaita Sans"), k == "caption"), d["font"])
        q.restore()
        if self.isSelected():
            q.setPen(QPen(QColor("#ee4688"), 4, Qt.DashLine))
            q.setBrush(Qt.NoBrush)
            q.drawRect(r)


def draw(q, store, book, index):
    header(q, book, index)
    for d in book["pages"][index]:
        if not d.get("hidden"):
            layer = Layer(d, store, book["style"] == "Манга")
            q.save()
            q.translate(layer.pos())
            q.translate(layer.rect().center())
            q.rotate(layer.rotation())
            q.translate(-layer.rect().center())
            layer.paint(q, None)
            q.restore()


def publish(store, book, path):
    ext = path.suffix.lower()
    if ext not in (".pdf", ".zip", ".png", ".webp", ".cbz"):
        raise ValueError("Неизвестный тип экспорта")
    pages = ext in (".png", ".webp")
    dest = path.with_suffix("") if pages else path
    if dest.parent.is_symlink() or dest.is_symlink():
        raise ValueError("Недопустимая ссылка в пути экспорта")
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".chapter-") as tmp:
        staged = Path(tmp) / ("pages" if pages else "chapter" + ext)
        _render(store, book, staged, ext)
        if pages:
            with write_guard(dest.parent):
                _install_pages(staged, dest)
        else:
            staged.replace(dest)
    return dest


def _install_pages(staged: Path, dest: Path) -> None:
    if dest.is_symlink():
        raise ValueError("Ссылка вместо папки вывода")
    if not dest.exists():
        staged.replace(dest)
        return
    if not dest.is_dir():
        raise ValueError("Файл вместо папки вывода")
    # Only replace the rendered pages. Other formats and user files may share this folder.
    backup = Path(tempfile.mkdtemp(dir=dest.parent, prefix=".previous-"))
    changed = []
    try:
        for page in sorted(staged.iterdir()):
            target = dest / page.name
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError("Недопустимый путь страницы")
            if target.exists():
                shutil.copy2(target, backup / target.name)
            page.replace(target)
            changed.append(target)
    except BaseException:
        # Leave the backups recoverable if the filesystem also refuses the rollback.
        for target in reversed(changed):
            old = backup / target.name
            if old.exists():
                old.replace(target)
            else:
                target.unlink(missing_ok=True)
        shutil.rmtree(backup)
        raise
    shutil.rmtree(backup)


def _render(store, book, path, ext):
    h = height(book)
    if ext == ".zip":
        with ZipFile(path, "w", ZIP_DEFLATED) as z:
            z.writestr("book.json", json.dumps(book, ensure_ascii=False))
            for im in store.asset("assets").glob("*"):
                if im.is_file() and not im.is_symlink():
                    z.write(im, "assets/" + im.name)
        return
    if ext == ".pdf":
        with closing(QFile(str(path))) as output:
            if not output.open(QIODevice.WriteOnly):
                raise OSError(output.errorString())
            device = QPdfWriter(output)
            device.setResolution(144)
            device.setPageSize(QPageSize(QSizeF(W/2, h/2), QPageSize.Point))
            device.setTitle(book["title"])
            q = QPainter(device)
            if not q.isActive():
                raise OSError("Не удалось открыть PDF для записи")
            try:
                for i in range(len(book["pages"])):
                    if i and not device.newPage():
                        raise OSError("Не удалось добавить страницу PDF")
                    q.setWindow(0, 0, W, h)
                    draw(q, store, book, i)
            finally:
                q.end()
            if not output.flush() or output.error() != QFile.NoError:
                raise OSError(output.errorString())
        return
    if ext != ".cbz":
        path.mkdir()
    archive = ZipFile(path, "w", ZIP_DEFLATED) if ext == ".cbz" else None
    try:
        for i in range(len(book["pages"])):
            im = QImage(W, h, QImage.Format_RGB32)
            q = QPainter(im)
            try:
                draw(q, store, book, i)
            finally:
                q.end()
            if archive:
                buf = QBuffer()
                buf.open(QBuffer.WriteOnly)
                if not im.save(buf, "PNG"):
                    raise OSError("Не удалось записать страницу")
                archive.writestr(f"{i+1:03d}.png", bytes(buf.data()))
            elif not im.save(str(path / f"{i+1:03d}{ext}"), quality=95):
                raise OSError("Не удалось записать " + ext)
    finally:
        if archive:
            archive.close()
