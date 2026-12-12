"""Ties it together: tray icon, drag watcher, radial widget, background jobs."""
from __future__ import annotations

import os
import sys
import traceback
import winreg
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, QRunnable, QSettings, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QColorDialog, QDialog, QFileDialog, QMenu, QMessageBox, QSystemTrayIcon

from core import formats
from core.converters import convert
from core.tools import run_tool
from core.util import ConvertError, Result
from .editor import CompressToDialog, ImageEditor, ResizeDialog
from .radial import RadialMenu
from .toast import Toast, open_url, reveal
from .watcher import DragWatcher

APP = "ConvertApp"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
EDITOR_TOOLS = {"crop", "annotate", "redact", "adjust"}
HELP = """<b>Drag any file</b> (from Explorer or the desktop) and, while still holding it:<br><br>
&nbsp;&nbsp;• press <b>Shift</b> → the <b>Convert</b> wheel (PDF → DOCX, PNG, …)<br>
&nbsp;&nbsp;• press <b>Ctrl</b> → the <b>Tools</b> wheel (compress, crop, resize, …)<br><br>
Move onto a segment and let go.  The result is saved in your Downloads folder.<br>
Press the other key while the wheel is open to switch wheels.  Drop in the middle to cancel.<br><br>
You can also right-click the tray icon → <i>Convert a file…</i> / <i>Tools for a file…</i>"""


def app_icon() -> QIcon:
    return QIcon(app_icon_pixmap(64))


def app_icon_pixmap(size: int = 64) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 64, size / 64)
    p.setPen(QColor(200, 200, 208))
    p.setBrush(QColor(250, 250, 251))
    p.drawEllipse(QRectF(3, 3, 58, 58))
    p.setBrush(QColor(10, 102, 230))
    p.setPen(Qt.NoPen)
    for i in range(6):
        p.drawPie(QRectF(10, 10, 44, 44), (90 - 30 - i * 60 + 6) * 16, 48 * 16)
    p.setBrush(QColor(250, 250, 251))
    p.drawEllipse(QRectF(22, 22, 20, 20))
    p.end()
    return pm


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class Job(QRunnable):
    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args
        self.signals = _Signals()

    def run(self):
        try:
            self.signals.done.emit(self.fn(*self.args))
        except ConvertError as e:
            self.signals.failed.emit(str(e))
        except Exception as e:  # unexpected: keep the app alive, show a short message
            traceback.print_exc()
            self.signals.failed.emit(f"{type(e).__name__}: {e}")


