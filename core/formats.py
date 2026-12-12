"""File-type detection and the menus shown in each radial widget.

Each radial has an *inner* ring and an *outer* ring.  The convert menu is
built from the dropped file's type; the tools menu is always the same 14
tools, with the ones that don't apply to the file greyed out.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

IMAGE = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff", "ico", "heic", "heif", "jfif"}
PDF = {"pdf"}
DOCX = {"docx"}
PPTX = {"pptx"}
SHEET = {"xlsx", "xlsm"}
CSV = {"csv"}
TEXT = {"txt", "log"}
MARKDOWN = {"md", "markdown"}
HTML = {"html", "htm"}
SVG = {"svg"}
EBOOK = {"epub", "mobi", "fb2", "xps", "cbz"}
VIDEO = {"mp4", "mov", "mkv", "avi", "webm", "wmv", "m4v"}
AUDIO = {"mp3", "wav", "ogg", "flac", "m4a", "aac", "wma"}


def ext_of(path: str | Path) -> str:
    e = Path(path).suffix.lower().lstrip(".")
    return "jpg" if e in ("jpeg", "jfif") else ("tiff" if e == "tif" else e)


def kind_of(path: str | Path) -> str:
    e = ext_of(path)
    for name, group in (("image", IMAGE | {"jpg", "tiff"}), ("pdf", PDF), ("docx", DOCX), ("pptx", PPTX),
                        ("sheet", SHEET), ("csv", CSV), ("text", TEXT), ("markdown", MARKDOWN),
                        ("html", HTML), ("svg", SVG), ("ebook", EBOOK), ("video", VIDEO), ("audio", AUDIO)):
        if e in group:
            return name
    return "other"


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


# ---------------------------------------------------------------- convert menu
# target ids are the output extension; labels are what the ring shows.
LABELS = {"md": "MARKDOWN", "jpg": "JPG", "tiff": "TIFF"}


def label(target: str) -> str:
    return LABELS.get(target, target.upper())


def convert_targets(path: str | Path) -> tuple[list[str], list[str]]:
    """Return (inner, outer) lists of target extensions for this file."""
    k, e = kind_of(path), ext_of(path)
    if k == "image":
        inner = [t for t in ("png", "jpg", "webp", "pdf") if t != e][:3]
        outer = [t for t in ("pdf", "ico", "bmp", "gif", "tiff", "svg", "heic", "webp", "png", "jpg")
                 if t != e and t not in inner][:6]
        return inner, outer
    if k == "pdf":
        return ["png", "jpg", "svg"], ["docx", "txt", "md", "epub", "pptx", "xlsx"]
    if k == "docx":
        return ["pdf", "txt", "md"], ["html", "epub", "png"]
    if k == "pptx":
        return ["pdf", "png", "txt"], ["md", "html"]
    if k == "sheet":
        return ["csv", "pdf", "json"], ["html", "md"]
    if k == "csv":
        return ["xlsx", "json", "pdf"], ["html", "md"]
    if k == "text":
        return ["pdf", "docx", "md"], ["html", "epub"]
    if k == "markdown":
        return ["pdf", "docx", "html"], ["txt", "epub"]
    if k == "html":
        return ["pdf", "docx", "md"], ["txt", "epub"]
    if k == "svg":
        return ["png", "jpg", "pdf"], ["webp", "ico"]
    if k == "ebook":
        return ["pdf", "txt", "md"], [t for t in ("epub", "html", "docx") if t != e]
    if k == "video":
        return ["mp4", "mp3", "gif"], [t for t in ("webm", "wav", "mov", "mkv") if t != e]
    if k == "audio":
        return [t for t in ("mp3", "wav", "m4a") if t != e][:3], [t for t in ("ogg", "flac", "aac", "mp3", "wav") if t != e][:4]
    return [], ["zip"]


# ------------------------------------------------------------------ tools menu
@dataclass(frozen=True)
class Tool:
    id: str
    label: str
    glyph: str  # Segoe Fluent / MDL2 icon code point


# Same order/placement as the design: outer ring starts at the top, clockwise.
TOOLS_OUTER = [
    Tool("resize", "RESIZE", ""),
    Tool("frame", "ADD FRAME", ""),
    Tool("qr", "READ\nQR CODE", ""),
    Tool("adjust", "ADJUST", ""),
    Tool("annotate", "ANNOTATE", ""),
    Tool("crop", "CROP", ""),
    Tool("redact", "REDACT", ""),
    Tool("background", "ADD\nBACKGROUND", ""),
    Tool("compress_to", "COMPRESS TO", ""),
]
TOOLS_INNER = [
    Tool("compress", "COMPRESS", ""),
    Tool("strip", "STRIP\nMETADATA", ""),
    Tool("half", "HALF SIZE", ""),
    Tool("rotate", "ROTATE 90°", ""),
    Tool("ocr", "EXTRACT\nTEXT", ""),
]

_IMAGE_TOOLS = {t.id for t in TOOLS_OUTER + TOOLS_INNER}
_PDF_TOOLS = {"compress", "strip", "rotate", "ocr", "qr"}
_OTHER_TOOLS = {"compress"}  # zips the file


def tool_enabled(tool_id: str, path: str | Path) -> bool:
    k = kind_of(path)
    if k == "image":
        return tool_id in _IMAGE_TOOLS
    if k == "pdf":
        return tool_id in _PDF_TOOLS
    if k == "svg":
        return tool_id in {"compress", "qr"}
    return tool_id in _OTHER_TOOLS
