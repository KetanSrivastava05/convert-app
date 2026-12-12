"""Convert App — a floating radial converter for Windows.

Drag a file, then while still holding it press
  Shift  → convert wheel (PDF → DOCX / PNG / …)
  Ctrl   → tools wheel   (compress, crop, resize, …)

Run:   start.bat           (tray app)
CLI:   python main.py convert <file> <format>
       python main.py tool <file> <tool-id>
"""
import sys
import warnings
from pathlib import Path

import os

warnings.filterwarnings("ignore", category=FutureWarning)  # pdf2docx still imports the old 'fitz' name

# The windowed .exe (and pythonw) has no console: give libraries that print somewhere harmless to write.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parent))


def cli(argv):
    from core.converters import convert
    from core.tools import run_tool
    cmd, path, what = argv[0], argv[1], argv[2]
    res = convert(path, what) if cmd == "convert" else run_tool(path, what)
    for p in res.paths:
        print(p)
    if res.message:
        print(res.message)
    if res.text:
        print(res.text)


def main():
    import multiprocessing
    multiprocessing.freeze_support()  # packaged exe: let worker processes start without relaunching the app
    if len(sys.argv) >= 5 and sys.argv[1] == "--office-pdf":
        from core.office_pdf import main as office_pdf
        return office_pdf(*sys.argv[2:5])
    if len(sys.argv) >= 4 and sys.argv[1] in ("convert", "tool"):
        return cli(sys.argv[1:])

    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Convert App")

    # single instance
    sock = QLocalSocket()
    sock.connectToServer("convert_app_instance")
    if sock.waitForConnected(300):
        return 0
    QLocalServer.removeServer("convert_app_instance")
    server = QLocalServer()
    server.listen("convert_app_instance")

    from ui.app import Controller, app_icon
    app.setWindowIcon(app_icon())
    controller = Controller(app)  # noqa: F841  (kept alive)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main() or 0)
