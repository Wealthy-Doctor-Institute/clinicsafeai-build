"""Picture files: PNG, JPEG and TIFF (contract 0.3.0, decision D-32), in memory.

Each frame is a page (several for a multi-page TIFF). Its text is read with OCR (documents/ocr.py):
each block of words becomes a visible "picture" unit with one box per character, in pixels of the
upright frame. The whole frame is a picture area, so a page download keeps only the words read and
paints over everything else (photos, signatures, handwriting, words read with low confidence).

Text stored in the file itself is hidden content: EXIF fields (author, description, comments,
dates, the camera's owner), PNG text chunks and XMP metadata. The GPS position is a location.
Without Tesseract installed the picture cannot be read, which blocks release.
"""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from PIL import ExifTags, Image

from contracts import CanonicalDocument, Locator, Page

from . import ocr, pages, picture_checks
from ._side_by_side import side_by_side
from .inventory import (
    NEEDS_OCR, TOO_LARGE, UNKNOWN_PART, UNREADABLE_FILE, Inventory, pictures_not_read_clearly,
    pictures_without_text,
)

_FORMATS = {"PNG", "JPEG", "MPO", "TIFF"}
_PERSON_TAGS = {"Artist", "XPAuthor", "CameraOwnerName", "OwnerName"}
_DATE_TAGS = {"DateTime", "DateTimeOriginal", "DateTimeDigitized", "GPSDateStamp"}
_EXIF_DATE = re.compile(r"^(\d{4}):(\d{2}):(\d{2})")
_NOT_TEXT = {"ExifVersion", "FlashPixVersion", "ComponentsConfiguration"}   # format version codes


def _exif_text(value) -> str | None:
    if isinstance(value, bytes):
        if value.startswith((b"ASCII\x00\x00\x00", b"UNICODE\x00", b"JIS\x00\x00\x00\x00\x00")):
            value = value[8:]
        for encoding in ("utf-16-le", "utf-8", "latin-1") if b"\x00" in value else ("utf-8", "latin-1"):
            try:
                value = value.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            return None
    if isinstance(value, str):
        value = value.replace("\x00", "").strip()
        return value or None
    return None


