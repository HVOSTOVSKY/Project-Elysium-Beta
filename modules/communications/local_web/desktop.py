"""Show Eliza in a transparent desktop window above other applications."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import weakref
from functools import partial
from pathlib import Path
from typing import cast

from PySide6.QtCore import (
    ClassInfo,
    QEvent,
    QObject,
    QPoint,
    QSettings,
    Qt,
    QTimer,
    QUrl,
    Slot,
)
from PySide6.QtDBus import QDBusConnection, QDBusInterface
from PySide6.QtGui import QAction, QColor, QGuiApplication, QIcon, QRegion
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMenu

from ely.paths import profile_home

GRIP = 24
BUS_NAME, BUS_PATH = "org.elysium.PublicAvatar", "/Avatar"
KWIN_NAME = "elysium-eliza"

KWIN_SCRIPT = """
function report() {
  var out = [], list = workspace.stackingOrder;
  for (var i = 0; i < list.length; i++) {
    var w = list[i];
    if (!w.normalWindow || w.minimized) continue;
    if (!(w.onAllDesktops || (w.desktops || []).indexOf(workspace.currentDesktop) >= 0)) continue;
    var g = w.frameGeometry;
    out.push({id: String(w.internalId), x: g.x, y: g.y, w: g.width, h: g.height,
              active: w === workspace.activeWindow, full: w.fullScreen,
              title: String(w.caption).slice(0, 80), cls: String(w.resourceClass)});
  }
  var c = workspace.cursorPos;
  callDBus("__NAME__", "__PATH__", "__NAME__", "Report",
           JSON.stringify({windows: out, cursor: {x: c.x, y: c.y}}));
}
var timer = new QTimer();
timer.interval = 120;
timer.timeout.connect(report);
timer.start();
report();
""".replace("__NAME__", BUS_NAME).replace("__PATH__", BUS_PATH)

class InputShape:

    def __init__(self) -> None:
        import ctypes
        import ctypes.util

        class Rect(ctypes.Structure):
            _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short),
                        ("width", ctypes.c_ushort), ("height", ctypes.c_ushort)]
        self.ctypes, self.Rect = ctypes, Rect
        x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        self.xext = ctypes.CDLL(ctypes.util.find_library("Xext") or "libXext.so.6")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.xext.XShapeCombineRectangles.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        self.x11 = x11
        self.dpy = x11.XOpenDisplay(None)
        if not self.dpy:
            raise OSError("X11 недоступен")
        weakref.finalize(self, x11.XCloseDisplay, self.dpy)

    def set(self, window: int, rects: list[tuple[int, int, int, int]]) -> None:
        arr = (self.Rect * max(1, len(rects)))(*[self.Rect(*r) for r in rects])

        self.xext.XShapeCombineRectangles(self.dpy, window, 2, 0, 0, arr, len(rects), 0, 0)
        self.x11.XFlush(self.dpy)

@ClassInfo({"D-Bus Interface": BUS_NAME})  # type: ignore[call-arg]
class Sight(QObject):  # type: ignore[operator]
    """Receive desktop observations from the KWin script."""

    def __init__(self, window: Window) -> None:
        super().__init__(window)
        self.window = window
        self.last = ""

    @Slot(str)
    def Report(self, text: str) -> None:              # noqa: N802 - D-Bus fixes the method name
        self.last = text

def kwin_load(path: Path) -> bool:
    """Remove any orphaned KWin script before installing and starting its replacement."""
    kwin = QDBusInterface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting",
                          QDBusConnection.sessionBus())
    if not kwin.isValid():
        return False
    path.write_text(KWIN_SCRIPT, encoding="utf-8")
    kwin.call("unloadScript", KWIN_NAME)
    got = kwin.call("loadScript", str(path), KWIN_NAME)
    kwin.call("start")
    return bool(got.arguments()) and int(got.arguments()[0]) >= 0

def kwin_unload() -> None:
    kwin = QDBusInterface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting",
                          QDBusConnection.sessionBus())
    if kwin.isValid():
        kwin.call("unloadScript", KWIN_NAME)
SIZES = {"маленькая": (200, 290), "средняя": (270, 390), "большая": (360, 520)}

class Grip(QObject):

    def __init__(self, window: Window) -> None:
        super().__init__(window)
        self.window = window

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonPress \
                and event.button() == Qt.MouseButton.LeftButton \
                and event.position().y() <= GRIP:
            handle = self.window.windowHandle()
            if handle is not None and handle.startSystemMove():
                return True
        if event.type() == QEvent.Type.MouseButtonRelease:
            self.window.remember()
        return False

def _allow_microphone(origin: QUrl, port: int, feature: object) -> bool:
    return (origin.scheme() == "http" and origin.host() == "127.0.0.1"
            and origin.port(80) == port and getattr(feature, "name", "") == "MediaAudioCapture")

class Page(QWebEnginePage):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.port = parent.port

        if hasattr(self, "permissionRequested"):
            self.permissionRequested.connect(self._permission)
        else:
            self.featurePermissionRequested.connect(self._feature)

    def _permission(self, permission) -> None:
        if _allow_microphone(permission.origin(), self.port, permission.permissionType()):
            permission.grant()
        else:
            permission.deny()

    def _feature(self, origin, feature) -> None:
        ok = _allow_microphone(origin, self.port, feature)
        self.setFeaturePermission(
            origin, feature,
            QWebEnginePage.PermissionPolicy.PermissionGrantedByUser if ok
            else QWebEnginePage.PermissionPolicy.PermissionDeniedByUser)

    def javaScriptConsoleMessage(self, level, message, line, source) -> None:
        print(f"страница: {message} ({source}:{line})", file=sys.stderr,
              flush=True)

def _coordinate(value: object) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and -(2**31) <= value < 2**31)

def _hitbox(raw: object) -> tuple[int, int, int, int]:
    empty = (0, 0, 1, 1)
    if not isinstance(raw, str):
        return empty
    try:
        values = json.loads(raw)
    except (ValueError, RecursionError):
        return empty
    if not isinstance(values, list) or len(values) != 4 or not all(map(_coordinate, values)):
        return empty
    x, y, w, h = map(int, values)
    if not (-32768 <= x <= 32767 and -32768 <= y <= 32767 and 2 <= w <= 65535 and 2 <= h <= 65535):
        return empty
    return x, y, w, h

class Window(QWebEngineView):
    def __init__(self, port: int, mode: str = "window") -> None:
        super().__init__()
        self.port, self.mode = port, mode
        self.store = QSettings("elysium", "desktop-avatar")
        self.setWindowTitle("Элиза")

        icon = Path(__file__).resolve().parent / "static" / "eliza-face.png"
        if icon.is_file():
            self.setWindowIcon(QIcon(str(icon)))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.on_top = cast(bool, self.store.value("on_top", True, type=bool))
        self._flags()
        page = Page(self)
        page.setBackgroundColor(QColor(0, 0, 0, 0))
        self.setPage(page)
        settings = self.settings()
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.grip = Grip(self)
        floor = 0
        if mode == "body":

            screen = QGuiApplication.primaryScreen()
            full, free = screen.geometry(), screen.availableGeometry()
            floor = max(0, full.bottom() - free.bottom())
            self.setGeometry(full)

            try:
                self.input_shape: InputShape | None = InputShape()
            except OSError as fault:
                print(f"XShape недоступен ({fault}) — маска Qt", file=sys.stderr)
                self.input_shape = None
                self.setMask(QRegion(0, 0, 1, 1))
            self.shape_last: tuple = ()
            self._set_hitbox(None)
            self.mask_timer = QTimer(self)
            self.mask_timer.timeout.connect(self._ask_hitbox)
            self.mask_timer.start(100)
            self.origin = full.topLeft()
            self._eyes()
        else:
            w, h = SIZES["средняя"]
            self.resize(cast(int, self.store.value("w", w, type=int)),
                        cast(int, self.store.value("h", h, type=int)))
            pos = self.store.value("pos")
            if isinstance(pos, QPoint):
                self.move(pos)
            else:
                area = QGuiApplication.primaryScreen().availableGeometry()
                self.move(area.right() - self.width() - 24,
                          area.bottom() - self.height() - 24)
            self.loadFinished.connect(self._hook_grip)
        self.load(QUrl(f"http://127.0.0.1:{port}/avatar?desktop=1&mode={mode}&floor={floor}"))

    def _eyes(self) -> None:
        """Read window and pointer information from KWIN_SCRIPT when KWin is available."""
        self.sight = Sight(self)
        bus = QDBusConnection.sessionBus()
        if not (bus.registerService(BUS_NAME) and bus.registerObject(
                BUS_PATH, self.sight, QDBusConnection.RegisterOption.ExportAllSlots)):
            print("D-Bus: имя занято или шины нет — без окон и курсора", file=sys.stderr)
            return
        path = profile_home() / "avatar" / "kwin-eliza.js"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not kwin_load(path):
            print("KWin не взял скрипт — без окон и курсора", file=sys.stderr)
            return
        self.sent = ""
        self.world_timer = QTimer(self)
        self.world_timer.timeout.connect(self._send_world)
        self.world_timer.start(120)

    def _send_world(self) -> None:
        text = self.sight.last
        if not text or text == self.sent:
            return
        try:
            data = json.loads(text)
            if not isinstance(data, dict) or not isinstance(data.get("windows"), list):
                return
            cursor = data.get("cursor")
            if not isinstance(cursor, dict):
                return
            ox, oy = self.origin.x(), self.origin.y()
            for item in [*data["windows"], cursor]:
                if not isinstance(item, dict):
                    return
                keys = ("x", "y") if item is cursor else ("x", "y", "w", "h")
                if any(not _coordinate(item.get(key)) for key in keys):
                    return
                item["x"] -= ox
                item["y"] -= oy
            payload = json.dumps(data, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            return
        self.page().runJavaScript(
            f"window.ElyAvatar && ElyAvatar.world && ElyAvatar.world({payload})")
        self.sent = text

    def _ask_hitbox(self) -> None:
        self.page().runJavaScript(
            "window.ElyAvatar && ElyAvatar.hitbox ? "
            "JSON.stringify(ElyAvatar.hitbox()) : ''", 0, self._set_hitbox)

    def _set_hitbox(self, raw) -> None:

        x, y, w, h = _hitbox(raw)
        if self.input_shape is not None:
            window = int(self.winId())
            rect = (x, y, w, h) if w >= 2 and h >= 2 else ()
            if (window, rect) != self.shape_last:
                self.input_shape.set(window, [rect] if rect else [])
                self.shape_last = (window, rect)
            return
        if w < 2 or h < 2:
            x, y, w, h = 0, 0, 1, 1
        region = QRegion(x, y, w, h)
        if region != self.mask():
            self.setMask(region)

    def _flags(self) -> None:
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                 | Qt.WindowType.NoDropShadowWindowHint)
        if self.on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)

    def _hook_grip(self, _ok: bool) -> None:
        proxy = self.focusProxy()
        if proxy is not None:
            proxy.installEventFilter(self.grip)

    def remember(self) -> None:
        if self.mode == "body":
            return
        self.store.setValue("pos", self.pos())
        self.store.setValue("w", self.width())
        self.store.setValue("h", self.height())

    def _menu(self, at: QPoint) -> None:
        menu = QMenu(self)
        top = QAction("Поверх всех окон", menu, checkable=True)
        top.setChecked(self.on_top)
        top.toggled.connect(self._toggle_top)
        menu.addAction(top)
        if self.mode != "body":
            size = menu.addMenu("Размер")
            for name, (w, h) in SIZES.items():
                size.addAction(name, partial(self._resize, w, h))
        menu.addSeparator()
        menu.addAction("Открыть панель", self._open_panel)
        menu.addAction("Убрать с рабочего стола", self._turn_off)
        menu.exec(self.mapToGlobal(at))

    def _resize(self, w: int, h: int) -> None:
        self.resize(w, h)
        self.remember()

    def _toggle_top(self, on: bool) -> None:
        self.on_top = on
        self.store.setValue("on_top", on)
        self._flags()
        self.show()

    def _open_panel(self) -> None:
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(f"http://127.0.0.1:{self.port}/"))

    def _turn_off(self) -> None:

        self.remember()
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/avatar/settings",
            data=json.dumps({"desktop": False}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(request, timeout=5).read()
        except OSError as error:
            print(f"панель не ответила: {error}", file=sys.stderr, flush=True)
            QApplication.quit()

    def closeEvent(self, event) -> None:
        self.remember()
        super().closeEvent(event)

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--mode", choices=("window", "body"), default="window")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Элиза")
    app.setQuitOnLastWindowClosed(True)
    window = Window(args.port, args.mode)
    window.show()
    app.aboutToQuit.connect(kwin_unload)

    import signal
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    tick = QTimer()
    tick.start(500)
    tick.timeout.connect(lambda: None)
    return app.exec()

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    raise SystemExit(main())
