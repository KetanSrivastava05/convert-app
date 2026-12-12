"""The floating radial widget.

It pops up under the cursor while a file is being dragged.  Windows delivers
the dragged file to it (it is a normal drop target), the rings fill in with
the options for that file, and releasing over a segment picks that option.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal)
from PySide6.QtGui import (QBrush, QColor, QCursor, QFontMetrics, QGuiApplication, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QRadialGradient)
from PySide6.QtWidgets import QWidget

from core import formats
from .qtutil import icon_font, thumbnail, ui_font

# ---- geometry (logical px, before screen scaling) ----
WIN = 640
C = WIN / 2
R_CONT = 292            # white container disc
OUTER = (180, 282)      # outer ring radii
INNER = (98, 172)       # inner ring radii
CENTER_R = 90
GAP = 8                 # gap between tiles
CORNER = 16             # tile corner radius

# ---- colours ----
COL_CONT = QColor(250, 250, 251, 246)
COL_CONT_EDGE = QColor(214, 214, 220)
COL_TILE = QColor(240, 240, 243)
COL_TILE_EDGE = QColor(222, 222, 228)
COL_TILE_HOVER = QColor(255, 255, 255)
COL_ACCENT = QColor(10, 102, 230)
COL_TEXT = QColor(84, 84, 92)
COL_TEXT_OFF = QColor(192, 192, 198)


@dataclass
class Seg:
    id: str
    label: str
    glyph: str = ""
    enabled: bool = True
    path: QPainterPath | None = None
    center: QPointF | None = None


def _pt(r: float, deg: float) -> QPointF:
    """Point at radius r, angle deg measured clockwise from 12 o'clock."""
    a = math.radians(deg)
    return QPointF(C + r * math.sin(a), C - r * math.cos(a))


def _tile_path(r0: float, r1: float, a0: float, a1: float) -> QPainterPath:
    """Annular sector with a constant-width gap and rounded corners."""
    c = CORNER
    ri, ro = r0 + c, r1 - c
    di = math.degrees((GAP / 2 + c) / ri)
    do = math.degrees((GAP / 2 + c) / ro)
    p = QPainterPath()
    steps = 24
    p.moveTo(_pt(ro, a0 + do))
    for i in range(1, steps + 1):
        p.lineTo(_pt(ro, a0 + do + (a1 - a0 - 2 * do) * i / steps))
    for i in range(steps + 1):
        p.lineTo(_pt(ri, a1 - di - (a1 - a0 - 2 * di) * i / steps))
    p.closeSubpath()
    st = QPainterPathStroker()
    st.setWidth(2 * c)
    st.setJoinStyle(Qt.RoundJoin)
    return p.united(st.createStroke(p)).simplified()


