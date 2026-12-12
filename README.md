# Convert App

A floating radial converter for Windows. Drag any file and, **while still holding it**:

| Press | Wheel | What it does |
|---|---|---|
| **Shift** | **Convert** | Shows every format this file can become. A PDF offers PNG / JPG / SVG in the inner ring and DOCX / TXT / MARKDOWN / EPUB / PPTX / XLSX in the outer ring; a JPG offers PNG / WEBP / PDF / ICO / … |
| **Ctrl** | **Tools** | Resize, Add frame, Read QR code, Adjust, Annotate, Crop, Redact, Add background, Compress to, Compress, Strip metadata, Half size, Rotate 90°, Extract text. Tools that don't apply to the file are greyed out. |

Move onto a segment and let go. The result is saved in your **Downloads** folder (the original is never changed or moved), and a card in the bottom-right corner offers *Show in folder* / *Open*. Text from **Extract text** and **Read QR code** is copied to the clipboard.

- Press the other key while the wheel is open to switch wheels.
- Let go in the middle (or outside the wheel) to cancel.
- No drag handy? Right-click the tray icon → **Convert a file…** / **Tools for a file…** and click a segment.

## Download (no Python needed)

1. Go to **Releases** (right-hand side of this page) and download `ConvertApp-Windows.zip`.
2. Optional: check the file isn't tampered with. In PowerShell run
   `Get-FileHash ConvertApp-Windows.zip` and compare with the SHA-256 in the release notes.
3. Unzip anywhere and run **`ConvertApp.exe`**. Windows SmartScreen may say *"Windows protected your PC"*
   because the app isn't code-signed. Click **More info → Run anyway** (only for the file from this page).
4. The app sits in the system tray. Right-click it → **Start with Windows** / **Quit**.

Everything runs on your own PC; files are never uploaded. The app only watches the mouse button and the
Shift/Ctrl keys, so it knows when to show the wheel (see `ui/watcher.py`).

## Run from source

1. Install Python 3.10+ from python.org (tick *Add to PATH*).
2. Double-click **`setup.bat`** – it builds a private environment in `%LOCALAPPDATA%\convert_app\venv` and installs the packages.
3. Double-click **`start.bat`**.

To build the `.exe` yourself: run `setup.bat`, then
`%LOCALAPPDATA%\convert_app\venv\Scripts\python.exe -m pip install pyinstaller`, then `build_exe.bat`.
The zip lands in `%LOCALAPPDATA%\convert_app\dist`.

Optional extras:

- **Microsoft Office** – if installed, DOCX / PPTX / XLSX → PDF use Word / PowerPoint / Excel for exact layout (otherwise a built-in converter is used).
- **FFmpeg** (`winget install ffmpeg`) – enables audio/video conversions (MP4, MP3, GIF, WEBM, WAV, …).

## Supported conversions

| From | To |
|---|---|
| Images (JPG, PNG, WEBP, BMP, GIF, TIFF, ICO, HEIC) | PNG, JPG, WEBP, PDF, ICO, BMP, GIF, TIFF, SVG, HEIC |
| PDF | PNG, JPG, SVG (one file per page), DOCX, TXT, Markdown, EPUB, PPTX, XLSX (tables) |
| DOCX | PDF, TXT, Markdown, HTML, EPUB, PNG |
| PPTX | PDF, PNG, TXT, Markdown, HTML |
| XLSX / CSV | CSV, XLSX, JSON, PDF, HTML, Markdown |
| TXT / Markdown / HTML | PDF, DOCX, HTML, Markdown, TXT, EPUB |
| SVG | PNG, JPG, PDF, WEBP, ICO |
| EPUB / MOBI / XPS / FB2 / CBZ | PDF, TXT, Markdown, EPUB, HTML, DOCX |
| Video / audio (needs FFmpeg) | MP4, MP3, GIF, WEBM, WAV, MOV, MKV, M4A, OGG, FLAC, AAC |

Text recognition uses the OCR engine built into Windows – nothing extra to install.

## Settings (tray menu)

- **Pause** – stop reacting to drags.
- **Work with drags from any app** – by default the wheel only opens for drags that start in File Explorer or on the desktop, so Shift/Ctrl while selecting text elsewhere never pops it up.
- **Start with Windows**.

## Command line

```
python main.py convert "C:\path\Vineyard.pdf" docx
python main.py tool "C:\path\Vineyard.jpg" compress
```

## Layout

```
main.py            entry point (tray app + CLI)
ConvertApp.spec    PyInstaller recipe (build_exe.bat)
core/formats.py    file types, the options each wheel shows
core/converters.py conversions
core/tools.py      the 14 tools
core/ocr.py        Windows OCR bridge
core/office_pdf.py Word/PowerPoint/Excel to PDF helper
ui/radial.py       the radial widget (drawing, hit-testing, drop target)
ui/watcher.py      global drag + Shift/Ctrl detection
ui/editor.py       crop / annotate / redact / adjust / resize / compress-to dialogs
ui/toast.py        result notifications
ui/app.py          tray icon and wiring
```

## License

AGPL-3.0 (see `LICENSE`). Convert App uses PyMuPDF and pdf2docx, which are AGPL-licensed,
so the app is too: you may use, share and modify it freely, as long as the source stays available.
