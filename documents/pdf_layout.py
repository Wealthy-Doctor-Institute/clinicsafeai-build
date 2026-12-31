"""PDF download as real text on the page's look (contract 0.7.0, decision D-45).

Each page of the download is built new, with PDFium:

1. the background: a picture of the source page with every text object removed, so what is left is
   lines, boxes, shading, shapes and pictures. It is painted as a page download is (D-32): each
   picture area white except the words read from it, each replaced word read from a picture (and
   each word that moves, below) white, and each area the reviewer covered dark grey. A word of the source's own text
   keeps the picture under it only where this app read the same word in the picture (`PageWork.seen`); behind typed text the
   picture gives way to its plain colour;
2. the redacted text of every unit on the page, as real text: each word of the text layer at its
   own origin, size and colour, in the built-in PDF font closest to the source's (Helvetica, Times
   or Courier, bold and italic as in the source), stretched to the width it had; each replacement
   (a code, a year) black on a light grey band where what it replaces began; the words after it
   on its line move to make room or close up, and the replacement is made smaller only where the
   line cannot grow (`_Plan.line`). Words read from pictures (a scan, a pasted label) and the
   source's own invisible text layer lie over the picture as invisible text, so they can be
   selected and searched; where a replacement there needs room, the words after it on its row
   are written in visible text in their new place. So is a word of that layer whose picture is not on the page because the
   app could not read it. Where the app read something else, the page has what it read. Text under an area the reviewer
   covered is not written.

Nothing else from the source is in the file: no font, property, note, link, form field, bookmark,
attached file or script. Its text is the redacted text and nothing else, so the download re-scan
and Restore names read the codes exactly (`text_layer`, documents/restore.py). A few signs the
built-in fonts lack are written in their usual plain form (PLAIN_SIGNS: "≥" as ">=").

A page shown turned (/Rotate) is written as it is shown. Text the built-in fonts cannot show, text
turned on the page as it is shown, a page whose text cannot all be removed or a block that mixes
visible and invisible text raise LayoutError; the page writer then makes the picture download
(D-32).
"""

from __future__ import annotations

import ctypes
import hashlib
import io
import re
from collections.abc import Callable

from PIL import Image, ImageDraw, ImageStat

from contracts import CanonicalDocument, CoveredArea, DocumentResult

from . import pages
from ._page_work import OFF, Sheet, page_work, places_read
from ._styled import applied, segments
from .form_values import TYPED
from .pdf_adapter import char_styles

OUTPUT_DPI = 200                    # the background picture, as page downloads (page_writer.OUTPUT_DPI)
JPEG_QUALITY = 88
MAX_PICTURE_SIDE = 3000             # picture files, as page downloads
COVER = (217, 217, 217)             # behind a replacement
AREA = (70, 70, 70)                 # an area the reviewer covered
BLANK = (255, 255, 255)             # the unread part of a picture
MIN_STRETCH, MAX_STRETCH = 0.55, 1.6
CODE_SIZES = (1.0, 0.9, 0.8, 0.7, 0.6)   # a replacement may be drawn down to 0.6 of the line's size ...
CODE_SQUEEZE = 0.8                       # ... squeezed sideways to no less than 0.8 of its width,
LAST_SQUEEZE = 0.5                       # and only where nothing else fits down to 0.5
CAP_HEIGHT = 0.74                        # a word read from a picture is about this share of the type's size
GOOD_SIZE = 0.8                          # size times squeeze: smaller only past the text margin fails too
_SUBSET = re.compile(r"^[A-Z]{6}\+")
_DATE = re.compile(rb"(/(?:CreationDate|ModDate)\s*\(D:)(\d{1,14})")
_FILE_ID = re.compile(rb"(/ID\s*\[\s*<)([0-9A-F]{32})(>\s*<)([0-9A-F]{32})(>\s*\]\s*>>\s*startxref\s+\d+\s+%%EOF\s*)$")
_INVISIBLE_MODES = (3, 7)           # neither filled nor stroked: an OCR layer, a clipping path
STANDARD_FONTS = frozenset({
    "Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique",
    "Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic",
    "Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique"})
PLAIN_SIGNS = {
    "≥": ">=", "≤": "<=", "→": "->", "←": "<-", "↔": "<->", "⇒": "=>",
    "≈": "~", "≠": "!=", "−": "-", "‐": "-", "‑": "-", "‒": "-", "⁃": "-",
    "✓": "v", "✔": "v", "✗": "x", "✘": "x", "●": "•", "▪": "•",
    "■": "•", "◦": "o", "∙": "·", "′": "'", "″": '"', "⁄": "/",
    "∕": "/", "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
    " ": " ", " ": " ", " ": " ", " ": " ", "​": "", "﻿": "", " ": " ",
}


def _same_each_time(data: bytes) -> bytes:
    """PDFium writes the time it saved a file, and a random identifier. The file carries 2000-01-01
    instead (as page downloads, D-32) and the first half of the digest of its own bytes, so writing the
    same download twice gives the same file (D-58). The same number of bytes, so the cross-reference table stays
    right."""
    data = _DATE.sub(lambda m: m.group(1) + b"20000101000000"[:len(m.group(2))], data)
    if (found := _FILE_ID.search(data, max(0, len(data) - 512))) is None:
        return data
    own = hashlib.sha256(data[:found.start()]).hexdigest()[:32].upper().encode("ascii")
    return data[:found.start()] + found.expand(rb"\g<1>" + own + rb"\g<3>" + own + rb"\g<5>")


class LayoutError(Exception):
    """This file cannot be written as real text on its pages; the picture download is used."""


def _raw():
    import pypdfium2.raw as raw

    return raw


