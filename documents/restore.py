"""Restore names in a file (contract 0.4.0, decision D-33): implements contracts.FileRestorer.

A physician gives back a file the AI service returned, or a download from this app, and gets the
same type of file with every known code ([PATIENT-7K3Q9F]) replaced by the detail stored for it.
Everything happens in memory; the result holds patient data and is only returned to the caller.

- Text and Markdown: the codes are replaced in place; line endings and encoding are kept (Windows
  text that cannot hold a restored character is saved as UTF-8 with a byte-order mark).
- CSV: cell by cell, so a restored value with a comma or quote stays in its cell.
- JSON: in place, each restored value escaped as JSON text.
- Word and Excel: in every XML part of the package, including a code that Word split over several
  runs (a run of formatting changes inside it); the rest of the file is copied as it is.
- PDF and pictures: each page is read with OCR; every code found is covered and the stored detail
  is written in its place. The result has pictures of the pages only, like a page download.

A code that is not on this computer is left as it is and reported by the caller.
"""

from __future__ import annotations

import codecs
import csv
import io
import json
import re
import zipfile
from collections.abc import Callable
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw

from contracts import TOKEN_PATTERN

from . import ocr, pages
from ._text import decode
from .export import spreadsheet_literal

KINDS = ("txt", "md", "csv", "json", "docx", "xlsx", "pdf", "png", "jpg", "tiff")
MAX_PARTS = 5000
MAX_PART_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
READ_DPI = 300                         # pages of a PDF are read, painted and saved at this resolution
OUTPUT_DPI = 150
READ_UPSCALE_BELOW = 2600              # pixels on the long side

TOKEN = re.compile(TOKEN_PATTERN)
# Inside a Word or Excel part a code may be split by run and formatting tags; never by a tag that
# starts or ends a paragraph, cell, row, shared string or story.
_BOUNDARY = r"(?:p|tc|tr|tbl|body|hdr|ftr|footnote|endnote|comment|txbxContent|si|is|c|row|sheetData)"
_TAG = rf"(?:<(?!/?(?:\w+:)?{_BOUNDARY}[\s/>])[^<>]*>)*"
_SPLIT_TOKEN = re.compile(
    r"\[" + _TAG + r"((?:[A-Z_]" + _TAG + r"){1,24})-" + _TAG + "((?:[0-9A-HJKMNP-TV-Z]" + _TAG + r"){6})\]")
_TAGS = re.compile(r"<[^<>]*>")
_PAGE_CODE = re.compile(r"[\[(|{]?\s*([A-Za-z_]{2,24})\s*[-\u2010-\u2015~]\s*([0-9A-Za-z]{6,7})\s*[\])|}\\]?[A-Za-z]?[.,;:)]*")
_EDGE = "Il1i|!jJ"                      # a bracket OCR read as a letter
_CONFUSED = str.maketrans({"O": "0", "I": "1", "L": "1", "U": "V"})


class _Lookup:
    """Each code is looked up once; counts what was replaced and which codes are unknown."""

    def __init__(self, lookup: Callable[[str], str | None]) -> None:
        self._lookup = lookup
        self._known: dict[str, str | None] = {}
        self.restored = 0
        self.unknown: list[str] = []

    def probe(self, token: str) -> str | None:
        """The stored detail for a code, without counting it (for codes read from a page)."""
        if token not in self._known:
            self._known[token] = self._lookup(token)
        return self._known[token]

    def value(self, token: str) -> str | None:
        found = self.probe(token)
        if found is None:
            if token not in self.unknown:
                self.unknown.append(token)
        else:
            self.restored += 1
        return found

    def text(self, text: str, escape_value: Callable[[str], str] = lambda v: v) -> str:
        def swap(match: re.Match) -> str:
            found = self.value(match.group(0))
            return match.group(0) if found is None else escape_value(found)
        return TOKEN.sub(swap, text)


# -- text, CSV, JSON ------------------------------------------------------------------------------
def _decoded(data: bytes) -> tuple[str, str]:
    text, _ = decode(data)
    if text is None:
        raise ValueError("not a text file")
    if data.startswith(codecs.BOM_UTF8):
        return text, "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return text, "utf-16"
    try:
        data.decode("utf-8")
        return text, "utf-8"
    except UnicodeDecodeError:
        return text, "cp1252"


def _encoded(text: str, encoding: str) -> bytes:
    try:
        return text.encode(encoding)
    except UnicodeEncodeError:              # a restored name Windows text cannot hold
        return text.encode("utf-8-sig")


def _restore_text(data: bytes, found: _Lookup) -> bytes:
    text, encoding = _decoded(data)
    return _encoded(found.text(text), encoding)


def _restore_csv(data: bytes, found: _Lookup) -> bytes:
    text, encoding = _decoded(data)
    if not TOKEN.search(text):
        return data
    ending = "\r\n" if "\r\n" in text else "\n"
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=delimiter, lineterminator=ending)
    for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
        writer.writerow([spreadsheet_literal(found.text(cell)) if TOKEN.search(cell) else cell for cell in row])
    return _encoded(out.getvalue(), encoding)


