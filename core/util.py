"""Shared helpers: output naming, HTML handling, PDF/EPUB writers."""
from __future__ import annotations

import base64
import html as htmllib
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path


class ConvertError(Exception):
    """An error with a message that is safe to show the user."""


@dataclass
class Result:
    paths: list[Path] = field(default_factory=list)
    text: str | None = None          # e.g. OCR / QR result, copied to clipboard
    message: str = ""


# ------------------------------------------------------------------ naming
def unique_path(src: Path, ext: str, suffix: str = "", folder: Path | None = None) -> Path:
    folder = folder or output_dir()
    base = f"{src.stem}{suffix}"
    p = folder / f"{base}.{ext}"
    n = 1
    while p.exists():
        p = folder / f"{base} ({n}).{ext}"
        n += 1
    return p


def downloads_folder() -> Path:
    """The user's Downloads folder (follows it if it was moved in its Properties → Location)."""
    try:
        import ctypes
        from ctypes import wintypes
        guid = (ctypes.c_byte * 16).from_buffer_copy(
            __import__("uuid").UUID("374DE290-123F-4565-9164-39C4925E467B").bytes_le)  # FOLDERID_Downloads
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) == 0:
            path = Path(out.value)
            ctypes.windll.ole32.CoTaskMemFree(out)
            return path
    except Exception:
        pass
    return Path.home() / "Downloads"


def output_dir() -> Path:
    """Where every converted / edited file is saved."""
    d = downloads_folder()
    d.mkdir(parents=True, exist_ok=True)
    return d


def unique_dir(src: Path, suffix: str) -> Path:
    base = output_dir()
    p = base / f"{src.stem}{suffix}"
    n = 1
    while p.exists():
        p = base / f"{src.stem}{suffix} ({n})"
        n += 1
    p.mkdir(parents=True)
    return p


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            if enc == "utf-16" and not raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
                continue
            return text
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def text_to_html(text: str) -> str:
    paras = re.split(r"\n\s*\n", text.strip())
    return "\n".join(f"<p>{htmllib.escape(p).replace(chr(10), '<br/>')}</p>" for p in paras if p.strip())


def markdown_to_html(md: str) -> str:
    import markdown
    return markdown.markdown(md, extensions=["tables", "fenced_code", "sane_lists"])


def html_to_markdown(html: str) -> str:
    from markdownify import markdownify
    md = markdownify(html, heading_style="ATX", bullets="-")
    return re.sub(r"\n{3,}", "\n\n", md).strip() + "\n"


