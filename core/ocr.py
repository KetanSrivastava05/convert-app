"""Text recognition with the OCR engine built into Windows 10/11 (no extra installs)."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from .util import ConvertError

NO_WINDOW = 0x08000000

_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) {
    $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $null = $task.Wait(-1); $task.Result }
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($args[0])) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($engine -eq $null) { throw 'No OCR language installed' }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
foreach ($line in $result.Lines) { $line.Text }
$stream.Dispose()
"""


def ocr_image(img) -> str:
    """OCR a PIL image. Returns recognised text (lines joined by newlines)."""
    from PIL import Image
    img = img.convert("RGB")
    # Windows OCR works best around 1000-4000 px; upscale tiny images
    w, h = img.size
    if max(w, h) > 4000:
        s = 4000 / max(w, h)
        img = img.resize((int(w * s), int(h * s)), Image.LANCZOS)
    elif max(w, h) < 800:
        s = 1600 / max(w, h)
        img = img.resize((int(w * s), int(h * s)), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as td:
        png = Path(td) / "ocr.png"
        script = Path(td) / "ocr.ps1"
        img.save(png)
        script.write_text(_PS, encoding="utf-8-sig")
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), str(png)],
            capture_output=True, creationflags=NO_WINDOW, timeout=120)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ConvertError("Windows OCR failed: " + (err[0] if err else "unknown error"))
    return proc.stdout.decode("utf-8", "replace").strip()
