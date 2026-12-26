"""PDF adapter (R3.5, R3.6, R3.7), on pdfminer.six, in memory.

A page can hold text (a text layer), pictures (a scan, a photo, a stamp), shapes, or all of them:

- text layer: one visible unit per text block, with the page number, the block position and one
  box per character (`ContentUnit.char_boxes`, for the page download). Blocks that line up in rows
  and columns are the cells of a table: they carry `table`, `row` and `col`, so the engine reads
  them by column (contract 0.7.0, D-45);
- pictures, and shapes that are not plain lines or rectangles (text drawn as outlines, a drawn
  signature): their areas are read with OCR (documents/ocr.py, decision D-32). Each block of words
  read becomes a visible "picture" unit with its boxes. A word the text layer already has at the
  same place is not read twice; a word read with low confidence is left out, with a warning;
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
metadata, signatures and form field names are hidden units. Attached files, scripts, XFA forms
and password-protected files are unsupported.
"""

from __future__ import annotations

import io
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LAParams, LTAnno, LTChar, LTCurve, LTFigure, LTImage, LTLine, LTRect, LTTextBox
from pdfminer.pdfdocument import PDFDocument, PDFNoOutlines
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import PDFStream, resolve1
from pdfminer.utils import decode_text

from contracts import CanonicalDocument, Locator, Page
from contracts.tables import field_category, name_shaped

from . import ocr, pages, picture_checks
from ._page_work import page_work
from ._side_by_side import side_by_side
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
MAX_READ_PAGES = 200                   # pages read with OCR in one file
MIN_SHAPES_FOR_OUTLINED_TEXT = 10      # fewer drawn shapes with no text: a blank page with a rule or border
SCAN_AREA_SHARE = 0.5                  # a picture covering this share of the page is treated as a scan
OCR_DPI = 300
MIN_READABLE_POINTS = 14               # a picture narrower or lower than this holds no readable word
SHAPE_GAP = 4.0                        # shapes closer than this (points) are one drawing

SCRIPTS = "This file contains scripts, which could not be read."
XFA_FORM = "This file contains a form of a kind that could not be read."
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


def _text(value) -> str | None:
    """A PDF text string as str; None for anything that is not text (names, numbers, objects)."""
    value = resolve1(value)
    if isinstance(value, bytes):
        return decode_text(value).replace("\x00", "").strip() or None
    if isinstance(value, str):
        return value.strip() or None
    return None


def _name(value) -> str | None:
    value = resolve1(value)
    return getattr(value, "name", None) if value is not None else None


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

    def readable(self) -> list[tuple[tuple, bool]]:
        """The areas to read with OCR, each with whether it is a picture; the page as it looks when it
        has pictures and no text layer (a scan)."""
        if not self.blocks and self.pictures + self.drawings:
            return [((0.0, 0.0, self.width, self.height), True)]
        return [(area, is_picture) for areas, is_picture in ((self.pictures, True), (self.drawings, False)) for area in areas
                if area[2] - area[0] >= MIN_READABLE_POINTS and area[3] - area[1] >= MIN_READABLE_POINTS]