def drawable(text: str) -> str:
    """`text` as the built-in fonts can draw it (Windows-1252), with PLAIN_SIGNS. Raises LayoutError
    for anything else."""
    out = "".join(PLAIN_SIGNS.get(ch, ch) for ch in text)
    try:
        out.encode("cp1252")
    except UnicodeEncodeError:
        raise LayoutError("characters the built-in fonts cannot show") from None
    return out


# -- fonts --------------------------------------------------------------------------------------------
_SERIF = ("times", "serif", "georgia", "cambria", "garamond", "book", "palatino", "minion", "century",
          "baskerville", "bodoni", "caslon", "roman", "constantia", "charter")
_MONO = ("courier", "mono", "consolas", "menlo", "inconsolata", "typewriter", "lucidaconsole")


def standard_font(name: str) -> str:
    """The built-in PDF font closest to a source font name ("ABCDEF+Calibri-Bold" -> Helvetica-Bold)."""
    base = _SUBSET.sub("", name or "").lower().replace(" ", "")
    bold = any(w in base for w in ("bold", "black", "heavy", "semibold", "demi"))
    italic = any(w in base for w in ("italic", "oblique", "slant"))
    if any(w in base for w in _MONO):
        variants = ("Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique")
    elif any(w in base for w in _SERIF) and "sans" not in base:
        variants = ("Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic")
    else:
        variants = ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique")
    return variants[(1 if bold else 0) + (2 if italic else 0)]


def advance(text: str, font: str) -> float:
    """Width of `text` in a built-in font at size 1 (the fonts' published metrics; PDFium does not
    kern simple text)."""
    from pdfminer.fontmetrics import FONT_METRICS

    widths = FONT_METRICS[font][1]
    return sum(widths.get(ch, 500) for ch in text) / 1000.0


def _wide(text: str):
    data = (text + "\0").encode("utf-16-le")
    return ctypes.create_string_buffer(data, len(data))


def _bounds(obj) -> tuple[float, float, float, float]:
    c = _raw()
    left, bottom, right, top = (ctypes.c_float() for _ in range(4))
    if not c.FPDFPageObj_GetBounds(obj, ctypes.byref(left), ctypes.byref(bottom), ctypes.byref(right), ctypes.byref(top)):
        return (0.0, 0.0, 0.0, 0.0)
    return (left.value, bottom.value, right.value, top.value)


class _Page:
    """One page of the download being built. Coordinates are PDF points from the lower-left corner."""

    def __init__(self, pdf, width: float, height: float) -> None:
        self.pdf, self.width, self.height = pdf, width, height
        self.page = pdf.new_page(width, height)
        self.fonts: dict[str, object] = {}

    def background(self, jpeg: bytes) -> None:
        import pypdfium2 as pdfium

        image = pdfium.PdfImage.new(self.pdf)
        image.load_jpeg(io.BytesIO(jpeg), inline=True)
        image.set_matrix(pdfium.PdfMatrix().scale(self.width, self.height))
        self.page.insert_obj(image)

    def _font(self, name: str):
        if name not in self.fonts:
            handle = _raw().FPDFText_LoadStandardFont(self.pdf.raw, name.encode("ascii"))
            if not handle:
                raise LayoutError("a built-in font could not be loaded")
            self.fonts[name] = handle
        return self.fonts[name]

    def _object(self, text: str, font: str, size: float):
        c = _raw()
        obj = c.FPDFPageObj_CreateTextObj(self.pdf.raw, self._font(font), ctypes.c_float(size))
        if not obj:
            raise LayoutError("text could not be placed")
        if not c.FPDFText_SetText(obj, ctypes.cast(_wide(text), c.FPDF_WIDESTRING)):
            c.FPDFPageObj_Destroy(obj)
            raise LayoutError("text could not be placed")
        return obj

    def run(self, ops: list[tuple]) -> None:
        for op in ops:
            if op[0] == "rect":
                self.rect(*op[1:])
            else:
                text, font, size, x, y, stretch, color, visible = op[1:]
                self.text(text, font, size, x, y, stretch, color, visible)

    def text(self, text: str, font: str, size: float, x: float, y: float, stretch: float = 1.0,
             color: tuple[int, int, int] = (0, 0, 0), visible: bool = True) -> None:
        """`text` with its baseline starting at (x, y), stretched sideways by `stretch`."""
        c = _raw()
        obj = self._object(text, font, size)
        c.FPDFPageObj_Transform(obj, stretch, 0, 0, 1, x, y)
        c.FPDFPageObj_SetFillColor(obj, *color, 255)
        if not visible:
            c.FPDFTextObj_SetTextRenderMode(obj, c.FPDF_TEXTRENDERMODE_INVISIBLE)
        c.FPDFPage_InsertObject(self.page.raw, obj)

    def rect(self, x: float, y: float, w: float, h: float, color: tuple[int, int, int]) -> None:
        c = _raw()
        path = c.FPDFPageObj_CreateNewRect(ctypes.c_float(x), ctypes.c_float(y), ctypes.c_float(w), ctypes.c_float(h))
        c.FPDFPageObj_SetFillColor(path, *color, 255)
        c.FPDFPath_SetDrawMode(path, c.FPDF_FILLMODE_ALTERNATE, 0)
        c.FPDFPage_InsertObject(self.page.raw, path)

    def close(self) -> None:
        c = _raw()
        ok = c.FPDFPage_GenerateContent(self.page.raw)
        for handle in self.fonts.values():
            c.FPDFFont_Close(handle)
        self.page.close()
        if not ok:
            raise LayoutError("the page could not be written")


