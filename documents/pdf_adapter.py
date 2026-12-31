"""PDF adapter (R3.5, R3.6, R3.7), on pdfminer.six, in memory.

A page can hold text (a text layer), pictures (a scan, a photo, a stamp), shapes, or all of them:

- text layer: one visible unit per text block, with the page number, the block position and one
  box per character (`ContentUnit.char_boxes`, for the page download). Blocks that line up in rows
  and columns are the cells of a table: they carry `table`, `row` and `col`, so the engine reads
  them by column (contract 0.7.0, D-45);
- pictures, and shapes that are not plain lines or rectangles (text drawn as outlines, a drawn
  signature, a box filled with a pattern): their areas are read with OCR (documents/ocr.py, decision D-32), as they are
  without the page's typed text. Each block of words read becomes a visible "picture" unit with its boxes; a word read
  with low confidence is left out, with a warning;
- a scan can bring its own text, put there invisibly by the program that read it. That program can be wrong, and nobody sees
  it on the page. So each of its words is compared with what is read here at the same place (`_compared`): the same word is
  not read twice, and its place in the picture is noted for the downloads (`PageWork.seen`); where the two differ, what is
  read here becomes a unit too, a whole line at a time, and is checked like the text of any other picture. It has to be
  certain for that, or it is left out, unless the scan's own text is plainly not the text of this scan;
- a page with lines or shapes is searched for barcodes and QR codes as it is drawn: label programs draw them bar by bar;
- a page with no text layer at all is read with OCR as a whole (a scan);
- without Tesseract installed, a page with no text layer is unsupported, which blocks release, and
  pictures on a page with text get a warning (they are not checked and not in a text download);
- text that comes out as character codes (fonts without a character map): unsupported.

Every page is listed in `CanonicalDocument.pages` with its picture areas: in a page download only
the words read from them stay visible (documents/page_writer.py). Areas drawn as shapes (a logo,
text drawn as outlines) are listed apart, as `Page.drawings` (contract 0.7.0): they are read the
same way, but a shape holds nothing OCR does not read, so an empty one is neither warned about nor
painted over.

Values typed into form fields are visible units. Notes, link targets, properties, bookmarks, XMP
metadata, signatures and form field names are hidden units, and so is text that a field or a note
only draws (`_Reader.only_drawn`), with a warning: it is on the page and in no download. Attached files, scripts, XFA forms
and password-protected files are unsupported.
"""

from __future__ import annotations

import codecs
import html
import io
import logging
import re
import unicodedata
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from decimal import Decimal
from types import SimpleNamespace
from xml.etree import ElementTree as ET

from pdfminer.ascii85 import ascii85decode, asciihexdecode
from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LAParams, LTAnno, LTChar, LTCurve, LTFigure, LTImage, LTLine, LTPage, LTRect, LTTextBox
from pdfminer.pdfdocument import PDFDocument, PDFNoOutlines
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import PDFStream, dict_value, resolve1
from pdfminer.psparser import PSLiteral
from pdfminer.utils import MATRIX_IDENTITY, decode_text

from contracts import CanonicalDocument, Locator, Page
from contracts.tables import field_category, name_shaped

from . import _ink, ocr, pages, picture_checks
from ._page_work import OFF, moved_to, page_work
from ._side_by_side import side_by_side
from ._text import plain_breaks
from .form_values import TYPED, font_size, lay_out, too_long
from .inventory import (
    EMBEDDED_OBJECT, IMAGES_NOT_INCLUDED, TOO_LARGE, UNKNOWN_PART, UNREADABLE_FILE, Inventory,
    pictures_not_read_clearly, pictures_without_text,
)

# pdfminer logs warnings that can quote values from the file; logs must never carry PHI (invariant 3).
_log = logging.getLogger("pdfminer")
_log.addHandler(logging.NullHandler())
_log.propagate = False
_log.setLevel(logging.CRITICAL + 1)

MAX_PAGES = 1000
# Drawing commands one page may hold once unpacked, and the whole file (SEC-10): an 82 KB file whose page
# unpacks to 40 MB of path commands took 159 s and 5.3 GB to read. An ordinary page holds kilobytes, a
# dense chart a few megabytes.
MAX_PAGE_DRAWING = 16 * 1024 * 1024
MAX_FILE_DRAWING = 128 * 1024 * 1024
TOO_COMPLEX = "A page of this file holds more drawing than the app checks on one page. It can't be checked or shared."
MAX_LOOKS = 4 * 1024 * 1024            # what the fields and notes of one file draw for themselves, once unpacked
MAX_VALUE = 1 << 18                    # the bytes or letters of one form value: a hundred pages of text
MAX_READ_PAGES = 200                   # pages read with OCR in one file
MIN_SHAPES_FOR_OUTLINED_TEXT = 10      # fewer drawn shapes with no text: a blank page with a rule or border
SCAN_AREA_SHARE = 0.5                  # a picture covering this share of the page is treated as a scan
OCR_DPI = 300
CODE_DPI = 200                         # a page that is only searched for barcodes
MIN_READABLE_POINTS = 14               # a picture narrower or lower than this holds no readable word
MAX_SQUARE = 5.0                       # points: the squares a two-dimensional code is drawn with are smaller, and its runs of squares lower
MIN_INK = 60                           # of 255: something stands on the paper
MANY_DIFFERENCES = 0.1                 # share of a scan's own words that were not read in the scan: the reviewer is told
WRONG_TEXT = 0.2                       # share where the scan plainly says something else: its own text is no text of this scan
CERTAIN = 85                           # Tesseract's confidence in a word that the scan's own text contradicts: of right readings, nine in ten have it
SHAPE_GAP = 4.0                        # shapes closer than this (points) are one drawing

SCRIPTS = "This file contains scripts, which could not be read."
XFA_FORM = "This file contains a form of a kind that could not be read."
# What pdfminer.six does not know of text strings: PDF 2.0 allows UTF-8, and some programs write UTF-16 the other way round.
_TEXT_MARKS = {codecs.BOM_UTF8: "utf-8", codecs.BOM_UTF16_LE: "utf-16-le"}
_BLOCK_END, _TAG = re.compile(r"(?i)</p\s*>|<br\s*/?>"), re.compile(r"<[^<>]*>")
_CID = re.compile(r"\(cid:\d+\)")
_PDF_DATE = re.compile(r"^D:(\d{4})(\d{2})?(\d{2})?")
_INFO_CATEGORIES = {"Author": "PERSON", "CreationDate": "DATE", "ModDate": "DATE"}
_UNREADABLE_ANNOTATIONS = {"FileAttachment": EMBEDDED_OBJECT, "Sound": UNKNOWN_PART, "Movie": UNKNOWN_PART,
                           "Screen": UNKNOWN_PART, "RichMedia": UNKNOWN_PART, "3D": UNKNOWN_PART}


def scanned_page(page: int) -> str:
    return (f"Page {page} is a scan or a picture of text. Reading it needs the text recognition "
            "component, which is not installed on this computer.")


TOO_MANY_SCANS = (f"This file has more than {MAX_READ_PAGES} scanned pages or pages with pictures, more than "
                  "the app reads in one file. Please split it into smaller files.")


def unreadable_text(page: int) -> str:
    return f"Some text on page {page} could not be read."


def scan_with_text_layer(page: int) -> str:
    return (f"Page {page} looks like a scan with a text layer. Only the text layer was checked; "
            "please compare it with the page.")


def text_unlike_the_scan(page: int) -> str:
    return (f"Page {page} is a scan that brings its own text, and in several places that text is not what the app reads in the "
            "scan. Both were checked. A PDF download shows only the parts of the scan the app could read.")


def codes_not_searched(page: int) -> str:
    return f"Page {page} has lines or shapes that could not be searched for barcodes."


def not_in_the_download(page: int) -> str:
    return (f"Page {page} shows text in a form field or a note that is not in the download. What could be read of it is "
            "listed under Hidden content.")


