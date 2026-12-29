"""Export writers (R5.2, R5.3). They write the redacted text from DocumentResult.redacted_units
and use the CanonicalDocument only for order and position (locators). The original text of a
unit is never read here. Hidden units (properties, comments, tracked changes) are not exported.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date
from xml.sax.saxutils import escape

from contracts import CanonicalDocument, DocumentResult

EXPORT_EXTENSIONS = ("md", "txt", "csv", "xlsx", "docx", "json", "pdf", "png", "jpg", "tiff")


def neutral_name(number: int, extension: str, day: date | None = None) -> str:
    """`deidentified_YYYY-MM-DD_NNNN.<ext>`: the only source of export file names (invariant 9).
    Nothing from the original file goes into the name."""
    if extension not in EXPORT_EXTENSIONS:
        raise ValueError("extension must be one of " + ", ".join(EXPORT_EXTENSIONS))
    if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= 9999:
        raise ValueError("number must be between 1 and 9999")
    return f"deidentified_{(day or date.today()).isoformat()}_{number:04d}.{extension}"


def restored_name(number: int, extension: str, day: date | None = None) -> str:
    """`restored_YYYY-MM-DD_NNNN.<ext>` for a file with the names put back (contract 0.4.0)."""
    return "restored_" + neutral_name(number, extension, day)[len("deidentified_"):]


def _blocks(doc: CanonicalDocument, result: DocumentResult, only=None) -> list[tuple[str, object]]:
    """Visible content in document order: ("paragraph", text) or ("table", rows of cell texts).
    `only`, if given, picks the units to include (a Word download puts headers in their own part)."""
    if result.job_id != doc.job_id:
        raise ValueError("result does not belong to this document")
    blocks: list[tuple[str, object]] = []
    key = None
    cells: dict[tuple[int, int], list[str]] = {}

    def close() -> None:
        if cells:
            # Each row keeps its own width: one long row in a ragged export must not widen the rest.
            widths: dict[int, int] = {}
            for r, c in cells:
                widths[r] = max(widths.get(r, 0), c + 1)
            rows = [[" ".join(cells.get((r, c), [])) for c in range(widths.get(r, 0))]
                    for r in range(max(widths) + 1)]
            blocks.append(("table", rows))
            cells.clear()

    for unit in doc.units:
        if unit.hidden or (only is not None and not only(unit)):
            continue
        if unit.unit_id not in result.redacted_units:
            raise ValueError("a unit has no redacted text")       # fail closed: never fall back to the original
        text = result.redacted_units[unit.unit_id]
        loc = unit.locator
        if loc.row is not None and loc.col is not None:
            unit_key = (loc.kind, loc.part, loc.table)
            if unit_key != key:
                close()
                key = unit_key
            cells.setdefault((loc.row, loc.col), []).append(text)
        else:
            close()
            key = None
            if text.strip():
                blocks.append(("paragraph", text))
    close()
    return blocks


def _padded(rows: list[list[str]]) -> list[list[str]]:
    """A table with every row as wide as the widest (text and Markdown tables of documents)."""
    width = max((len(row) for row in rows), default=0)
    return [row + [""] * (width - len(row)) for row in rows]


class TextWriter:
    """Plain text: paragraphs separated by a blank line; table cells separated by tabs."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "txt") -> bytes:
        parts = []
        for kind, content in _blocks(doc, result):
            if kind == "paragraph":
                parts.append(content)
            else:
                parts.append("\n".join("\t".join(re.sub(r"\s+", " ", cell) for cell in row) for row in _padded(content)))
        return ("\n\n".join(parts) + "\n").encode("utf-8") if parts else b""