class RadialMenu(QWidget):
    chosen = Signal(str, str, str)      # mode, option id, file path
    dismissed = Signal()

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.mode = "convert"
        self.path: str | None = None
        self.inner: list[Seg] = []
        self.outer: list[Seg] = []
        self.hover: Seg | None = None
        self.state = "idle"          # idle | busy | done | error
        self.status = ""
        self.scale = 1.0
        self._thumb = None
        self._spin = 0
        self._progress = 0.0
        self._closing = False

        self._anim = QVariantAnimation(self, duration=200, easingCurve=QEasingCurve.OutBack)
        self._anim.valueChanged.connect(self._on_anim)
        self._anim.finished.connect(self._anim_done)
        self._spinner = QTimer(self, interval=16, timeout=self._tick)
        self.resize(WIN, WIN)
        self.winId()  # create the native window now so Windows registers it as a drop target

    # ------------------------------------------------------------ public API
    @property
    def busy(self) -> bool:
        return self.state == "busy"

    def popup(self, global_pos: QPoint, mode: str, path: str | None = None):
        screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        self.scale = min(1.0, avail.height() * 0.86 / WIN)
        side = int(WIN * self.scale)
        self.resize(side, side)
        x = min(max(global_pos.x() - side // 2, avail.left()), avail.right() - side)
        y = min(max(global_pos.y() - side // 2, avail.top()), avail.bottom() - side)
        self.move(x, y)
        self.state, self.status, self.hover = "idle", "", None
        self.path = None
        self._thumb = None
        self.set_mode(mode)
        if path:
            self.set_file(path)
        self._closing = False
        if not self.isVisible():
            self._progress = 0.0
            self.setWindowOpacity(0.0)
            self.show()
            self.raise_()
            self._animate(0.0, 1.0, QEasingCurve.OutBack, 220)
        self.update()

    def set_mode(self, mode: str):
        self.mode = mode
        self._build()
        self.update()

    def set_file(self, path: str):
        if path == self.path:
            return
        self.path = path
        self._thumb = thumbnail(path, QSize(92, 116))
        self._build()
        self.update()

    def show_busy(self, text="Working…"):
        self.state, self.status = "busy", text
        self.hover = None
        self._spinner.start()
        self.update()

    def show_result(self, ok: bool, text: str):
        self._spinner.stop()
        self.state, self.status = ("done" if ok else "error"), text
        self.update()
        QTimer.singleShot(900 if ok else 2600, self.dismiss)

    def dismiss(self):
        if not self.isVisible() or self._closing:
            return
        self._closing = True
        self._spinner.stop()
        self._animate(self._progress, 0.0, QEasingCurve.InCubic, 140)

    # ------------------------------------------------------------ building
    def _build(self):
        p = self.path
        if self.mode == "tools":
            inner = [Seg(t.id, t.label, t.glyph, p is None or formats.tool_enabled(t.id, p)) for t in formats.TOOLS_INNER]
            outer = [Seg(t.id, t.label, t.glyph, p is None or formats.tool_enabled(t.id, p)) for t in formats.TOOLS_OUTER]
        else:
            if p:
                i, o = formats.convert_targets(p)
            else:  # placeholder rings until Windows hands us the file
                i, o = ["", "", ""], ["", "", "", "", "", ""]
            inner = [Seg(t, formats.label(t) if t else "", "", bool(t)) for t in i]
            outer = [Seg(t, formats.label(t) if t else "", "", bool(t)) for t in o]
        for ring, (r0, r1) in ((inner, INNER), (outer, OUTER)):
            n = len(ring)
            for k, s in enumerate(ring):
                mid = k * 360 / n
                if n == 1:
                    s.path = QPainterPath()
                    s.path.addEllipse(QPointF(C, C), r1, r1)
                    hole = QPainterPath()
                    hole.addEllipse(QPointF(C, C), r0, r0)
                    s.path = s.path.subtracted(hole)
                else:
                    s.path = _tile_path(r0, r1, mid - 180 / n, mid + 180 / n)
                s.center = _pt((r0 + r1) / 2, mid) if n > 1 else _pt((r0 + r1) / 2, 0)
        self.inner, self.outer = inner, outer
        self.hover = None

    def _seg_at(self, pos: QPointF) -> Seg | None:
        x, y = pos.x() / self.scale, pos.y() / self.scale
        for s in self.inner + self.outer:
            if s.path is not None and s.path.contains(QPointF(x, y)):
                return s
        return None

    def _set_hover(self, pos: QPointF):
        if self.busy or self.state in ("done", "error"):
            return
        s = self._seg_at(pos)
        s = s if (s and s.enabled) else None
        if s is not self.hover:
            self.hover = s
            self.update()

    # ------------------------------------------------------------ drag & drop
    @staticmethod
    def _local_file(event) -> str | None:
        md = event.mimeData()
        if md.hasUrls():
            for url in md.urls():
                if url.isLocalFile() and Path(url.toLocalFile()).is_file():
                    return url.toLocalFile()
        return None

    def dragEnterEvent(self, e):
        f = self._local_file(e)
        if f and not self.busy:
            self.set_file(f)
            e.setDropAction(Qt.CopyAction)   # never let Explorer treat this as a move
            e.accept()
            self._set_hover(e.position())
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self._set_hover(e.position())
        e.setDropAction(Qt.CopyAction)
        e.accept()

    def dragLeaveEvent(self, e):
        self.hover = None
        self.update()

    def dropEvent(self, e):
        f = self._local_file(e)
        seg = self._seg_at(e.position())
        e.setDropAction(Qt.CopyAction)
        e.accept()
        if f and seg and seg.enabled and seg.id:
            self.set_file(f)
            self.hover = seg
            self.chosen.emit(self.mode, seg.id, f)
        else:
            self.dismiss()
            self.dismissed.emit()

    # ------------------------------------------------------------ mouse (click mode)
    def mouseMoveEvent(self, e):
        self._set_hover(e.position())

    def mousePressEvent(self, e):
        if self.busy:
            return
        seg = self._seg_at(e.position())
        if seg and seg.enabled and seg.id and self.path:
            self.chosen.emit(self.mode, seg.id, self.path)
        else:
            x, y = e.position().x() / self.scale - C, e.position().y() / self.scale - C
            if math.hypot(x, y) > R_CONT or math.hypot(x, y) < CENTER_R:
                self.dismiss()
                self.dismissed.emit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.dismiss()
            self.dismissed.emit()

    def leaveEvent(self, e):
        if not self.busy and self.hover:
            self.hover = None
            self.update()

    # ------------------------------------------------------------ animation
    def _animate(self, a, b, curve, ms):
        self._anim.stop()
        self._anim.setStartValue(float(a))
        self._anim.setEndValue(float(b))
        self._anim.setEasingCurve(curve)
        self._anim.setDuration(ms)
        self._anim.start()

    def _on_anim(self, v):
        self._progress = float(v)
        self.setWindowOpacity(max(0.0, min(1.0, self._progress)))
        self.update()

    def _anim_done(self):
        if self._closing:
            self.hide()
            self._closing = False
            self.state = "idle"
            self.path = None

    def _tick(self):
        self._spin = (self._spin + 6) % 360
        self.update()

    # ------------------------------------------------------------ painting
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        p.scale(self.scale, self.scale)
        z = 0.86 + 0.14 * self._progress
        p.translate(C, C)
        p.scale(z, z)
        p.translate(-C, -C)

        # soft shadow + container
        g = QRadialGradient(QPointF(C, C + 6), R_CONT + 26)
        g.setColorAt(R_CONT / (R_CONT + 26) - 0.02, QColor(0, 0, 0, 70))
        g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(C, C + 6), R_CONT + 26, R_CONT + 26)
        p.setBrush(COL_CONT)
        p.setPen(QPen(COL_CONT_EDGE, 1))
        p.drawEllipse(QPointF(C, C), R_CONT, R_CONT)

        for s in self.outer + self.inner:
            self._paint_tile(p, s)

        self._paint_center(p)
        p.end()

    def _paint_tile(self, p: QPainter, s: Seg):
        hovered = s is self.hover
        p.setBrush(COL_TILE_HOVER if hovered else COL_TILE)
        p.setPen(QPen(COL_ACCENT, 2) if hovered else QPen(COL_TILE_EDGE, 1))
        p.drawPath(s.path)
        if not s.label:
            return
        color = COL_ACCENT if hovered else (COL_TEXT if s.enabled else COL_TEXT_OFF)
        lines = s.label.split("\n")
        font = ui_font(12.5, spacing=0.9)
        fm = QFontMetrics(font)
        lh = fm.height()
        icon_h = 22 if s.glyph else 0
        total = icon_h + lh * len(lines)
        y = s.center.y() - total / 2
        p.setPen(color)
        if s.glyph:
            p.setFont(icon_font(17))
            p.drawText(QRectF(s.center.x() - 40, y, 80, icon_h), Qt.AlignCenter, s.glyph)
            y += icon_h + 1
        p.setFont(font if s.glyph else ui_font(15, spacing=1.2))
        if not s.glyph:
            lh = QFontMetrics(ui_font(15, spacing=1.2)).height()
            y = s.center.y() - lh * len(lines) / 2
        for line in lines:
            p.drawText(QRectF(s.center.x() - 75, y, 150, lh), Qt.AlignCenter, line)
            y += lh

    def _paint_center(self, p: QPainter):
        # thumbnail card
        if self._thumb is not None and not self._thumb.isNull():
            pm = self._thumb.scaled(QSize(92, 116), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            r = QRectF(C - w / 2, C - h / 2 - 8, w, h)
            p.setPen(Qt.NoPen)
            for i, a in enumerate((26, 16, 8)):
                p.setBrush(QColor(0, 0, 0, a))
                d = 2 + i * 2
                p.drawRoundedRect(r.adjusted(-d / 2, -d / 2 + 2, d / 2, d / 2 + 3), 6, 6)
            clip = QPainterPath()
            clip.addRoundedRect(r, 5, 5)
            p.save()
            p.setClipPath(clip)
            p.fillRect(r, Qt.white)
            p.drawPixmap(r, pm, QRectF(pm.rect()))
            p.restore()
            p.setPen(QPen(QColor(0, 0, 0, 30), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, 5, 5)
            name_y = r.bottom() + 10
        else:
            p.setPen(QPen(QColor(180, 180, 188), 1.5, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(C, C), 54, 54)
            p.setPen(COL_TEXT_OFF)
            p.setFont(ui_font(12, spacing=0.8))
            p.drawText(QRectF(C - 60, C - 10, 120, 20), Qt.AlignCenter,
                       "DROP HERE" if self.mode == "convert" else "DROP HERE")
            name_y = None

        # overlay for busy / done / error
        if self.state in ("busy", "done", "error"):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 215))
            p.drawEllipse(QPointF(C, C - 8), 40, 40)
            if self.state == "busy":
                p.setPen(QPen(COL_ACCENT, 4, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(QRectF(C - 22, C - 30, 44, 44), -self._spin * 16, 100 * 16)
            else:
                ok = self.state == "done"
                p.setPen(QPen(QColor(30, 160, 80) if ok else QColor(215, 50, 50), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                path = QPainterPath()
                if ok:
                    path.moveTo(C - 15, C - 8)
                    path.lineTo(C - 4, C + 3)
                    path.lineTo(C + 17, C - 20)
                else:
                    path.moveTo(C - 13, C - 21)
                    path.lineTo(C + 13, C + 5)
                    path.moveTo(C + 13, C - 21)
                    path.lineTo(C - 13, C + 5)
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)

        # file-name pill (or status text)
        text = self.status if self.state != "idle" and self.status else (Path(self.path).name if self.path else "")
        if text and name_y is not None:
            font = ui_font(13)
            fm = QFontMetrics(font)
            maxw = 230 if self.state == "idle" else 300
            text = fm.elidedText(text, Qt.ElideMiddle, maxw)
            w = fm.horizontalAdvance(text)
            pill = QRectF(C - w / 2 - 8, name_y, w + 16, fm.height() + 6)
            bg = {"error": QColor(215, 50, 50), "done": QColor(30, 150, 75)}.get(self.state, COL_ACCENT)
            p.setPen(Qt.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(pill, 6, 6)
            p.setPen(Qt.white)
            p.setFont(font)
            p.drawText(pill, Qt.AlignCenter, text)