# A form field's flags (PDF 32000-1, 12.5.3 and 12.7.4): hidden or not shown on a screen; text on several lines; a
# password, shown as stars; a button.
_NOT_SHOWN, _SEVERAL_LINES, _PASSWORD, _PUSH_BUTTON = 0b100010, 1 << 12, 1 << 13, 1 << 16



def _text(value) -> str | None:
    """A PDF text string as str; None for anything that is not text (names, numbers, objects)."""
    value = resolve1(value)
    if isinstance(value, bytes):
        mark = next((m for m in _TEXT_MARKS if value.startswith(m)), None)
        text = value[len(mark):].decode(_TEXT_MARKS[mark], "ignore") if mark else decode_text(value)
        return plain_breaks(text).replace("\x00", "").strip() or None
    if isinstance(value, str):
        return plain_breaks(value).strip() or None
    return None


def _as_text(value) -> str | None:
    """A form value as a reader shows it: some programs store a number as a number, and a choice as a name (D-65)."""
    value = resolve1(value)
    if isinstance(value, PSLiteral):
        return _text(value.name)
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return format(Decimal(str(value)), "f")
    return _text(value)


def _plain(rich: str | None) -> str | None:
    """The words of a text with formatting (/RV and /RC, a piece of XHTML), a line for each of its paragraphs."""
    return _text(html.unescape(_TAG.sub("", _BLOCK_END.sub("\n", rich or ""))))


def _letters(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum()).casefold()


def _name(value) -> str | None:
    value = resolve1(value)
    return getattr(value, "name", None) if value is not None else None


def _pages(document: PDFDocument) -> Iterator[PDFPage]:
    """The pages, each with its box and turn as PDFium takes them for its picture: the corners in order, whichever two
    the file names, and a turn in whole quarters."""
    for page in PDFPage.create_pages(document):
        x0, y0, x1, y1 = page.mediabox
        page.mediabox = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        turn = resolve1(page.attrs.get("Rotate"))
        page.rotate = int(turn / 90) % 4 * 90 if isinstance(turn, (int, float)) else 0
        yield page


def _shown_matrix(page) -> tuple[float, float, float, float, float, float]:
    """How pdfminer.six turns and shifts a page's own space (`PDFPageInterpreter.render_page`): what does not go through
    it, notes and form fields, is placed the same way."""
    x0, y0, x1, y1 = page.mediabox
    return {90: (0, -1, 1, 0, -y0, x1), 180: (-1, 0, 0, -1, x1, y1), 270: (0, 1, -1, 0, y1, -x0)}.get(
        page.rotate % 360, (1, 0, 0, 1, -x0, -y0))


def _cell(place) -> dict:
    """The table, row and column of a block, for its Locator."""
    return dict(zip(("table", "row", "col"), place)) if place else {}


def _beside(box, blocks) -> tuple[float, float]:
    """Where a value typed at `box` is read: after the nearest block of text on its left that shares its line, or
    else by its own place. As (top, left), the order of a page's units."""
    left = [b for b in blocks if b[4][0] < box[0] and min(b[4][3], box[3]) - max(b[4][1], box[1]) > 0.4 * min(box[3] - box[1], b[4][3] - b[4][1])]
    nearest = max(left, key=lambda b: b[4][2], default=None)
    if nearest is None:
        return box[1], box[0]
    return max(nearest[0], min(box[1], nearest[4][3])), box[0]


def _number(value) -> int:
    value = resolve1(value)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _inherited(node: dict, key: str):
    """A key of a form field, from the field itself or the nearest one above it that has it."""
    for _ in range(32):
        if key in node:
            return node[key]
        node = resolve1(node.get("Parent"))
        if not isinstance(node, dict):
            break
    return None


def _drawable(text: str) -> bool:
    from .pdf_layout import LayoutError, drawable

    try:
        drawable(text)
    except LayoutError:
        return False
    return True


def _date(text: str) -> str:
    match = _PDF_DATE.match(text)
    return "-".join(part for part in match.groups() if part) if match else text


