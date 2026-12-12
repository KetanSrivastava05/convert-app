"""Small Qt helpers: PIL<->QImage, thumbnails, fonts."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QFileInfo, QSize, Qt
from PySide6.QtGui import QFont, QFontDatabase, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import QFileIconProvider


def pil_to_qimage(img) -> QImage:
    img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    q = QImage(data, img.width, img.height, img.width * 4, QImage.Format_RGBA8888)
    return q.copy()  # own the buffer


def qimage_to_pil(q: QImage):
    from PIL import Image
    q = q.convertToFormat(QImage.Format_RGBA8888)
    return Image.frombuffer("RGBA", (q.width(), q.height()), bytes(q.constBits()), "raw", "RGBA",
                            q.bytesPerLine(), 1).copy()


_icon_family = None


def icon_font(px: float) -> QFont:
    """Windows 11 'Segoe Fluent Icons' (falls back to Windows 10 'Segoe MDL2 Assets')."""
    global _icon_family
    if _icon_family is None:
        fams = set(QFontDatabase.families())
        _icon_family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), "")
    f = QFont(_icon_family)
    f.setPixelSize(int(px))
    return f


def ui_font(px: float, weight=QFont.DemiBold, spacing: float = 0.0) -> QFont:
    f = QFont("Segoe UI Variable Text")
    if "Segoe UI Variable Text" not in QFontDatabase.families():
        f = QFont("Segoe UI")
    f.setPixelSize(max(1, int(round(px))))
    f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


def thumbnail(path: str | Path, box: QSize) -> QPixmap:
    """A preview of the file's first page / image, or its shell icon."""
    from core.formats import kind_of
    path = str(path)
    kind = kind_of(path)
    img = QImage()
    try:
        if kind == "image":
            r = QImageReader(path)
            r.setAutoTransform(True)
            sz = r.size()
            if sz.isValid():
                r.setScaledSize(sz.scaled(box * 2, Qt.KeepAspectRatio))
            img = r.read()
            if img.isNull():  # e.g. HEIC -> via Pillow
                from core.converters import _open_image
                im = _open_image(Path(path))
                im.thumbnail((box.width() * 2, box.height() * 2))
                img = pil_to_qimage(im)
        elif kind in ("pdf", "ebook"):
            import pymupdf as fitz
            with fitz.open(path) as doc:
                page = doc[0]
                zoom = min(box.width() * 2 / page.rect.width, box.height() * 2 / page.rect.height)
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        elif kind == "svg":
            from PySide6.QtSvg import QSvgRenderer
            rnd = QSvgRenderer(path)
            if rnd.isValid():
                s = rnd.defaultSize().scaled(box * 2, Qt.KeepAspectRatio)
                img = QImage(s, QImage.Format_ARGB32_Premultiplied)
                img.fill(Qt.white)
                p = QPainter(img)
                rnd.render(p)
                p.end()
    except Exception:
        img = QImage()
    if not img.isNull():
        return QPixmap.fromImage(img)
    icon = QFileIconProvider().icon(QFileInfo(path))
    return icon.pixmap(QSize(96, 96))