# -- the source page without its text -----------------------------------------------------------------
def _objects(page_raw, form=None) -> list:
    """What a page, or a form on it, is drawn with."""
    c = _raw()
    if form is None:
        return [c.FPDFPage_GetObject(page_raw, i) for i in range(c.FPDFPage_CountObjects(page_raw))]
    return [c.FPDFFormObj_GetObject(form, i) for i in range(c.FPDFFormObj_CountObjects(form))]


def _strip(page_raw, form=None, invisible: list | None = None) -> None:
    """Remove every text object of a page, inside forms too; the bounds of page-level invisible
    text go to `invisible`. Raises LayoutError for invisible text inside a form (not placed)."""
    c = _raw()
    for obj in _objects(page_raw, form):
        kind = c.FPDFPageObj_GetType(obj)
        if kind == c.FPDF_PAGEOBJ_TEXT:
            if c.FPDFTextObj_GetTextRenderMode(obj) in _INVISIBLE_MODES:
                if form is not None:
                    raise LayoutError("invisible text inside a form")
                if invisible is not None:
                    invisible.append(_bounds(obj))
            done = c.FPDFPage_RemoveObject(page_raw, obj) if form is None else c.FPDFFormObj_RemoveObject(form, obj)
            if not done:
                raise LayoutError("text could not be removed from the page")
            c.FPDFPageObj_Destroy(obj)
        elif kind == c.FPDF_PAGEOBJ_FORM:
            _strip(page_raw, obj, invisible)


def _strip_the_rest(page_raw, form=None) -> None:
    """Remove everything but the text of a page, inside forms too, and make the text black."""
    c = _raw()
    for obj in _objects(page_raw, form):
        kind = c.FPDFPageObj_GetType(obj)
        if kind == c.FPDF_PAGEOBJ_TEXT:
            c.FPDFPageObj_SetFillColor(obj, 0, 0, 0, 255)
        elif kind == c.FPDF_PAGEOBJ_FORM:
            _strip_the_rest(page_raw, obj)
        elif c.FPDFPage_RemoveObject(page_raw, obj) if form is None else c.FPDFFormObj_RemoveObject(form, obj):
            c.FPDFPageObj_Destroy(obj)
        else:
            raise LayoutError("a picture could not be removed from the page")


def text_alone(source: bytes, number: int, dpi: float) -> Image.Image:
    """The visible text of page `number` in black on white, without anything else the page shows. White when the rest of the
    page cannot be taken away."""
    import pypdfium2 as pdfium

    with pages._PDFIUM:
        pdf = pdfium.PdfDocument(source)
        try:
            page = pdf[number - 1]
            pages.whole_page(page)
            try:
                _strip_the_rest(page.raw)
            except LayoutError:
                width, height = page.get_size()
                return Image.new("L", (int(width * dpi / 72) + 1, int(height * dpi / 72) + 1), 255)
            return page.render(scale=dpi / 72.0, draw_annots=False, may_draw_forms=False).to_pil().convert("L")
        finally:
            pdf.close()


def textless(source: bytes, number: int, dpi: float = OUTPUT_DPI, strict: bool = True, drawn: bool = True):
    """(picture of page `number` as it is shown, without any of its text, at `dpi`; its width and
    height in points as shown; boxes of the page's invisible text from the top-left corner). Without
    `drawn` the picture is None and the rest is the same, sooner. With
    `strict`, raises LayoutError for text left after removal (checked by reading the page's text)."""
    import pypdfium2 as pdfium

    with pages._PDFIUM:
        pdf = pdfium.PdfDocument(source)
        try:
            page = pdf[number - 1]
            turn = page.get_rotation() % 360
            x0, y0, x1, y1 = pages.whole_page(page)
            width, height = (y1 - y0, x1 - x0) if turn in (90, 270) else (x1 - x0, y1 - y0)
            if width * height * (dpi / 72.0) ** 2 > pages.MAX_PIXELS:
                raise pages.PictureTooLarge
            invisible: list = []
            try:
                _strip(page.raw, invisible=invisible)
            except LayoutError:
                if strict:
                    raise
            _raw().FPDFPage_GenerateContent(page.raw)
            if strict:
                textpage = page.get_textpage()
                try:
                    left = textpage.get_text_range()
                finally:
                    textpage.close()
                if left.strip():
                    raise LayoutError("text is left on the page")
            boxes = [_shown((x0, y0, x1, y1), turn, box) for box in invisible]
            picture = None
            if drawn:
                picture = page.render(scale=dpi / 72.0, draw_annots=False, may_draw_forms=False).to_pil().convert("RGB")
            return picture, float(width), float(height), boxes
        finally:
            pdf.close()


def _shown(media, turn: int, box) -> tuple[float, float, float, float]:
    """A box in the page's own space (left, bottom, right, top) as it is shown, from the top-left
    corner, on a page turned `turn` degrees clockwise, as pdfminer.six places the text."""
    x0, y0, x1, y1 = media

    def point(x: float, y: float) -> tuple[float, float]:
        if turn == 90:
            return y - y0, x - x0
        if turn == 180:
            return x1 - x, y - y0
        if turn == 270:
            return y1 - y, x1 - x
        return x - x0, y1 - y

    corners = [point(box[0], box[1]), point(box[2], box[3])]
    return (min(c[0] for c in corners), min(c[1] for c in corners), max(c[0] for c in corners), max(c[1] for c in corners))


# -- placing --------------------------------------------------------------------------------------------
def _px(box, scale: float, pad: float = 0.0) -> tuple[int, int, int, int]:
    return (int((box[0] - pad) * scale), int((box[1] - pad) * scale),
            int((box[2] + pad) * scale + 0.999), int((box[3] + pad) * scale + 0.999))


def _inside(box, area, slack: float = 0.0) -> bool:
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return area[0] - slack <= x <= area[2] + slack and area[1] - slack <= y <= area[3] + slack


