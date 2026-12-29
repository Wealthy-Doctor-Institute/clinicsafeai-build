"""Pages as pictures: PDF pages rendered with PDFium, picture files opened with Pillow (contract
0.3.0, D-32). Everything stays in memory.

A PDF page is drawn as pdfminer.six reads it (documents/pdf_adapter.py): its whole media box,
turned by the page's rotation, without notes, links or form fields, so every position the
adapter records (points from the top-left corner) is the same spot in the picture. A picture file
is drawn upright (its orientation tag applied), one frame per page; its positions are pixels.

PDFium may not be used from two threads at once, so every call into it takes `_PDFIUM`.
"""

from __future__ import annotations

import io
import threading
from collections.abc import Iterator

from PIL import Image, ImageOps

_PDFIUM = threading.RLock()     # PDFium is not thread-safe; a writer holds it across nested calls
MAX_PIXELS = 60_000_000          # one page or frame; anything larger is refused, not decoded
MAX_FRAMES = 200


class PictureTooLarge(Exception):
    pass


def pixels_only(picture: Image.Image) -> Image.Image:
    """A new picture with the same pixels and nothing else: no comment, XMP, EXIF, colour profile or
    text chunk. Pillow writes a picture's own `info` (a JPEG comment, a colour profile) into every file
    it saves, so a download is always saved from one of these (R5.2, SEC-11)."""
    clean = Image.new(picture.mode, picture.size)
    clean.paste(picture)
    return clean


def pdf_page_count(data: bytes) -> int:
    import pypdfium2 as pdfium

    with _PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            return len(pdf)
        finally:
            pdf.close()


def whole_page(page) -> tuple[float, float, float, float]:
    """Has PDFium draw all of a page's media box, the area pdfminer.six reads, whatever its crop box says. Returns that box
    with its corners in order: left, bottom, right, top. An empty crop box means the media box; asking for the media box
    itself gives it as it is written, in reverse too, and nothing for one the page takes from the node above it."""
    page.set_cropbox(0, 0, 0, 0)
    return page.get_bbox()


def render_pdf_page(data: bytes, number: int, dpi: float) -> Image.Image:
    """Page `number` (1-based) of a PDF at `dpi`, as pdfminer.six lays it out."""
    import pypdfium2 as pdfium

    with _PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            page = pdf[number - 1]
            whole_page(page)
            width, height = page.get_size()
            if width * height * (dpi / 72.0) ** 2 > MAX_PIXELS:
                raise PictureTooLarge
            bitmap = page.render(scale=dpi / 72.0, draw_annots=False, may_draw_forms=False)
            return bitmap.to_pil().convert("RGB")
        finally:
            pdf.close()


def open_picture(data: bytes) -> Image.Image:
    """A picture file, checked for size before its pixels are decoded."""
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        picture = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError:
        raise PictureTooLarge from None
    if picture.width * picture.height > MAX_PIXELS:
        raise PictureTooLarge
    return picture


def picture_frames(picture: Image.Image) -> Iterator[Image.Image]:
    """Each frame of a picture file (several for a multi-page TIFF), upright, in RGB."""
    count = getattr(picture, "n_frames", 1)
    if count > MAX_FRAMES:
        raise PictureTooLarge
    for index in range(count):
        picture.seek(index)
        frame = ImageOps.exif_transpose(picture.copy()).convert("RGB")
        frame.info = {}                              # pixels only: no comment, profile or text (SEC-11)
        yield frame


def picture_frame(data: bytes, number: int) -> Image.Image:
    for index, frame in enumerate(picture_frames(open_picture(data)), start=1):
        if index == number:
            return frame
    raise IndexError("no such frame")
