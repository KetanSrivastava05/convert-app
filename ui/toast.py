"""A small notification card in the bottom-right corner."""
from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QGuiApplication, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

CSS = """
QLabel#title { color: #1f1f24; font-size: 14px; font-weight: 600; }
QLabel#body { color: #5a5a63; font-size: 12px; }
QPushButton { background: #f1f1f4; border: 1px solid #dcdce2; border-radius: 7px; padding: 5px 12px;
              color: #2b2b30; font-size: 12px; }
QPushButton:hover { background: #e7eeff; border-color: #a8c1f0; }
QPushButton#close { background: transparent; border: none; color: #8a8a93; font-size: 14px; padding: 0 4px; }
"""


def reveal(path: Path):
    """Open Explorer with the file selected."""
    subprocess.Popen(["explorer.exe", "/select,", str(path)])


class Toast(QWidget):
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(CSS)
        self.setFixedWidth(360)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 14, 14)
        top = QHBoxLayout()
        self.title = QLabel(objectName="title")
        close = QPushButton("✕", objectName="close")
        close.clicked.connect(self.hide)
        top.addWidget(self.title, 1)
        top.addWidget(close, 0, Qt.AlignTop)
        outer.addLayout(top)
        self.body = QLabel(objectName="body")
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        outer.addWidget(self.body)
        self.actions = QHBoxLayout()
        self.actions.addStretch()
        outer.addLayout(self.actions)
        self.ok = True
        self._timer = QTimer(self, singleShot=True, timeout=self.hide)

    def notify(self, title: str, body: str = "", actions: list[tuple[str, callable]] | None = None,
               ok: bool = True, ms: int = 6000):
        self.ok = ok
        self.title.setText(title)
        self.body.setText(body)
        self.body.setVisible(bool(body))
        while self.actions.count() > 1:
            w = self.actions.takeAt(1).widget()
            if w:
                w.deleteLater()
        for text, fn in actions or []:
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=fn: (f(), self.hide()))
            self.actions.addWidget(b)
        self.adjustSize()
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        self.move(g.right() - self.width() - 16, g.bottom() - self.height() - 16)
        self.show()
        self.raise_()
        self._timer.start(ms)

    def enterEvent(self, e):
        self._timer.stop()

    def leaveEvent(self, e):
        self._timer.start(2500)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(4, 4, -4, -4)
        for i, a in enumerate((18, 10, 5)):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, a))
            p.drawRoundedRect(r.adjusted(-i - 1, -i, i + 1, i + 2), 14, 14)
        p.setBrush(QColor(252, 252, 253))
        p.setPen(QColor(222, 222, 228))
        p.drawRoundedRect(r, 12, 12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(30, 150, 75) if self.ok else QColor(215, 50, 50))
        p.drawRoundedRect(r.adjusted(0, 14, -r.width() + 4, -14), 2, 2)


def open_url(text: str):
    QDesktopServices.openUrl(QUrl(text))