def _restore_json(data: bytes, found: _Lookup) -> bytes:
    text, encoding = _decoded(data)
    restored = found.text(text, lambda value: json.dumps(value, ensure_ascii=False)[1:-1])
    try:
        json.loads(text)
    except ValueError:
        return _encoded(restored, encoding)   # not JSON to begin with: replaced as text
    json.loads(restored)                      # still valid JSON, or ValueError
    return _encoded(restored, encoding)


# -- Word and Excel ---------------------------------------------------------------------------------
def _xml_value(value: str) -> str:
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", value), {'"': "&quot;", "'": "&apos;"})


def _restore_xml(xml: str, found: _Lookup) -> str:
    def swap(match: re.Match) -> str:
        token = "[" + _TAGS.sub("", match.group(1)) + "-" + _TAGS.sub("", match.group(2)) + "]"
        value = found.value(token)
        if value is None:
            return match.group(0)
        # The value goes where the code starts; tags that were inside the code are dropped, and
        # because they never open or close a paragraph or cell, the XML stays well formed.
        return _xml_value(value)
    return _SPLIT_TOKEN.sub(swap, xml)


def _restore_package(data: bytes, found: _Lookup, main: str) -> bytes:
    try:
        source = zipfile.ZipFile(io.BytesIO(data))
        infos = source.infolist()
    except (zipfile.BadZipFile, OSError, ValueError):
        raise ValueError("not a Word or Excel file") from None
    if main not in {i.filename for i in infos} or any(i.flag_bits & 0x1 for i in infos):
        raise ValueError("not a Word or Excel file, or protected with a password")
    if (len(infos) > MAX_PARTS or sum(i.file_size for i in infos) > MAX_TOTAL_BYTES
            or any(i.file_size > MAX_PART_BYTES for i in infos)):
        raise ValueError("this file is too large")
    out = io.BytesIO()
    with source, zipfile.ZipFile(out, "w") as target:
        for info in infos:
            with source.open(info) as stream:
                raw = stream.read(MAX_PART_BYTES + 1)
            if len(raw) > MAX_PART_BYTES:
                raise ValueError("this file is too large")
            if info.filename.lower().endswith((".xml", ".rels")) and b"[" in raw:
                text = raw.decode("utf-8")
                restored = _restore_xml(text, found)
                if restored != text:
                    ET.fromstring(restored.encode("utf-8"))      # well formed, or ParseError (a ValueError)
                    raw = restored.encode("utf-8")
            target.writestr(info, raw, compress_type=info.compress_type)
    return out.getvalue()


# -- PDF and pictures -------------------------------------------------------------------------------
def _font(size: int):
    from PIL import ImageFont

    return ImageFont.load_default(size=max(6, size))


def _background(picture: Image.Image, box: tuple[float, float, float, float]) -> tuple[int, int, int]:
    """The colour around a code (white on a page, light grey on a page download's label)."""
    left, top, right, bottom = (int(v) for v in box)
    spots = [(x, y) for x in range(max(0, left), min(picture.width, right), 3) for y in (top - 3, bottom + 2)
             if 0 <= y < picture.height]
    colours: dict = {}
    for spot in spots:
        colour = picture.getpixel(spot)
        colours[colour] = colours.get(colour, 0) + 1
    return max(colours, key=colours.get) if colours else (255, 255, 255)


def _write_value(picture: Image.Image, box: tuple[float, float, float, float], value: str, limit: float) -> None:
    """Cover a code and write the stored detail in its place, as large as the code's line."""
    value = " ".join(value.split())         # a detail found across a line break goes back on one line
    draw = ImageDraw.Draw(picture)
    left, top, right, bottom = box
    height = max(6, int(bottom - top))
    font = _font(int(height * 1.15))
    width = draw.textlength(value, font=font)
    room = max(right, min(limit, left + width + 4)) - left
    if width > room:                        # squeeze sideways rather than run into the next word
        font = _font(max(6, int(height * 1.15 * room / max(width, 1))))
    draw.rectangle((left - 1, top - 2, max(right, left + min(width, room)) + 2, bottom + 2), fill=_background(picture, box))
    text_top, text_bottom = font.getbbox(value)[1::2]
    draw.text((left, top + (height - (text_bottom - text_top)) / 2 - text_top), value, fill=(0, 0, 0), font=font)


def _read(picture: Image.Image, upscale: bool) -> list[ocr.Word]:
    """Words with boxes in the picture's pixels. A small picture file is read at twice its size,
    where the letters of a code are read more reliably (a PDF page is already drawn at 300 dpi)."""
    factor = 2 if upscale and max(picture.size) < READ_UPSCALE_BELOW else 1
    if factor == 1:
        return ocr.read_words(picture)
    words = ocr.read_words(picture.resize((picture.width * factor, picture.height * factor), Image.LANCZOS))
    return [ocr.Word(w.text, tuple(v / factor for v in w.box), w.confidence, w.block, w.paragraph, w.line)
            for w in words]


