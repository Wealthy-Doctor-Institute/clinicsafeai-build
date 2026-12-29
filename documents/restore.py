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
- A PDF whose codes are text (a PDF download of this app, D-45): each code is replaced in the
  text object that holds it, in the same place, squeezed sideways where the detail is longer; the
  rest of the file is written again as it is.
- Other PDFs and pictures: each page is read with OCR; every code found is covered and the stored
  detail is written in its place. The result has pictures of the pages only, like a page download.
  A page is read again at another size while a word with the shape of a code is not restored,
  because readings at different sizes miss different codes. A page with its text sideways is read
  at its turn; a place that shows only the type ("[PHONE]") is counted as not restored.

A code that is not on this computer is left as it is and reported by the caller.
"""

from __future__ import annotations

import codecs
import csv
import io
import json
import re
import zipfile
from collections.abc import Callable, Iterable
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw

from contracts import TOKEN_PATTERN, TOKENIZED_CATEGORIES

from . import ocr, pages
from ._text import decode
from .csv_adapter import _delimiter
from .export import spreadsheet_literal

KINDS = ("txt", "md", "csv", "json", "docx", "xlsx", "pdf", "png", "jpg", "tiff")
MAX_PARTS = 5000
MAX_PART_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
READ_DPI = 300                         # pages of a PDF are read, painted and saved at this resolution
OUTPUT_DPI = 200                       # as a page download (documents/page_writer.py)
READ_UPSCALE_BELOW = 2600              # pixels on the long side
REREAD_PIXELS = 50_000_000             # the largest picture given to OCR when a page is read again

TOKEN = re.compile(TOKEN_PATTERN)
# Inside a Word or Excel part a code may be split by run and formatting tags; never by a tag that
# starts or ends a paragraph, cell, row, shared string or story.
_BOUNDARY = r"(?:p|tc|tr|tbl|body|hdr|ftr|footnote|endnote|comment|txbxContent|si|is|c|row|sheetData)"
_TAG = rf"(?:<(?!/?(?:\w+:)?{_BOUNDARY}[\s/>])[^<>]*>)*"
_SPLIT_TOKEN = re.compile(
    r"\[" + _TAG + r"((?:[A-Z_]" + _TAG + r"){1,24})-" + _TAG + "((?:[0-9A-HJKMNP-TV-Z]" + _TAG + r"){6})\]")
_TAGS = re.compile(r"<[^<>]*>")
_PAGE_CODE = re.compile(r"[\[(|{]?\s*([A-Za-z_]{2,24})\s*[-\u2010-\u2015~]\s*([0-9A-Za-z\u00e9]{6,7})\s*[\])|}\\]?[A-Za-z]?[.,;:)]*")
# An item a page download shows by its type only, its code having no room ("[PHONE]" on a sideways line): there is
# nothing to restore it by, which is said rather than passed over.
_TYPE_ONLY = re.compile(r"[\[{|]([A-Z_]{2,24})[\]}|][.,;:)]*")
_EDGE = "Il1i|!jJ"                      # a bracket OCR read as a letter
_DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2015~"
# A word on a page that has the shape of a code but was not read as one: a square bracket (or what
# OCR writes for one) at one end and a dash inside. It is counted as a code that could not be read,
# so the physician is told (QA-014). Round brackets alone are ordinary text: "(non-smoker)".
_UNREAD_CODE = re.compile(r"(?:[\[{|][A-Za-z_]{2,24}[-\u2010-\u2015~]\S{3,9}?[\])}|\\]?"
                          r"|[(]?[A-Za-z_]{2,24}[-\u2010-\u2015~]\S{3,9}?[\]}|\\])[.,;:)]*")
_STRAY = re.compile(r"^\S(?=\[[A-Za-z_]{2,24}[-\u2010-\u2015~])")     # "I[MRN-...": a mark OCR read in front of the bracket
# A code OCR cut in two inside its last part ("[PATIENT-D69AF" and "1]"), and a code with marks OCR
# read between its characters ("[PHONE-3NV0W'1]"): the commonest misreadings of a typed page.
_OPEN_CODE = re.compile(r"[\[({|]([A-Za-z_]{2,24})[-\u2010-\u2015~][0-9A-Za-z]{0,6}")
_CODE_END = re.compile(r"[0-9A-Za-z]{1,6}[\])}|\\][.,;:)]*")
_MARKED_CODE = re.compile(r"([\[({|][A-Za-z_]{2,24}[-\u2010-\u2015~])([^\s\[\]{}|\\]{6,10})([\]}|\\][.,;:)]*)")
_CODE_CHARS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
# What text recognition writes for a character of a code in small type, measured on page downloads
# (QA-014): mostly the small letter for a capital (taken care of by reading in capitals), and these
# look-alikes. Read character -> the code characters it may also stand for.
_READS_AS = {
    "o": "0Q", "O": "0Q9", "Q": "09", "0": "QD", "D": "0", "a": "Q4", "A": "4", "4": "A",
    "u": "JV", "U": "VJ", "i": "1J", "l": "1", "I": "1", "L": "1", "|": "1", "j": "J", "J": "1",
    "g": "96", "G": "63", "6": "G", "9": "G", "q": "9Q", "s": "583", "S": "583", "5": "S", "3": "S", "8": "SB",
    "B": "8", "b": "6", "z": "2", "Z": "2", "2": "Z", "c": "G", "C": "G", "e": "6", "\u00e9": "6",
    "y": "VJ", "Y": "V", "v": "Y", "V": "YJ", "E": "6G", "t": "7", "T": "7", "7": "T",
}
MAX_CODE_VARIANTS = 150                 # codes tried for one word: keeps a chance match on another code remote


class _Lookup:
    """Each code is looked up once; counts what was replaced and which codes are unknown. Codes known
    ahead are asked for together where the caller's `lookup` can (`many(tokens)`, giving a dict): a
    workbook with 6,000 codes waited for as many writes to the vault (D-58)."""

    def __init__(self, lookup: Callable[[str], str | None]) -> None:
        self._lookup = lookup
        self._known: dict[str, str | None] = {}
        self.restored = 0
        self.unknown: list[str] = []

    def ahead(self, tokens: Iterable[str]) -> None:
        many = getattr(self._lookup, "many", None)
        new = [t for t in dict.fromkeys(tokens) if t not in self._known]
        if callable(many) and len(new) > 1:
            self._known.update(many(new))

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
        self.ahead(m.group(0) for m in TOKEN.finditer(text))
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
    found.ahead(m.group(0) for m in TOKEN.finditer(text))
    ending = "\r\n" if "\r\n" in text else "\n"
    delimiter = _delimiter(text)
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
    def token_of(match: re.Match) -> str:
        return "[" + _TAGS.sub("", match.group(1)) + "-" + _TAGS.sub("", match.group(2)) + "]"

    def swap(match: re.Match) -> str:
        value = found.value(token_of(match))
        if value is None:
            return match.group(0)
        # The value goes where the code starts; tags that were inside the code are dropped, and
        # because they never open or close a paragraph or cell, the XML stays well formed.
        return _xml_value(value)
    found.ahead(token_of(m) for m in _SPLIT_TOKEN.finditer(xml))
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


def _read(picture: Image.Image, factor: float) -> list[ocr.Word]:
    """Words with boxes in the picture's pixels, read from the picture at `factor` times its size."""
    if factor == 1:
        return ocr.read_words(picture)
    words = ocr.read_words(picture.resize((round(picture.width * factor), round(picture.height * factor)), Image.LANCZOS))
    return [ocr.Word(w.text, tuple(v / factor for v in w.box), w.confidence, w.block, w.paragraph, w.line)
            for w in words]