class _Refused(Exception):
    """A file that is not read further; `reason` is one of the fixed sentences of inventory.py."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class _PageRead:
    """The layout of one page: its text blocks as (top, left, text, char boxes, bbox), its picture
    areas and clusters of drawn lines, and its notes and links."""
    number: int
    width: float
    height: float
    blocks: list
    pictures: list
    drawings: list
    annotations: object
    unreadable: bool                      # text without a readable alphabet
    largest_picture: float                # its share of the page
    scans_before: int = 0                 # earlier pages with something to read by OCR
    matrix: tuple = (1, 0, 0, 1, 0, 0)    # from the page's own space to the page as it is shown
    shapes: int = 0                       # lines, boxes and curves drawn on the page
    squares: list = field(default_factory=list)      # the middles of the small filled boxes among them
    turn: int = 0                         # the way most of its text runs: 90 up, 180 upside down, 270 down

    def readable(self) -> list[tuple[tuple, bool]]:
        """The areas to read with OCR, each with whether it is a picture; the page as it looks when it
        has pictures and no text layer (a scan)."""
        if not self.blocks and self.pictures + self.drawings:
            return [((0.0, 0.0, self.width, self.height), True)]
        return [(area, is_picture) for areas, is_picture in ((self.pictures, True), (self.drawings, False)) for area in areas
                if area[2] - area[0] >= MIN_READABLE_POINTS and area[3] - area[1] >= MIN_READABLE_POINTS]


@dataclass
class _Seen:
    """What was read in the pictures of a page: (words, which of them the page's own text has too, which it contradicts and
    are not certain, offset in points, is a picture, faces and codes)."""
    areas: list = field(default_factory=list)
    own_text: dict = field(default_factory=dict)      # word of the page's own text -> where the same word was read in the picture, or None
    contradicted: set = field(default_factory=set)    # words of a scan's own text where something else was read, certainly
    codes: list = field(default_factory=list)         # barcodes and QR codes drawn on the page, in pixels at `dpi`
    dpi: float = 0.0
    not_searched: bool = False                        # the search for them stopped
    too_large: bool = False
    failed: bool = False                  # Tesseract stopped on one of them


class _Reader:
    def __init__(self, inv: Inventory, document: PDFDocument, data: bytes) -> None:
        self.inv = inv
        self.document = document
        self.data = data
        self.metadata_seen: set[tuple[str, str]] = set()
        self.fields_done: set[int] = set()
        self.unread_pictures = False          # pictures that could not be read (no OCR)
        self.read_pages = 0
        self.page_list: list[Page] = []
        self.unclear_pages: list[int] = []     # pages with words read with low confidence
        self.marks: dict[int, list[tuple[str, tuple]]] = {}   # page -> faces and codes found (D-47)
        self.textless_pages: list[int] = []    # pages with a picture that holds no readable text
        self.styles: dict[tuple[int, tuple], list] = {}       # see char_styles
        self.seen: dict[tuple[int, tuple], list] = {}         # see PageWork.seen
        self.ticks: dict[int, list[tuple]] = {}               # page -> the boxes of a form that are ticked (D-65)
        form = dict_value(document.catalog.get("AcroForm"))
        self.form_appearance = _text(form.get("DA"))
        self.form_resources = dict_value(form.get("DR"))
        self.fonts = PDFResourceManager()
        self.looks: dict[int, str | None] = {}                # see drawn_text
        self.looks_left = MAX_LOOKS

    def metadata(self, field: str, text: str | None, category: str | None = None) -> None:
        if text and (field, text) not in self.metadata_seen:
            self.metadata_seen.add((field, text))
            self.inv.metadata(field, text, category)

    # -- pages ------------------------------------------------------------------------------
    # A page is read in three steps, so that several pages can be looked at side by side (D-58):
    # `begin` reads its layout, `look` its pictures (Tesseract; no state is touched), and `finish`
    # adds its units, page after page in their order.
    def begin(self, number: int, layout, annotations, patterns: frozenset[str] = frozenset()) -> _PageRead:
        width, height = float(layout.bbox[2]), float(layout.bbox[3])
        area = max(width * height, 1.0)
        unreadable = False
        boxes, images, drawings, shapes, squares = [], [], [], [], []
        stack = [layout]
        while stack:
            for item in stack.pop():
                if isinstance(item, LTTextBox):
                    boxes.append(item)
                elif isinstance(item, LTImage):
                    images.append(item)
                elif isinstance(item, LTFigure):
                    stack.append(item)
                elif isinstance(item, LTCurve):
                    shapes.append(item)
                    if item.fill and len(item.pts) in (4, 5) and min(item.width, item.height) <= MAX_SQUARE:
                        squares.append(((item.x0 + item.x1) / 2, height - (item.y0 + item.y1) / 2))
                    if not isinstance(item, (LTLine, LTRect)) or _filled_with(item, patterns):
                        drawings.append(self.position(item.bbox, height))
        level, turned, letters = [], [], 0
        for box in boxes:
            chars = [c for line in box for c in (line if hasattr(line, "__iter__") else [line]) if isinstance(c, LTChar)]
            if chars and 2 * sum(_is_turned(c) for c in chars) > len(chars):
                turned += chars                      # read again in lines along its own direction
            else:
                level.append(box)
                letters += len(chars)
        blocks = []                                  # (top, left, text, char boxes, bbox)
        for text, char_boxes, bbox in _turned_blocks(turned, lambda b: self.position(b, height)):
            blocks.append((char_boxes_top(char_boxes), bbox[0], text, char_boxes, bbox))
            unreadable = unreadable or bool(_CID.search(text))
        for box in level:
            text, char_boxes = self.characters(number, box, height)
            if text:
                blocks.append((char_boxes_top(char_boxes), box.x0, text, char_boxes, self.position(box.bbox, height)))
                unreadable = unreadable or bool(_CID.search(text))
        pictures = [self.position(i.bbox, height) for i in images]
        ink = [self.position(area, height) for area in _ink.areas(shapes)] if blocks or pictures else []
        pictures += ink                              # handled as a picture: what is not read in it is in no download (D-72)
        shapes_drawn = _clusters([box for box in drawings if not _middle_in(box, ink)])
        if not blocks and not pictures and not shapes_drawn and len(shapes) >= MIN_SHAPES_FOR_OUTLINED_TEXT:
            pictures = [(0.0, 0.0, width, height)]  # lines and boxes only: read the whole page
        if not blocks and shapes_drawn and not pictures:
            pictures, shapes_drawn = pictures + shapes_drawn, []   # no text layer: the drawing is the page
        largest = max(((i.x1 - i.x0) * (i.y1 - i.y0) for i in images), default=0.0) / area
        return _PageRead(number, width, height, blocks, pictures, shapes_drawn, annotations, unreadable, largest,
                         shapes=len(shapes), squares=squares, turn=_turn(turned, letters))

    def finish(self, page: _PageRead, seen: _Seen) -> None:
        """Adds a page's units, its notes and links, and what is said about its pictures."""
        number, height, blocks = page.number, page.height, page.blocks
        self.matrix = page.matrix
        if page.unreadable:
            self.inv.block(unreadable_text(number))
        readings = self.read_pictures(page, seen)
        cells = _table_cells(blocks)
        entries = [(b[0], b[1], b[2], b[3], Locator("page_block", page=number, bbox=b[4], **_cell(cells.get(i))), None)
                   for i, b in enumerate(blocks)]
        entries += [(*r[:4], Locator("picture", page=number, bbox=r[4]), None) for r in readings]
        typed, unseen = self.typed(number, page.annotations, height, blocks)
        entries += typed
        for _top, _left, text, char_boxes, locator, category in sorted(entries, key=lambda e: (e[0], e[1])):
            self.inv.add(text, locator, category=category, char_boxes=tuple(char_boxes))
        for owner, value, box, category in unseen:       # after the page's own text, as its notes and links
            if value:
                self.inv.add(value, Locator("page_block", page=number, bbox=box), True, category)
            self.field_extras(owner)
        self.annotations(number, page.annotations, height)
        marks = tuple(self.marks.get(number, ()))
        if marks:
            self.inv.warn(picture_checks.warning(number, [kind for kind, _ in marks]))
        self.page_list.append(Page(number, round(page.width, 2), round(height, 2), tuple(page.pictures),
                                   tuple(page.drawings), marks, tuple(self.ticks.get(number, ()))))

    def characters(self, number: int, box, height: float) -> tuple[str, list]:
        """The text of a block and one box per character (None between lines and words). How each
        character is drawn goes to `styles`, for the PDF download (`char_styles`, D-45)."""
        text, char_boxes, styles = "", [], []
        for line in box:
            for item in line if hasattr(line, "__iter__") else [line]:
                if isinstance(item, LTChar):
                    piece = item.get_text()
                    text += piece
                    char_boxes += [self.position(item.bbox, height)] * len(piece)
                    color = getattr(item.graphicstate, "ncolor", None)
                    styles += [(item.fontname or "", float(item.size), _rgb(color),
                                (float(item.matrix[4]), float(item.matrix[5])), bool(item.upright))] * len(piece)
                elif isinstance(item, LTAnno):
                    piece = item.get_text()
                    text += piece
                    char_boxes += [None] * len(piece)
                    styles += [None] * len(piece)
        start = len(text) - len(text.lstrip())
        end = len(text.rstrip())
        self.styles[(number, tuple(char_boxes[start:end]))] = styles[start:end]
        return text[start:end], char_boxes[start:end]

    def look(self, page: _PageRead) -> _Seen:
        """OCR and the picture checks of the picture areas of one page (the whole page when it has no
        text layer), at the positions they have on it, and the search for codes drawn on it. Runs on a thread of its own:
        it changes nothing here."""
        readable = page.readable() if ocr.available() and page.scans_before < MAX_READ_PAGES else []
        if not readable and not page.shapes:
            return _Seen()
        seen = _Seen(dpi=OCR_DPI if readable else CODE_DPI)
        scale = seen.dpi / 72.0
        try:
            picture, unseen_text = self.drawn(page, seen.dpi)
        except pages.PictureTooLarge:
            seen.too_large = True
            return seen
        if page.shapes:
            try:
                codes = picture_checks.find_codes(picture, [(x * scale, y * scale) for x, y in page.squares])
                seen.codes = [c for c in codes if not _middle_in([v / scale for v in c.box], page.pictures)]
            except Exception:                  # fail closed: what is drawn on the page is in its downloads (invariant 7)
                seen.not_searched = True
        own = _own_words(page.blocks)
        for n, ((left, top, right, bottom), is_picture) in enumerate(readable):
            crop = picture.crop((int(left * scale), int(top * scale), int(right * scale) + 1, int(bottom * scale) + 1))
            within = any(_holds(other, (left, top, right, bottom)) and (m < n or other != (left, top, right, bottom))
                         and (other_is_picture or not is_picture) for m, (other, other_is_picture) in enumerate(readable))
            try:                               # a scan is often packed as two or three pictures on one another: read once
                words = [] if within else ocr.read_words(crop, page.turn)
            except ocr.OcrUnavailable:
                seen.failed = True
                return seen
            words, marks = picture_checks.words_and_codes(crop, words)
            if is_picture and picture_checks.available():
                try:
                    marks = marks + picture_checks.find_marks(crop)
                except Exception:              # fail closed: the picture is painted over in any case
                    pass
            offset = (int(left * scale) / scale, int(top * scale) / scale)
            here = [w for w in own if _overlap(w.box, (left, top, right, bottom))]
            same, places, other = _compared(words, 1 / scale, offset, here)
            unseen = {w for w in here if is_picture and _middle_in(w.box, unseen_text)}
            seen.own_text.update(places)
            seen.own_text.update({w: None for w in unseen if w not in seen.own_text and _has_ink(picture, w.box, scale)})
            doubtful = {i for ours, _ in other for i in ours if words[i].confidence < CERTAIN}
            seen.contradicted |= {w for ours, theirs in other if any(i not in doubtful and _is_read(words[i]) for i in ours) for w in theirs & unseen}
            seen.areas.append((words, same, doubtful, offset, is_picture and not within, marks))
        return seen

    def drawn(self, page: _PageRead, dpi: float):
        """The page as a PDF download has it under its text: without its typed text, which would be read a second time and
        can stand over other words. With the boxes of its invisible text. A page on which no text was found is drawn whole."""
        if not page.blocks:
            return pages.render_pdf_page(self.data, page.number, dpi), []
        from .pdf_layout import textless

        picture, _, _, unseen_text = textless(self.data, page.number, dpi, strict=False)
        return picture, unseen_text

    def read_pictures(self, page: _PageRead, seen: _Seen) -> list:
        """The words read in the pictures of a page, and what is said when they could not be. Only an
        empty picture is reported, not an empty drawing. Returns (top, left, text, char boxes, bbox)
        for each block of words read."""
        number, has_text = page.number, bool(page.blocks)
        if seen.not_searched:
            self.inv.block(codes_not_searched(number))
        self.keep_marks(number, seen.codes, (0.0, 0.0), seen.dpi)
        readable = page.readable()
        if not readable:
            return []
        if not any(is_picture for _, is_picture in readable) and not ocr.available():
            return []                                          # shapes only, and nothing to read them with
        if not ocr.available():
            if not has_text:
                self.inv.block(scanned_page(number))
            else:
                self.unread_pictures = True
                if page.largest_picture >= SCAN_AREA_SHARE:
                    self.inv.warn(scan_with_text_layer(number))
            return []
        self.read_pages += 1
        if self.read_pages > MAX_READ_PAGES:
            self.inv.block(TOO_MANY_SCANS)
            return []
        if seen.too_large:
            self.inv.block(TOO_LARGE)
            return []
        found, dropped, empty = [], 0, False
        wrong = len(seen.contradicted) > WRONG_TEXT * len(seen.own_text)
        for words, same, doubtful, offset, is_picture, marks in seen.areas:
            words = [replace(w, confidence=0.0) if i in doubtful and not wrong else w for i, w in enumerate(words)]
            readings, left_out = ocr.blocks(_to_check(words, same), 72.0 / OCR_DPI, offset)
            dropped += left_out
            empty = empty or (is_picture and not readings and not same)
            found += [(r.box[1], r.box[0], r.text, r.char_boxes, r.box) for r in readings]
            self.keep_marks(number, marks, offset)
        if seen.failed:
            if not has_text:
                self.inv.block(scanned_page(number))
            else:
                self.unread_pictures = True
            return []
        not_read = list(seen.own_text.values()).count(None)
        blocks = [(number, tuple(block[3])) for block in page.blocks]
        for word in _own_words(page.blocks) if seen.own_text else ():
            if word in seen.own_text or wrong:
                answer = seen.own_text.get(word) or (OFF if wrong else None)
                self.seen.setdefault(blocks[word.block], []).append((word.start, word.end, answer))
        if not_read > MANY_DIFFERENCES * len(seen.own_text):
            self.inv.warn(text_unlike_the_scan(number))
        if dropped:
            self.unclear_pages.append(number)
        if empty:
            self.textless_pages.append(number)
        return found

    def keep_marks(self, number: int, marks: list, offset: tuple[float, float], dpi: float = OCR_DPI) -> None:
        """Faces and codes in a picture of the page, or drawn on it (contract 0.9.0, D-47): marks of the page, a
        code's content a hidden unit."""
        scale = dpi / 72.0
        for mark in marks:
            box = tuple(round(v, 2) for v in (mark.box[0] / scale + offset[0], mark.box[1] / scale + offset[1],
                                              mark.box[2] / scale + offset[0], mark.box[3] / scale + offset[1]))
            self.marks.setdefault(number, []).append((mark.kind, box))
            if mark.text:
                self.inv.add(mark.text, Locator("picture", page=number, bbox=box, field="barcode"), hidden=True)

    @staticmethod
    def position(bbox, height: float) -> tuple[float, float, float, float]:
        """Left, top, right, bottom in points, measured from the top-left corner of the page."""
        x0, y0, x1, y1 = (float(v) for v in bbox)
        return (round(x0, 2), round(height - y1, 2), round(x1, 2), round(height - y0, 2))

    def rect(self, annotation: dict, height: float):
        """Where a note, a link or a form field stands on the page as it is shown: turned and shifted like its text."""
        rect = resolve1(annotation.get("Rect"))
        try:
            x0, y0, x1, y1 = (float(resolve1(v)) for v in rect)
        except (TypeError, ValueError):
            return None
        a, b, c, d, e, f = self.matrix
        xs = [a * x + c * y + e for x, y in ((x0, y0), (x1, y1))]
        ys = [b * x + d * y + f for x, y in ((x0, y0), (x1, y1))]
        return self.position((min(xs), min(ys), max(xs), max(ys)), height)

    def annotations(self, number: int, annotations, height: float) -> None:
        """Notes and links become hidden units, and so does what a note or a form field draws and does not say."""
        for reference in resolve1(annotations) or []:
            annotation = resolve1(reference)
            if not isinstance(annotation, dict):
                continue
            subtype = _name(annotation.get("Subtype"))
            locator = Locator("page_block", page=number, bbox=self.rect(annotation, height))
            if subtype in _UNREADABLE_ANNOTATIONS:
                self.inv.block(_UNREADABLE_ANNOTATIONS[subtype])
            self.only_drawn(annotation, locator)
            if subtype == "Widget":                       # see `typed`
                continue
            for key in ("Contents", "RC", "Subj"):
                text = _text(annotation.get(key))
                if text:
                    self.inv.add(text, locator, True)
            self.metadata("annotation_author", _text(annotation.get("T")), "PERSON")
            for key in ("M", "CreationDate"):
                text = _text(annotation.get(key))
                self.metadata("annotation_date", _date(text) if text else None, "DATE")
            action = resolve1(annotation.get("A"))
            if isinstance(action, dict):
                target = _text(action.get("URI")) or _text(action.get("F"))
                if target:
                    self.inv.add(target, locator, True, "URL")
                if _name(action.get("S")) == "JavaScript":
                    self.inv.block(SCRIPTS)

    def only_drawn(self, annotation: dict, locator: Locator) -> None:
        """A field or a note can bring its own picture (/AP), and a reader shows that: a signature with the signer's name, a
        stamp, a field a program filled in without its value. Text in it that the field or note does not say is hidden
        content, and the reviewer is told: a download has what it says, and never its picture."""
        if _name(annotation.get("Subtype")) == "Widget":
            owner, button = self.field_owner(annotation), _name(_inherited(annotation, "FT")) == "Btn"
            if button and not _number(_inherited(annotation, "Ff")) & _PUSH_BUTTON:
                return                                    # a tick is a letter of a font of signs
            words = _text(dict_value(annotation.get("MK")).get("CA")) if button else None
            self.metadata("form_field", words)
            said = [words or "", *self.shown_values(owner), *self.field_values(_inherited(owner, "Opt"))]
        else:
            said = [_text(annotation.get("Contents")) or "", _plain(_text(annotation.get("RC"))) or ""]
        drawn, known = self.drawn_text(annotation), _letters("".join(said))
        if drawn is None or any(_letters(word) not in known for word in drawn.split()):
            if drawn:
                self.inv.add(drawn, locator, True)
            if not _number(annotation.get("F")) & _NOT_SHOWN:
                self.inv.warn(not_in_the_download(locator.page))

    def drawn_text(self, annotation: dict) -> str | None:
        """The text in the picture a field or a note brings; None for one that cannot be read."""
        look = resolve1(dict_value(annotation.get("AP")).get("N"))
        if not isinstance(look, PDFStream):               # none, or one for each state of a button
            return ""
        if id(look) not in self.looks:
            self.looks[id(look)] = None
            try:
                self.looks_left -= _drawing_size(SimpleNamespace(contents=[look], resources=None), max(0, self.looks_left))
                if self.looks_left >= 0:
                    device = PDFPageAggregator(self.fonts, laparams=LAParams(all_texts=True))
                    device.begin_page(SimpleNamespace(mediabox=(0, 0, 1, 1)), MATRIX_IDENTITY)
                    PDFPageInterpreter(self.fonts, device).render_contents(
                        dict_value(look.get("Resources")) or self.form_resources, [look])
                    device.end_page(None)
                    self.looks[id(look)] = _text(_CID.sub("", _text_in(device.get_result()))) or ""
            except Exception:                             # a damaged picture is no reason to refuse the page
                pass
        return self.looks[id(look)]

    # -- form fields ------------------------------------------------------------------------
    def typed(self, number: int, annotations, height: float, blocks) -> tuple[list[tuple], list[tuple]]:
        """The form of a page (D-65): what was typed in each field, laid out where it stands, as entries for `finish`;
        ticked boxes go to `ticks`. A value comes right after the text it stands beside, its label.

        Returns:
            tuple: (those entries, and for each field met for the first time what nobody sees of it: the field, its value
            when the field is hidden, its box and category).
        """
        out, unseen = [], []
        for annotation in map(resolve1, resolve1(annotations) or []):
            if isinstance(annotation, dict) and _name(annotation.get("Subtype")) == "Widget":
                box, owner = self.rect(annotation, height), self.field_owner(annotation)
                shown = box is not None and not _number(annotation.get("F")) & _NOT_SHOWN
                stars = _name(_inherited(annotation, "FT")) == "Tx" and _number(_inherited(annotation, "Ff")) & _PASSWORD
                again = id(owner) in self.fields_done
                self.fields_done.add(id(owner))
                if shown and self.is_ticked(annotation):
                    self.ticks.setdefault(number, []).append(box)
                value = "\n".join(self.shown_values(owner))
                if len(value) > MAX_VALUE:
                    raise _Refused(TOO_LARGE)
                shown = shown and not stars
                category = _field_category(owner)
                sure_category = category[0] if category[1] or name_shaped(value) else None
                if not again:
                    unseen.append((owner, "" if shown else value, box, sure_category))
                if not value or not shown:
                    continue
                out.append((*_beside(box, blocks), value, self.place(number, annotation, value, box, height),
                            Locator("page_block", page=number, bbox=box, field=TYPED), sure_category))
        return out, unseen

    @staticmethod
    def is_ticked(annotation: dict) -> bool:
        if _name(_inherited(annotation, "FT")) != "Btn" or _number(_inherited(annotation, "Ff")) & _PUSH_BUTTON:
            return False
        state = _name(annotation.get("AS"))
        if state is None:                                # a form that some programs fill in says it by its value alone
            looks = resolve1(dict_value(annotation.get("AP")).get("N"))
            state = _name(_inherited(annotation, "V"))
            if isinstance(looks, dict) and state not in looks:
                return False
        return state not in (None, "Off")

    def shown_values(self, owner: dict) -> list[str]:
        """What a field shows. A list gives the words of the choice, not the short form it is stored as."""
        values = self.values(owner, "V")
        if not values and (rich := _plain("\n".join(self.values(owner, "RV")))):
            return [rich]
        words = {}
        for choice in resolve1(_inherited(owner, "Opt")) or [] if _name(_inherited(owner, "FT")) == "Ch" else []:
            pair = resolve1(choice)
            if isinstance(pair, list) and len(pair) == 2:
                stored, shown = _text(pair[0]), _text(pair[1])
                if stored and shown:
                    words[stored] = shown
        return [words.get(v, v) for v in values]

    def place(self, number: int, annotation: dict, value: str, box, height: float) -> list:
        """The boxes of a value's characters in its field; how each is drawn goes to `styles`."""
        size = font_size(_text(_inherited(annotation, "DA")) or self.form_appearance)
        lines = bool(_number(_inherited(annotation, "Ff")) & _SEVERAL_LINES) or "\n" in value
        boxes, styles = lay_out(value, box, size, lines, height)
        self.styles[(number, tuple(boxes))] = styles
        if not lines and too_long(value, box):
            self.inv.warn(f"Page {number} has a form field with more text than fits in it. A PDF or picture download shows it very small; "
                          "a text download shows it well.")
        if not _drawable(value):
            self.inv.warn(f"Page {number} has text typed into its form that a PDF or picture download cannot show. A text "
                          "download shows it.")
        return boxes

    @staticmethod
    def field_owner(widget: dict) -> dict:
        """The field a widget belongs to: the nearest one, itself or above it, that has the value; else the nearest that has
        a type."""
        line = [widget]
        while len(line) < 33 and isinstance(parent := resolve1(line[-1].get("Parent")), dict):
            line.append(parent)
        return next((n for key in ("V", "FT") for n in line if key in n), line[-1])

    def values(self, field: dict, key: str) -> list[str]:
        """The texts a field has under `key`. The state of a button is a name, and no text."""
        return self.field_values(field.get(key), _name(_inherited(field, "FT")) != "Btn")

    def field_values(self, value, names: bool = True) -> list[str]:
        value = resolve1(value)
        if isinstance(value, list):
            return [text for item in value for text in self.field_values(item, names)]
        if isinstance(value, PDFStream):
            if _unpacked_size(value, MAX_VALUE) > MAX_VALUE:
                raise _Refused(TOO_LARGE)
            value = value.get_data()
        if isinstance(value, dict):                      # a signature
            self.metadata("signature", _text(value.get("Name")), "PERSON")
            for key in ("Reason", "Location", "ContactInfo"):
                self.metadata("signature", _text(value.get(key)))
            return []
        text = _as_text(value) if names else _text(value)
        return [text] if text else []

    def field_extras(self, field: dict) -> None:
        for key in ("T", "TU", "TM"):
            self.metadata("form_field_name", _text(field.get(key)))
        for text in self.values(field, "DV") + self.values(field, "Opt"):
            self.metadata("form_field", text)
        values, rich = self.values(field, "V"), _plain("\n".join(self.values(field, "RV")))
        if values and rich and _letters(rich) != _letters("".join(values)):      # it says one thing twice, in two ways
            self.metadata("form_field", rich)

    def form(self, catalog: dict) -> None:
        form = resolve1(catalog.get("AcroForm"))
        if not isinstance(form, dict):
            return
        if form.get("XFA") is not None:
            self.inv.block(XFA_FORM)
        pending = [(resolve1(f), 0) for f in resolve1(form.get("Fields")) or []]
        while pending:
            field, depth = pending.pop()
            if not isinstance(field, dict) or depth > 32:
                continue
            if id(field) not in self.fields_done:
                self.fields_done.add(id(field))
                for value in self.shown_values(field):               # a field that is on no page
                    self.metadata("form_field", value)
                self.field_extras(field)
            pending += [(resolve1(kid), depth + 1) for kid in resolve1(field.get("Kids")) or []]

    # -- document level ---------------------------------------------------------------------
    def properties(self) -> None:
        for info in self.document.info:
            for key, value in (info or {}).items():
                text = _text(value)
                if not text:
                    continue
                category = _INFO_CATEGORIES.get(key)
                if key in ("Title", "Author", "Subject", "Keywords", "Creator", "Producer", "CreationDate", "ModDate"):
                    self.metadata(key, _date(text) if category == "DATE" else text, category)
                else:
                    self.metadata("custom_property_name", key)
                    self.metadata("custom_property", text)

    def xmp(self, catalog: dict) -> None:
        stream = resolve1(catalog.get("Metadata"))
        if not isinstance(stream, PDFStream):
            return
        data = stream.get_data()
        if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
            self.inv.block(UNKNOWN_PART)
            return
        try:
            root = ET.fromstring(data.strip(b"\x00 \r\n\t"))
        except ET.ParseError:
            self.inv.block(UNKNOWN_PART)
            return
        for element in root.iter():
            pieces = [element.text, element.tail] + [v for k, v in element.attrib.items() if not k.endswith("}about")]
            for piece in pieces:
                self.metadata("xmp", piece.strip() if piece else None)

    def bookmarks(self) -> None:
        try:
            for entry in self.document.get_outlines():
                self.metadata("bookmark", _text(entry[1]))
        except PDFNoOutlines:
            pass

    def attachments_and_scripts(self, catalog: dict) -> None:
        names = resolve1(catalog.get("Names"))
        if isinstance(names, dict):
            if names.get("EmbeddedFiles") is not None:
                self.inv.block(EMBEDDED_OBJECT)
            if names.get("JavaScript") is not None:
                self.inv.block(SCRIPTS)
        for key in ("OpenAction", "AA"):
            action = resolve1(catalog.get(key))
            if key == "AA" and action is not None:
                self.inv.block(SCRIPTS)
            elif isinstance(action, dict) and _name(action.get("S")) == "JavaScript":
                self.inv.block(SCRIPTS)
        if catalog.get("Collection") is not None:
            self.inv.block(EMBEDDED_OBJECT)