class Controller(QObject):
    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.settings = QSettings(APP, APP)
        self.pool = QThreadPool.globalInstance()
        self.jobs: set[Job] = set()

        self.radial = RadialMenu()
        self.radial.chosen.connect(self.on_chosen)
        self.toast = Toast()

        self.watcher = DragWatcher(self)
        self.watcher.any_app = self.settings.value("any_app", False, type=bool)
        self.watcher.widget_open = lambda: self.radial.isVisible() and not self.radial._closing
        self.watcher.trigger.connect(self.on_trigger)
        self.watcher.switch.connect(self.on_switch)
        self.watcher.released.connect(self.on_released)
        self.watcher.start()

        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip("Convert App — drag a file, then press Shift (convert) or Ctrl (tools)")
        self.tray.setContextMenu(self._menu())
        self.tray.activated.connect(lambda r: self.show_help() if r == QSystemTrayIcon.DoubleClick else None)
        self.tray.show()
        if not self.settings.value("welcomed", False, type=bool):
            self.settings.setValue("welcomed", True)
            QTimer.singleShot(800, lambda: self.toast.notify(
                "Convert App is running",
                "Drag a file and press Shift to convert it, or Ctrl for tools. It lives in the system tray.", ms=9000))

    # ------------------------------------------------------------ tray menu
    def _menu(self) -> QMenu:
        m = QMenu()
        m.addAction("Convert a file…", lambda: self.pick_file("convert"))
        m.addAction("Tools for a file…", lambda: self.pick_file("tools"))
        m.addSeparator()
        self.act_pause = QAction("Pause", m, checkable=True)
        self.act_pause.toggled.connect(lambda on: setattr(self.watcher, "enabled", not on))
        m.addAction(self.act_pause)
        act_any = QAction("Work with drags from any app", m, checkable=True, checked=self.watcher.any_app)
        act_any.toggled.connect(self.set_any_app)
        m.addAction(act_any)
        act_start = QAction("Start with Windows", m, checkable=True, checked=self.autostart_enabled())
        act_start.toggled.connect(self.set_autostart)
        m.addAction(act_start)
        m.addSeparator()
        m.addAction("How to use", self.show_help)
        m.addAction("Quit", self.app.quit)
        self._menu_ref = m
        return m

    def set_any_app(self, on: bool):
        self.watcher.any_app = on
        self.settings.setValue("any_app", on)

    def autostart_enabled(self) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, APP)
                return True
        except OSError:
            return False

    def set_autostart(self, on: bool):
        exe = Path(sys.executable)
        pyw = exe.with_name("pythonw.exe") if exe.name.lower() == "python.exe" else exe
        main = Path(__file__).resolve().parent.parent / "main.py"
        cmd = f'"{pyw}" "{main}"' if exe.suffix.lower() == ".exe" and "python" in exe.name.lower() else f'"{exe}"'
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, APP)
                except OSError:
                    pass

    def show_help(self):
        box = QMessageBox()
        box.setWindowTitle("Convert App")
        box.setWindowIcon(app_icon())
        box.setTextFormat(Qt.RichText)
        box.setText(HELP)
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        box.exec()

    def pick_file(self, mode: str):
        path, _ = QFileDialog.getOpenFileName(None, "Choose a file", str(Path.home() / "Desktop"))
        if path:
            pos = QGuiApplication.primaryScreen().availableGeometry().center()
            self.radial.popup(pos, mode, path)
            self.radial.activateWindow()

    # ------------------------------------------------------------ watcher events
    def on_trigger(self, mode: str, pos: QPoint):
        if self.radial.busy:
            return
        self.radial.popup(pos, mode)

    def on_switch(self, mode: str):
        if not self.radial.busy and self.radial.mode != mode:
            self.radial.set_mode(mode)

    def on_released(self):
        # Give the drop event (delivered separately by Windows) a moment to arrive.
        QTimer.singleShot(350, self._close_if_idle)

    def _close_if_idle(self):
        if self.radial.isVisible() and self.radial.state == "idle" and not self.radial.isActiveWindow():
            self.radial.dismiss()

    # ------------------------------------------------------------ actions
    def on_chosen(self, mode: str, option: str, path: str):
        if mode == "convert":
            self.radial.show_busy(f"Converting to {formats.label(option)}…")
            self._run(convert, path, option)
            return
        params: dict = {}
        if option in EDITOR_TOOLS or option in ("resize", "compress_to", "background"):
            self.radial.dismiss()
            QTimer.singleShot(60, lambda: self._interactive(option, path))
            return
        label = next((t.label for t in formats.TOOLS_INNER + formats.TOOLS_OUTER if t.id == option), option)
        self.radial.show_busy(label.replace("\n", " ").title() + "…")
        self._run(run_tool, path, option, params)

    def _interactive(self, tool: str, path: str):
        try:
            if tool in EDITOR_TOOLS:
                dlg = ImageEditor(path, tool)
                if dlg.exec() != QDialog.Accepted or dlg.result_image is None:
                    return
                params = {"image": dlg.result_image}
            elif tool == "resize":
                dlg = ResizeDialog(path)
                if dlg.exec() != QDialog.Accepted:
                    return
                params = dlg.params()
            elif tool == "compress_to":
                dlg = CompressToDialog(path)
                if dlg.exec() != QDialog.Accepted:
                    return
                params = dlg.params()
            else:  # background
                c = QColorDialog.getColor(Qt.white, None, "Background colour")
                if not c.isValid():
                    return
                params = {"color": (c.red(), c.green(), c.blue())}
        except Exception as e:
            self.on_failed(f"Couldn't open the file: {e}", radial=False)
            return
        self._run(run_tool, path, tool, params, radial=False)

    def _run(self, fn, *args, radial: bool = True):
        job = Job(fn, *args)
        self.jobs.add(job)
        job.signals.done.connect(lambda res, j=job: (self.jobs.discard(j), self.on_done(res, radial)))
        job.signals.failed.connect(lambda msg, j=job: (self.jobs.discard(j), self.on_failed(msg, radial)))
        self.pool.start(job)

    def on_done(self, res: Result, radial: bool = True):
        if res.text:
            QGuiApplication.clipboard().setText(res.text)
        if radial and self.radial.isVisible():
            self.radial.show_result(True, "Done")
        actions = []
        if res.paths:
            first = res.paths[0]
            actions.append(("Show in folder", lambda p=first: reveal(p)))
            if first.is_file():
                actions.append(("Open", lambda p=first: os.startfile(p)))
            title = f"Saved {first.name}" + (f"  (+{len(res.paths) - 1} more)" if len(res.paths) > 1 else "")
        else:
            title = "Copied to clipboard"
        body = res.message
        if res.text:
            preview = res.text if len(res.text) < 220 else res.text[:220] + "…"
            body = (body + "\n\n" if body and res.paths else "") + preview
            if res.text.startswith(("http://", "https://")):
                actions.insert(0, ("Open link", lambda t=res.text.split()[0]: open_url(t)))
        self.toast.notify(title, body, actions)

    def on_failed(self, msg: str, radial: bool = True):
        if radial and self.radial.isVisible():
            self.radial.show_result(False, "Failed")
        self.toast.notify("That didn't work", msg, ok=False, ms=9000)