def _restore_picture(picture: Image.Image, found: _Lookup, upscale: bool = True) -> Image.Image:
    """The stored details written over the codes read on a picture.

    One reading of a page misses a code now and then, and readings at different sizes miss
    different ones (QA-014, measured on fresh downloads with fresh codes). A small picture file is
    read at twice its size and as it is, and at three times its size while a word with the shape of
    a code is still not restored (230 screenshots in small type: a code left in 11 files after two
    readings, in 5 after three). A PDF page, drawn at 300 dpi, or a large picture is read once, and
    again at twice its size in that case (475 scanned pages: a code left in 11 after one reading,
    in 2 after two). What is still not restored is counted once, so the physician is told. A page with
    its text sideways is read, and written, at its turn."""
    picture = picture.convert("RGB")
    if upscale and max(picture.size) < READ_UPSCALE_BELOW:
        first, again = (2, 1), 3
    else:
        first, again = (1,), min(2.0, (REREAD_PIXELS / (picture.width * picture.height)) ** 0.5)
    turn, words = _turned(picture, first[0])
    if turn:
        picture = picture.rotate(turn, expand=True)
    unread: list[tuple[tuple[float, float, float, float], str]] = []
    done: list[tuple[float, float, float, float]] = []
    for factor in first:
        unread = _restore_words(picture, words if factor == first[0] else _read(picture, factor), found, unread, done)
    if again >= 1.25 and not all(_TYPE_ONLY.fullmatch(shown) for _, shown in unread):
        unread = _restore_words(picture, _read(picture, again), found, unread, done)
    for _, shown in unread:
        if _TYPE_ONLY.fullmatch(shown):
            found.unknown.append(shown)     # each place by itself: the type says nothing about whose it is
        else:
            found.value(shown)              # counted once: not on this computer, or not read as a code
    return picture.rotate(-turn, expand=True) if turn else picture


