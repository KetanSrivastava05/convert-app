"""Dialogs for the tools that need input: crop, annotate, redact, adjust, resize, compress-to."""
from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QInputDialog,
                               QLabel, QPushButton, QSlider, QSpinBox, QVBoxLayout, QWidget)

from .qtutil import pil_to_qimage, qimage_to_pil

STYLE = """
QDialog { background: #f7f7f9; }
QLabel { color: #3b3b42; font-size: 13px; }
QPushButton { background: #ffffff; border: 1px solid #d6d6dc; border-radius: 8px; padding: 7px 16px;
              color: #2b2b30; font-size: 13px; }
QPushButton:hover { background: #f0f4ff; border-color: #a8c1f0; }
QPushButton:checked { background: #e3ecff; border-color: #0a66e6; color: #0a4fb3; }
QPushButton#primary { background: #0a66e6; border-color: #0a66e6; color: white; font-weight: 600; }
QPushButton#primary:hover { background: #0857c4; }
QPushButton#swatch { padding: 0; min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px;
                     border-radius: 11px; }
QSpinBox, QComboBox { background: white; border: 1px solid #d6d6dc; border-radius: 6px; padding: 4px 8px;
                      font-size: 13px; min-height: 22px; }
QSlider::groove:horizontal { height: 4px; background: #dcdce2; border-radius: 2px; }
QSlider::handle:horizontal { background: #0a66e6; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }
"""


def _buttons(dialog: QDialog, ok_text="Save") -> QHBoxLayout:
    row = QHBoxLayout()
    row.addStretch()
    cancel = QPushButton("Cancel")
    cancel.clicked.connect(dialog.reject)
    ok = QPushButton(ok_text)
    ok.setObjectName("primary")
    ok.setDefault(True)
    ok.clicked.connect(dialog.accept)
    row.addWidget(cancel)
    row.addWidget(ok)
    return row


def _prep(dialog: QDialog, title: str):
    dialog.setWindowTitle(title)
    dialog.setStyleSheet(STYLE)
    dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)