@dataclass
class _Seen:
    """What was read in the pictures of a page: (words, offset in points, is a picture, faces and codes)."""
    areas: list = field(default_factory=list)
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

    def metadata(self, field: str, text: str | None, category: str | None = None) -> None:
        if text and (field, text) not in self.metadata_seen:
            self.metadata_seen.add((field, text))
            self.inv.metadata(field, text, category)

    # -- pages ------------------------------------------------------------------------------
    # A page is read in three steps, so that several pages can be looked at side by side (D-58):
    # `begin` reads its layout, `look` its pictures (Tesseract; no state is touched), and `finish`
    # adds its units, page after page in their order.
    def begin(self, number: int, layout, annotations) -> _PageRead:
        width, height = float(layout.bbox[2]), float(layout.bbox[3])
        area = max(width * height, 1.0)
        unreadable = False
        boxes, images, drawings, shapes = [], [], [], 0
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
                    shapes += 1
                    if not isinstance(item, (LTLine, LTRect)):
                        drawings.append(self.position(item.bbox, height))
        level, turned = [], []
        for box in boxes:
            chars = [c for line in box for c in (line if hasattr(line, "__iter__") else [line]) if isinstance(c, LTChar)]
            if chars and 2 * sum(_is_turned(c) for c in chars) > len(chars):
                turned += chars                      # read again in lines along its own direction
            else:
                level.append(box)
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
        shapes_drawn = _clusters(drawings)
        if not blocks and not pictures and not shapes_drawn and shapes >= MIN_SHAPES_FOR_OUTLINED_TEXT:
            pictures = [(0.0, 0.0, width, height)]  # lines and boxes only: read the whole page
        if not blocks and shapes_drawn and not pictures:
            pictures, shapes_drawn = pictures + shapes_drawn, []   # no text layer: the drawing is the page
        largest = max(((i.x1 - i.x0) * (i.y1 - i.y0) for i in images), default=0.0) / area
        return _PageRead(number, width, height, blocks, pictures, shapes_drawn, annotations, unreadable, largest)

    def finish(self, page: _PageRead, seen: _Seen) -> None:
        """Adds a page's units, its notes and links, and what is said about its pictures."""
        number, height, blocks = page.number, page.height, page.blocks
        if page.unreadable:
            self.inv.block(unreadable_text(number))
        readings = self.read_pictures(page, seen)
        cells = _table_cells(blocks)
        entries = [(*b, "page_block", cells.get(i)) for i, b in enumerate(blocks)] + [(*r, "picture", None) for r in readings]
        for top, left, text, char_boxes, bbox, kind, cell in sorted(entries, key=lambda e: (e[0], e[1])):
            table, row, col = cell if cell else (None, None, None)
            self.inv.add(text, Locator(kind, page=number, bbox=bbox, table=table, row=row, col=col),
                         char_boxes=tuple(char_boxes))
        self.annotations(number, page.annotations, height)
        marks = tuple(self.marks.get(number, ()))
        if marks:
            self.inv.warn(picture_checks.warning(number, [kind for kind, _ in marks]))
        self.page_list.append(Page(number, round(page.width, 2), round(height, 2), tuple(page.pictures),
                                   tuple(page.drawings), marks))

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
        self.styles[(number, self.position(box.bbox, height))] = styles[start:end]
        return text[start:end], char_boxes[start:end]

    def look(self, page: _PageRead) -> _Seen:
        """OCR and the picture checks of the picture areas of one page (the whole page when it has no
        text layer), at the positions they have on it. Runs on a thread of its own: it changes
        nothing here."""
        readable = page.readable()
        if not readable or not ocr.available() or page.scans_before >= MAX_READ_PAGES:
            return _Seen()
        try:
            picture = pages.render_pdf_page(self.data, page.number, OCR_DPI)
        except pages.PictureTooLarge:
            return _Seen(too_large=True)
        scale = OCR_DPI / 72.0
        seen = _Seen()
        for (left, top, right, bottom), is_picture in readable:
            crop = picture.crop((int(left * scale), int(top * scale), int(right * scale) + 1, int(bottom * scale) + 1))
            try:
                words = ocr.read_words(crop)
            except ocr.OcrUnavailable:
                return _Seen(failed=True, areas=seen.areas)
            marks = []
            if is_picture and picture_checks.available():
                try:
                    marks = picture_checks.find_marks(crop)
                except Exception:              # fail closed: the picture is painted over in any case
                    marks = []
            seen.areas.append((words, (int(left * scale) / scale, int(top * scale) / scale), is_picture, marks))
        return seen

    def read_pictures(self, page: _PageRead, seen: _Seen) -> list:
        """The words read in the pictures of a page, and what is said when they could not be. Only an
        empty picture is reported, not an empty drawing. Returns (top, left, text, char boxes, bbox)
        for each block of words read."""
        number, has_text = page.number, bool(page.blocks)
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
        layer = _layer_words(page.blocks)
        found, dropped, empty = [], 0, False
        for words, offset, is_picture, marks in seen.areas:
            words = [w for w in words if not _typed_already(w, 72.0 / OCR_DPI, offset, layer)]
            readings, left_out = ocr.blocks(words, 72.0 / OCR_DPI, offset)
            dropped += left_out
            empty = empty or (is_picture and not readings)
            found += [(r.box[1], r.box[0], r.text, r.char_boxes, r.box) for r in readings]
            self.keep_marks(number, marks, offset)
        if seen.failed:
            if not has_text:
                self.inv.block(scanned_page(number))
            else:
                self.unread_pictures = True
            return []
        if dropped:
            self.unclear_pages.append(number)
        if empty:
            self.textless_pages.append(number)
        return found

    def keep_marks(self, number: int, marks: list, offset: tuple[float, float]) -> None:
        """Faces and codes in a picture of the page (contract 0.9.0, D-47): marks of the page, a
        code's content a hidden unit."""
        scale = OCR_DPI / 72.0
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
        rect = resolve1(annotation.get("Rect"))
        try:
            x0, y0, x1, y1 = (float(resolve1(v)) for v in rect)
        except (TypeError, ValueError):
            return None
        return self.position((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)), height)

    def annotations(self, number: int, annotations, height: float) -> bool:
        """Notes and links become hidden units; values typed into form fields become visible units."""
        visible = False
        for reference in resolve1(annotations) or []:
            annotation = resolve1(reference)
            if not isinstance(annotation, dict):
                continue
            subtype = _name(annotation.get("Subtype"))
            locator = Locator("page_block", page=number, bbox=self.rect(annotation, height))
            if subtype in _UNREADABLE_ANNOTATIONS:
                self.inv.block(_UNREADABLE_ANNOTATIONS[subtype])
            if subtype == "Widget":
                owner = self.field_owner(annotation)
                if id(owner) not in self.fields_done:
                    self.fields_done.add(id(owner))
                    category = _field_category(owner)
                    for value in self.field_values(owner.get("V")):
                        sure_category = category[0] if category[1] or name_shaped(value) else None
                        self.inv.add(value, locator, category=sure_category)
                        visible = True
                    self.field_extras(owner)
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
        return visible

    # -- form fields ------------------------------------------------------------------------
    @staticmethod
    def field_owner(widget: dict) -> dict:
        """The field a widget belongs to: the nearest ancestor that carries the value."""
        node, steps = widget, 0
        while "V" not in node and "FT" not in node and steps < 32:
            parent = resolve1(node.get("Parent"))
            if not isinstance(parent, dict):
                break
            node, steps = parent, steps + 1
        return node

    def field_values(self, value) -> list[str]:
        value = resolve1(value)
        if isinstance(value, list):
            return [text for item in value for text in self.field_values(item)]
        if isinstance(value, PDFStream):
            text = decode_text(value.get_data()).strip()
            return [text] if text else []
        if isinstance(value, dict):                      # a signature
            self.metadata("signature", _text(value.get("Name")), "PERSON")
            for key in ("Reason", "Location", "ContactInfo"):
                self.metadata("signature", _text(value.get(key)))
            return []
        text = _text(value)
        return [text] if text else []

    def field_extras(self, field: dict) -> None:
        for key in ("T", "TU", "TM"):
            self.metadata("form_field_name", _text(field.get(key)))
        for text in self.field_values(field.get("DV")) + self.field_values(field.get("Opt")):
            self.metadata("form_field", text)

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
                for value in self.field_values(field.get("V")):      # a field that is on no page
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
        styles = None
        try:
            styles = self._read(data, inv)
        except Exception:                       # fail closed: the parser can raise anything on a damaged file
            inv.units.clear()
            inv.warnings.clear()
            inv.unsupported.clear()
            inv.block(UNREADABLE_FILE)
        doc = inv.document()
        page_work(doc).styles = styles              # a PDF download does not read the file a second time (D-58)
        return doc

    def _read(self, data: bytes, inv: Inventory) -> dict | None:
        """Reads the file into `inv`. Returns how its characters are drawn (`char_styles`)."""
        document = PDFDocument(PDFParser(io.BytesIO(data)))          # password-protected files raise here
        reader = _Reader(inv, document, data)
        resources = PDFResourceManager()
        device = PDFPageAggregator(resources, laparams=LAParams(all_texts=True))
        interpreter = PDFPageInterpreter(resources, device)

        def layouts() -> Iterator[_PageRead]:
            total_drawing = scans = 0
            for number, page in enumerate(PDFPage.create_pages(document), start=1):
                if number > MAX_PAGES:
                    raise _Refused(TOO_LARGE)
                drawing = _drawing_size(page, MAX_PAGE_DRAWING)
                total_drawing += drawing
                if drawing > MAX_PAGE_DRAWING or total_drawing > MAX_FILE_DRAWING:
                    raise _Refused(TOO_COMPLEX)
                interpreter.process_page(page)
                read = reader.begin(number, device.get_result(), page.annots)
                read.scans_before = scans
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
        return reader.styles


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


