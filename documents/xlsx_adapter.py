"""Excel workbook (.xlsx) adapter (contract 0.3.0, decision D-32): standard library only, in memory.

Every cell with a value becomes a visible "xlsx_cell" unit: `table` is the sheet (0-based, in
workbook order), `row` counts from the sheet's first row with a value (the header row is 0) and
`col` is the column. A cell under a known header (MRN, DOB, Name, ...) is marked as that category,
as in a CSV file (documents/csv_adapter.py). A date is shown as the date the spreadsheet shows, not
as its serial number, so the date rule applies to it. Cells in hidden sheets, rows and columns are
read like any other.

Hidden content: sheet names, defined names, formulas, comments and their authors, headers and
footers, file properties, and the text of drawings, charts, tables and pivot caches. Text in
pictures is read with OCR (documents/image_adapter.py). What a link shows, its tip, a picture's
description and the account behind a threaded comment are hidden content too (D-40). Macros
(VBA and Excel 4 macro sheets), embedded objects, ActiveX controls and password-protected files
are unsupported, which blocks release.
"""

from __future__ import annotations

import io
import re
import zipfile
import zlib
from datetime import datetime, timedelta
from html import unescape
from xml.etree import ElementTree as ET

from contracts import CanonicalDocument, Locator
from contracts.tables import column_categories, column_texts, find_header_row, label_columns

from . import _xml
from ._names import APP_NO_TEXT
from ._symbols import shown
from ._text import plain_breaks
from ._values import cell_place
from .csv_adapter import MAX_CELLS, TOO_MANY_CELLS
from .image_adapter import READABLE_PICTURES, read_embedded_picture
from .inventory import (
    CHARTS_NOT_INCLUDED,
    EMBEDDED_OBJECT,
    IMAGES_NOT_INCLUDED,
    MACROS,
    PICTURE_WORDS_UNCLEAR,
    RESULTS_NOT_SAVED,
    TOO_LARGE,
    UNKNOWN_PART,
    UNREADABLE_FILE,
    Inventory,
)