# ====================================================================== canvas
class Canvas(QWidget):
    """Shows an image scaled to fit and reports mouse positions in image pixels."""
    changed = Signal()

    def __init__(self, qimage: QImage, mode: str):
        super().__init__()
        self.base = qimage
        self.mode = mode
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)
        self.crop: QRectF | None = None
        self.redactions: list[QRectF] = []
        self.shapes: list[dict] = []
        self.preview: QImage | None = None   # adjust / redact preview
        self.tool = "pen"
        self.color = QColor(235, 59, 59)
        self.width_px = 6
        self._drag_start: QPointF | None = None
        self._cur: dict | None = None
        self._rect: QRectF | None = None
        self.setCursor(Qt.CrossCursor if mode != "adjust" else Qt.ArrowCursor)

    def sizeHint(self):
        s = self.base.size()
        s.scale(QSize(1100, 720), Qt.KeepAspectRatio)
        return s.expandedTo(QSize(480, 320)) if s.width() < 480 else s

    # geometry
    def _view(self) -> tuple[QRectF, float]:
        iw, ih = self.base.width(), self.base.height()
        s = min(self.width() / iw, self.height() / ih)
        w, h = iw * s, ih * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), s

    def to_img(self, p: QPointF) -> QPointF:
        r, s = self._view()
        x = min(max((p.x() - r.x()) / s, 0), self.base.width())
        y = min(max((p.y() - r.y()) / s, 0), self.base.height())
        return QPointF(x, y)

    # mouse
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or self.mode == "adjust":
            return
        p = self.to_img(e.position())
        self._drag_start = p
        if self.mode == "annotate":
            if self.tool == "text":
                text, ok = QInputDialog.getText(self, "Add text", "Text:")
                if ok and text:
                    self.shapes.append({"t": "text", "c": QColor(self.color), "w": self.width_px, "p": [p], "text": text})
                    self.changed.emit()
                    self.update()
                self._drag_start = None
                return
            self._cur = {"t": self.tool, "c": QColor(self.color), "w": self.width_px, "p": [p]}
        else:
            self._rect = QRectF(p, p)

    def mouseMoveEvent(self, e):
        if self._drag_start is None:
            return
        p = self.to_img(e.position())
        if self._cur is not None:
            if self._cur["t"] in ("pen", "marker"):
                self._cur["p"].append(p)
            else:
                self._cur["p"] = [self._drag_start, p]
        elif self._rect is not None:
            self._rect = QRectF(self._drag_start, p).normalized()
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag_start is None:
            return
        if self._cur is not None:
            if len(self._cur["p"]) > 1:
                self.shapes.append(self._cur)
            self._cur = None
        elif self._rect is not None and self._rect.width() > 2 and self._rect.height() > 2:
            if self.mode == "crop":
                self.crop = self._rect
            elif self.mode == "redact":
                self.redactions.append(self._rect)
            self._rect = None
        self._drag_start = None
        self.changed.emit()
        self.update()

    def undo(self):
        if self.mode == "annotate" and self.shapes:
            self.shapes.pop()
        elif self.mode == "redact" and self.redactions:
            self.redactions.pop()
        elif self.mode == "crop":
            self.crop = None
        self.changed.emit()
        self.update()

    # drawing (shared by screen and export)
    @staticmethod
    def draw_shape(p: QPainter, sh: dict, scale: float = 1.0):
        c = QColor(sh["c"])
        w = sh["w"] * scale
        t = sh["t"]
        pts = sh["p"]
        if t == "marker":
            c.setAlpha(110)
            w *= 3
        pen = QPen(c, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if t in ("pen", "marker"):
            path = QPainterPath(pts[0])
            for q in pts[1:]:
                path.lineTo(q)
            p.drawPath(path)
        elif t == "rect":
            p.drawRoundedRect(QRectF(pts[0], pts[-1]).normalized(), 3 * scale, 3 * scale)
        elif t == "ellipse":
            p.drawEllipse(QRectF(pts[0], pts[-1]).normalized())
        elif t == "arrow":
            a, b = pts[0], pts[-1]
            p.drawLine(a, b)
            ang = math.atan2(b.y() - a.y(), b.x() - a.x())
            head = max(14 * scale, w * 3.2)
            l = QPointF(b.x() - head * math.cos(ang - 0.45), b.y() - head * math.sin(ang - 0.45))
            r = QPointF(b.x() - head * math.cos(ang + 0.45), b.y() - head * math.sin(ang + 0.45))
            p.setBrush(c)
            p.drawPolygon(QPolygonF([b, l, r]))
        elif t == "text":
            f = p.font()
            f.setPixelSize(max(10, int(sh["w"] * 5 * scale)))
            f.setBold(True)
            p.setFont(f)
            p.drawText(pts[0], sh["text"])

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(232, 232, 236))
        r, s = self._view()
        p.drawImage(r, self.preview if self.preview is not None else self.base)
        p.save()
        p.translate(r.topLeft())
        p.scale(s, s)
        ui = 1 / s  # one screen pixel in image units
        if self.mode == "annotate":
            for sh in self.shapes + ([self._cur] if self._cur else []):
                self.draw_shape(p, sh)
        if self.mode == "redact" and self._rect is not None:
            p.setPen(QPen(QColor(10, 102, 230), 2 * ui, Qt.DashLine))
            p.setBrush(QColor(0, 0, 0, 120))
            p.drawRect(self._rect)
        if self.mode == "crop":
            sel = self._rect or self.crop
            if sel is not None:
                outside = QPainterPath()
                outside.addRect(QRectF(0, 0, self.base.width(), self.base.height()))
                inside = QPainterPath()
                inside.addRect(sel)
                p.fillPath(outside.subtracted(inside), QColor(0, 0, 0, 140))
                p.setPen(QPen(Qt.white, 2 * ui))
                p.setBrush(Qt.NoBrush)
                p.drawRect(sel)
                p.setPen(QPen(QColor(255, 255, 255, 110), 1 * ui))
                for i in (1, 2):
                    x = sel.left() + sel.width() * i / 3
                    y = sel.top() + sel.height() * i / 3
                    p.drawLine(QPointF(x, sel.top()), QPointF(x, sel.bottom()))
                    p.drawLine(QPointF(sel.left(), y), QPointF(sel.right(), y))
        p.restore()
        if self.mode == "crop" and (self._rect or self.crop):
            sel = self._rect or self.crop
            p.setPen(Qt.white)
            p.drawText(QRectF(r.left() + 8, r.top() + 6, 300, 20), Qt.AlignLeft,
                       f"{int(sel.width())} × {int(sel.height())}")


