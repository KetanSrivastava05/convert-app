"""Format conversion engine.  convert(path, target) -> Result."""
from __future__ import annotations

import csv
import html as htmllib
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .formats import kind_of, ext_of
from .util import (ConvertError, Result, unique_path, unique_dir, read_text, text_to_html, markdown_to_html,
                   html_to_markdown, html_to_text, html_to_pdf, html_to_docx, write_epub, split_chapters,
                   to_xhtml_fragment, html_body, png_data_uri, pil_to_png_bytes)

try:  # HEIC support is optional
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover
    pillow_heif = None

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW


def convert(path: str | Path, target: str) -> Result:
    src = Path(path)
    if not src.is_file():
        raise ConvertError(f"File not found: {src}")
    kind = kind_of(src)
    fn = {
        "image": _from_image, "pdf": _from_pdf, "docx": _from_docx, "pptx": _from_pptx,
        "sheet": _from_sheet, "csv": _from_csv, "text": _from_text, "markdown": _from_markdown,
        "html": _from_html, "svg": _from_svg, "ebook": _from_ebook, "video": _from_media, "audio": _from_media,
    }.get(kind)
    if target == "zip":
        out = unique_path(src, "zip")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(src, src.name)
        return Result([out])
    if fn is None:
        raise ConvertError(f"Can't convert .{ext_of(src)} files yet")
    out = fn(src, target)
    return out if isinstance(out, Result) else Result(out if isinstance(out, list) else [out])


# ================================================================== images
def _open_image(src: Path):
    from PIL import Image, ImageOps
    img = Image.open(src)
    try:
        img.seek(0)
    except Exception:
        pass
    img = ImageOps.exif_transpose(img)
    return img


def _flatten(img, color=(255, 255, 255)):
    from PIL import Image
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, color)
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


def save_image(img, out: Path, quality: int = 92):
    """Save a PIL image to the format implied by out's extension."""
    from PIL import Image
    fmt = ext_of(out)
    if fmt == "jpg":
        _flatten(img).save(out, "JPEG", quality=quality, optimize=True, progressive=True)
    elif fmt == "png":
        (img if img.mode in ("RGB", "RGBA", "L", "LA", "P") else img.convert("RGBA")).save(out, "PNG", optimize=True)
    elif fmt == "webp":
        img.convert("RGBA" if "A" in img.getbands() else "RGB").save(out, "WEBP", quality=quality, method=6)
    elif fmt == "bmp":
        _flatten(img).save(out, "BMP")
    elif fmt == "gif":
        img.convert("RGBA").save(out, "GIF")
    elif fmt == "tiff":
        img.save(out, "TIFF", compression="tiff_lzw")
    elif fmt == "ico":
        im = img.convert("RGBA")
        side = max(im.size)
        sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        sizes = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256) if s <= max(side, 16)]
        sq.resize((256, 256), Image.LANCZOS).save(out, "ICO", sizes=sizes)
    elif fmt == "pdf":
        _flatten(img).save(out, "PDF", resolution=150)
    elif fmt == "heic":
        if pillow_heif is None:
            raise ConvertError("HEIC needs the pillow-heif package")
        img.convert("RGBA" if "A" in img.getbands() else "RGB").save(out, "HEIF", quality=quality)
    elif fmt == "svg":
        data = png_data_uri(pil_to_png_bytes(img.convert("RGBA")))
        w, h = img.size
        out.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                       f'width="{w}" height="{h}" viewBox="0 0 {w} {h}"><image width="{w}" height="{h}" '
                       f'xlink:href="{data}" href="{data}"/></svg>', encoding="utf-8")
    else:
        raise ConvertError(f"Unsupported image format: {fmt}")
    return out


def _from_image(src: Path, target: str):
    img = _open_image(src)
    if target == "pdf" and getattr(img, "n_frames", 1) > 1:  # multi-page TIFF -> multi-page PDF
        from PIL import ImageSequence
        frames = [_flatten(f.copy()) for f in ImageSequence.Iterator(img)]
        out = unique_path(src, "pdf")
        frames[0].save(out, "PDF", save_all=True, append_images=frames[1:], resolution=150)
        return out
    return save_image(img, unique_path(src, target))