def html_to_text(html: str) -> str:
    class P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.out, self.skip = [], 0

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style", "head"):
                self.skip += 1
            if tag in ("br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"):
                self.out.append("\n")

        def handle_endtag(self, tag):
            if tag in ("script", "style", "head"):
                self.skip = max(0, self.skip - 1)
            if tag in ("td", "th"):
                self.out.append("\t")

        def handle_data(self, data):
            if not self.skip:
                self.out.append(data)

    p = P()
    p.feed(html)
    text = "".join(p.out)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def html_body(html: str) -> str:
    m = re.search(r"<body[^>]*>(.*)</body>", html, re.S | re.I)
    return m.group(1) if m else html


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def to_xhtml_fragment(html: str) -> str:
    """Re-serialise arbitrary (tag-soup) HTML as well-formed XHTML."""
    class P(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.out, self.stack, self.skip = [], [], 0

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style", "head", "html", "body", "meta", "link", "title"):
                if tag in ("script", "style", "head", "title"):
                    self.skip += 1
                return
            if self.skip:
                return
            keep = [(k, v) for k, v in attrs if k in ("href", "src", "alt", "colspan", "rowspan", "id") and v is not None]
            a = "".join(f' {k}="{htmllib.escape(v, quote=True)}"' for k, v in keep)
            if tag in VOID:
                self.out.append(f"<{tag}{a}/>")
            else:
                self.out.append(f"<{tag}{a}>")
                self.stack.append(tag)

        def handle_startendtag(self, tag, attrs):
            self.handle_starttag(tag, attrs)
            if tag not in VOID and self.stack and self.stack[-1] == tag:
                self.handle_endtag(tag)

        def handle_endtag(self, tag):
            if tag in ("script", "style", "head", "title"):
                self.skip = max(0, self.skip - 1)
                return
            if self.skip or tag in VOID or tag not in self.stack:
                return
            while self.stack:
                t = self.stack.pop()
                self.out.append(f"</{t}>")
                if t == tag:
                    break

        def handle_data(self, data):
            if not self.skip:
                self.out.append(htmllib.escape(data, quote=False))

    p = P()
    p.feed(html)
    p.close()
    return "".join(p.out) + "".join(f"</{t}>" for t in reversed(p.stack))


# ------------------------------------------------------------------ PDF from HTML
CSS = """
body { font-family: sans-serif; font-size: 11pt; line-height: 1.4; }
h1 { font-size: 20pt; } h2 { font-size: 16pt; } h3 { font-size: 13pt; }
pre, code { font-family: monospace; font-size: 9.5pt; }
table { border-collapse: collapse; }
td, th { border: 0.5pt solid #999; padding: 3pt 5pt; font-size: 9pt; }
th { background-color: #eee; }
"""


def html_to_pdf(html: str, out: Path) -> Path:
    import pymupdf as fitz
    story = fitz.Story(html=html_body(html), user_css=CSS)
    writer = fitz.DocumentWriter(str(out))
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (50, 50, -50, -50)
    more = 1
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    return out


# ------------------------------------------------------------------ DOCX from HTML
def html_to_docx(html: str, out: Path) -> Path:
    from docx import Document
    from docx.shared import Pt

    doc = Document()

    class P(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.para = None
            self.fmt = {"b": 0, "i": 0, "code": 0}
            self.lists: list[str] = []
            self.pre = 0
            self.skip = 0
            self.table = None   # list of rows
            self.cell = None

        def new_para(self, style=None):
            self.para = doc.add_paragraph(style=style) if style else doc.add_paragraph()

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style", "head", "title"):
                self.skip += 1
                return
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                self.para = doc.add_heading(level=min(int(tag[1]), 9))
            elif tag in ("p", "div", "blockquote"):
                if self.cell is None:
                    self.new_para()
            elif tag in ("ul", "ol"):
                self.lists.append(tag)
            elif tag == "li":
                self.new_para("List Number" if self.lists and self.lists[-1] == "ol" else "List Bullet")
            elif tag == "pre":
                self.pre += 1
                self.new_para()
            elif tag in ("b", "strong"):
                self.fmt["b"] += 1
            elif tag in ("i", "em"):
                self.fmt["i"] += 1
            elif tag == "code":
                self.fmt["code"] += 1
            elif tag == "br":
                if self.para is not None:
                    self.para.add_run().add_break()
            elif tag == "hr":
                self.new_para()
            elif tag == "table":
                self.table = []
            elif tag == "tr" and self.table is not None:
                self.table.append([])
            elif tag in ("td", "th") and self.table is not None:
                self.cell = []

        def handle_endtag(self, tag):
            if tag in ("script", "style", "head", "title"):
                self.skip = max(0, self.skip - 1)
            elif tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "li", "blockquote"):
                if self.cell is None:
                    self.para = None
            elif tag in ("ul", "ol") and self.lists:
                self.lists.pop()
            elif tag == "pre":
                self.pre = max(0, self.pre - 1)
                self.para = None
            elif tag in ("b", "strong"):
                self.fmt["b"] = max(0, self.fmt["b"] - 1)
            elif tag in ("i", "em"):
                self.fmt["i"] = max(0, self.fmt["i"] - 1)
            elif tag == "code":
                self.fmt["code"] = max(0, self.fmt["code"] - 1)
            elif tag in ("td", "th") and self.cell is not None and self.table:
                self.table[-1].append(" ".join("".join(self.cell).split()))
                self.cell = None
            elif tag == "table" and self.table is not None:
                rows = [r for r in self.table if r]
                if rows:
                    cols = max(len(r) for r in rows)
                    t = doc.add_table(rows=len(rows), cols=cols)
                    t.style = "Table Grid"
                    for i, r in enumerate(rows):
                        for j, v in enumerate(r):
                            t.cell(i, j).text = v
                self.table = None
                self.para = None

        def handle_data(self, data):
            if self.skip:
                return
            if self.cell is not None:
                self.cell.append(data)
                return
            if not self.pre:
                data = re.sub(r"\s+", " ", data)
                if not data.strip() and self.para is None:
                    return
            if self.para is None:
                self.new_para()
            run = self.para.add_run(data)
            run.bold = bool(self.fmt["b"]) or None
            run.italic = bool(self.fmt["i"]) or None
            if self.pre or self.fmt["code"]:
                run.font.name = "Consolas"
                run.font.size = Pt(9.5)

    P().feed(html_body(html))
    doc.save(str(out))
    return out


# ------------------------------------------------------------------ EPUB
def write_epub(out: Path, title: str, chapters: list[tuple[str, str]]) -> Path:
    """chapters: list of (chapter title, XHTML body fragment)."""
    uid = str(uuid.uuid4())
    esc = lambda s: htmllib.escape(s, quote=True)
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>', compress_type=zipfile.ZIP_DEFLATED)
        manifest, spine, nav = [], [], []
        for i, (ctitle, body) in enumerate(chapters, 1):
            name = f"ch{i:03d}.xhtml"
            z.writestr(f"OEBPS/{name}",
                       '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
                       '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
                       f'<title>{esc(ctitle)}</title></head><body>{body}</body></html>',
                       compress_type=zipfile.ZIP_DEFLATED)
            manifest.append(f'<item id="c{i}" href="{name}" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="c{i}"/>')
            nav.append(f'<li><a href="{name}">{esc(ctitle)}</a></li>')
        z.writestr("OEBPS/nav.xhtml",
                   '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
                   '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
                   f'<head><title>{esc(title)}</title></head><body><nav epub:type="toc"><ol>{"".join(nav)}</ol></nav>'
                   '</body></html>', compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf",
                   '<?xml version="1.0" encoding="utf-8"?>\n'
                   '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f'<dc:identifier id="uid">urn:uuid:{uid}</dc:identifier><dc:title>{esc(title)}</dc:title>'
                   '<dc:language>en</dc:language>'
                   '<meta property="dcterms:modified">2000-01-01T00:00:00Z</meta></metadata>'
                   f'<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                   f'{"".join(manifest)}</manifest><spine>{"".join(spine)}</spine></package>',
                   compress_type=zipfile.ZIP_DEFLATED)
    return out


def split_chapters(xhtml: str, fallback_title: str) -> list[tuple[str, str]]:
    """Split an XHTML fragment into chapters at <h1>/<h2> headings."""
    parts = re.split(r"(?=<h[12][ >])", xhtml)
    chapters = []
    for part in parts:
        if not part.strip():
            continue
        m = re.match(r"<h[12][^>]*>(.*?)</h[12]>", part, re.S)
        t = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else ""
        chapters.append((htmllib.unescape(t) or fallback_title, part))
    return chapters or [(fallback_title, "<p></p>")]


def png_data_uri(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode()


def pil_to_png_bytes(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