def _same_line(a, b) -> bool:
    return abs(a[1] - b[1]) <= (b[3] - b[1]) / 2


def _word_spans(boxes, start: int = 0, end: int | None = None, text: str | None = None) -> list[tuple[int, int]]:
    """(i, j) of each run of drawn characters on one line between `start` and `end`; with `text`
    (the redacted text from `start`, one character per position), a space also ends a word."""
    end = len(boxes) if end is None else end
    out, first = [], None
    for i in range(start, end + 1):
        box = boxes[i] if i < end else None
        if box is not None and text is not None and text[i - start].isspace():
            box = None
        breaks = box is None or (first is not None and (box[0] < boxes[i - 1][0] - 1 or not _same_line(box, boxes[i - 1])))
        if breaks and first is not None:
            out.append((first, i))
            first = None
        if box is not None and first is None:
            first = i
    return out


def _span_box(boxes, i: int, j: int):
    drawn = [b for b in boxes[i:j] if b]
    return (min(b[0] for b in drawn), min(b[1] for b in drawn), max(b[2] for b in drawn), max(b[3] for b in drawn))


def _line_boxes(boxes, start: int, end: int) -> list:
    """The box of each line of the characters start..end."""
    return [_span_box(boxes, i, j) for i, j in _word_spans_lines(boxes, start, end)]


def _word_spans_lines(boxes, start: int, end: int) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for i in range(start, min(end, len(boxes))):
        if boxes[i] is None:
            continue
        if out and _same_line(boxes[i], boxes[out[-1][1] - 1]) and boxes[i][0] >= boxes[out[-1][1] - 1][0] - 1:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1])
    return [(a, b) for a, b in out]


def _same_row(a, b) -> bool:
    """Two word boxes on one row: the middle of each is within the other's height."""
    return b[1] <= (a[1] + a[3]) / 2 <= b[3] or a[1] <= (b[1] + b[3]) / 2 <= a[3]


def _one_for_each_place(items: list[_Item]) -> list[_Item]:
    """The words of a picture without those that stand at the place of another. What this app read in the picture comes
    before the source's own text of it, but a replacement in either comes before a word that is kept: no word stays under it."""
    layer, read = [i for i in items if i.layer], [i for i in items if not i.layer]
    if not layer or not read:
        return items
    read = [r for r in read if r.code or not any(w.code and _on_one_place(r.box, w.box) for w in layer)]
    return read + [w for w in layer if not any(_on_one_place(r.box, w.box) for r in read)]


def _on_one_place(a, b) -> bool:
    width, height = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return width > 0.3 * min(a[2] - a[0], b[2] - b[0]) and height > 0.3 * min(a[3] - a[1], b[3] - b[1])


def _covered(box, areas) -> bool:
    return any(_inside(box, a.bbox) for a in areas)


class _Item:
    """A kept word (its runs) or a replacement (its text and the style of what it replaces) on one
    line, with the box it had in the source. `picture`: read from a picture, so its pixels are on
    the page and it is written invisibly while it keeps its place. `layer`: from the source's own invisible text; then
    `spots` are the boxes it was read in, and `unread` says that its pixels are not on the page, because it was not."""

    __slots__ = ("box", "runs", "code", "style", "picture", "band", "layer", "spots", "unread")

    def __init__(self, box, runs: list | None = None, code: str = "", style: tuple | None = None, picture: bool = False,
                 band: bool = True, layer: bool = False, spots: list | None = None, unread: bool = False) -> None:
        self.box, self.runs, self.code, self.style, self.picture = box, runs or [], code, style, picture
        self.band, self.layer, self.spots, self.unread = band, layer, spots or [], unread