# ================================================================== PDF / fitz documents
def _open_fitz(src: Path):
    import pymupdf as fitz
    try:
        return fitz.open(str(src))
    except Exception as e:
        raise ConvertError(f"Couldn't open {src.name}: {e}")


def _render_pages(doc, src: Path, target: str, zoom: float = 2.0) -> list[Path]:
    import pymupdf as fitz
    n = doc.page_count
    folder = None if n == 1 else unique_dir(src, f" - {target.upper()}")
    outs = []
    for i, page in enumerate(doc):
        out = unique_path(src, target) if n == 1 else folder / f"{src.stem} - page {i + 1:0{len(str(n))}d}.{target}"
        if target == "svg":
            out.write_text(page.get_svg_image(text_as_path=False), encoding="utf-8")
        else:
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            if target == "jpg":
                pix.save(str(out), jpg_quality=90)
            else:
                pix.save(str(out))
        outs.append(out)
    return [folder] if n > 1 else outs


def _xhtml_pages(doc) -> list[str]:
    import pymupdf as fitz
    flags = fitz.TEXTFLAGS_XHTML & ~fitz.TEXT_PRESERVE_IMAGES
    return [page.get_text("xhtml", flags=flags) for page in doc]


def _doc_markdown(doc) -> str:
    try:
        import pymupdf4llm
        return pymupdf4llm.to_markdown(doc, show_progress=False)
    except Exception:
        return "\n\n---\n\n".join(p.get_text() for p in doc)


def _from_pdf(src: Path, target: str):
    if target in ("png", "jpg", "svg"):
        with _open_fitz(src) as doc:
            return _render_pages(doc, src, target)
    if target == "docx":
        from pdf2docx import Converter
        out = unique_path(src, "docx")
        cv = Converter(str(src))
        try:
            cv.convert(str(out))
        finally:
            cv.close()
        return out
    with _open_fitz(src) as doc:
        if target == "txt":
            out = unique_path(src, "txt")
            out.write_text("\n\n".join(p.get_text() for p in doc), encoding="utf-8")
            return out
        if target == "md":
            out = unique_path(src, "md")
            out.write_text(_doc_markdown(doc), encoding="utf-8")
            return out
        if target == "html":
            import pymupdf as fitz
            out = unique_path(src, "html")
            body = "\n".join(p.get_text("xhtml") for p in doc)
            out.write_text(f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{htmllib.escape(src.stem)}"
                           f"</title></head><body>{body}</body></html>", encoding="utf-8")
            return out
        if target == "epub":
            out = unique_path(src, "epub")
            chapters = [(f"Page {i + 1}", x) for i, x in enumerate(_xhtml_pages(doc))]
            return write_epub(out, (doc.metadata or {}).get("title") or src.stem, chapters)
        if target == "pptx":
            return _doc_to_pptx(doc, src)
        if target == "xlsx":
            return _pdf_to_xlsx(doc, src)
    raise ConvertError(f"PDF → {target.upper()} isn't supported")


def _doc_to_pptx(doc, src: Path) -> Path:
    import pymupdf as fitz
    from pptx import Presentation
    from pptx.util import Emu
    import io
    prs = Presentation()
    r = doc[0].rect
    prs.slide_width = Emu(int(r.width * 12700))
    prs.slide_height = Emu(int(r.height * 12700))
    blank = prs.slide_layouts[6]
    for page in doc:
        slide = prs.slides.add_slide(blank)
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        slide.shapes.add_picture(io.BytesIO(pix.tobytes("png")), 0, 0, prs.slide_width, prs.slide_height)
    out = unique_path(src, "pptx")
    prs.save(str(out))
    return out