MAX_PARTS = 5000
MAX_PART_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"     # an encrypted workbook is an OLE file, not a zip package
_BY_NUMBER = re.compile(r"_x([0-9A-Fa-f]{4})_")
# Built-in number formats that show a date or a time (ECMA-376 part 1, 18.8.30).
_DATE_FORMATS = set(range(14, 23)) | set(range(27, 37)) | {45, 46, 47} | set(range(50, 59))
_WITH_SECONDS = {19: "h:mm:ss", 21: "h:mm:ss", 45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss.0"}
_NO_TEXT = ("[content_types].xml", "xl/styles.xml", "xl/calcchain.xml")
_NO_TEXT_PREFIXES = ("xl/theme/", "xl/printersettings/", "docprops/thumbnail.")
# The boxes of notes and form controls (VML): where a box stands is no text, what it shows and refers to is.
_VML_PLACE = re.compile(r"<(\w+:(?:MoveWithCells|SizeWithCells|Anchor|Row|Column|AutoFill|AutoLine|Visible|TextHAlign|TextVAlign|"
                        r"LockText|PrintObject|Locked|DefaultSize|Disabled|Checked|NoThreeD|Val|Min|Max|Inc|Page|Dx|Sel|"
                        r"SelType|LCT|DropStyle|DropLines|CF))\b[^<>]*>[^<>]*</\1>")
_VML_WORDS = re.compile(r"""(?:\s(?:alt|(?:\w+:)?title)=(?:"([^"]*)"|'([^']*)'))|>([^<>]+)<""")
_BLOCKED = (("xl/vbaproject", MACROS), ("xl/macrosheets/", MACROS),      # VBA, and Excel 4 macro sheets (D-40)
            ("xl/embeddings/", EMBEDDED_OBJECT), ("xl/activex/", EMBEDDED_OBJECT), ("xl/ctrlprops/", EMBEDDED_OBJECT))
# Text a workbook keeps in attributes, not in element text (D-40): what a link shows and its tip,
# and the description and title of a picture or shape.
_LINK_ATTRIBUTES = ("display", "tooltip", "location")
_DRAWING_ATTRIBUTES = ("descr", "title")
_PEOPLE = {"creator": "PERSON", "lastmodifiedby": "PERSON", "created": "DATE", "modified": "DATE",
           "lastprinted": "DATE", "manager": "PERSON"}


class _Unreadable(Exception):
    pass


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse(raw: bytes) -> ET.Element:
    try:
        return _xml.parse(raw)
    except _xml.UnreadableXml:
        raise _Unreadable from None


def shown_string(text: str) -> str:
    """A string of a workbook as Excel shows it: a character may be stored by its number, as "_x000D_" for a line break
    XML would lose (ECMA-376 part 1, 22.9.2.19). A character that is no text is a space, as in a download."""
    if "_x" in text:
        text = _BY_NUMBER.sub(lambda m: chr(int(m.group(1), 16)), text)
        text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")       # two halves of one character
        text = re.sub(r"[\x00-\x08\x0e-\x1b\x1f]", " ", text)
    return plain_breaks(text)


def stored_string(text: str) -> str:
    """`text` as a workbook stores it: what only looks like a character's number is shown as it is."""
    return re.sub(r"_(?=x[0-9A-Fa-f]{4}_)", "_x005F_", text)


def _rich(run: ET.Element) -> str:
    """The text of one run of a cell with mixed formatting, as its font shows it."""
    font = next((f.get("val") for props in run if _local(props.tag) == "rPr" for f in props if _local(f.tag) == "rFont"), None)
    return shown("".join(t.text or "" for t in run if _local(t.tag) == "t"), font)


def _texts(element: ET.Element, attributes: bool = False) -> list[str]:
    out = []
    for e in element.iter():
        for piece in [e.text] + (list(e.attrib.values()) if attributes else []):
            if piece and piece.strip():
                out.append(shown_string(piece).strip())
    return out


def _is_date_format(code: str) -> bool:
    code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.|_.|\*.', "", code).lower()
    return "general" not in code and bool(re.search(r"[dmyhs]", code))


def _serial_text(value: str, date1904: bool, code: str = "") -> str:
    """A date or time as the sheet shows it, to the second: a program may save 8 o'clock a hair under it. A length of
    time ("[h]:mm") is no date, however long."""
    serial = float(value)
    code = re.sub(r'"[^"]*"|\\.', "", code).lower()
    fraction = re.search(r"s\.(0{1,3})", code)
    digits = len(fraction.group(1)) if fraction else 0
    seconds = round(serial * 86400, digits)
    tail = f"{seconds % 1:.{digits}f}"[1:] if digits else ""
    elapsed = re.search(r"\[(h+|m+|s+)\]", code)
    if elapsed and serial >= 0:
        whole, unit = int(seconds), elapsed.group(1)
        hours, minutes, rest = whole // 3600, whole // 60 % 60, f"{whole % 60:02d}{tail}"
        if unit[0] == "h":
            return f"{hours:0{len(unit)}d}:{minutes:02d}" + (f":{rest}" if "s" in code else "")
        return f"{whole // 60:0{len(unit)}d}:{rest}" if unit[0] == "m" else f"{whole}{tail}"
    base = datetime(1904, 1, 1) if date1904 else datetime(1899, 12, 30)
    moment = base + timedelta(seconds=int(seconds))
    clock = moment.strftime("%H:%M:%S") + tail if "s" in code else moment.strftime("%H:%M")
    if serial < 1:                                   # a time of day only
        return clock
    return moment.strftime("%Y-%m-%d") if moment.hour == moment.minute == 0 and clock.strip("0:.") == "" \
        else moment.strftime("%Y-%m-%d ") + clock


def _fifteen_digits(value: str) -> str:
    """A decimal as Excel shows it, to 15 digits. The file holds more of them for most: 82.07 is saved as
    "82.069999999999993", which no sheet shows and which reads as a telephone number. A whole number stays as it is, however
    long: it can be a record number."""
    if "." not in value or len(re.sub(r"[eE].*|\D", "", value).lstrip("0")) <= 15:
        return value
    try:
        short = format(float(value), ".15g")
    except ValueError:
        return value
    return value if "e" in short else short


def _filled_in(value: str, code: str) -> str:
    """A whole number whose format fills in zeros, dashes or brackets, as the sheet shows it: the record number
    "00482913", the ZIP code "02139", "(419) 555-0182". Any other number as it is stored."""
    if not re.fullmatch(r"\d{1,15}", value):
        return value
    sections = code.split(";")
    limit = re.match(r"\[<(=?)(\d+)\]", sections[0])
    if limit and len(sections) > 1 and int(value) >= int(limit.group(2)) + bool(limit.group(1)):
        sections = sections[1:]
    section = re.sub(r"\[[^\]]*\]|_.|\*.", "", sections[0])
    section = re.sub(r'"([^"]*)"|\\(.)', lambda m: m.group(1) or m.group(2) or "", section)
    slots = sum(ch in "0#" for ch in section)
    if not re.fullmatch(r"[0#()/ -]+", section) or slots < 2 or "#" in section and len(value) < slots:
        return value
    left, out = value.rjust(slots, "0"), ""
    for ch in section:
        if ch in "0#":
            take = len(left) - slots + 1             # digits beyond the format stand before its first place
            out, left, slots = out + left[:take], left[take:], slots - 1
        else:
            out += ch
    return out


class XlsxAdapter:
    """Implements contracts.DocumentAdapter for .xlsx files."""

    source_type = "xlsx"

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        inv = Inventory(job_id, self.source_type, data)
        if data.startswith(_OLE):
            inv.block(UNREADABLE_FILE)
            return inv.document()
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as package:
                _Workbook(package, inv).read()
        except _TooManyCells:
            inv.units.clear()
            inv.block(TOO_MANY_CELLS)
        except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, EOFError, OSError,
                zlib.error, KeyError, ValueError, IndexError):
            inv.units.clear()
            inv.block(UNREADABLE_FILE)
        return inv.document()