def _turned(picture: Image.Image, factor: float) -> tuple[int, list[ocr.Word]]:
    """How far a page has to be turned for its text to stand level, 0, 90 or 270 degrees, and its words read so. It is
    read at its turns only when few of its words are clear and level: a page of ordinary text is read once."""
    def level(words: list[ocr.Word]) -> int:
        return sum(w.confidence >= ocr.MIN_CONFIDENCE and w.box[2] - w.box[0] > w.box[3] - w.box[1] for w in long(words))

    def long(words: list[ocr.Word]) -> list[ocr.Word]:
        return [w for w in words if sum(ch.isalpha() for ch in w.text) >= 3]

    words = _read(picture, factor)
    if len(words) < 3 or level(words) * 2 >= len(long(words)) > 0:
        return 0, words
    readings = [(0, words)] + [(turn, _read(picture.rotate(turn, expand=True), factor)) for turn in (90, 270)]
    return max(readings, key=lambda r: level(r[1]))


def _restore_words(picture: Image.Image, words: list[ocr.Word], found: _Lookup,
                   before: list[tuple[tuple[float, float, float, float], str]],
                   done: list[tuple[float, float, float, float]]):
    """One reading of the picture: a code this computer holds is covered and its detail written
    (its box is added to `done`; a place restored by an earlier reading is left alone). Returns
    the words with the shape of a code that were not restored, each with its box: those of an
    earlier reading that this one did not restore, then the new ones."""
    lines: dict[tuple[int, int, int], list[ocr.Word]] = {}
    for word in words:
        lines.setdefault((word.block, word.paragraph, word.line), []).append(word)
    unread = []
    for line in lines.values():
        line.sort(key=lambda w: w.box[0])
        i = 0
        while i < len(line):
            # A code is one word, or two when OCR cut it in two: the two together are tried first.
            settled = None
            for span in (2, 1):
                group = line[i:i + span]
                if len(group) < span or (span == 2 and not _one_code(group)):
                    continue
                code = _code_on_page("".join(w.text for w in group), found)
                if code is not None and (settled is None or code[1] is not None or span == 1):
                    settled = (span, group, code)       # a restored code first; else the single word
                    if code[1] is not None:
                        break
            if settled is None:
                i += 1
                continue
            span, group, code = settled
            box = (group[0].box[0], min(w.box[1] for w in group), group[-1].box[2], max(w.box[3] for w in group))
            if any(_same_place(box, other) for other in done):
                pass                                    # restored by an earlier reading
            elif code[1] is None:
                unread.append((box, code[0]))
            else:
                after = line[i + span].box[0] - 6 if i + span < len(line) else picture.width - 4
                _write_value(picture, box, code[1], after)
                found.value(code[0])                    # counted as restored
                done.append(box)
            i += span
    left = [(box, shown) for box, shown in before if not any(_same_place(box, other) for other in done)]
    return left + [(box, shown) for box, shown in unread if not any(_same_place(box, other) for other, _ in left)]


def _one_code(group: list[ocr.Word]) -> bool:
    """Two words that can be one code: OCR split it at the dash, or cut off its last characters."""
    first, second = group[0].text, group[1].text
    if first[-1:] in _DASHES or second[:1] in _DASHES:
        return True
    opened = _OPEN_CODE.fullmatch(first)
    return bool(opened and _categories(opened.group(1)) and _CODE_END.fullmatch(second))


def _same_place(a, b) -> bool:
    """Two boxes on the same word: the middle of one lies in the other."""
    def inside(box, other):
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        return other[0] <= x <= other[2] and other[1] <= y <= other[3]
    return inside(a, b) or inside(b, a)


def _categories(name: str) -> list[str]:
    """The kinds of code a word's first part can stand for: as read, or with a bracket that OCR
    read as a letter left out in front ("IMRN")."""
    names = [name.upper()] + ([name[1:].upper()] if name[0] in _EDGE and len(name) > 2 else [])
    return [n for n in names if n in TOKENIZED_CATEGORIES]