def _pdf_to_xlsx(doc, src: Path) -> Path:
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    count = 0
    for pno, page in enumerate(doc, 1):
        try:
            tables = page.find_tables().tables
        except Exception:
            tables = []
        for tno, t in enumerate(tables, 1):
            count += 1
            ws = wb.create_sheet(f"P{pno} T{tno}"[:31])
            for row in t.extract():
                ws.append([_num(c) for c in row])
    if not count:  # no tables detected: one row per text line
        ws = wb.create_sheet("Text")
        for pno, page in enumerate(doc, 1):
            for line in page.get_text().splitlines():
                if line.strip():
                    ws.append([pno, line])
    out = unique_path(src, "xlsx")
    wb.save(out)
    return out


def _num(v):
    if v is None:
        return None
    s = str(v).strip()
    if re.fullmatch(r"-?\d{1,15}", s):
        return int(s)
    if re.fullmatch(r"-?\d{1,3}(,\d{3})*(\.\d+)?|-?\d*\.\d+", s):
        return float(s.replace(",", ""))
    return s


def _from_ebook(src: Path, target: str):
    with _open_fitz(src) as doc:
        if target == "pdf":
            out = unique_path(src, "pdf")
            out.write_bytes(doc.convert_to_pdf())
            return out
        if target == "txt":
            out = unique_path(src, "txt")
            out.write_text("\n\n".join(p.get_text() for p in doc), encoding="utf-8")
            return out
        if target == "md":
            out = unique_path(src, "md")
            out.write_text(_doc_markdown(doc), encoding="utf-8")
            return out
        if target == "html":
            out = unique_path(src, "html")
            out.write_text("<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
                           + "\n".join(p.get_text("xhtml") for p in doc) + "</body></html>", encoding="utf-8")
            return out
        if target == "epub":
            return write_epub(unique_path(src, "epub"), src.stem,
                              [(f"Part {i + 1}", x) for i, x in enumerate(_xhtml_pages(doc))])
        if target == "docx":
            with tempfile.TemporaryDirectory() as td:
                tmp = Path(td) / f"{src.stem}.pdf"
                tmp.write_bytes(doc.convert_to_pdf())
                from pdf2docx import Converter
                out = unique_path(src, "docx")
                cv = Converter(str(tmp))
                try:
                    cv.convert(str(out))
                finally:
                    cv.close()
                return out
    raise ConvertError(f"{ext_of(src).upper()} → {target.upper()} isn't supported")


# ================================================================== Office (COM when available)
OFFICE_EXE = {"docx": "winword.exe", "pptx": "powerpnt.exe", "sheet": "excel.exe"}
_office_missing: set[str] = set()


def _office_installed(kind: str) -> bool:
    import winreg
    progid = {"docx": "Word.Application", "pptx": "PowerPoint.Application", "sheet": "Excel.Application"}[kind]
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid + r"\CLSID"))
        return True
    except OSError:
        return False


def _office_pids(kind: str) -> set[int]:
    name = OFFICE_EXE[kind]
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    return {int(row.split('","')[1]) for row in out.splitlines() if row.lower().startswith(f'"{name}')}


def _office_to_pdf(src: Path, out: Path, timeout: int = 120) -> bool:
    """Use installed Microsoft Office for a perfect-fidelity PDF.

    Runs in a helper process with a timeout; returns False (caller falls back
    to the built-in converter) if Office is missing, fails or hangs."""
    import sys
    kind = kind_of(src)
    if kind not in OFFICE_EXE or kind in _office_missing:
        return False
    if not _office_installed(kind):
        _office_missing.add(kind)
        return False
    if getattr(sys, "frozen", False):  # packaged ConvertApp.exe re-runs itself in helper mode
        cmd = [sys.executable, "--office-pdf"]
    else:
        py = Path(sys.executable)
        if py.name.lower() == "pythonw.exe":
            py = py.with_name("python.exe")
        cmd = [str(py), str(Path(__file__).resolve().parent.parent / "main.py"), "--office-pdf"]
    before = _office_pids(kind)
    try:
        subprocess.run([*cmd, kind, str(src.resolve()), str(out.resolve())],
                       capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        for pid in _office_pids(kind) - before:  # only the instance we started
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=NO_WINDOW)
        return False
    return out.exists() and out.stat().st_size > 0