class _TooManyCells(Exception):
    pass


class _Workbook:
    def __init__(self, package: zipfile.ZipFile, inv: Inventory) -> None:
        self.package = package
        self.inv = inv
        infos = [i for i in package.infolist() if not i.is_dir()]
        self.names = {i.filename.lower(): i for i in infos}
        self.infos = infos
        self.done: set[str] = set()
        self.cells = 0
        self.codes: dict[int, str] = {}                 # cell style -> its number format, where it has its own

    def part(self, name: str) -> ET.Element | None:
        info = self.names.get(name.lower())
        if info is None:
            return None
        self.done.add(name.lower())
        with self.package.open(info) as stream:
            raw = stream.read(MAX_PART_BYTES + 1)
        try:
            return _parse(raw)
        except _Unreadable:
            self.inv.block(UNKNOWN_PART)
            return None

    def read(self) -> None:
        if "xl/workbook.xml" not in self.names or any(i.flag_bits & 0x1 for i in self.infos):
            self.inv.block(UNREADABLE_FILE)
            return
        if (len(self.infos) > MAX_PARTS or sum(i.file_size for i in self.infos) > MAX_TOTAL_BYTES
                or any(i.file_size > MAX_PART_BYTES for i in self.infos)):
            self.inv.block(TOO_LARGE)
            return
        for name in self.names:
            for prefix, description in _BLOCKED:
                if name.startswith(prefix):
                    self.inv.block(description)
        workbook = self.part("xl/workbook.xml")
        if workbook is None:
            return
        targets = self.relationships("xl/_rels/workbook.xml.rels", "xl/")
        date1904 = any(_local(e.tag) == "workbookPr" and e.get("date1904") in ("1", "true") for e in workbook.iter())
        shared = self.shared_strings()
        dates = self.date_styles()
        sheets = [e for e in workbook.iter() if _local(e.tag) == "sheet"]
        for e in workbook.iter():
            if _local(e.tag) == "definedName" and e.text:
                self.inv.metadata("defined_name", e.text)
                self.inv.metadata("defined_name", e.get("name", ""))
        for index, sheet in enumerate(sheets):
            self.inv.metadata("sheet_name", sheet.get("name", ""))
            rid = next((v for k, v in sheet.attrib.items() if _local(k) == "id"), None)
            target = targets.get(rid or "")
            if target is None:
                self.inv.block(UNKNOWN_PART)
                continue
            self.sheet(index, target, shared, dates, date1904)
        self.comments_and_rest()

    def relationships(self, name: str, base: str) -> dict[str, str]:
        root = self.part(name)
        out = {}
        if root is None:
            return out
        for e in root.iter():
            if _local(e.tag) != "Relationship":
                continue
            target = e.get("Target", "")
            if e.get("TargetMode") == "External":
                self.inv.metadata("link", target, "URL")
                continue
            out[e.get("Id", "")] = target.lstrip("/") if target.startswith("/") else base + target
        return out

    def shared_strings(self) -> list[str]:
        root = self.part("xl/sharedStrings.xml")
        out = []
        if root is None:
            return out
        for si in root:
            if _local(si.tag) != "si":
                continue
            pieces = []
            for child in si:
                kind = _local(child.tag)
                if kind == "t":
                    pieces.append(child.text or "")
                elif kind == "r":
                    pieces.append(_rich(child))
                elif kind == "rPh":                  # a phonetic guide: shown above the text, not in it
                    for t in child.iter():
                        if _local(t.tag) == "t" and t.text:
                            self.inv.metadata("phonetic_guide", t.text)
            out.append(shown_string("".join(pieces)))
        return out

    def date_styles(self) -> set[int]:
        """The cell styles that show a date or a time; `self.codes` keeps each style's number format."""
        root = self.part("xl/styles.xml")
        if root is None:
            return set()
        custom = {}
        for e in root.iter():
            if _local(e.tag) == "numFmt":
                try:
                    custom[int(e.get("numFmtId", "-1"))] = e.get("formatCode", "")
                except ValueError:
                    continue
        dates = set()
        xfs = next((e for e in root if _local(e.tag) == "cellXfs"), None)
        for index, xf in enumerate(xfs if xfs is not None else []):
            try:
                fmt = int(xf.get("numFmtId", "0"))
            except ValueError:
                continue
            self.codes[index] = custom.get(fmt) or _WITH_SECONDS.get(fmt, "")
            if fmt in _DATE_FORMATS or (fmt in custom and _is_date_format(custom[fmt])):
                dates.add(index)
        return dates

    def sheet(self, index: int, name: str, shared: list[str], dates: set[int], date1904: bool) -> None:
        root = self.part(name)
        if root is None:
            return
        cells = []
        for row in root.iter():
            if _local(row.tag) != "row":
                continue
            for c in row:
                if _local(c.tag) != "c":
                    continue
                place = cell_place(c.get("r", ""))
                if place is None:                       # none, or one beyond the last cell of a sheet
                    raise ValueError("cell without a reference")
                text, formula = self.value(c, shared, dates, date1904)
                if formula:
                    self.inv.metadata("formula", formula)
                    if text is None and c.get("t", "n") == "n":        # a result "" is saved as a string
                        self.inv.warn(RESULTS_NOT_SAVED)
                if text is not None and text.strip():
                    cells.append((place[0], place[1] - 1, text))
        self.cells += len(cells)
        if self.cells > MAX_CELLS:
            raise _TooManyCells
        if cells:
            first = min(r for r, _, _ in cells)
            # The header is the first row that reads as one; a title row may be above it (D-45).
            rows: dict[int, dict[int, str]] = {}
            for r, col, text in cells:
                rows.setdefault(r, {})[col] = text
            found = find_header_row(rows)
            top = found if found is not None else first
            names = rows.get(top, {})
            below = column_texts(rows, top)
            found = column_categories([names.get(c, "") for c in range(len(below))], below)   # contract 0.10.0
            # Labels down the side: each row has its own, and the engine reads them (contracts.tables.label_columns).
            header = {col: found.get(col) for col in names} if not label_columns(rows) else {}
            for r, col, text in sorted(cells):
                category = header.get(col) if r > top else None
                self.inv.add(text, Locator("xlsx_cell", table=index, row=r - first, col=col), category=category)
        for e in root:
            if _local(e.tag) != "sheetData":
                for piece in _texts(e):
                    self.inv.metadata("sheet_part", piece)
            if _local(e.tag) == "hyperlinks":
                for link in e:
                    for key in _LINK_ATTRIBUTES:
                        if link.get(key, "").strip():
                            self.inv.metadata("link", link.get(key).strip())

    def value(self, c: ET.Element, shared: list[str], dates: set[int], date1904: bool) -> tuple[str | None, str | None]:
        kind = c.get("t", "n")
        v = next((e.text for e in c if _local(e.tag) == "v"), None)
        formula = next((e.text for e in c if _local(e.tag) == "f"), None)
        if kind == "s":
            return (shared[int(v)] if v is not None else None), formula
        if kind == "inlineStr":
            parts = [e for part in c if _local(part.tag) == "is" for e in part]
            for t in (t for e in parts if _local(e.tag) == "rPh" for t in e if t.text):
                self.inv.metadata("phonetic_guide", t.text)
            return shown_string("".join(_rich(e) if _local(e.tag) == "r" else e.text or "" for e in parts
                                        if _local(e.tag) in ("t", "r"))), formula
        if kind == "b":
            return ("TRUE" if v == "1" else "FALSE") if v is not None else None, formula
        if kind in ("str", "e", "d"):
            return shown_string(v) if v is not None else None, formula
        if v is None:
            return None, formula
        try:
            style = int(c.get("s", "0"))
        except ValueError:
            style = 0
        if style in dates:
            try:
                return _serial_text(v, date1904, self.codes.get(style, "")), formula
            except (ValueError, OverflowError):
                return v, formula
        return _filled_in(_fifteen_digits(v), self.codes.get(style, "")), formula

    def drawn_boxes(self, info: zipfile.ZipInfo) -> None:
        """The words of the boxes of notes and form controls. Every workbook with a note has such a part; Excel writes
        it as HTML would be written, with line breaks that are never closed, so it is not read as XML."""
        with self.package.open(info) as stream:
            text = stream.read(MAX_PART_BYTES + 1).decode("utf-8", "replace")
        for match in _VML_WORDS.finditer(_VML_PLACE.sub("", text)):
            self.inv.metadata("workbook_part", shown_string(unescape(next(filter(None, match.groups()), ""))).strip())

    def comments_and_rest(self) -> None:
        pictures = []
        for name, info in sorted(self.names.items()):
            if name in self.done:
                continue
            if name.endswith(".rels"):
                root = self.part(info.filename)
                if root is not None:
                    for e in root.iter():
                        if e.get("TargetMode") == "External":
                            self.inv.metadata("link", e.get("Target", ""), "URL")
                continue
            if name in _NO_TEXT or name.startswith(_NO_TEXT_PREFIXES) or name.endswith(".bin") and "printer" in name:
                continue
            if name.startswith("xl/media/"):
                pictures.append(info)
                continue
            if name.startswith(tuple(prefix for prefix, _ in _BLOCKED)):
                continue                                # already listed as unsupported
            if name.endswith(".vml") and name.startswith("xl/drawings/"):
                self.drawn_boxes(info)
                continue
            if not name.endswith(".xml"):
                self.inv.block(UNKNOWN_PART)
                continue
            root = self.part(info.filename)
            if root is None:
                continue
            if name.startswith("docprops/"):
                for e in root.iter():
                    field = _local(e.tag).lower()
                    if e.text and e.text.strip() and _local(e.tag) not in APP_NO_TEXT:
                        self.inv.metadata(field, e.text.strip(), _PEOPLE.get(field))
            elif name.startswith(("xl/comments", "xl/threadedcomments/")):
                for e in root.iter():
                    tag = _local(e.tag)
                    if tag == "author" and e.text:
                        self.inv.metadata("comment_author", e.text, "PERSON")
                    elif tag in ("comment", "threadedComment"):
                        text = " ".join(_texts(e))
                        self.inv.metadata("comment", text)
            elif name.startswith("xl/persons/"):
                for e in root.iter():
                    if e.get("displayName"):
                        self.inv.metadata("comment_author", e.get("displayName"), "PERSON")
                    if e.get("userId", "").strip():     # the commenter's sign-in name or e-mail address
                        self.inv.metadata("comment_account", e.get("userId").strip(), "USERNAME")
            else:                                       # drawings, charts, tables, pivot caches, links
                if name.startswith("xl/charts/chart"):
                    self.inv.warn(CHARTS_NOT_INCLUDED)
                for piece in _texts(root, attributes=name.startswith(("xl/pivotcache/", "xl/externallinks/"))):
                    self.inv.metadata("workbook_part", piece)
                if name.startswith("xl/drawings/"):
                    for e in root.iter():
                        for key in _DRAWING_ATTRIBUTES:
                            if e.get(key, "").strip():
                                self.inv.metadata("picture_description", e.get(key).strip())
        outcomes = []
        for index, info in enumerate(pictures):
            if not info.filename.lower().endswith(READABLE_PICTURES):
                outcomes.append("unread")
                continue
            with self.package.open(info) as stream:
                data = stream.read(MAX_PART_BYTES + 1)
            outcomes.append(read_embedded_picture(data, self.inv, Locator("picture", part="picture", paragraph=index)))
        if "unread" in outcomes:
            self.inv.warn(IMAGES_NOT_INCLUDED)
        if "unclear" in outcomes:
            self.inv.warn(PICTURE_WORDS_UNCLEAR)