def _unpacked_size(stream, limit: int) -> int:
    """How many bytes a content stream unpacks to, counting no further than `limit` + 1: a Flate stream is
    inflated piece by piece, so a stream that unpacks to gigabytes is never held in memory."""
    import zlib

    filters = [_name(f) for f, _ in stream.get_filters()]
    raw = stream.get_rawdata()
    if raw is None:                                   # already decoded by pdfminer
        return len(stream.get_data() or b"")
    if not filters:
        return len(raw)
    if all(f in ("FlateDecode", "Fl") for f in filters) and len(filters) == 1:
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


def _is_turned(ch) -> bool:
    """A character not written left to right on a level line: on a page shown turned, in a block
    turned by its own matrix, or upside down."""
    return _direction(ch)[0] < TURNED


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


def _norm_word(word: str) -> str:
    return word.strip(".,;:!?()[]{}\"'").casefold()


def _layer_words(blocks: list) -> list:
    """Words of the text layer with their boxes, to tell a word OCR reads again from a new one."""
    out = []
    for _, _, text, char_boxes, _ in blocks:
        for m in re.finditer(r"\S+", text):
            drawn = [b for b in char_boxes[m.start():m.end()] if b]
            if drawn:
                out.append((_norm_word(m.group()), (min(b[0] for b in drawn), min(b[1] for b in drawn),
                                                    max(b[2] for b in drawn), max(b[3] for b in drawn))))
    return out