class PdfAdapter:
    """Implements contracts.DocumentAdapter for .pdf files."""

    source_type = "pdf"

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        inv = Inventory(job_id, self.source_type, data)
        if b"%PDF-" not in data[:1024]:
            inv.block(UNREADABLE_FILE)
            return inv.document()
        drawn = None
        try:
            drawn = self._read(data, inv)
        except Exception:                       # fail closed: the parser can raise anything on a damaged file
            inv.units.clear()
            inv.warnings.clear()
            inv.unsupported.clear()
            inv.block(UNREADABLE_FILE)
        doc = inv.document()
        page_work(doc).styles, page_work(doc).seen = drawn or (None, {})    # a PDF download does not read the file a second time (D-58)
        return doc

    def _read(self, data: bytes, inv: Inventory) -> tuple[dict, dict] | None:
        """Reads the file into `inv`. Returns how its characters are drawn (`char_styles`), and which words of its text
        stand in its pictures too (`PageWork.seen`)."""
        document = PDFDocument(PDFParser(io.BytesIO(data)))          # password-protected files raise here
        reader = _Reader(inv, document, data)
        resources = PDFResourceManager()
        device = PDFPageAggregator(resources, laparams=LAParams(all_texts=True))
        interpreter = PDFPageInterpreter(resources, device)

        def layouts() -> Iterator[_PageRead]:
            total_drawing = scans = 0
            for number, page in enumerate(_pages(document), start=1):
                if number > MAX_PAGES:
                    raise _Refused(TOO_LARGE)
                drawing = _drawing_size(page, MAX_PAGE_DRAWING)
                total_drawing += drawing
                if drawing > MAX_PAGE_DRAWING or total_drawing > MAX_FILE_DRAWING:
                    raise _Refused(TOO_COMPLEX)
                interpreter.process_page(page)
                read = reader.begin(number, device.get_result(), page.annots, _patterns(page.resources))
                read.scans_before, read.matrix = scans, _shown_matrix(page)
                scans += bool(read.readable())
                yield read

        try:
            for read, seen in side_by_side(reader.look, layouts()):
                reader.finish(read, seen)
        except _Refused as refused:
            inv.units.clear()
            inv.block(refused.reason)
            return None
        catalog = document.catalog if isinstance(document.catalog, dict) else {}
        reader.form(catalog)
        reader.properties()
        reader.xmp(catalog)
        reader.bookmarks()
        reader.attachments_and_scripts(catalog)
        if reader.unread_pictures:
            inv.warn(IMAGES_NOT_INCLUDED)
        if reader.textless_pages:
            inv.warn(pictures_without_text(reader.textless_pages))
        if reader.unclear_pages:
            inv.warn(pictures_not_read_clearly(reader.unclear_pages))
        inv.pages = reader.page_list
        return reader.styles, reader.seen