class _Plan:
    """What one page of the download shows: drawing operations in order, and the words read from a
    picture that moved (their pixels are painted white before the picture is placed)."""

    def __init__(self, width: float, height: float, factor: float, units, by_unit, areas, invisible: set[str], seen: dict) -> None:
        self.width, self.height, self.factor = width, height, factor
        self.seen = {u.unit_id: seen.get((u.locator.page, u.char_boxes), ()) for u in units if u.unit_id in invisible}
        self.by_unit, self.areas, self.invisible = by_unit, areas, invisible
        self.drawn = [b for u in units for b in u.char_boxes if b]
        self.margin = max((b[2] for b in self.drawn), default=width / factor)
        self.ops: list[tuple] = []
        self.moved: list = []
        self.pool: list[_Item] = []

    def y(self, top: float) -> float:
        return self.height - top * self.factor

    def room(self, box, right: float) -> tuple[float, float]:
        """How far right a line that ends at `right` may grow, in page units: (near, far). Both stop
        before the next character drawn on its line by any unit (a table cell is a unit of its
        own). Otherwise `near` is the page's text margin (the right edge of its text, plus a
        little) and `far` half an inch from the page's edge: a line goes past its margin only where
        its replacements would otherwise be smaller than GOOD_SIZE."""
        after = [b[0] for b in self.drawn if b[0] >= right - 0.5 and b[1] < box[3] and b[3] > box[1]]
        if after:
            limit = max(right, min(after) - max(1.5, (box[3] - box[1]) * 0.35))
            return limit, limit
        edge = self.width / self.factor
        return max(right, min(edge - 18.0, self.margin + 24.0)), max(right, edge - 36.0)

    def settled(self) -> _Plan:
        """The finished plan, to be kept: without the working lists, which hold the whole page."""
        self.drawn, self.by_unit, self.areas, self.seen = [], {}, [], {}
        return self

    # -- the units --------------------------------------------------------------------------------
    def unit(self, unit, shared: str, style: list | None) -> None:
        """A block of the source's visible text layer (`style` given) or of words read from a
        picture or the source's invisible text layer: kept words and replacements, line by line."""
        boxes = unit.char_boxes
        pieces = segments(len(boxes), shared, self.by_unit.get(unit.unit_id, []))
        if pieces is None:
            raise LayoutError("the shared text does not follow the findings")
        picture, layer = style is None, unit.unit_id in self.invisible
        answers = self.seen.get(unit.unit_id, ())
        gone, off = ([(start, end) for start, end, place in answers if place == answer] for answer in (None, OFF))
        items: list[_Item] = []
        for piece in pieces:
            if piece[0] == "keep":
                _, text, start, _ = piece
                for i, j in _word_spans(boxes, start, start + len(text), text):
                    box = _span_box(boxes, i, j)
                    if _covered(box, self.areas) or any(a < j and i < b for a, b in off):
                        continue
                    if picture:
                        word = drawable(text[i - start:j - start])
                        if word.strip():
                            items.append(_Item(box, runs=[(word, self.read_style(box), (box[2] - box[0]) * self.factor)],
                                               picture=True, layer=layer, spots=places_read(answers, boxes, i, j),
                                               unread=any(a < j and i < b for a, b in gone)))
                    else:
                        items.append(_Item(box, runs=self.runs(boxes, style, text, start, i, j)))
                continue
            _, text, start, end, finding = piece
            lines = _line_boxes(boxes, start, max(end, start + 1))
            if not text or not lines or _covered(lines[0], self.areas):
                continue
            if picture:
                items.append(_Item(lines[0], code=drawable(text), style=self.read_style(lines[0]), picture=True,
                                   band=banded(finding), layer=layer))
                continue
            first = next(k for k in range(start, len(boxes)) if boxes[k] is not None)
            if not style[first][4]:
                raise LayoutError("rotated text")
            items.append(_Item(lines[0], code=drawable(text), style=style[first], band=banded(finding)))
        if picture:
            self.pool.extend(items)          # text recognition cuts a line into blocks: laid out by row (`finish`)
            return
        line: list[_Item] = []
        for item in items:
            if line and not (_same_line(item.box, line[-1].box) and item.box[0] >= line[-1].box[0] - 1):
                self.line(line)
                line = []
            line.append(item)
        if line:
            self.line(line)

    def finish(self) -> None:
        """The words read from pictures, in rows across the blocks text recognition made, top to
        bottom and left to right, so a replacement can move what follows it on its row."""
        rows: list[list[_Item]] = []
        for item in sorted(_one_for_each_place(self.pool), key=lambda i: (i.box[1], i.box[0])):
            row = next((r for r in rows if _same_row(item.box, r[0].box)), None)
            if row is None:
                rows.append([item])
            else:
                row.append(item)
        for row in rows:
            row.sort(key=lambda i: i.box[0])
            heights = sorted(i.box[3] - i.box[1] for i in row)
            bottoms = sorted(i.box[3] for i in row)
            size = heights[(len(heights) - 1) // 2] * self.factor / CAP_HEIGHT     # most words have a capital or a tall letter
            baseline = self.y(bottoms[len(bottoms) // 2])                   # most words have no descender
            for item in row:
                style = ("Helvetica", max(1.0, size), (0, 0, 0), (item.box[0] * self.factor, baseline), True)
                item.style = style if item.code else None
                item.runs = [(piece, style, width) for piece, _, width in item.runs]
            self.line(row)
        self.pool = []

    def read_style(self, box) -> tuple:
        """How a word read from a picture is written: Helvetica, sized to its box."""
        height = (box[3] - box[1]) * self.factor
        return ("Helvetica", max(1.0, height * 1.1), (0, 0, 0), (box[0] * self.factor, self.y(box[3]) + 0.15 * height), True)

    def runs(self, boxes, style: list, text: str, start: int, i: int, j: int) -> list[tuple]:
        """A kept word in runs of one font, size and colour: (text, style, width in points)."""
        out, k = [], i
        while k < j:
            m = k + 1
            while m < j and style[m][:3] == style[k][:3]:
                m += 1
            if not style[k][4]:
                raise LayoutError("rotated text")
            piece = drawable(text[k - start:m - start])
            if piece.strip():
                out.append((piece, style[k], (boxes[m - 1][2] - boxes[k][0]) * self.factor))
            k = m
        return out

    # -- one line -----------------------------------------------------------------------------------
    def line(self, items: list[_Item]) -> None:
        """One line. A replacement takes the room it needs: the words after it on the line move
        right, and back left after a shorter one, keeping the space they had; a word after a wider
        gap (a tab stop, a column) keeps its place unless a replacement reaches it. Words read from
        a picture only move right, where a replacement reaches them: then they are written in
        visible text and their pixels painted white. The line may grow to the next text on its
        line or to the page's text margin; where it would go further, the replacements are made
        smaller (CODE_SIZES, CODE_SQUEEZE)."""
        right = max(item.box[2] for item in items)
        if not any(item.code for item in items):
            placed = [(item, item.box[0] * self.factor, 0.0, 0.0) for item in items]
        else:
            near, far = self.room(items[-1].box, right)
            tries = sorted(((k, q) for k in CODE_SIZES for q in (1.0, 0.9, CODE_SQUEEZE)),
                           key=lambda t: (-t[0] * t[1], -t[0]))
            plans = ([(k, q, near) for k, q in tries if k * q >= GOOD_SIZE] + [(k, q, far) for k, q in tries]
                     + [(CODE_SIZES[-1], LAST_SQUEEZE, far)])
            for k, q, limit in plans:
                placed, end = self.place(items, k, q)
                if end <= limit * self.factor + 0.01:
                    break
        for item, x, width, size in placed:
            if item.code:
                s = item.style
                font = standard_font(s[0])
                line = (item.box[3] - item.box[1]) * self.factor
                if item.band:
                    self.ops.append(("rect", x - 0.6, s[3][1] - 0.24 * line, width + 1.2, line * 1.02, COVER))
                color = (0, 0, 0) if item.band else s[2]
                self.ops.append(("text", item.code, font, size, x, s[3][1], width / measure(item.code, font, size), color, True))
                self.ops.append(("text", " ", font, size, x + width, s[3][1], 1.0, (0, 0, 0), False))
                continue
            shift = x - item.box[0] * self.factor
            visible = not item.picture
            if item.picture and (abs(shift) > 0.25 or item.unread):
                self.moved += [item.box, *item.spots]
                visible = True
            for n, (piece, s, run_width) in enumerate(item.runs):
                font = standard_font(s[0])
                stretch = run_width / measure(piece, font, s[1])
                stretch = max(MIN_STRETCH, min(MAX_STRETCH, stretch)) if visible else max(0.1, min(5.0, stretch))
                tail = " " if n == len(item.runs) - 1 else ""
                self.ops.append(("text", piece + tail, font, s[1], s[3][0] + shift, s[3][1], stretch, s[2], visible))

    def place(self, items: list[_Item], k: float, squeeze: float) -> tuple[list[tuple], float]:
        """Where each item of a line goes with replacements at `k` of their size, squeezed to
        `squeeze`: ([(item, x, width, size)], right end), in points."""
        out, delta, end = [], 0.0, 0.0
        for n, item in enumerate(items):
            x0, x1 = item.box[0] * self.factor, item.box[2] * self.factor
            x = x0 + delta
            if not item.code:
                out.append((item, x, x1 - x0, 0.0))
                end = max(end, x + x1 - x0)
                continue
            s = item.style
            size = s[1] * k
            width = measure(item.code, standard_font(s[0]), size) * squeeze
            out.append((item, x, width, size))
            end = max(end, x + width)
            following = items[n + 1] if n + 1 < len(items) else None
            if following is None:
                continue
            space = 0.27 * s[1]
            gap = following.box[0] * self.factor - x1
            if gap <= 2.5 * space and not following.picture:
                delta += width - (x1 - x0)                 # the next word keeps the space it had
            else:
                delta += max(0.0, x + width + space - (following.box[0] * self.factor + delta))
        return out, end


_CODE_SHAPE = re.compile(r"\[[A-Z_]+(?:-[0-9A-Z]{6})?\]")


def banded(finding) -> bool:
    """Whether a replacement is drawn on a grey band: a code, a shortened date or ZIP code, an
    age over 89. A detail Safe Harbor lets stay (a state, an age under 90) and the reviewer's own
    wording are drawn as text of the page."""
    replacement = getattr(finding, "replacement", "") or ""
    category = getattr(finding, "category", "")
    if category == "WORDING":
        return False
    if _CODE_SHAPE.fullmatch(replacement) or category in ("DATE", "ZIP"):
        return True
    return category == "AGE" and "+" in replacement


def measure(text: str, font: str, size: float) -> float:
    """The advance width of `text` in a built-in font: what the next word's position follows."""
    return max(0.01, advance(text, font) * size)


def _paint(page, units, by_unit, areas, invisible_units: set[str], moved: list, seen: dict) -> tuple:
    """
    What is painted on the picture of a page without its text, as plain values, so that a page is
    drawn again only when this changes.

    Returns:
        tuple: (what, box in page units) in order: "blank" for each picture area, with "keep" for the
        words read from it (D-32) and "plain" for the typed text over it, which is written there again; "blank" for each
        replaced word and each word that moved where it was
        in the picture (they are written as text), and for faces and codes, whatever was read in them
        (D-47), with their margin in points; "tick" for each ticked box of a form (D-65); "area" for each area the reviewer covered.
    """
    out, words = [], []
    for unit in units if page.pictures else ():
        answers = seen.get((page.number, unit.char_boxes), ())
        if unit.unit_id in invisible_units:
            words += [("keep", 1.0, box) for _, _, box in answers if box]
        else:
            what = "keep" if unit.locator.kind == "picture" else "plain"
            words += [(what, 1.0, _span_box(unit.char_boxes, i, j)) for i, j in _word_spans(unit.char_boxes)]
    words.sort(key=lambda word: word[0], reverse=True)         # "plain" first: what was read in a picture is kept beside typed text
    for area in page.pictures:
        out.append(("blank", 0.0, tuple(area)))
        out += [word for word in words if _inside(word[2], area)]
    out += [("tick", 0.0, tuple(box)) for box in page.ticks]
    for unit in units:
        if unit.locator.kind != "picture" and unit.unit_id not in invisible_units:
            continue                                   # typed text is not in the picture
        for f in applied(by_unit.get(unit.unit_id, [])):                                 # its replacement is on a band over it
            out += [("blank", 1.0, box) for box in _line_boxes(unit.char_boxes, f.start, f.end)]
            out += [("blank", 1.0, box) for box in places_read(seen.get((page.number, unit.char_boxes), ()), unit.char_boxes, f.start, f.end)]
    out += [("blank", 1.0, box) for box in moved]
    out += [("blank", 2.0, tuple(box)) for _kind, box in page.marks]
    out += [("area", 0.0, tuple(area.bbox)) for area in areas]
    return tuple(out)


def _painted(picture: Image.Image, scale: float, paint: tuple) -> bytes:
    """The picture with `paint` on it, as the JPEG a download holds."""
    from .page_writer import draw_tick

    original = picture.copy() if any(what in ("keep", "plain") for what, _, _ in paint) else picture
    draw = ImageDraw.Draw(picture)
    for what, margin, box in paint:
        spot = _px(box, scale, margin)
        if what == "keep":
            picture.paste(original.crop(spot), spot[:2])
        elif what == "plain":
            draw.rectangle(spot, fill=tuple(ImageStat.Stat(original.crop(spot)).median))
        elif what == "tick":
            draw_tick(draw, scale, box)
        else:
            draw.rectangle(spot, fill=BLANK if what == "blank" else AREA)
    buffer = io.BytesIO()
    pages.pixels_only(picture.convert("RGB")).save(buffer, format="JPEG", quality=JPEG_QUALITY)
    return buffer.getvalue()


def _invisible_units(units, boxes: list) -> set[str]:
    """Units of the text layer drawn invisibly in the source (a scan's OCR layer)."""
    out = set()
    for unit in units:
        if unit.locator.kind != "page_block" or unit.locator.field == TYPED:      # a form is on top of the page, never in it
            continue
        drawn = [b for b in unit.char_boxes if b]
        inside = sum(any(_inside(b, box, 0.5) for box in boxes) for b in drawn)
        if inside == len(drawn) and drawn:
            out.add(unit.unit_id)
        elif inside:
            raise LayoutError("visible and invisible text in one block")
    return out


class _Download:
    """The "pdf" download of a PDF or picture file as real text on the page's look, page by page. What does
    not change with a decision is kept with the document (documents/_page_work.py): how the source's
    characters are drawn, the look of each page, and the plan of each page whose own text, items and
    covered areas are as they were. Used under `pages._PDFIUM`."""

    def __init__(self, source: bytes, doc: CanonicalDocument, result: DocumentResult, areas: list[CoveredArea]) -> None:
        if result.job_id != doc.job_id:
            raise ValueError("result does not belong to this document")
        if not doc.pages:
            raise LayoutError("no pages")
        self.source, self.doc, self.result = source, doc, result
        self.is_pdf = doc.source_type == "pdf"
        self.work = page_work(doc)
        if self.work.styles is None:
            self.work.styles = char_styles(source) if self.is_pdf else {}
        self.pages = {p.number: p for p in doc.pages}
        self.units: dict[int, list] = {number: [] for number in self.pages}
        for unit in doc.units:
            if (not unit.hidden and unit.char_boxes and unit.locator.kind in ("page_block", "picture")
                    and unit.locator.page in self.units):
                self.units[unit.locator.page].append(unit)
        self.by_unit: dict[str, list] = {}
        for f in result.findings:
            self.by_unit.setdefault(f.unit_id, []).append(f)
        self.areas: dict[int, list[CoveredArea]] = {}
        for area in areas:
            self.areas.setdefault(area.page, []).append(area)

    def draw(self, number: int) -> tuple[Image.Image, float]:
        """A page without its text, and the scale from page units to its pixels. Notes its sheet."""
        if self.is_pdf:
            picture, width, height, invisible = textless(self.source, number)
            scale = OUTPUT_DPI / 72.0
        else:
            from .page_writer import _page_picture

            picture, scale = _page_picture(self.source, self.doc, number, OUTPUT_DPI, MAX_PICTURE_SIDE)
            width, height, invisible = picture.width * 72.0 / OUTPUT_DPI, picture.height * 72.0 / OUTPUT_DPI, []
        self.work.sheets.setdefault(number, Sheet(width, height, invisible))
        return picture, scale

    def sheet(self, number: int) -> Sheet:
        if number not in self.work.sheets:
            if self.is_pdf:
                self.work.sheets[number] = Sheet(*textless(self.source, number, drawn=False)[1:])
            else:
                self.draw(number)
        return self.work.sheets[number]

    def plan(self, number: int) -> _Plan:
        """What the page shows; raises LayoutError when it cannot be real text."""
        units = self.units[number]
        state = ([self.result.redacted_units.get(u.unit_id) for u in units],
                 [(f.unit_id, f.start, f.end, f.status, f.category, f.replacement) for u in units
                  for f in self.by_unit.get(u.unit_id, ())],
                 [a.bbox for a in self.areas.get(number, ())])
        kept = self.work.plans.get(number)
        if kept is None or kept[0] != state:
            try:
                kept = (state, self._planned(number))
            except LayoutError as exc:
                kept = (state, str(exc))         # not the exception: its traceback holds the document
            self.work.plans[number] = kept
        if isinstance(kept[1], str):
            raise LayoutError(kept[1])
        return kept[1]

    def _planned(self, number: int) -> _Plan:
        page, units, sheet = self.pages[number], self.units[number], self.sheet(number)
        invisible = _invisible_units(units, sheet.invisible) if self.is_pdf else set()
        plan = _Plan(sheet.width, sheet.height, sheet.width / page.width if page.width else 1.0, units, self.by_unit,
                     self.areas.get(number, []), invisible, self.work.seen)
        for unit in units:
            shared = self.result.redacted_units.get(unit.unit_id)
            if shared is None:
                raise LayoutError("a unit has no redacted text")
            style = None
            if unit.locator.kind == "page_block" and unit.unit_id not in invisible:
                style = self.work.styles.get((number, unit.char_boxes))
                if style is None or len(style) != len(unit.char_boxes):
                    raise LayoutError("the text layer could not be matched")
            plan.unit(unit, shared, style)
        plan.finish()
        return plan.settled()

    def background(self, number: int, plan: _Plan) -> bytes:
        """The picture under the page's text, drawn again only when what is painted on it changed."""
        sheet = self.sheet(number)
        paint = _paint(self.pages[number], self.units[number], self.by_unit, self.areas.get(number, []), plan.invisible,
                       plan.moved, self.work.seen)
        if sheet.painted != paint:
            sheet.jpeg, sheet.painted = _painted(*self.draw(number), paint), paint
        return sheet.jpeg

    def write(self, numbers: list[int]) -> bytes:
        """A PDF of these pages."""
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument.new()
        try:
            for number in numbers:
                plan, sheet = self.plan(number), self.sheet(number)
                out = _Page(pdf, sheet.width, sheet.height)
                out.background(self.background(number, plan))
                out.run(plan.ops)
                out.close()
            buffer = io.BytesIO()
            pdf.save(buffer)
            return _same_each_time(buffer.getvalue())
        finally:
            pdf.close()


def write_pdf_layout(source: bytes, doc: CanonicalDocument, result: DocumentResult, areas: list[CoveredArea]) -> bytes:
    """The "pdf" download of a PDF or picture file as real text on the page's look."""
    with pages._PDFIUM:
        return _Download(source, doc, result, areas).write([p.number for p in doc.pages])


def write_pdf_page(source: bytes, doc: CanonicalDocument, result: DocumentResult, areas: list[CoveredArea],
                   number: int) -> bytes:
    """One page of that download, as a PDF of its own, for its preview (D-58). Raises LayoutError exactly
    where the whole download would, so the preview never shows a page the download does not have."""
    with pages._PDFIUM:
        download = _Download(source, doc, result, areas)
        for page in doc.pages:
            download.plan(page.number)
        return download.write([number])


# -- reading a download back --------------------------------------------------------------------------------
def text_layer(data: bytes) -> list[str]:
    """The text of each page of a PDF, as PDFium reads it."""
    import pypdfium2 as pdfium

    with pages._PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            out = []
            for i in range(len(pdf)):
                textpage = pdf[i].get_textpage()
                try:
                    out.append(textpage.get_text_range())
                finally:
                    textpage.close()
            return out
        finally:
            pdf.close()


def picture_without_text(data: bytes, number: int, dpi: float) -> Image.Image:
    """A page of a PDF drawn without its text: what only text recognition can read."""
    return textless(data, number, dpi, strict=False)[0]


# -- restoring names in a download ------------------------------------------------------------------------
def _object_text(obj, textpage) -> str:
    c = _raw()
    size = c.FPDFTextObj_GetText(obj, textpage, None, 0)
    if size <= 2:
        return ""
    buffer = ctypes.create_string_buffer(size)
    c.FPDFTextObj_GetText(obj, textpage, ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ushort)), size)
    return buffer.raw[:size - 2].decode("utf-16-le", "replace")


def _base_font(obj) -> str:
    c = _raw()
    font = c.FPDFTextObj_GetFont(obj)
    if not font:
        return ""
    size = c.FPDFFont_GetBaseFontName(font, None, 0)
    buffer = ctypes.create_string_buffer(max(1, size))
    c.FPDFFont_GetBaseFontName(font, buffer, size)
    return buffer.value.decode("ascii", "replace")


def page_text_objects(data: bytes) -> list[tuple[str, bool]]:
    """(text, drawn in a built-in font) of every text object placed directly on a page."""
    import pypdfium2 as pdfium

    c = _raw()
    out = []
    with pages._PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            for i in range(len(pdf)):
                page = pdf[i]
                textpage = page.get_textpage()
                try:
                    for k in range(c.FPDFPage_CountObjects(page.raw)):
                        obj = c.FPDFPage_GetObject(page.raw, k)
                        if c.FPDFPageObj_GetType(obj) == c.FPDF_PAGEOBJ_TEXT:
                            out.append((_object_text(obj, textpage.raw), _base_font(obj) in STANDARD_FONTS))
                finally:
                    textpage.close()
        finally:
            pdf.close()
    return out


def replace_text(data: bytes, new_text: Callable[[str], str | None]) -> bytes:
    """A copy of a PDF in which each text object placed directly on a page, in a built-in font, for
    which `new_text(text)` is not None shows that text instead, squeezed sideways to its old width
    where it is wider (to no less than half). The rest of the file is written again as it is."""
    import pypdfium2 as pdfium

    c = _raw()
    with pages._PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            for i in range(len(pdf)):
                page = pdf[i]
                textpage = page.get_textpage()
                changed = False
                try:
                    for k in range(c.FPDFPage_CountObjects(page.raw)):
                        obj = c.FPDFPage_GetObject(page.raw, k)
                        if c.FPDFPageObj_GetType(obj) != c.FPDF_PAGEOBJ_TEXT or _base_font(obj) not in STANDARD_FONTS:
                            continue
                        replacement = new_text(_object_text(obj, textpage.raw))
                        if replacement is None:
                            continue
                        before = _bounds(obj)
                        if not c.FPDFText_SetText(obj, ctypes.cast(_wide(drawable(replacement)), c.FPDF_WIDESTRING)):
                            raise LayoutError("text could not be replaced")
                        after = _bounds(obj)
                        old, new = before[2] - before[0], after[2] - after[0]
                        if new > old > 0:
                            matrix = c.FS_MATRIX()
                            c.FPDFPageObj_GetMatrix(obj, ctypes.byref(matrix))
                            squeeze = max(0.5, old / new)
                            matrix.a, matrix.b = matrix.a * squeeze, matrix.b * squeeze
                            c.FPDFPageObj_SetMatrix(obj, ctypes.byref(matrix))
                        changed = True
                finally:
                    textpage.close()
                if changed and not c.FPDFPage_GenerateContent(page.raw):
                    raise LayoutError("the page could not be written")
            buffer = io.BytesIO()
            pdf.save(buffer)
            return buffer.getvalue()
        finally:
            pdf.close()
