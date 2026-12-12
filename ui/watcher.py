"""Watches the mouse and keyboard globally to spot "dragging a file + Shift/Ctrl".

Windows doesn't tell other programs that a file drag has started, so we poll:
left button held down, the pointer moved past the drag threshold, and the drag
started on an Explorer window or the desktop.  Pressing Shift (convert) or
Ctrl (tools) during that drag pops up the radial under the cursor.
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from PySide6.QtCore import QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QCursor

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

VK_LBUTTON, VK_RBUTTON, VK_SHIFT, VK_CONTROL, VK_MENU = 0x01, 0x02, 0x10, 0x11, 0x12
SM_SWAPBUTTON = 23
GA_ROOT = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DRAG_THRESHOLD = 10  # px

# Programs that files are dragged from.  "Any app" mode skips this check.
FILE_SOURCES = {"explorer.exe"}


def _down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _process_at_cursor() -> str:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    hwnd = user32.WindowFromPoint(pt)
    if not hwnd:
        return ""
    hwnd = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(h)
    return ""


class DragWatcher(QObject):
    trigger = Signal(str, QPoint)   # mode ("convert"/"tools"), cursor position
    switch = Signal(str)            # other modifier pressed while the widget is open
    released = Signal()             # mouse button released

    def __init__(self, parent=None):
        super().__init__(parent)
        self.any_app = False
        self.enabled = True
        self.widget_open = lambda: False
        self._timer = QTimer(self, interval=20, timeout=self._poll)
        self._prev_btn = False
        self._prev_shift = False
        self._prev_ctrl = False
        self._press_pos: QPoint | None = None
        self._press_ok = False
        self._dragging = False

    def start(self):
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def _poll(self):
        btn_vk = VK_RBUTTON if user32.GetSystemMetrics(SM_SWAPBUTTON) else VK_LBUTTON
        btn = _down(btn_vk)
        shift, ctrl = _down(VK_SHIFT), _down(VK_CONTROL)
        pos = QCursor.pos()

        if btn and not self._prev_btn:  # drag may be starting
            self._press_pos = pos
            self._dragging = False
            self._press_ok = self.any_app or _process_at_cursor() in FILE_SOURCES
        if btn and self._press_pos is not None and not self._dragging:
            d = pos - self._press_pos
            self._dragging = abs(d.x()) + abs(d.y()) > DRAG_THRESHOLD

        shift_edge = shift and not self._prev_shift and not ctrl
        ctrl_edge = ctrl and not self._prev_ctrl and not shift

        if self.enabled and btn and self._dragging and self._press_ok:
            if self.widget_open():
                if shift_edge:
                    self.switch.emit("convert")
                elif ctrl_edge:
                    self.switch.emit("tools")
            elif shift_edge:
                self.trigger.emit("convert", pos)
            elif ctrl_edge:
                self.trigger.emit("tools", pos)

        if not btn and self._prev_btn:
            self._dragging = False
            self._press_pos = None
            self.released.emit()

        self._prev_btn, self._prev_shift, self._prev_ctrl = btn, shift, ctrl