def _field_category(field: dict) -> tuple[str | None, bool]:
    """What a form field holds, from its tooltip or its name ("Patient first name", "PatientFirstName",
    "emergency_contact"): a name field's value is replaced whole in any casing (contract 0.10.0)."""
    for key in ("TU", "T"):
        label = _text(field.get(key))
        if label:
            found = field_category(label)
            if found[0] is not None:
                return found
    return None, False


_AS_LETTERS = {"ASCII85Decode": ascii85decode, "A85": ascii85decode, "ASCIIHexDecode": asciihexdecode, "AHx": asciihexdecode}


def _unpacked_size(stream, limit: int) -> int:
    """How many bytes a content stream unpacks to, counting no further than `limit` + 1: a Flate stream is
    inflated piece by piece, so a stream that unpacks to gigabytes is never held in memory."""
    import zlib

    filters = [_name(f) for f, _ in stream.get_filters()]
    raw = stream.get_rawdata()
    if raw is None:                                   # already decoded by pdfminer
        return len(stream.get_data() or b"")
    if stream.decipher is not None and stream.objid is not None:     # a file that opens without a password, encrypted
        raw = stream.decipher(stream.objid, stream.genno, raw, stream.attrs)
    while filters and filters[0] in _AS_LETTERS:
        raw = _AS_LETTERS[filters.pop(0)](raw)
    if not filters:
        return len(raw)
    if len(filters) > 1:                             # packed twice, which only a file made as a trap is
        return limit + 1
    if filters[0] in ("FlateDecode", "Fl"):
        inflate, size = zlib.decompressobj(), 0
        data = raw
        while data and size <= limit:
            out = inflate.decompress(data, 1 << 20)
            size += len(out)
            data = inflate.unconsumed_tail
            if not out and not data:
                break
        return size
    if len(raw) > 1024 * 1024:                       # other filters: only small streams are unpacked to count
        return limit + 1
    return len(stream.get_data() or b"")