def _docx_html(src: Path) -> str:
    import mammoth
    with open(src, "rb") as f:
        return mammoth.convert_to_html(f).value


def _from_docx(src: Path, target: str):
    if target == "pdf":
        out = unique_path(src, "pdf")
        if not _office_to_pdf(src, out):
            html_to_pdf(_docx_html(src), out)
        return out
    if target == "png":
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / f"{src.stem}.pdf"
            if not _office_to_pdf(src, tmp):
                html_to_pdf(_docx_html(src), tmp)
            with _open_fitz(tmp) as doc:
                return _render_pages(doc, src, "png")
    if target == "txt":
        import mammoth
        out = unique_path(src, "txt")
        with open(src, "rb") as f:
            out.write_text(mammoth.extract_raw_text(f).value, encoding="utf-8")
        return out
    html = _docx_html(src)
    return _from_html_string(src, html, target)


def _pptx_slides_text(src: Path) -> list[list[str]]:
    from pptx import Presentation
    prs = Presentation(str(src))
    slides = []
    for slide in prs.slides:
        lines = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                for p in shape.text_frame.paragraphs:
                    t = "".join(r.text for r in p.runs).strip()
                    if t:
                        lines.append(t)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    lines.append(" | ".join(c.text for c in row.cells))
        slides.append(lines)
    return slides


def _from_pptx(src: Path, target: str):
    if target in ("pdf", "png"):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / f"{src.stem}.pdf"
            if not _office_to_pdf(src, tmp):
                slides = _pptx_slides_text(src)
                html = "".join(f"<h2>Slide {i + 1}</h2>" + "".join(f"<p>{htmllib.escape(l)}</p>" for l in s)
                               for i, s in enumerate(slides))
                html_to_pdf(html, tmp)
            if target == "pdf":
                out = unique_path(src, "pdf")
                shutil.copyfile(tmp, out)
                return out
            with _open_fitz(tmp) as doc:
                return _render_pages(doc, src, "png", zoom=1.5)
    slides = _pptx_slides_text(src)
    if target == "txt":
        out = unique_path(src, "txt")
        out.write_text("\n\n".join(f"--- Slide {i + 1} ---\n" + "\n".join(s) for i, s in enumerate(slides)), encoding="utf-8")
        return out
    if target == "md":
        out = unique_path(src, "md")
        parts = []
        for i, s in enumerate(slides):
            head = s[0] if s else f"Slide {i + 1}"
            parts.append(f"## {head}\n\n" + "\n".join(f"- {l}" for l in s[1:]))
        out.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
        return out
    if target == "html":
        out = unique_path(src, "html")
        body = "".join(f"<section><h2>Slide {i + 1}</h2>" + "".join(f"<p>{htmllib.escape(l)}</p>" for l in s)
                       + "</section>" for i, s in enumerate(slides))
        out.write_text(_page(src.stem, body), encoding="utf-8")
        return out
    raise ConvertError(f"PPTX → {target.upper()} isn't supported")


# ================================================================== tables
def _sheet_tables(src: Path) -> list[tuple[str, list[list]]]:
    from openpyxl import load_workbook
    wb = load_workbook(src, data_only=True, read_only=True)
    out = []
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        while rows and all(v is None for v in rows[-1]):
            rows.pop()
        out.append((ws.title, rows))
    wb.close()
    return out


def _csv_rows(src: Path) -> list[list]:
    text = read_text(src)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [list(r) for r in csv.reader(text.splitlines(), dialect)]


def _cell(v) -> str:
    return "" if v is None else str(v)