def _code_on_page(word: str, found: _Lookup) -> tuple[str, str | None] | None:
    """What a word read on a page is: None for ordinary text; (code, stored detail) for a code this
    computer holds; (the word to report, None) for a code it does not hold, or a word with the
    shape of a code that was not read as one.

    An ordinary word with a dash is no code (QA-043): "non-smoker" and "post-partum" name no kind
    of code, and "patient-focused" names one but has no bracket and no digit."""
    word = _STRAY.sub("", word)
    alone = _TYPE_ONLY.fullmatch(word)
    if alone and _categories(alone.group(1)):
        return word, None
    match = _PAGE_CODE.fullmatch(word)
    if match is None:
        marked = _MARKED_CODE.fullmatch(word)           # marks between the characters are left out
        if marked:
            match = _PAGE_CODE.fullmatch(marked.group(1) + re.sub(r"[^0-9A-Za-z\u00e9]", "", marked.group(2)) + marked.group(3))
    if match and _categories(match.group(1)):
        token, value = _page_token(match, found)
        if value is not None:
            return token, value
        bare = word.rstrip(".,;:")
        marked = (bare[:1] in "[{|" or bare[-1:] in "]}|\\" or match.group(1).upper() not in TOKENIZED_CATEGORIES
                  or any(ch.isdigit() for ch in match.group(2)))
        return (token, None) if marked else None
    return (word, None) if _UNREAD_CODE.fullmatch(word) else None


def _page_token(match: re.Match, found: _Lookup) -> tuple[str | None, str | None]:
    """The code a word read from a page stands for, trying the ways OCR misreads a bracket and
    look-alike characters: (token, stored detail), or (code as read, None) when no stored code
    matches exactly. A code is never matched loosely: every code tried must be one this computer
    holds, character for character, and only a bounded number is tried (MAX_CODE_VARIANTS), so a
    wrong match, which would put another patient's details in the file, stays remote."""
    names, read = _categories(match.group(1)), match.group(2)
    if len(read) == 6:
        candidates = _look_alikes(read, 2)
    else:
        # OCR added a character (a bracket, or a letter between two): each one left out in turn.
        candidates = []
        for k in range(len(read)):
            candidates += _look_alikes(read[:k] + read[k + 1:], 1)
        candidates = list(dict.fromkeys(candidates))
    first = None
    for name in names:
        for variant in candidates[:MAX_CODE_VARIANTS]:
            token = f"[{name.upper()}-{variant}]"
            if not TOKEN.fullmatch(token):
                continue
            first = first or token
            value = found.probe(token)
            if value is not None:
                return token, value             # counted by the caller when it is written on the page
    # Read as a code but not one this computer has: counted, so the physician is told.
    return first or f"[{match.group(1).upper()}-{match.group(2).upper()}]", None


def _look_alikes(read: str, swaps: int) -> list[str]:
    """Codes a word as read may stand for, the likeliest first: each character as its capital, then
    with one, then two, characters taken for a look-alike. A character the codes never use ("u",
    "O") must be one of its look-alikes."""
    choices = []
    for ch in read:
        plain = ch.upper() if ch.upper() in _CODE_CHARS else None
        others = [c for c in _READS_AS.get(ch, "") if c != plain]
        choices.append((plain, others))
    forced = [k for k, (plain, _) in enumerate(choices) if plain is None]
    if any(not choices[k][1] for k in forced) or len(forced) > swaps + 2:
        return []
    out: list[str] = []

    def build(position: int, text: str, left: int) -> None:
        if len(out) >= MAX_CODE_VARIANTS * 4:
            return
        if position == len(choices):
            out.append(text)
            return
        plain, others = choices[position]
        if plain is not None:
            build(position + 1, text + plain, left)
        if plain is None or left > 0:
            for other in others:
                build(position + 1, text + other, left if plain is None else left - 1)

    for allowed in range(swaps + 1):                    # none swapped first, then one, then two
        build(0, "", allowed)
    return list(dict.fromkeys(out))


def _restore_text_layer(data: bytes, found: _Lookup) -> bytes | None:
    """A PDF with its codes as text, restored in its text objects; None when the codes are not all
    whole in text objects in a built-in font, or a stored detail cannot be drawn in one: then the
    pages are read with OCR instead."""
    from .pdf_layout import LayoutError, drawable, page_text_objects, replace_text, text_layer

    try:
        codes = [m.group(0) for page in text_layer(data) for m in TOKEN.finditer(page)]
        if not codes:
            return None
        objects = page_text_objects(data)
    except Exception:                               # not a PDF PDFium reads: the pages are read instead
        return None
    whole = [m.group(0) for text, standard in objects if standard for m in TOKEN.finditer(text)]
    if sorted(whole) != sorted(codes):
        return None                                 # a code split over text objects, or in another font
    found.ahead(codes)
    for code in set(codes):
        value = found.probe(code)
        if value is not None:
            try:
                drawable(value)
            except LayoutError:
                return None
    return replace_text(data, lambda text: found.text(text) if TOKEN.search(text) else None)


def _restore_pages(data: bytes, kind: str, found: _Lookup) -> bytes:
    from .page_writer import save_pages

    if kind == "pdf":
        restored = _restore_text_layer(data, found)
        if restored is not None:
            return restored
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