def _drawing_size(page, limit: int) -> int:
    """Bytes of drawing commands of a page once unpacked: its content streams and the form drawings its
    resources name, each counted once, up to just past `limit`."""
    seen: set[int] = set()
    total = 0
    pending = [(c, 0) for c in (page.contents or [])]
    resources = resolve1(page.resources) if page.resources else None
    pending += [(x, 1) for x in _forms(resources)]
    while pending and total <= limit:
        item, depth = pending.pop()
        stream = resolve1(item)
        if not isinstance(stream, PDFStream) or id(stream) in seen or depth > 8:
            continue
        seen.add(id(stream))
        total += _unpacked_size(stream, limit - total)
        if _name(stream.get("Subtype")) == "Form":
            pending += [(x, depth + 1) for x in _forms(resolve1(stream.get("Resources")))]
    return total


def _forms(resources) -> list:
    if not isinstance(resources, dict):
        return []
    xobjects = resolve1(resources.get("XObject"))
    if not isinstance(xobjects, dict):
        return []
    out = []
    for value in xobjects.values():
        obj = resolve1(value)
        if isinstance(obj, PDFStream) and _name(obj.get("Subtype")) == "Form":
            out.append(value)
    return out


TURNED = 0.985                         # cos 10 degrees: a character turned further than this is not level


def _direction(ch) -> tuple[float, float]:
    a, b = float(ch.matrix[0]), float(ch.matrix[1])
    norm = (a * a + b * b) ** 0.5 or 1.0
    return a / norm, b / norm