def _tables_html(tables) -> str:
    parts = []
    for name, rows in tables:
        if len(tables) > 1:
            parts.append(f"<h2>{htmllib.escape(name)}</h2>")
        parts.append("<table>")
        for i, r in enumerate(rows):
            tag = "th" if i == 0 else "td"
            parts.append("<tr>" + "".join(f"<{tag}>{htmllib.escape(_cell(c))}</{tag}>" for c in r) + "</tr>")
        parts.append("</table>")
    return "".join(parts)


def _tables_md(tables) -> str:
    parts = []
    for name, rows in tables:
        if not rows:
            continue
        if len(tables) > 1:
            parts.append(f"## {name}\n")
        w = max(len(r) for r in rows)
        norm = [[_cell(c).replace("|", "\\|").replace("\n", " ") for c in r] + [""] * (w - len(r)) for r in rows]
        parts.append("| " + " | ".join(norm[0]) + " |")
        parts.append("|" + "---|" * w)
        parts += ["| " + " | ".join(r) + " |" for r in norm[1:]]
        parts.append("")
    return "\n".join(parts) + "\n"


def _tables_json(tables):
    def rows_to_objs(rows):
        if not rows:
            return []
        head = [_cell(h) or f"col{i + 1}" for i, h in enumerate(rows[0])]
        return [{head[i]: (v if not hasattr(v, "isoformat") else v.isoformat()) for i, v in enumerate(r) if i < len(head)}
                for r in rows[1:]]
    if len(tables) == 1:
        return rows_to_objs(tables[0][1])
    return {name: rows_to_objs(rows) for name, rows in tables}