class MarkdownWriter:
    """Markdown: paragraphs separated by a blank line; tables as pipe tables."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "md") -> bytes:
        parts = []
        for kind, content in _blocks(doc, result):
            if kind == "paragraph":
                parts.append(content)
                continue
            lines = []
            for index, row in enumerate(_padded(content)):
                lines.append("| " + " | ".join(re.sub(r"\s+", " ", cell).replace("|", "\\|") for cell in row) + " |")
                if index == 0:
                    lines.append("|" + " --- |" * len(row))
            parts.append("\n".join(lines))
        return ("\n\n".join(parts) + "\n").encode("utf-8") if parts else b""


# A spreadsheet runs a cell that starts with one of these as a formula when it opens a CSV file.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\n")
_PLAIN_NUMBER = re.compile(r"[-+]?\$?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?|[-+]?\$?\.\d+%?")


def spreadsheet_literal(value: str) -> str:
    """A CSV cell that opens in a spreadsheet as the reviewed text, never as a formula: text that
    starts like a formula ("=HYPERLINK(...)", "+1 419 555 0182", "@SUM") is written with an
    apostrophe first, which spreadsheets show as text. A plain number ("-320.08") stays a number."""
    if len(value) > 1 and value.startswith(_FORMULA_START) and not _PLAIN_NUMBER.fullmatch(value):
        return "'" + value
    return value


def csv_dialect(source: bytes | None) -> tuple[str, str, bool, bool]:
    """How the uploaded CSV file was written (D-45): (delimiter, line ending, every field quoted,
    byte order mark). Read from the layout of the file only; comma, LF, minimal quoting and no
    mark when there is no source. A file that was not UTF-8 is written as UTF-8 with the mark, so
    spreadsheets read its accented letters right."""
    if not source:
        return ",", "\n", False, False
    from ._text import decode
    from .csv_adapter import _delimiter

    text, warnings = decode(source)
    if text is None:
        return ",", "\n", False, False
    delimiter = _delimiter(text)
    ending = "\r\n" if "\r\n" in text[:65536] else "\n"
    lines = [line for line in text[:65536].splitlines() if line.strip()][:20]
    quoted = bool(lines) and all(all(f.startswith('"') and f.endswith('"') and len(f) >= 2
                                     for f in _split_plain(line, delimiter)) for line in lines)
    mark = source.startswith(b"\xef\xbb\xbf") or bool(warnings)
    return delimiter, ending, quoted, mark


def _split_plain(line: str, delimiter: str) -> list[str]:
    """Fields of one line as written, quotes kept (for the quoting style only)."""
    fields, current, inside = [], "", False
    for ch in line:
        if ch == '"':
            inside = not inside
        if ch == delimiter and not inside:
            fields.append(current)
            current = ""
        else:
            current += ch
    fields.append(current)
    return fields


class CsvWriter:
    """CSV with the same rows and columns as the source table; formula-like text is literal. Written
    in the source's delimiter, line ending, quoting and byte order mark (D-45)."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "csv", source: bytes | None = None) -> bytes:
        delimiter, ending, quoted, mark = csv_dialect(source)
        out = io.StringIO(newline="")
        writer = csv.writer(out, delimiter=delimiter, lineterminator=ending,
                            quoting=csv.QUOTE_ALL if quoted else csv.QUOTE_MINIMAL)
        for kind, content in _blocks(doc, result):
            for row in (content if kind == "table" else [[content]]):
                writer.writerow([spreadsheet_literal(cell) for cell in row])
        return (b"\xef\xbb\xbf" if mark else b"") + out.getvalue().encode("utf-8")


def read_back_csv(data: bytes) -> bytes:
    """A written CSV download as comma-separated UTF-8 text, so the re-scan reads its cells under
    the column plans whatever delimiter it was written with (R5.4, D-45)."""
    from ._text import decode
    from .csv_adapter import _delimiter

    text, _ = decode(data)
    if text is None:
        raise ValueError("the written CSV file could not be read back")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    for row in csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text)):
        writer.writerow(row)
    return buffer.getvalue().encode("utf-8")