def _text_in(item) -> str:
    """The text of a layout, box after box."""
    if isinstance(item, LTTextBox):
        return item.get_text()
    return "".join(map(_text_in, item)) if isinstance(item, LTFigure | LTPage) else ""


def _is_turned(ch) -> bool:
    """A character not written left to right on a level line: on a page shown turned, in a block
    turned by its own matrix, or upside down."""
    return _direction(ch)[0] < TURNED


def _turn(turned: list, others: int) -> int:
    """The way the text of a page runs, in quarters, when more of its characters are turned than not: a scan that lies on its
    side has its own text turned like it, and is read the same way."""
    if len(turned) <= others:
        return 0
    quarters = Counter(round(_degrees(_direction(ch)) / 90) * 90 % 360 for ch in turned)
    return quarters.most_common(1)[0][0]


def _turned_blocks(chars: list, position) -> list[tuple[str, list, tuple]]:
    """Characters of turned text in blocks of lines along their own direction (pdfminer.six lays
    turned text out one character per line). Returns (text, one box per character, bbox) per
    block, boxes from `position(pdf bbox)`; None for a space or line break added between words or
    lines. Lines follow each other up the glyphs' own "up"; a gap of more than two lines starts a
    new block."""
    groups: dict[int, list] = {}
    for ch in chars:
        u = _direction(ch)
        angle = round(_degrees(u) / 5.0) * 5 % 360
        groups.setdefault(angle, []).append(ch)
    out = []
    for group in groups.values():
        u = _direction(group[0])
        up = (-u[1], u[0])

        def across(ch) -> float:                 # the type's size: the box's extent across the line
            x0, y0, x1, y1 = ch.bbox
            return abs(up[0]) * (x1 - x0) + abs(up[1]) * (y1 - y0)

        def along(ch) -> float:                  # its advance: the box's extent along the line
            x0, y0, x1, y1 = ch.bbox
            return abs(u[0]) * (x1 - x0) + abs(u[1]) * (y1 - y0)

        placed = sorted(((ch.matrix[4] * up[0] + ch.matrix[5] * up[1], ch.matrix[4] * u[0] + ch.matrix[5] * u[1], ch)
                         for ch in group), key=lambda t: (-t[0], t[1]))
        lines: list[list] = []
        for level, pos, ch in placed:
            if lines and lines[-1][0][0] - level <= 0.5 * across(ch):
                lines[-1].append((level, pos, ch))
            else:
                lines.append([(level, pos, ch)])
        blocks: list[list[list]] = []
        for line in lines:
            line.sort(key=lambda t: t[1])
            size = max(across(t[2]) for t in line)
            if blocks and blocks[-1][-1][0][0] - line[0][0] <= 2.0 * size:
                blocks[-1].append(line)
            else:
                blocks.append([line])
        for block in blocks:
            text, boxes = "", []
            for n, line in enumerate(block):
                if n:
                    text, boxes = text + "\n", boxes + [None]
                end = None
                for _, pos, ch in line:
                    if end is not None and pos - end > 0.25 * across(ch):
                        text, boxes = text + " ", boxes + [None]
                    piece = ch.get_text()
                    text += piece
                    boxes += [position(ch.bbox)] * len(piece)
                    end = pos + along(ch)
            start, stop = len(text) - len(text.lstrip()), len(text.rstrip())
            text, boxes = text[start:stop], boxes[start:stop]
            drawn = [b for b in boxes if b]
            if text and drawn:
                bbox = (min(b[0] for b in drawn), min(b[1] for b in drawn), max(b[2] for b in drawn), max(b[3] for b in drawn))
                out.append((text, boxes, bbox))
    return out


def _degrees(u: tuple[float, float]) -> float:
    import math

    return math.degrees(math.atan2(u[1], u[0]))


def char_boxes_top(char_boxes: list) -> float:
    drawn = [b for b in char_boxes if b]
    return min(b[1] for b in drawn) if drawn else 0.0


def _patterns(resources) -> frozenset[str]:
    """The names of a page's patterns that can show text or a picture; a gradient and a hatch of lines cannot."""
    found, seen, pending = set(), set(), [resources]
    while pending:
        item = dict_value(pending.pop())
        if not item or id(item) in seen:
            continue
        seen.add(id(item))
        for name, value in dict_value(item.get("Pattern")).items():
            pattern = resolve1(value)
            if isinstance(pattern, PDFStream) and dict_value(pattern.get("Resources")).keys() & {"Font", "XObject", "Pattern"}:
                found.add(name)
        pending += [resolve1(x).get("Resources") for x in _forms(item)]
    return frozenset(found)


def _filled_with(shape, patterns: frozenset[str]) -> bool:
    """Whether a shape is drawn with one of `patterns`: pdfminer.six gives a pattern by its name in place of a colour."""
    colours = [c for used, c in ((shape.fill, shape.non_stroking_color), (shape.stroke, shape.stroking_color)) if used]
    return any((c[-1] if isinstance(c, tuple) and c else c) in patterns for c in colours)


def _clusters(boxes: list) -> list:
    """Drawn shapes grouped into drawings: boxes closer than SHAPE_GAP become one area."""
    areas: list[list[float]] = []
    for box in sorted(boxes):
        grown = [box[0] - SHAPE_GAP, box[1] - SHAPE_GAP, box[2] + SHAPE_GAP, box[3] + SHAPE_GAP]
        merged = [a for a in areas if a[0] <= grown[2] and grown[0] <= a[2] and a[1] <= grown[3] and grown[1] <= a[3]]
        for a in merged:
            areas.remove(a)
        group = [list(box)] + merged
        areas.append([min(g[0] for g in group), min(g[1] for g in group), max(g[2] for g in group), max(g[3] for g in group)])
    return [tuple(round(v, 2) for v in a) for a in areas]


@dataclass(frozen=True)
class _OwnWord:
    """A word of the page's own text: characters `start` to `end` of a block."""
    block: int
    start: int
    end: int
    text: str
    box: tuple[float, float, float, float]


def _own_words(blocks: list) -> list[_OwnWord]:
    out = []
    for n, (_, _, text, char_boxes, _) in enumerate(blocks):
        for m in re.finditer(r"\S+", text):
            drawn = [b for b in char_boxes[m.start():m.end()] if b]
            if drawn:
                out.append(_OwnWord(n, m.start(), m.end(), m.group(), _around(drawn)))
    return out


def _around(boxes: list) -> tuple[float, float, float, float]:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _overlap(a, b, share: float = 0.0) -> bool:
    """Whether two boxes lie on one another, in both directions by more than `share` of the smaller."""
    return all(min(a[i + 2], b[i + 2]) - max(a[i], b[i]) > share * min(a[i + 2] - a[i], b[i + 2] - b[i]) for i in (0, 1))


def _holds(area, box) -> bool:
    return area[0] <= box[0] + 1 and area[1] <= box[1] + 1 and area[2] >= box[2] - 1 and area[3] >= box[3] - 1


def _middle_in(box, areas) -> bool:
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(a[0] <= x <= a[2] and a[1] <= y <= a[3] for a in areas)


def _has_ink(picture, box, scale: float) -> bool:
    low, high = picture.crop(tuple(int(v * scale) for v in box[:2]) + tuple(int(v * scale) + 1 for v in box[2:])).convert("L").getextrema()
    return high - low >= MIN_INK


def _same_word(a: str, b: str) -> bool:
    """The same letters and digits, whatever the marks and accents around them. Capitals count, because the checks take "Will"
    for a name and "will" for none, and so does an O for a 0: a number read wrongly is no number to them."""
    a, b = (unicodedata.normalize("NFKD", text) for text in (a, b))
    return "".join(filter(str.isalnum, a)) == "".join(filter(str.isalnum, b)) and any(map(str.isalnum, a)) or a == b