def _write_tables(src: Path, tables, target: str):
    if target == "csv":
        outs = []
        for name, rows in tables:
            suffix = f" - {name}" if len(tables) > 1 else ""
            out = unique_path(src, "csv", suffix)
            with open(out, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerows([[_cell(c) for c in r] for r in rows])
            outs.append(out)
        return outs
    if target == "json":
        out = unique_path(src, "json")
        out.write_text(json.dumps(_tables_json(tables), indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        return out
    if target == "html":
        out = unique_path(src, "html")
        out.write_text(_page(src.stem, _tables_html(tables)), encoding="utf-8")
        return out
    if target == "md":
        out = unique_path(src, "md")
        out.write_text(_tables_md(tables), encoding="utf-8")
        return out
    if target == "pdf":
        out = unique_path(src, "pdf")
        if kind_of(src) == "sheet" and _office_to_pdf(src, out):
            return out
        return html_to_pdf(_tables_html(tables), out)
    if target == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        wb.remove(wb.active)
        for name, rows in tables:
            ws = wb.create_sheet(name[:31] or "Sheet1")
            for r in rows:
                ws.append([_num(c) if isinstance(c, str) else c for c in r])
        out = unique_path(src, "xlsx")
        wb.save(out)
        return out
    raise ConvertError(f"Can't convert a table to {target.upper()}")


def _from_sheet(src: Path, target: str):
    return _write_tables(src, _sheet_tables(src), target)


def _from_csv(src: Path, target: str):
    return _write_tables(src, [(src.stem[:31], _csv_rows(src))], target)


# ================================================================== text-like
def _page(title: str, body: str) -> str:
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{htmllib.escape(title)}</title>"
            "<style>body{font-family:system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;line-height:1.5}"
            "table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:4px 8px}</style></head>"
            f"<body>{body}</body></html>")


def _from_html_string(src: Path, html: str, target: str):
    if target == "pdf":
        return html_to_pdf(html, unique_path(src, "pdf"))
    if target == "docx":
        return html_to_docx(html, unique_path(src, "docx"))
    if target == "md":
        out = unique_path(src, "md")
        out.write_text(html_to_markdown(html_body(html)), encoding="utf-8")
        return out
    if target == "txt":
        out = unique_path(src, "txt")
        out.write_text(html_to_text(html), encoding="utf-8")
        return out
    if target == "html":
        out = unique_path(src, "html")
        out.write_text(html if "<html" in html.lower() else _page(src.stem, html), encoding="utf-8")
        return out
    if target == "epub":
        return write_epub(unique_path(src, "epub"), src.stem, split_chapters(to_xhtml_fragment(html_body(html)), src.stem))
    raise ConvertError(f"Can't convert to {target.upper()}")


def _from_text(src: Path, target: str):
    text = read_text(src)
    if target == "md":
        out = unique_path(src, "md")
        out.write_text(text, encoding="utf-8")
        return out
    html = f"<pre>{htmllib.escape(text)}</pre>" if target == "pdf" and _looks_preformatted(text) else text_to_html(text)
    return _from_html_string(src, html, target)


def _looks_preformatted(text: str) -> bool:
    lines = text.splitlines()[:200]
    return sum(1 for l in lines if l.startswith(("    ", "\t"))) > len(lines) * 0.3


def _from_markdown(src: Path, target: str):
    md = read_text(src)
    if target == "txt":
        out = unique_path(src, "txt")
        out.write_text(html_to_text(markdown_to_html(md)), encoding="utf-8")
        return out
    html = markdown_to_html(md)
    if target == "html":
        out = unique_path(src, "html")
        out.write_text(_page(src.stem, html), encoding="utf-8")
        return out
    return _from_html_string(src, html, target)


def _from_html(src: Path, target: str):
    return _from_html_string(src, read_text(src), target)


# ================================================================== SVG (rendered with Qt)
def render_svg(src: Path, max_side: int = 2048):
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QImage, QPainter, QGuiApplication
    from PySide6.QtSvg import QSvgRenderer
    from PIL import Image
    if QGuiApplication.instance() is None:
        render_svg._app = QGuiApplication([])  # keep a reference (CLI use)
    r = QSvgRenderer(str(src))
    if not r.isValid():
        raise ConvertError("That SVG couldn't be read")
    size = r.defaultSize()
    if size.isEmpty():
        size = QSize(512, 512)
    scale = max_side / max(size.width(), size.height())
    scale = min(scale, 4.0) if max(size.width(), size.height()) < max_side else scale
    w, h = max(1, int(size.width() * scale)), max(1, int(size.height() * scale))
    img = QImage(w, h, QImage.Format_RGBA8888)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    r.render(p)
    p.end()
    return Image.frombuffer("RGBA", (w, h), bytes(img.constBits()), "raw", "RGBA", img.bytesPerLine(), 1).copy()


def _from_svg(src: Path, target: str):
    img = render_svg(src)
    return save_image(img, unique_path(src, target))


# ================================================================== audio / video (FFmpeg)
FFMPEG_ARGS = {
    "mp4": ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "23", "-c:a", "aac", "-b:a", "160k"],
    "mov": ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"],
    "mkv": ["-c:v", "libx264", "-c:a", "aac"],
    "webm": ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "32", "-c:a", "libopus"],
    "gif": ["-vf", "fps=12,scale='min(480,iw)':-2:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse", "-loop", "0"],
    "mp3": ["-vn", "-c:a", "libmp3lame", "-q:a", "2"],
    "wav": ["-vn", "-c:a", "pcm_s16le"],
    "m4a": ["-vn", "-c:a", "aac", "-b:a", "192k"],
    "aac": ["-vn", "-c:a", "aac", "-b:a", "192k"],
    "ogg": ["-vn", "-c:a", "libvorbis", "-q:a", "5"],
    "flac": ["-vn", "-c:a", "flac"],
}


def _from_media(src: Path, target: str):
    ff = shutil.which("ffmpeg")
    if not ff:
        raise ConvertError("Audio/video needs FFmpeg. Install it with:  winget install ffmpeg")
    out = unique_path(src, target)
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), *FFMPEG_ARGS.get(target, []), str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW)
    if proc.returncode != 0:
        out.unlink(missing_ok=True)
        raise ConvertError("FFmpeg failed: " + (proc.stderr.strip().splitlines() or ["unknown error"])[-1])
    return out