# ====================================================================== editor
class ImageEditor(QDialog):
    TITLES = {"crop": "Crop", "annotate": "Annotate", "redact": "Redact", "adjust": "Adjust"}

    def __init__(self, path: str, mode: str):
        super().__init__()
        from core.converters import _open_image
        _prep(self, f"{self.TITLES[mode]} — {Path(path).name}")
        self.mode = mode
        self.pil = _open_image(Path(path)).convert("RGBA")
        self.qimg = pil_to_qimage(self.pil)
        self.canvas = Canvas(self.qimg, mode)
        self.result_image = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)
        bar = QHBoxLayout()
        lay.addLayout(bar)
        lay.addWidget(self.canvas, 1)

        if mode == "annotate":
            group = QButtonGroup(self)
            for tid, name in (("pen", "Pen"), ("marker", "Highlighter"), ("arrow", "Arrow"),
                              ("rect", "Box"), ("ellipse", "Circle"), ("text", "Text")):
                b = QPushButton(name, checkable=True)
                b.setChecked(tid == "pen")
                b.clicked.connect(lambda _=False, t=tid: setattr(self.canvas, "tool", t))
                group.addButton(b)
                bar.addWidget(b)
            bar.addSpacing(12)
            for col in ("#eb3b3b", "#f5a524", "#2fb35a", "#0a66e6", "#111111", "#ffffff"):
                sw = QPushButton(objectName="swatch")
                sw.setStyleSheet(f"background:{col}; border:2px solid #c8c8d0;")
                sw.clicked.connect(lambda _=False, c=col: setattr(self.canvas, "color", QColor(c)))
                bar.addWidget(sw)
            bar.addSpacing(12)
            bar.addWidget(QLabel("Size"))
            size = QSlider(Qt.Horizontal, minimum=2, maximum=30, value=6)
            size.setFixedWidth(110)
            size.valueChanged.connect(lambda v: setattr(self.canvas, "width_px", v))
            bar.addWidget(size)
            self.canvas.width_px = max(2, int(max(self.pil.size) / 300))
            size.setValue(self.canvas.width_px)
        elif mode == "redact":
            bar.addWidget(QLabel("Drag over anything you want hidden.  Style:"))
            self.style_box = QComboBox()
            self.style_box.addItems(["Black box", "Pixelate", "Blur"])
            self.style_box.currentIndexChanged.connect(self._refresh_redact)
            bar.addWidget(self.style_box)
            self.canvas.changed.connect(self._refresh_redact)
        elif mode == "crop":
            bar.addWidget(QLabel("Drag to select the area to keep."))
        elif mode == "adjust":
            self.small = self.pil.copy()
            self.small.thumbnail((1400, 1400))
            form = QFormLayout()
            self.sliders = {}
            for key in ("Brightness", "Contrast", "Saturation", "Sharpness", "Warmth"):
                s = QSlider(Qt.Horizontal, minimum=-100, maximum=100, value=0)
                s.setMinimumWidth(260)
                s.valueChanged.connect(self._refresh_adjust)
                s.setToolTip("Double-click the label to reset")
                form.addRow(key, s)
                self.sliders[key] = s
            reset = QPushButton("Reset")
            reset.clicked.connect(lambda: [s.setValue(0) for s in self.sliders.values()])
            holder = QHBoxLayout()
            holder.addLayout(form)
            holder.addWidget(reset, 0, Qt.AlignBottom)
            bar.addLayout(holder)
        bar.addStretch()
        if mode in ("annotate", "redact", "crop"):
            undo = QPushButton("Undo")
            undo.clicked.connect(self.canvas.undo)
            bar.addWidget(undo)
            QShortcut(QKeySequence.Undo, self, activated=self.canvas.undo)
        lay.addLayout(_buttons(self))
        self.resize(self.canvas.sizeHint() + QSize(40, 150))

    # previews
    def _apply_redactions(self, img):
        from PIL import Image, ImageDraw, ImageFilter
        img = img.copy()
        style = self.style_box.currentText()
        for r in self.canvas.redactions:
            box = tuple(int(round(v)) for v in (r.left(), r.top(), r.right(), r.bottom()))
            if box[2] - box[0] < 1 or box[3] - box[1] < 1:
                continue
            if style == "Black box":
                ImageDraw.Draw(img).rectangle(box, fill=(0, 0, 0, 255))
            else:
                region = img.crop(box)
                if style == "Pixelate":
                    bw, bh = region.size
                    k = max(8, max(bw, bh) // 12)
                    region = region.resize((max(1, bw // k), max(1, bh // k)), Image.BILINEAR).resize((bw, bh), Image.NEAREST)
                else:
                    region = region.filter(ImageFilter.GaussianBlur(max(8, max(region.size) // 10)))
                img.paste(region, box[:2])
        return img

    def _refresh_redact(self):
        self.canvas.preview = pil_to_qimage(self._apply_redactions(self.pil)) if self.canvas.redactions else None
        self.canvas.update()

    def _adjusted(self, img):
        from PIL import ImageEnhance
        v = {k: s.value() for k, s in self.sliders.items()}
        rgb, alpha = img.convert("RGB"), img.getchannel("A")
        if v["Brightness"]:
            rgb = ImageEnhance.Brightness(rgb).enhance(1 + v["Brightness"] / 100)
        if v["Contrast"]:
            rgb = ImageEnhance.Contrast(rgb).enhance(1 + v["Contrast"] / 100)
        if v["Saturation"]:
            rgb = ImageEnhance.Color(rgb).enhance(1 + v["Saturation"] / 100)
        if v["Sharpness"]:
            rgb = ImageEnhance.Sharpness(rgb).enhance(1 + v["Sharpness"] / 40)
        if v["Warmth"]:
            w = v["Warmth"] / 100 * 0.12
            r, g, b = rgb.split()
            r = r.point(lambda x: min(255, int(x * (1 + w))))
            b = b.point(lambda x: min(255, int(x * (1 - w))))
            from PIL import Image
            rgb = Image.merge("RGB", (r, g, b))
        rgb.putalpha(alpha)
        return rgb

    def _refresh_adjust(self):
        self.canvas.preview = pil_to_qimage(self._adjusted(self.small))
        self.canvas.update()

    # result
    def accept(self):
        m = self.mode
        if m == "crop":
            r = self.canvas.crop
            if r is None:
                return  # nothing selected yet
            self.result_image = self.pil.crop(tuple(int(round(v)) for v in (r.left(), r.top(), r.right(), r.bottom())))
        elif m == "redact":
            if not self.canvas.redactions:
                return
            self.result_image = self._apply_redactions(self.pil)
        elif m == "adjust":
            self.result_image = self._adjusted(self.pil)
        elif m == "annotate":
            if not self.canvas.shapes:
                return
            img = self.qimg.copy()
            p = QPainter(img)
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            for sh in self.canvas.shapes:
                Canvas.draw_shape(p, sh)
            p.end()
            self.result_image = qimage_to_pil(img)
        # keep JPEG-style images opaque
        if self.result_image is not None and self.pil.getextrema()[3] == (255, 255):
            self.result_image = self.result_image.convert("RGB")
        super().accept()


# ====================================================================== small dialogs
class ResizeDialog(QDialog):
    def __init__(self, path: str):
        super().__init__()
        from core.converters import _open_image
        _prep(self, f"Resize — {Path(path).name}")
        self.w0, self.h0 = _open_image(Path(path)).size
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.addWidget(QLabel(f"Current size: {self.w0} × {self.h0} px"))
        presets = QHBoxLayout()
        for pct in (25, 50, 75, 150, 200):
            b = QPushButton(f"{pct}%")
            b.clicked.connect(lambda _=False, p=pct: self.w.setValue(round(self.w0 * p / 100)))
            presets.addWidget(b)
        lay.addLayout(presets)
        form = QFormLayout()
        self.w = QSpinBox(minimum=1, maximum=30000, value=self.w0, suffix=" px")
        self.h = QSpinBox(minimum=1, maximum=30000, value=self.h0, suffix=" px")
        self.lock = QCheckBox("Keep proportions", checked=True)
        form.addRow("Width", self.w)
        form.addRow("Height", self.h)
        form.addRow("", self.lock)
        lay.addLayout(form)
        lay.addLayout(_buttons(self, "Resize"))
        self._sync = False
        self.w.valueChanged.connect(self._w_changed)
        self.h.valueChanged.connect(self._h_changed)

    def _w_changed(self, v):
        if self.lock.isChecked() and not self._sync:
            self._sync = True
            self.h.setValue(max(1, round(v * self.h0 / self.w0)))
            self._sync = False

    def _h_changed(self, v):
        if self.lock.isChecked() and not self._sync:
            self._sync = True
            self.w.setValue(max(1, round(v * self.w0 / self.h0)))
            self._sync = False

    def params(self):
        return {"width": self.w.value(), "height": self.h.value()}


class CompressToDialog(QDialog):
    def __init__(self, path: str):
        super().__init__()
        _prep(self, f"Compress to — {Path(path).name}")
        size_kb = Path(path).stat().st_size / 1024
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.addWidget(QLabel(f"Current file size: {size_kb:,.0f} KB.  Make it at most:"))
        presets = QHBoxLayout()
        self.kb = QSpinBox(minimum=5, maximum=100000, value=int(min(500, max(20, size_kb / 2))), suffix=" KB")
        for v in (50, 100, 200, 500, 1000):
            b = QPushButton(f"{v} KB" if v < 1000 else "1 MB")
            b.clicked.connect(lambda _=False, x=v: self.kb.setValue(x))
            presets.addWidget(b)
        lay.addLayout(presets)
        lay.addWidget(self.kb)
        lay.addLayout(_buttons(self, "Compress"))

    def params(self):
        return {"target_kb": self.kb.value()}