def _on_page(box, scale: float, offset: tuple[float, float]) -> tuple[float, float, float, float]:
    """A box in the pixels of a picture that begins at `offset`, in points of the page."""
    return (offset[0] + box[0] * scale, offset[1] + box[1] * scale, offset[0] + box[2] * scale, offset[1] + box[3] * scale)


def _is_read(word: ocr.Word) -> bool:
    return word.confidence >= ocr.MIN_CONFIDENCE and any(map(str.isalnum, word.text))


def _compared(words: list[ocr.Word], scale: float, offset: tuple[float, float],
              own: list[_OwnWord]) -> tuple[set[int], dict, list[tuple[set, set]]]:
    """
    What the page's own text and our reading of a picture under it have in common.

    Two programs cut a line into words at different places ("Phone:(419)", "Phone: (419)"), so words that lie on one
    another are compared together. The same letters at the same place are the same words; the text can stand a little beside
    them, so the place noted is the one they were read in.

    Args:
        words (list): The words read in the picture, in its pixels.
        scale (float): Points for a pixel.
        offset (tuple): Where the picture begins on the page, in points.
        own (list): The words of the page's own text over the picture.

    Returns:
        tuple: (the numbers of the words read that the text has too, {word of the text: where it was read, in points}, and for
        each place where the two differ the numbers of the words read and the words of the text).
    """
    read = [_on_page(w.box, scale, offset) for w in words]
    near: dict[int, set[int]] = {}                       # a strip of the page, a line high -> the text's words in it
    for j, word in enumerate(own):
        for strip in range(int(word.box[1] // 12), int(word.box[3] // 12) + 1):
            near.setdefault(strip, set()).add(j)
    groups: list[tuple[set, set]] = []
    for i, box in enumerate(read):
        close = set().union(*(near.get(strip, ()) for strip in range(int(box[1] // 12), int(box[3] // 12) + 1)))
        ours, theirs = {i}, {j for j in close if _overlap(box, own[j].box, 0.4)}
        for group in [g for g in groups if g[1] & theirs]:
            groups.remove(group)
            ours, theirs = ours | group[0], theirs | group[1]
        if theirs:
            groups.append((ours, theirs))
    same, places, other = set(), {}, []
    for ours, theirs in groups:
        a, b = _around([read[i] for i in ours]), _around([own[j].box for j in theirs])
        if _same_word("".join(words[i].text for i in sorted(ours)), "".join(own[j].text for j in sorted(theirs))):
            same |= ours
            places.update({own[j]: moved_to(own[j].box, b, a) for j in theirs})
        else:
            other.append((ours, {own[j] for j in theirs}))
    return same, places, other


def _to_check(words: list[ocr.Word], same: set[int]) -> list[ocr.Word]:
    """The words of a picture that the page's own text does not have. A word is given with what says what it is ("Patient:"):
    its whole line, and the line before where it is at the beginning; a word both have is certain, however faint it is."""
    lines: dict[tuple[int, int, int], list[int]] = {}
    for i, word in enumerate(words):
        lines.setdefault((word.block, word.paragraph, word.line), []).append(i)
    given, before = set(range(len(words))) - same, None
    for line, own in lines.items():
        new = [n for n, i in enumerate(own) if i not in same and _is_read(words[i])]
        if new:
            given |= set(own)
            if new[0] < 2 and before is not None and before[0] == line[0]:
                given |= set(lines[before])
        before = line
    return [replace(word, confidence=100.0) if i in same else word for i, word in enumerate(words) if i in given]


ROW_SLACK = 2.5                         # points: blocks this close in height are on one row
MAX_ROW_GAP = 3.0                       # rows of one table: at most this many line heights apart


def _table_cells(blocks: list) -> dict[int, tuple[int, int, int]]:
    """Blocks that line up in rows and columns: block index -> (table, row, col), tables numbered
    from 0 on the page. A table has two or more rows of two or more one-line blocks each, and every
    block of a row starts within a column the first row started (D-45)."""
    single = [i for i, b in enumerate(blocks) if "\n" not in b[2] and b[2].strip()]
    single.sort(key=lambda i: (blocks[i][4][1], blocks[i][4][0]))
    rows: list[list[int]] = []
    for i in single:
        top = blocks[i][4][1]
        if rows and abs(blocks[rows[-1][0]][4][1] - top) <= ROW_SLACK:
            rows[-1].append(i)
        else:
            rows.append([i])
    rows = [sorted(r, key=lambda i: blocks[i][4][0]) for r in rows if len(r) >= 2]
    found: dict[int, tuple[int, int, int]] = {}
    table, run = 0, []

    def close(run: list[list[int]]) -> None:
        nonlocal table
        if len(run) >= 2:
            for r, row in enumerate(run):
                for i, c in row:
                    found[i] = (table, r, c)
            table += 1

    starts: list[float] = []
    for row in rows:
        mapped = _columns(row, blocks, starts) if run else None
        line = max(blocks[i][4][3] - blocks[i][4][1] for i in row)
        previous_bottom = max(blocks[i][4][3] for i, _ in run[-1]) if run else None
        near = previous_bottom is not None and blocks[row[0]][4][1] - previous_bottom <= MAX_ROW_GAP * line
        if run and mapped is not None and near:
            run.append(mapped)
            continue
        close(run)
        starts = [blocks[i][4][0] for i in row]
        run = [[(i, c) for c, i in enumerate(row)]]
    close(run)
    return found


def _columns(row: list[int], blocks: list, starts: list[float]) -> list[tuple[int, int]] | None:
    """The column of each block of a row, from the left edges of the table's first row; None when
    a block starts outside every column or two blocks fall in one column."""
    out, used = [], set()
    for i in row:
        left = blocks[i][4][0]
        col = max((c for c, x in enumerate(starts) if x - 6 <= left), default=None)
        if col is None or col in used:
            return None
        nxt = starts[col + 1] if col + 1 < len(starts) else None
        if nxt is not None and left >= nxt - 1:
            return None
        used.add(col)
        out.append((i, col))
    return out


def _rgb(color) -> tuple[int, int, int]:
    """A pdfminer fill colour as RGB 0-255: grey, RGB or CMYK; black when unknown."""
    try:
        values = [float(v) for v in (color if isinstance(color, (list, tuple)) else [color])]
    except (TypeError, ValueError):
        return (0, 0, 0)
    if len(values) == 1:
        g = round(255 * min(1.0, max(0.0, values[0])))
        return (g, g, g)
    if len(values) == 3:
        return tuple(round(255 * min(1.0, max(0.0, v))) for v in values)
    if len(values) == 4:
        c, m, y, k = (min(1.0, max(0.0, v)) for v in values)
        return (round(255 * (1 - c) * (1 - k)), round(255 * (1 - m) * (1 - k)), round(255 * (1 - y) * (1 - k)))
    return (0, 0, 0)


def char_styles(data: bytes) -> dict[tuple[int, tuple], list]:
    """(page, a block's character boxes) -> one entry per character of that block's unit text: (font name, size,
    RGB, origin in PDF points from the lower-left corner of the media box, upright) for a drawn
    character, None for a space or line break the layout added. Keys match `Locator.page` and
    `ContentUnit.char_boxes` of the "page_block" units: two fields of a form can have one box (D-65)."""
    inv = Inventory("styles", "pdf", data)
    document = PDFDocument(PDFParser(io.BytesIO(data)))
    reader = _Reader(inv, document, data)
    resources = PDFResourceManager()
    device = PDFPageAggregator(resources, laparams=LAParams(all_texts=True))
    interpreter = PDFPageInterpreter(resources, device)
    for number, page in enumerate(_pages(document), start=1):
        if number > MAX_PAGES:
            break
        interpreter.process_page(page)
        read = reader.begin(number, device.get_result(), page.annots)
        reader.matrix = _shown_matrix(page)
        reader.typed(number, page.annots, read.height, read.blocks)
    return reader.styles

