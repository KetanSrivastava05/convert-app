# PyInstaller recipe for ConvertApp.exe  —  build with:  build_exe.bat
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = []
for pkg in ("docx", "pptx", "pymupdf4llm"):
    datas += collect_data_files(pkg)

hidden = [
    "PySide6.QtSvg", "PySide6.QtNetwork", "win32com.client", "pythoncom", "pywintypes",
    "zxingcpp", "pillow_heif", "pymupdf", "pdf2docx", "mammoth", "markdownify", "openpyxl",
    "markdown.extensions.tables", "markdown.extensions.fenced_code", "markdown.extensions.sane_lists",
    "core.office_pdf",
] + collect_submodules("pymupdf4llm")

excludes = [
    "tkinter", "matplotlib", "IPython", "pandas", "scipy", "pytest",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtQuick3D", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtDesigner", "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtLocation",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtTest", "PySide6.QtSql", "PySide6.QtOpenGL",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    datas=datas,
    hiddenimports=hidden,
    excludes=excludes,
    noarchive=False,
)
# Drop large DLLs the app never loads (video I/O in OpenCV, software OpenGL, Qt Quick/QML/PDF).
UNUSED = ("opencv_videoio_ffmpeg", "opengl32sw", "qt6quick", "qt6qml", "qt6pdf", "qt6virtualkeyboard",
          "qt6opengl", "qt6qmlmodels", "qt6qmlworkerscript")
a.binaries = [b for b in a.binaries if not any(u in b[0].lower().replace("/", "\\").rsplit("\\", 1)[-1] for u in UNUSED)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="ConvertApp",
    icon="assets/icon.ico",
    console=False,
    version="version_info.txt",
)
coll = COLLECT(exe, a.binaries, a.datas, name="ConvertApp")