def _restore_picture(picture: Image.Image, found: _Lookup, upscale: bool = True) -> Image.Image:
    picture = picture.convert("RGB")
    words = _read(picture, upscale)
    lines: dict[tuple[int, int, int], list[ocr.Word]] = {}
    for word in words:
        lines.setdefault((word.block, word.paragraph, word.line), []).append(word)
    for line in lines.values():
        line.sort(key=lambda w: w.box[0])
        i = 0
        while i < len(line):
            # A code is one word, or two when OCR split it at the dash.
            for span in (1, 2):
                group = line[i:i + span]
                if len(group) < span:
                    break
                match = _PAGE_CODE.fullmatch("".join(w.text for w in group))
                if not match:
                    continue
                token, value = _page_token(match, found)
                if value is None:
                    found.value(token)              # counted as not on this computer
                    break
                box = (group[0].box[0], min(w.box[1] for w in group), group[-1].box[2], max(w.box[3] for w in group))
                after = line[i + span].box[0] - 6 if i + span < len(line) else picture.width - 4
                _write_value(picture, box, value, after)
                i += span - 1
                break
            i += 1
    return picture


def _page_token(match: re.Match, found: _Lookup) -> tuple[str | None, str | None]:
    """The code a word read from a page stands for, trying the ways OCR misreads a bracket and
    look-alike letters: (token, stored detail), or (code as read, None) when no stored code
    matches exactly. A code is never matched loosely: a wrong match would put another patient's
    details in the file."""
    names, read = [match.group(1)], match.group(2).upper().translate(_CONFUSED)
    if names[0][0] in _EDGE and len(names[0]) > 2:
        names.append(names[0][1:])
    if len(read) == 6:
        candidates = _look_alikes(read)
    else:
        # OCR added a character (a bracket, or a letter between two): each one left out, exactly.
        candidates = list(dict.fromkeys(read[:k] + read[k + 1:] for k in range(len(read))))
    first = None
    for name in names:
        for variant in candidates:
            token = f"[{name.upper()}-{variant}]"
            if not TOKEN.fullmatch(token):
                continue
            first = first or token
            value = found.probe(token)
            if value is not None:
                found.value(token)
                return token, value
    # Read as a code but not one this computer has: counted, so the physician is told.
    return first or f"[{match.group(1).upper()}-{match.group(2).upper()}]", None


# Characters OCR mixes up in a code. Only one is swapped at a time, so few codes are tried and an
# exact match on a code issued to another patient stays very unlikely (D-33).
_ALIKE = {"0": "Q", "Q": "0", "5": "S", "S": "58", "8": "SB", "B": "8", "2": "Z", "Z": "2", "6": "G", "G": "6",
          "A": "4", "4": "A", "V": "Y", "Y": "V"}


def _look_alikes(code: str) -> list[str]:
    """The code as read, then with one look-alike character swapped."""
    variants = [code]
    for k, ch in enumerate(code):
        variants += [code[:k] + other + code[k + 1:] for other in _ALIKE.get(ch, "")]
    return list(dict.fromkeys(variants))


def _restore_pages(data: bytes, kind: str, found: _Lookup) -> bytes:
    from .page_writer import save_pages

    if not ocr.available():
        raise ocr.OcrUnavailable("tesseract_missing")
    if kind == "pdf":
        count = pages.pdf_page_count(data)
        if count > pages.MAX_FRAMES:
            raise ValueError("this file has too many pages")
        frames = []
        for number in range(1, count + 1):
            page = _restore_picture(pages.render_pdf_page(data, number, READ_DPI), found, upscale=False)
            scale = OUTPUT_DPI / READ_DPI
            frames.append(page.resize((max(1, round(page.width * scale)), max(1, round(page.height * scale))),
                                      Image.LANCZOS))
    else:
        frames = [_restore_picture(frame, found) for frame in pages.picture_frames(pages.open_picture(data))]
        if kind in ("png", "jpg") and len(frames) != 1:
            kind = "tiff"
    return save_pages(frames, kind)


class FileRestore:
    """Implements contracts.FileRestorer."""

    kinds = KINDS

    def restore(self, data: bytes, kind: str, lookup: Callable[[str], str | None]) -> tuple[bytes, int, list[str]]:
        found = _Lookup(lookup)
        if kind in ("txt", "md"):
            out = _restore_text(data, found)
        elif kind == "csv":
            out = _restore_csv(data, found)
        elif kind == "json":
            out = _restore_json(data, found)
        elif kind == "docx":
            out = _restore_package(data, found, "word/document.xml")
        elif kind == "xlsx":
            out = _restore_package(data, found, "xl/workbook.xml")
        elif kind in ("pdf", "png", "jpg", "tiff"):
            out = _restore_pages(data, kind, found)
        else:
            raise ValueError("this type of file cannot be restored")
        return out, found.restored, found.unknown
