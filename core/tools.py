"""The quick tools (the Ctrl widget).  run_tool(path, tool_id, params) -> Result.

Interactive tools (crop, annotate, redact, adjust) are edited in the UI first;
the edited PIL image arrives in params["image"].
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from .converters import _open_image, _flatten, save_image
from .formats import kind_of, ext_of
from .util import ConvertError, Result, unique_path

SUFFIX = {
    "resize": "-resized", "frame": "-framed", "adjust": "-adjusted", "annotate": "-annotated",
    "crop": "-cropped", "redact": "-redacted", "background": "-background", "compress_to": "-small",
    "compress": "-compressed", "strip": "-clean", "half": "-half", "rotate": "-rotated",
}


def run_tool(path: str | Path, tool_id: str, params: dict | None = None) -> Result:
    src = Path(path)
    params = params or {}
    kind = kind_of(src)
    if tool_id == "ocr":
        return _extract_text(src, kind)
    if tool_id == "qr":
        return _read_codes(src, kind)
    if kind == "pdf":
        return _pdf_tool(src, tool_id)
    if kind == "svg" and tool_id == "compress" or kind not in ("image", "pdf"):
        if tool_id != "compress":
            raise ConvertError("That tool doesn't work on this file type")
        out = unique_path(src, "zip")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.write(src, src.name)
        return Result([out], message=_saving(src, out))
    return _image_tool(src, tool_id, params)


# ------------------------------------------------------------------ images
def _out_ext(src: Path) -> str:
    e = ext_of(src)
    return e if e in ("jpg", "png", "webp", "gif", "tiff", "bmp", "ico", "heic") else "png"


def _image_tool(src: Path, tool_id: str, params: dict) -> Result:
    from PIL import Image, ImageDraw
    sfx = SUFFIX.get(tool_id, "-edited")

    if "image" in params:  # edited in the UI
        out = save_image(params["image"], unique_path(src, _out_ext(src), sfx), quality=95)
        return Result([out])

    img = _open_image(src)
    if img.mode == "P":
        img = img.convert("RGBA")
    w, h = img.size

    if tool_id == "half":
        img = img.resize((max(1, w // 2), max(1, h // 2)), Image.LANCZOS)
    elif tool_id == "resize":
        nw, nh = int(params.get("width", w)), int(params.get("height", h))
        img = img.resize((max(1, nw), max(1, nh)), Image.LANCZOS)
    elif tool_id == "rotate":
        img = img.rotate(-90, expand=True)
    elif tool_id == "frame":
        color = params.get("color", (255, 255, 255))
        b = max(10, int(min(w, h) * 0.05))
        mode = "RGBA" if "A" in img.getbands() else "RGB"
        framed = Image.new(mode, (w + 2 * b, h + 2 * b), color)
        framed.paste(img, (b, b), img if mode == "RGBA" else None)
        d = ImageDraw.Draw(framed)
        line = max(1, b // 12)
        d.rectangle([b - line, b - line, b + w + line - 1, b + h + line - 1], outline=(200, 200, 205), width=line)
        d.rectangle([0, 0, framed.width - 1, framed.height - 1], outline=(150, 150, 155), width=max(1, line // 2))
        img = framed
    elif tool_id == "background":
        if "A" not in img.getbands():
            raise ConvertError("This image has no transparent areas to fill")
        img = _flatten(img, params.get("color", (255, 255, 255)))
    elif tool_id == "strip":
        img = Image.frombytes(img.mode, img.size, img.tobytes())  # pixels only, no EXIF/GPS/ICC/text
        out = save_image(img, unique_path(src, _out_ext(src), sfx), quality=95)
        return Result([out], message="Removed EXIF, GPS and other metadata")
    elif tool_id == "compress":
        return _compress_image(src, img)
    elif tool_id == "compress_to":
        return _compress_to(src, img, int(params.get("target_kb", 200)))
    else:
        raise ConvertError(f"'{tool_id}' needs the editor")

    out = save_image(img, unique_path(src, _out_ext(src), sfx))
    return Result([out])


def _saving(src: Path, out: Path) -> str:
    a, b = src.stat().st_size, out.stat().st_size
    if b >= a:
        return f"{_size(b)} (already well compressed)"
    return f"{_size(a)} → {_size(b)}  (−{100 - b * 100 // a}%)"


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _compress_image(src: Path, img) -> Result:
    from PIL import Image
    e = ext_of(src)
    has_alpha = "A" in img.getbands()
    if e == "png" or (e in ("bmp", "tiff", "gif", "ico") and has_alpha):
        out = unique_path(src, "png", "-compressed")
        q = img.convert("RGBA").quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG) \
            if has_alpha else img.convert("RGB").quantize(256, method=Image.Quantize.MEDIANCUT)
        q.save(out, "PNG", optimize=True)
    elif e == "webp":
        out = unique_path(src, "webp", "-compressed")
        img.save(out, "WEBP", quality=70, method=6)
    else:  # jpg, heic, bmp, tiff without alpha -> JPEG
        out = unique_path(src, "jpg", "-compressed")
        _flatten(img).save(out, "JPEG", quality=72, optimize=True, progressive=True)
    return Result([out], message=_saving(src, out))


def _compress_to(src: Path, img, target_kb: int) -> Result:
    from PIL import Image
    target = target_kb * 1024
    use_webp = "A" in img.getbands() or ext_of(src) == "webp"
    fmt, ext = ("WEBP", "webp") if use_webp else ("JPEG", "jpg")
    base = img.convert("RGBA") if use_webp else _flatten(img)

    def encode(im, q):
        buf = io.BytesIO()
        im.save(buf, fmt, quality=q, **({"method": 6} if use_webp else {"optimize": True, "progressive": True}))
        return buf.getvalue()

    im = base
    best = None
    for _ in range(12):
        lo, hi = 10, 95
        while lo <= hi:
            mid = (lo + hi) // 2
            data = encode(im, mid)
            if len(data) <= target:
                best, lo = data, mid + 1
            else:
                hi = mid - 1
        if best is not None:
            break
        im = im.resize((max(1, int(im.width * 0.8)), max(1, int(im.height * 0.8))), Image.LANCZOS)
    if best is None:
        raise ConvertError(f"Couldn't get this image under {target_kb} KB")
    out = unique_path(src, ext, f"-{target_kb}KB")
    out.write_bytes(best)
    note = "" if im is base else f", resized to {im.width}×{im.height}"
    return Result([out], message=f"{_size(len(best))}{note}")


# ------------------------------------------------------------------ PDF
def _pdf_tool(src: Path, tool_id: str) -> Result:
    import pymupdf as fitz
    doc = fitz.open(str(src))
    try:
        if tool_id == "rotate":
            for page in doc:
                page.set_rotation((page.rotation + 90) % 360)
        elif tool_id == "strip":
            doc.set_metadata({})
            try:
                doc.del_xml_metadata()
            except Exception:
                pass
        elif tool_id == "compress":
            try:
                doc.rewrite_images(dpi_threshold=160, dpi_target=130, quality=70)
            except Exception:
                pass  # older PyMuPDF: lossless clean-up only
            try:
                doc.subset_fonts()
            except Exception:
                pass
        else:
            raise ConvertError("That tool doesn't work on PDFs")
        out = unique_path(src, "pdf", SUFFIX[tool_id])
        doc.save(str(out), garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
    finally:
        doc.close()
    msg = _saving(src, out) if tool_id == "compress" else ("Removed document metadata" if tool_id == "strip" else "")
    return Result([out], message=msg)


def _pdf_pages_as_images(src: Path, limit: int = 30):
    import pymupdf as fitz
    from PIL import Image
    with fitz.open(str(src)) as doc:
        for i, page in enumerate(doc):
            if i >= limit:
                break
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            yield Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


# ------------------------------------------------------------------ text & codes
def _extract_text(src: Path, kind: str) -> Result:
    from .ocr import ocr_image
    if kind == "pdf":
        import pymupdf as fitz
        with fitz.open(str(src)) as doc:
            text = "\n\n".join(p.get_text() for p in doc).strip()
        if len(text) < 20:  # scanned PDF -> OCR each page
            text = "\n\n".join(ocr_image(im) for im in _pdf_pages_as_images(src)).strip()
    elif kind == "image":
        text = ocr_image(_open_image(src))
    else:
        raise ConvertError("Extract text works on images and PDFs")
    if not text:
        raise ConvertError("No text found")
    out = unique_path(src, "txt", "-text")
    out.write_text(text + "\n", encoding="utf-8")
    return Result([out], text=text, message="Text copied to clipboard")


def _read_codes(src: Path, kind: str) -> Result:
    import zxingcpp
    if kind == "pdf":
        images = list(_pdf_pages_as_images(src, limit=10))
    elif kind == "svg":
        from .converters import render_svg
        images = [render_svg(src).convert("RGB")]
    else:
        images = [_open_image(src).convert("RGB")]
    found: list[str] = []
    for im in images:
        for code in zxingcpp.read_barcodes(im):
            if code.text and code.text not in found:
                found.append(code.text)
    if not found:
        raise ConvertError("No QR code or barcode found")
    text = "\n".join(found)
    return Result([], text=text, message="Copied to clipboard")