class ImageAdapter:
    """Implements contracts.DocumentAdapter for .png, .jpg, .jpeg, .tif and .tiff files."""

    source_type = "image"

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        inv = Inventory(job_id, self.source_type, data)
        try:
            picture = pages.open_picture(data)
            if picture.format not in _FORMATS:
                inv.block(UNREADABLE_FILE)
                return inv.document()
            self._metadata(picture, inv)
            self._frames(picture, inv)
        except pages.PictureTooLarge:
            inv.units.clear()
            inv.block(TOO_LARGE)
        except Exception:                       # fail closed: a damaged file can raise anything
            inv.units.clear()
            inv.warnings.clear()
            inv.pages.clear()
            inv.block(UNREADABLE_FILE)
        return inv.document()

    def _frames(self, picture: Image.Image, inv: Inventory) -> None:
        if not ocr.available():
            inv.block(NEEDS_OCR)
            return
        unclear, textless = [], []
        many = getattr(picture, "n_frames", 1) > 1
        for (number, frame), (words, found) in side_by_side(self._look, enumerate(pages.picture_frames(picture), start=1)):
            if words is None:
                inv.units.clear()
                inv.block(NEEDS_OCR)
                return
            readings, dropped = ocr.blocks(words)
            for r in sorted(readings, key=lambda r: (r.box[1], r.box[0])):
                inv.add(r.text, Locator("picture", page=number, bbox=r.box), char_boxes=tuple(r.char_boxes))
            marks = self._marks(found, number, inv)
            if marks:
                inv.warn(picture_checks.warning(number if many else None, [kind for kind, _ in marks]))
            inv.pages.append(Page(number, float(frame.width), float(frame.height),
                                  ((0.0, 0.0, float(frame.width), float(frame.height)),), (), marks))
            if dropped:
                unclear.append(number)
            if not readings:
                textless.append(number)
        if textless:
            inv.warn(pictures_without_text(textless))
        if unclear:
            inv.warn(pictures_not_read_clearly(unclear))

    @staticmethod
    def _look(page: tuple[int, Image.Image]) -> tuple[list | None, list]:
        """The words of one picture (None when it could not be read), and the faces and codes in it.
        Runs on a thread of its own, several pictures side by side (D-58)."""
        _, frame = page
        try:
            words = ocr.read_words(frame)
        except ocr.OcrUnavailable:
            return None, []
        words, codes = picture_checks.words_and_codes(frame, words)
        try:
            return words, codes + picture_checks.find_marks(frame) if picture_checks.available() else codes
        except Exception:                      # fail closed: the picture is painted over in any case
            return words, codes

    @staticmethod
    def _marks(found: list, number: int, inv: Inventory) -> tuple:
        """Faces and codes in the picture (contract 0.9.0, D-47); a code's content is a hidden unit."""
        out = []
        for mark in found:
            box = tuple(round(v, 2) for v in mark.box)
            out.append((mark.kind, box))
            if mark.text:
                inv.add(mark.text, Locator("picture", page=number, bbox=box, field="barcode"), hidden=True)
        return tuple(out)

    @staticmethod
    def _metadata(picture: Image.Image, inv: Inventory) -> None:
        exif = picture.getexif()
        try:
            fields = list(exif.items()) + list(exif.get_ifd(ExifTags.IFD.Exif).items())
            gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        except Exception:                  # noqa: BLE001 - a damaged block is listed, not skipped
            inv.block(UNKNOWN_PART)
            return
        for tag, value in fields:
            name = ExifTags.TAGS.get(tag, "")
            text = _exif_text(value)
            if text is None or name in _NOT_TEXT:
                continue
            if name in _DATE_TAGS:
                match = _EXIF_DATE.match(text)
                inv.metadata("exif_date", "-".join(match.groups()) if match else text, "DATE")
            elif name in _PERSON_TAGS:
                inv.metadata("exif_person", text, "PERSON")
            else:
                inv.metadata("exif", text)
        if gps:
            inv.metadata("gps", "; ".join(f"{ExifTags.GPSTAGS.get(k, k)}: {v}" for k, v in gps.items()), "LOCATION")
        for key, value in picture.info.items():
            if key in ("xmp", "XML:com.adobe.xmp"):
                ImageAdapter._xmp(value, inv)
            elif key == "comment":
                inv.metadata("picture_text", _exif_text(value) or "")
            elif isinstance(value, str):
                inv.metadata("picture_text", f"{key}: {value}")

    @staticmethod
    def _xmp(value, inv: Inventory) -> None:
        raw = value.encode("utf-8", "replace") if isinstance(value, str) else bytes(value)
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            inv.block(UNKNOWN_PART)
            return
        start = raw.find(b"<x:xmpmeta")
        end = raw.rfind(b"</x:xmpmeta>")
        if start < 0 or end < 0:
            inv.block(UNKNOWN_PART)
            return
        try:
            root = ET.fromstring(raw[start:end + len(b"</x:xmpmeta>")])
        except ET.ParseError:
            inv.block(UNKNOWN_PART)
            return
        for element in root.iter():
            for piece in [element.text, element.tail] + [v for k, v in element.attrib.items() if not k.endswith("}about")]:
                if piece and piece.strip():
                    inv.metadata("xmp", piece.strip())


READABLE_PICTURES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp")


def read_embedded_picture(data: bytes, inv: Inventory, locator: Locator) -> str:
    """OCR of a picture inside a Word file or a spreadsheet: one visible "picture" unit per block of
    words, at `locator`. Returns "read", "no_text", "unclear" (some words left out) or "unread"."""
    if not ocr.available():
        return "unread"
    try:
        picture = pages.open_picture(data)
        frame = next(pages.picture_frames(picture))
        readings, dropped = ocr.blocks(ocr.read_words(frame))
    except (ocr.OcrUnavailable, pages.PictureTooLarge, OSError, ValueError, StopIteration, Image.DecompressionBombError):
        return "unread"
    for r in sorted(readings, key=lambda r: (r.box[1], r.box[0])):
        inv.add(r.text, locator)
    if not readings:
        return "no_text"
    return "unclear" if dropped else "read"