_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d{1,15})?")
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_STYLES = (f'<styleSheet xmlns="{_MAIN}"><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
           '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/>'
           '</fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
           '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
           '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs></styleSheet>')


def _letters(col: int) -> str:
    out = ""
    col += 1
    while col:
        col, rest = divmod(col - 1, 26)
        out = chr(65 + rest) + out
    return out


class XlsxWriter:
    """A workbook with the source's sheets, rows and columns, values only: no formulas, styles,
    comments, names or properties. Sheets are named Sheet1, Sheet2, ..., never as in the source.
    Text is written as text, so nothing can run as a formula; plain numbers stay numbers."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "xlsx") -> bytes:
        if result.job_id != doc.job_id:
            raise ValueError("result does not belong to this document")
        sheets: dict[int, dict[int, dict[int, str]]] = {}
        for unit in doc.units:
            loc = unit.locator
            if unit.hidden or loc.kind != "xlsx_cell":
                continue
            if unit.unit_id not in result.redacted_units:
                raise ValueError("a unit has no redacted text")       # fail closed
            sheets.setdefault(loc.table, {}).setdefault(loc.row, {})[loc.col] = result.redacted_units[unit.unit_id]
        from .xlsx_adapter import stored_string

        order = sorted(sheets) or [0]
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
            def put(name: str, text: str) -> None:
                package.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)),
                                 '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + text)
            overrides = "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/'
                                f'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(order)))
            put("[Content_Types].xml",
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                'spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/'
                f'vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>{overrides}</Types>')
            put("_rels/.rels", f'<Relationships xmlns="{_PKG}"><Relationship Id="rId1" Type="{_REL}/officeDocument" '
                'Target="xl/workbook.xml"/></Relationships>')
            names = "".join(f'<sheet name="Sheet{i + 1}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i in range(len(order)))
            put("xl/workbook.xml", f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><sheets>{names}</sheets></workbook>')
            rels = "".join(f'<Relationship Id="rId{i + 1}" Type="{_REL}/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                           for i in range(len(order)))
            put("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{_PKG}">{rels}<Relationship '
                f'Id="rId{len(order) + 1}" Type="{_REL}/styles" Target="styles.xml"/></Relationships>')
            put("xl/styles.xml", _STYLES)
            for i, table in enumerate(order):
                rows = []
                for r, cells in sorted(sheets.get(table, {}).items()):
                    out_cells = []
                    for c, text in sorted(cells.items()):
                        ref = f"{_letters(c)}{r + 1}"
                        text = _NOT_XML.sub(" ", text)
                        if _NUMBER.fullmatch(text):
                            out_cells.append(f'<c r="{ref}"><v>{text}</v></c>')
                        elif text:
                            out_cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">'
                                             f'{escape(stored_string(text))}</t></is></c>')
                    rows.append(f'<row r="{r + 1}">{"".join(out_cells)}</row>')
                put(f"xl/worksheets/sheet{i + 1}.xml", f'<worksheet xmlns="{_MAIN}"><sheetData>{"".join(rows)}'
                    '</sheetData></worksheet>')
        return out.getvalue()


def read_back_xlsx(data: bytes) -> list[tuple[int, bytes]]:
    """Each sheet of a written workbook as CSV text, for the download re-scan (R5.4). Read with the
    same adapter as an uploaded workbook, so whatever the file holds is seen."""
    from .xlsx_adapter import XlsxAdapter

    doc = XlsxAdapter().read(data, "read-back")
    if doc.unsupported:
        raise ValueError("the written workbook could not be read back")
    sheets: dict[int, dict[int, dict[int, str]]] = {}
    extra = []
    for unit in doc.units:
        loc = unit.locator
        if loc.kind == "xlsx_cell":
            sheets.setdefault(loc.table, {}).setdefault(loc.row, {})[loc.col] = unit.text
        elif not (loc.kind == "metadata" and loc.field == "sheet_name"):
            extra.append(unit.text)
    out = []
    for index, rows in sorted(sheets.items()):
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        for r in range(max(rows) + 1):
            cells = rows.get(r, {})
            writer.writerow([cells.get(c, "") for c in range(max(cells) + 1)] if cells else [])
        out.append((index, buffer.getvalue().encode("utf-8")))
    if extra:                                        # anything besides cells and the neutral sheet names
        out.append((None, "\n".join(extra).encode("utf-8")))
    return out


class DocumentWriter:
    """Implements contracts.ExportWriter: picks the writer for the requested format."""

    # A download in the uploaded file's own type (D-33) exists only for that type of file. "pdf" here
    # is the plain PDF built from the redacted text (documents/pdf_text_writer.py, D-40); the page
    # download that keeps the look of the pages is contracts.PageWriter.
    _ONLY_FOR = {"csv": "csv", "xlsx": "xlsx", "docx": "docx", "json": "json", "pdf": "pdf"}

    def __init__(self) -> None:
        from .docx_writer import DocxWriter
        from .json_writer import JsonWriter
        from .pdf_text_writer import PdfTextWriter

        self._writers = {"md": MarkdownWriter(), "txt": TextWriter(), "csv": CsvWriter(), "xlsx": XlsxWriter(),
                         "docx": DocxWriter(), "json": JsonWriter(), "pdf": PdfTextWriter()}

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str, header: str | None = None,
              source: bytes | None = None) -> bytes:
        """`header` (R5.5) is the caller's first line, from contracts.export_header_text(): an HTML
        comment in Markdown, plain text in .txt, never in a file that keeps the source's shape.
        `source` is the uploaded file: the JSON writer takes its structure, and the Word and workbook
        writers its layout through an allow-list (D-45); none takes any text from it."""
        if fmt not in self._writers:
            raise ValueError("format must be md, txt, csv, xlsx, docx, json or pdf")
        if (fmt == "csv") != (doc.source_type == "csv") or self._ONLY_FOR.get(fmt, doc.source_type) != doc.source_type:
            raise ValueError("this format is not available for this kind of file")
        if fmt in ("json", "csv"):
            body = self._writers[fmt].write(doc, result, fmt, source=source)
        elif fmt in ("docx", "xlsx") and source is not None:
            from . import docx_layout, xlsx_layout

            module = docx_layout if fmt == "docx" else xlsx_layout
            try:
                body = (module.write_docx_layout if fmt == "docx" else module.write_xlsx_layout)(source, doc, result)
            except module.LayoutError:
                body = self._writers[fmt].write(doc, result, fmt)   # the plain file (D-33)
        else:
            body = self._writers[fmt].write(doc, result, fmt)
        if header is None:
            return body
        if fmt not in ("md", "txt"):
            raise ValueError("this download has no header line")
        if not header or "\n" in header or "\r" in header or "--" in header:
            raise ValueError("the header must be one line of plain text")
        line = f"<!-- {header} -->" if fmt == "md" else header
        return (line + "\n").encode("utf-8") + body

    def read_back(self, data: bytes, fmt: str) -> list[tuple[int | None, bytes]]:
        """What the re-scan reads of a written download (contract 0.3.0, 0.4.0): the file itself,
        one CSV text per sheet of a workbook, or all text of a Word or JSON file read as an upload."""
        if fmt == "xlsx":
            return read_back_xlsx(data)
        if fmt == "docx":
            from .docx_writer import read_back_docx

            return read_back_docx(data)
        if fmt == "json":
            from .json_writer import read_back_json

            return read_back_json(data)
        if fmt == "pdf":
            from .pdf_text_writer import read_back_pdf_text

            return read_back_pdf_text(data)
        if fmt == "csv":
            return [(None, read_back_csv(data))]
        if fmt not in ("md", "txt"):
            raise ValueError("format must be md, txt, csv, xlsx, docx, json or pdf")
        return [(None, data)]