def _typed_already(word: ocr.Word, scale: float, offset: tuple[float, float], layer: list) -> bool:
    """True when the text layer has the same word at the same place: a scan with a recognised-text
    layer, or typed text under a transparent picture. A different word there is read on its own."""
    text = _norm_word(word.text)
    cx = offset[0] + (word.box[0] + word.box[2]) / 2 * scale
    cy = offset[1] + (word.box[1] + word.box[3]) / 2 * scale
    for other, (left, top, right, bottom) in layer:
        pad = (bottom - top) / 2
        if other == text and left - pad <= cx <= right + pad and top - pad <= cy <= bottom + pad:
            return True
    return False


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
    """(page, block box) -> one entry per character of that block's unit text: (font name, size,
    RGB, origin in PDF points from the lower-left corner of the media box, upright) for a drawn
    character, None for a space or line break the layout added. Keys match `Locator.page` and
    `Locator.bbox` of the "page_block" units."""
    inv = Inventory("styles", "pdf", data)
    document = PDFDocument(PDFParser(io.BytesIO(data)))
    reader = _Reader(inv, document, data)
    resources = PDFResourceManager()
    device = PDFPageAggregator(resources, laparams=LAParams(all_texts=True))
    interpreter = PDFPageInterpreter(resources, device)
    for number, page in enumerate(PDFPage.create_pages(document), start=1):
        if number > MAX_PAGES:
            break
        interpreter.process_page(page)
        reader.begin(number, device.get_result(), page.annots)
    return reader.styles

