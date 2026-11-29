"""Excel (.xlsx) adapter (contract 0.4.0; R3.1, R3.3, R3.6, R3.7).

Reads the package with the standard library only (zipfile and ElementTree), in memory, like the
Word adapter. Each cell of a visible sheet becomes a visible unit with its sheet (by position, never
by name), row and column; a header row that names an identifier gives its column a category, as in
CSV files (R3.3). A number shown as a date is read as the date it shows and classified as a date.

Everything else that holds text becomes a hidden unit, checked but never downloaded: cells on hidden
sheets, in hidden rows or columns, formulas, comments and their authors, sheet names, defined names,
headers and footers, file properties, text in drawings, charts, tables and pivot caches, links to
outside files. Macros, embedded objects, controls and unknown parts are listed as unsupported,
which blocks release (fail closed).
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from datetime import datetime, timedelta
from xml.etree import ElementTree as ET

from contracts import CanonicalDocument, Locator

from .csv_adapter import header_category
from .docx_adapter import MAX_PART_BYTES, MAX_PARTS, MAX_TOTAL_BYTES, _attr, _local, _parse, _Reader, _Unreadable
from .inventory import (
    EMBEDDED_OBJECT, IMAGES_NOT_INCLUDED, MACROS, TOO_LARGE, UNKNOWN_PART, UNREADABLE_FILE, Inventory,
)

HIDDEN_PARTS = ("This workbook has hidden sheets, rows or columns. They are checked, and they are left out of "
                "the download.")
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".emf", ".wmf", ".svg")
_NO_TEXT = ("[content_types].xml", "xl/styles.xml", "xl/calcchain.xml", "docprops/thumbnail.jpeg",
            "docprops/thumbnail.emf", "docprops/thumbnail.wmf")
_NO_TEXT_PREFIXES = ("xl/theme/", "xl/printersettings/", "customxml/itemprops")
_SWEEP_PREFIXES = ("xl/drawings/", "xl/charts/", "xl/chartsheets/", "xl/tables/", "xl/pivotcache/", "xl/pivottables/",
                   "xl/externallinks/", "xl/querytables/", "xl/slicers/", "xl/slicercaches/", "xl/timelines/",
                   "xl/timelinecaches/", "xl/namedsheetviews/", "xl/richdata/", "xl/metadata.xml",
                   "xl/connections.xml", "xl/customproperties/", "customxml/item", "docmetadata/")
# Built-in number formats that show a date or a time (ECMA-376 part 1, 18.8.30).
_DATE_FORMAT_IDS = set(range(14, 23)) | set(range(27, 37)) | {45, 46, 47} | set(range(50, 59))
_CELL_REF = re.compile(r"([A-Z]{1,3})(\d{1,7})")


def classify_part(name: str) -> str:
    """How a part of an .xlsx package is handled: "read", "relationships", "no_text", "image",
    "sweep" (all text as hidden units) or "unsupported"."""
    lower = name.lower()
    if lower.endswith(".rels"):
        return "relationships"
    if lower in ("xl/workbook.xml", "xl/sharedstrings.xml", "docprops/core.xml", "docprops/app.xml",
                 "docprops/custom.xml", "xl/persons/person.xml") or (
            lower.endswith(".xml") and lower.startswith(("xl/worksheets/", "xl/comments", "xl/threadedcomments/"))):
        return "read"
    if lower in _NO_TEXT or lower.startswith(_NO_TEXT_PREFIXES) or lower.endswith(".bin") and "printersettings" in lower:
        return "no_text"
    if lower.startswith("xl/media/") and lower.endswith(_IMAGE_SUFFIXES):
        return "image"
    if lower.startswith("xl/drawings/") and lower.endswith(".vml"):
        return "sweep"
    if lower.endswith(".xml") and lower.startswith(_SWEEP_PREFIXES):
        return "sweep"
    return "unsupported"


def _unsupported_description(lower: str) -> str:
    if "vbaproject" in lower or "vbadata" in lower:
        return MACROS
    if lower.startswith(("xl/embeddings/", "xl/activex/", "xl/ctrlprops/")) or lower.endswith(".bin"):
        return EMBEDDED_OBJECT
    return UNKNOWN_PART


def column_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def _is_date_format(code: str) -> bool:
    code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code)        # quoted text, colours, conditions, escapes
    return bool(re.search(r"[dmyhs]", code, re.I)) and not re.fullmatch(r"(?i)general", code.strip())


def serial_to_text(serial: float, date1904: bool) -> str | None:
    """The date (and time) a date-formatted number shows, as ISO text; None when out of range."""
    if not 0 <= serial < 2958466:                              # 9999-12-31
        return None
    base = datetime(1904, 1, 1) if date1904 else datetime(1899, 12, 30)
    if not date1904 and serial < 60:
        base += timedelta(days=1)                              # Excel counts 29 February 1900
    moment = base + timedelta(days=serial)
    if serial == int(serial):
        return moment.date().isoformat()
    if serial < 1:
        return moment.strftime("%H:%M:%S")
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _number_text(raw: str) -> str:
    try:
        value = float(raw)
    except ValueError:
        return raw
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return repr(value)


def _rich_text(element: ET.Element, inv: Inventory) -> str:
    """Text of a shared or inline string: runs and plain text, without phonetic hints (those are
    hidden units)."""
    parts: list[str] = []
    for child in element:
        name = _local(child.tag)
        if name == "t":
            parts.append(child.text or "")
        elif name == "r":
            parts.extend(t.text or "" for t in child if _local(t.tag) == "t")
        elif name == "rPh":
            inv.metadata("phonetic_text", "".join(child.itertext()))
    return "".join(parts)


class XlsxAdapter:
    """Implements contracts.DocumentAdapter for .xlsx files."""

    source_type = "xlsx"

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        inv = Inventory(job_id, self.source_type, data)
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as package:
                _Workbook(package, inv).read()
        except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, EOFError, OSError,
                zlib.error, ValueError, KeyError, IndexError):
            inv.units.clear()
            inv.block(UNREADABLE_FILE)
        return inv.document()


class _Workbook:
    def __init__(self, package: zipfile.ZipFile, inv: Inventory):
        self.package, self.inv = package, inv
        infos = [info for info in package.infolist() if not info.is_dir()]
        self.infos = infos
        self.names = {info.filename.lower(): info for info in infos}
        self.date1904 = False
        self.shared: list[str] = []
        self.date_styles: set[int] = set()
        self.any_hidden = False
        self.read_parts: set[str] = set()

    def root(self, lower: str) -> ET.Element | None:
        info = self.names.get(lower)
        if info is None:
            return None
        with self.package.open(info) as stream:
            raw = stream.read(MAX_PART_BYTES + 1)
        if len(raw) > MAX_PART_BYTES:
            self.inv.block(TOO_LARGE)
            return None
        try:
            return _parse(raw)
        except _Unreadable:
            self.inv.block(UNKNOWN_PART)
            return None

    def read(self) -> None:
        inv = self.inv
        if "xl/workbook.xml" not in self.names or any(info.flag_bits & 0x1 for info in self.infos):
            inv.block(UNREADABLE_FILE)
            return
        if (len(self.infos) > MAX_PARTS or sum(i.file_size for i in self.infos) > MAX_TOTAL_BYTES
                or any(i.file_size > MAX_PART_BYTES for i in self.infos)):
            inv.block(TOO_LARGE)
            return
        if len(self.names) != len(self.infos):
            inv.block(UNKNOWN_PART)
        kinds = {name: classify_part(name) for name in self.names}
        for name, kind in kinds.items():
            if kind == "unsupported":
                inv.block(_unsupported_description(name))

        self.styles()
        self.shared_strings()
        sheets = self.workbook()
        for index, (part, hidden) in enumerate(sheets):
            self.sheet(index, part, hidden)
        # A worksheet part the workbook does not list is still read: all of its text, hidden.
        for name in sorted(n for n, k in kinds.items() if k == "read" and n.startswith("xl/worksheets/")
                           and n not in self.read_parts):
            root = self.root(name)
            if root is not None:
                self.any_hidden = True
                for piece in root.itertext():
                    inv.metadata("other_part", piece)
        comment_parts = sorted(n for n, k in kinds.items() if k == "read" and n.startswith(("xl/comments",
                                                                                              "xl/threadedcomments/")))
        for name in comment_parts:
            root = self.root(name)
            if root is not None:
                self.comments(root)
        root = self.root("xl/persons/person.xml")
        if root is not None:
            for person in root.iter():
                inv.metadata("comment_author", _attr(person, "displayName") or "", "PERSON")
                inv.metadata("account", _attr(person, "userId") or "", "USERNAME")
        reader = _Reader(inv)
        for name in ("docprops/core.xml", "docprops/app.xml", "docprops/custom.xml"):
            root = self.root(name)
            if root is not None:
                reader.properties(root, name)
        seen: set[str] = set()
        for name in sorted(n for n, k in kinds.items() if k == "relationships"):
            root = self.root(name)
            if root is None:
                continue
            for relation in root:
                target = (_attr(relation, "Target") or "").strip()
                if (_attr(relation, "TargetMode") or "").lower() == "external" and target and target not in seen:
                    seen.add(target)
                    inv.metadata("external_link", target, "URL")
        for name in sorted(n for n, k in kinds.items() if k == "sweep"):
            root = self.root(name)
            if root is not None:
                for piece in root.itertext():
                    inv.metadata("other_part", piece)
                for element in root.iter():                    # text kept in attributes (names, captions)
                    for key in ("name", "caption", "descr", "title", "uniqueName", "v"):
                        inv.metadata("other_part", _attr(element, key) or "")
        if any(kind == "image" for kind in kinds.values()):
            inv.warn(IMAGES_NOT_INCLUDED)
        if self.any_hidden:
            inv.warn(HIDDEN_PARTS)

    # -- workbook parts --------------------------------------------------------------------------
    def styles(self) -> None:
        info = self.names.get("xl/styles.xml")
        if info is None:
            return
        root = self.root("xl/styles.xml")
        if root is None:
            return
        custom = {}
        for element in root.iter():
            if _local(element.tag) == "numFmt":
                custom[int(_attr(element, "numFmtId") or -1)] = _attr(element, "formatCode") or ""
        xfs = next((e for e in root if _local(e.tag) == "cellXfs"), None)
        for index, xf in enumerate(xfs if xfs is not None else []):
            fmt = int(_attr(xf, "numFmtId") or 0)
            if fmt in _DATE_FORMAT_IDS or (fmt in custom and _is_date_format(custom[fmt])):
                self.date_styles.add(index)

    def shared_strings(self) -> None:
        root = self.root("xl/sharedstrings.xml")
        if root is not None:
            self.shared = [_rich_text(si, self.inv) for si in root if _local(si.tag) == "si"]

    def workbook(self) -> list[tuple[str, bool]]:
        """(sheet part, hidden) in workbook order; sheet and defined names become hidden units."""
        root = self.root("xl/workbook.xml")
        if root is None:
            return []
        rels = self._relationships("xl/_rels/workbook.xml.rels", "xl")
        sheets: list[tuple[str, bool]] = []
        for element in root.iter():
            name = _local(element.tag)
            if name == "workbookPr":
                self.date1904 = (_attr(element, "date1904") or "").lower() in ("1", "true")
            elif name == "sheet":
                self.inv.metadata("sheet_name", _attr(element, "name") or "")
                part = rels.get(_attr(element, "id") or "")
                hidden = (_attr(element, "state") or "visible") != "visible"
                if part is None or part not in self.names:
                    self.inv.block(UNKNOWN_PART)
                    continue
                sheets.append((part, hidden))
            elif name == "definedName":
                self.inv.metadata("defined_name", _attr(element, "name") or "")
                self.inv.metadata("defined_name", element.text or "")
        return sheets

    def _relationships(self, lower: str, folder: str) -> dict[str, str]:
        root = self.root(lower)
        out: dict[str, str] = {}
        for relation in root if root is not None else []:
            target = _attr(relation, "Target") or ""
            if (_attr(relation, "TargetMode") or "").lower() == "external":
                continue
            path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
            out[_attr(relation, "Id") or ""] = path.lower()
        return out

    def sheet(self, index: int, part: str, sheet_hidden: bool) -> None:
        self.read_parts.add(part)
        root = self.root(part)
        if root is None:
            return
        inv = self.inv
        sheet = f"sheet{index + 1}"
        hidden_cols: set[int] = set()
        cells: list[tuple[int, int, str, bool, bool]] = []      # row, col, text, hidden, is date
        for element in root:
            name = _local(element.tag)
            if name == "cols":
                for col in element:
                    if (_attr(col, "hidden") or "").lower() in ("1", "true"):
                        low, high = int(_attr(col, "min") or 1), int(_attr(col, "max") or 1)
                        hidden_cols.update(range(low - 1, min(high, 16384)))
            elif name == "sheetData":
                for row in element:
                    if _local(row.tag) != "row":
                        continue
                    row_hidden = (_attr(row, "hidden") or "").lower() in ("1", "true")
                    for position, cell in enumerate(c for c in row if _local(c.tag) == "c"):
                        self.cell(cell, row, position, row_hidden, cells)
            elif name == "headerFooter":
                for piece in element.itertext():
                    inv.metadata("header_footer", re.sub(r"&[A-Za-z]|&\"[^\"]*\"|&\d+", " ", piece))
            elif name not in ("sheetPr", "dimension", "sheetViews", "sheetFormatPr", "mergeCells", "pageMargins",
                              "pageSetup", "printOptions", "conditionalFormatting", "drawing", "legacyDrawing",
                              "tableParts", "phoneticPr", "rowBreaks", "colBreaks", "ignoredErrors", "extLst",
                              "sheetProtection", "autoFilter", "sortState", "picture", "customSheetViews"):
                for piece in element.itertext():               # data validation lists, hyperlinks, other text
                    inv.metadata("other_part", piece)
            if name in ("conditionalFormatting", "autoFilter", "extLst", "customSheetViews"):
                for piece in element.itertext():
                    inv.metadata("other_part", piece)
            if name == "hyperlinks":
                for link in element:
                    for key in ("display", "tooltip", "location"):
                        inv.metadata("link", _attr(link, key) or "", "URL" if key == "location" else None)

        first_row = min((r for r, _, text, hidden, _ in cells if not hidden and text.strip()), default=None)
        header: dict[int, str | None] = {}
        if first_row is not None:
            row_cells = [(c, text, is_date) for r, c, text, hidden, is_date in cells if r == first_row and not hidden]
            if row_cells and not any(is_date or re.fullmatch(r"-?[\d.,]+", text.strip()) for _, text, is_date in row_cells):
                header = {c: header_category(text) for c, text, _ in row_cells}
        for r, c, text, hidden, is_date in cells:
            hidden = hidden or sheet_hidden or c in hidden_cols
            self.any_hidden |= hidden
            category = "DATE" if is_date else (header.get(c) if first_row is not None and r > first_row else None)
            inv.add(text, Locator("xlsx_cell", part=sheet, table=index, row=r, col=c), hidden=hidden,
                    category=category if text.strip() else None)

    def cell(self, cell: ET.Element, row: ET.Element, position: int, row_hidden: bool, cells: list) -> None:
        ref = _attr(cell, "r") or ""
        match = _CELL_REF.fullmatch(ref)
        if match:
            r, c = int(match.group(2)) - 1, column_index(match.group(1))
        else:
            r, c = int(_attr(row, "r") or 1) - 1, position
        kind = _attr(cell, "t") or "n"
        style = int(_attr(cell, "s") or 0)
        value = formula = None
        inline = None
        for child in cell:
            name = _local(child.tag)
            if name == "v":
                value = child.text or ""
            elif name == "f":
                formula = child.text or ""
            elif name == "is":
                inline = child
        if formula:
            self.inv.metadata("formula", formula)
        is_date = False
        if kind == "s" and value is not None:
            text = self.shared[int(value)]
        elif kind == "inlineStr" and inline is not None:
            text = _rich_text(inline, self.inv)
        elif kind == "b" and value is not None:
            text = "TRUE" if value.strip() == "1" else "FALSE"
        elif kind in ("str", "e"):
            text = value or ""
        elif value is not None and value.strip():
            text = _number_text(value.strip())
            if style in self.date_styles:
                shown = serial_to_text(float(value), self.date1904)
                if shown is not None:
                    text, is_date = shown, True
        else:
            return
        cells.append((r, c, text, row_hidden, is_date))

    def comments(self, root: ET.Element) -> None:
        for element in root.iter():
            name = _local(element.tag)
            if name == "author":
                self.inv.metadata("comment_author", element.text or "", "PERSON")
            elif name in ("comment", "threadedComment"):
                text = " ".join(piece.strip() for piece in element.itertext() if piece.strip())
                self.inv.metadata("comment", text)
