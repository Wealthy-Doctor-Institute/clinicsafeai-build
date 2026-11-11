"""PDF adapter (R3.5, R3.6, R3.7), on pdfminer.six, in memory.

A page can hold text (a text layer), pictures (a scan), or both, and the adapter treats each
case on its own:

- text layer: one visible unit per text block, with the page number and block position;
- no text but pictures or many drawn shapes (a scan, or text drawn as outlines): the page is
  listed as unsupported, which blocks release (optical character recognition is a later phase);
- text and pictures: the text is read and a warning says the pictures were not checked; when one
  picture covers most of the page (a scan with a recognised-text layer) the warning names the page;
- text that comes out as character codes (fonts without a character map): unsupported.

Values typed into form fields are visible units. Notes, link targets, properties, bookmarks, XMP
metadata, signatures and form field names are hidden units. Attached files, scripts, XFA forms
and password-protected files are unsupported.
"""

from __future__ import annotations

import io
import logging
import re
from xml.etree import ElementTree as ET

from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LAParams, LTCurve, LTFigure, LTImage, LTTextBox
from pdfminer.pdfdocument import PDFDocument, PDFNoOutlines
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import PDFStream, resolve1
from pdfminer.utils import decode_text

from contracts import CanonicalDocument, Locator

from .inventory import (
    EMBEDDED_OBJECT, IMAGES_NOT_INCLUDED, TOO_LARGE, UNKNOWN_PART, UNREADABLE_FILE, Inventory,
)

# pdfminer logs warnings that can quote values from the file; logs must never carry PHI (invariant 3).
_log = logging.getLogger("pdfminer")
_log.addHandler(logging.NullHandler())
_log.propagate = False
_log.setLevel(logging.CRITICAL + 1)

MAX_PAGES = 1000
MIN_SHAPES_FOR_OUTLINED_TEXT = 10      # fewer drawn shapes with no text: a blank page with a rule or border
SCAN_AREA_SHARE = 0.5                  # a picture covering this share of the page is treated as a scan

SCRIPTS = "This file contains scripts, which could not be read."
XFA_FORM = "This file contains a form of a kind that could not be read."
_CID = re.compile(r"\(cid:\d+\)")
_PDF_DATE = re.compile(r"^D:(\d{4})(\d{2})?(\d{2})?")
_INFO_CATEGORIES = {"Author": "PERSON", "CreationDate": "DATE", "ModDate": "DATE"}
_UNREADABLE_ANNOTATIONS = {"FileAttachment": EMBEDDED_OBJECT, "Sound": UNKNOWN_PART, "Movie": UNKNOWN_PART,
                           "Screen": UNKNOWN_PART, "RichMedia": UNKNOWN_PART, "3D": UNKNOWN_PART}


def scanned_page(page: int) -> str:
    return f"Page {page} is a scan or a picture of text; scanned pages are not supported yet."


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


class _Reader:
    def __init__(self, inv: Inventory, document: PDFDocument) -> None:
        self.inv = inv
        self.document = document
        self.metadata_seen: set[tuple[str, str]] = set()
        self.fields_done: set[int] = set()
        self.pictures = False

    def metadata(self, field: str, text: str | None, category: str | None = None) -> None:
        if text and (field, text) not in self.metadata_seen:
            self.metadata_seen.add((field, text))
            self.inv.metadata(field, text, category)

    # -- pages ------------------------------------------------------------------------------
    def page(self, number: int, layout, annotations) -> None:
        height = layout.bbox[3]
        area = max((layout.bbox[2] - layout.bbox[0]) * (layout.bbox[3] - layout.bbox[1]), 1.0)
        boxes, images, shapes = [], [], 0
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
        boxes.sort(key=lambda box: (-round(box.y1), box.x0))
        found_text = False
        for box in boxes:
            text = box.get_text().strip()
            if not text:
                continue
            found_text = True
            self.inv.add(text, Locator("page_block", page=number, bbox=self.position(box.bbox, height)))
            if _CID.search(text):
                self.inv.block(unreadable_text(number))
        found_text = self.annotations(number, annotations, height) or found_text
        if images:
            self.pictures = True
        if not found_text and (images or shapes >= MIN_SHAPES_FOR_OUTLINED_TEXT):
            self.inv.block(scanned_page(number))
        elif images and max((i.x1 - i.x0) * (i.y1 - i.y0) for i in images) / area >= SCAN_AREA_SHARE:
            self.inv.warn(scan_with_text_layer(number))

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
                    for value in self.field_values(owner.get("V")):
                        self.inv.add(value, locator)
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
        try:
            self._read(data, inv)
        except Exception:                       # fail closed: the parser can raise anything on a damaged file
            inv.units.clear()
            inv.warnings.clear()
            inv.unsupported.clear()
            inv.block(UNREADABLE_FILE)
        return inv.document()

    def _read(self, data: bytes, inv: Inventory) -> None:
        document = PDFDocument(PDFParser(io.BytesIO(data)))          # password-protected files raise here
        reader = _Reader(inv, document)
        resources = PDFResourceManager()
        device = PDFPageAggregator(resources, laparams=LAParams(all_texts=True))
        interpreter = PDFPageInterpreter(resources, device)
        for number, page in enumerate(PDFPage.create_pages(document), start=1):
            if number > MAX_PAGES:
                inv.units.clear()
                inv.block(TOO_LARGE)
                return
            interpreter.process_page(page)
            reader.page(number, device.get_result(), page.annots)
        catalog = document.catalog if isinstance(document.catalog, dict) else {}
        reader.form(catalog)
        reader.properties()
        reader.xmp(catalog)
        reader.bookmarks()
        reader.attachments_and_scripts(catalog)
        if reader.pictures:
            inv.warn(IMAGES_NOT_INCLUDED)
