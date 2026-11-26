"""Export writers (R5.2, R5.3; D-25). They write the redacted text from DocumentResult.redacted_units
and use the CanonicalDocument only for order and position (locators). The original text of a
unit is never read here. Hidden units (properties, comments, tracked changes) are not exported.

A Word or PDF download is a new file built from that text with the standard library: paragraphs
in order, tables as tables (Word) or rows (PDF), one PDF page per source page. Nothing is copied
from the source file, so no part, property, author name, picture or embedded object carries over.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date
from xml.sax.saxutils import escape

from contracts import EXPORT_FORMATS, CanonicalDocument, DocumentResult, ExportNotPossible

EXPORT_EXTENSIONS = ("txt", "md", "csv", "docx", "pdf", "xlsx")


def neutral_name(number: int, extension: str, day: date | None = None) -> str:
    """`deidentified_YYYY-MM-DD_NNNN.<ext>`: the only source of export file names (invariant 9).
    Nothing from the original file goes into the name."""
    if extension not in EXPORT_EXTENSIONS:
        raise ValueError("extension must be one of " + ", ".join(EXPORT_EXTENSIONS))
    if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= 9999:
        raise ValueError("number must be between 1 and 9999")
    return f"deidentified_{(day or date.today()).isoformat()}_{number:04d}.{extension}"


def _blocks(doc: CanonicalDocument, result: DocumentResult) -> list[tuple[str, object]]:
    """Visible content in document order: ("paragraph", text) or ("table", rows of cell texts)."""
    return [(kind, content) for kind, content, _ in _paged_blocks(doc, result)]


def _paged_blocks(doc: CanonicalDocument, result: DocumentResult) -> list[tuple[str, object, int | None]]:
    """As _blocks, with the source page of each block (PDF sources; None otherwise)."""
    if result.job_id != doc.job_id:
        raise ValueError("result does not belong to this document")
    blocks: list[tuple[str, object, int | None]] = []
    key = None
    cells: dict[tuple[int, int], list[str]] = {}
    table_page: list[int | None] = [None]

    def close() -> None:
        if cells:
            rows = max(r for r, _ in cells) + 1
            cols = max(c for _, c in cells) + 1
            blocks.append(("table", [[" ".join(cells.get((r, c), [])) for c in range(cols)] for r in range(rows)],
                           table_page[0]))
            cells.clear()

    for unit in doc.units:
        if unit.hidden:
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
                table_page[0] = loc.page
            cells.setdefault((loc.row, loc.col), []).append(text)
        else:
            close()
            key = None
            if text.strip():
                blocks.append(("paragraph", text, loc.page))
    close()
    return blocks


class TextWriter:
    """Plain text: paragraphs separated by a blank line; table cells separated by tabs."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "txt") -> bytes:
        parts = []
        for kind, content in _blocks(doc, result):
            if kind == "paragraph":
                parts.append(content)
            else:
                parts.append("\n".join("\t".join(re.sub(r"\s+", " ", cell) for cell in row) for row in content))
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
            for index, row in enumerate(content):
                lines.append("| " + " | ".join(re.sub(r"\s+", " ", cell).replace("|", "\\|") for cell in row) + " |")
                if index == 0:
                    lines.append("|" + " --- |" * len(row))
            parts.append("\n".join(lines))
        return ("\n\n".join(parts) + "\n").encode("utf-8") if parts else b""


class CsvWriter:
    """CSV with the same rows and columns as the source table."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "csv") -> bytes:
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        for kind, content in _blocks(doc, result):
            for row in (content if kind == "table" else [[content]]):
                writer.writerow(row)
        return out.getvalue().encode("utf-8")


_XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_DOCX_PARTS = {
    "[Content_Types].xml": (
        _XML_DECL + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"),
    "_rels/.rels": (
        _XML_DECL + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
        'officeDocument" Target="word/document.xml"/></Relationships>'),
}
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _runs(text: str) -> str:
    """One paragraph's text as Word runs: tabs and line breaks kept, nothing else."""
    out = []
    for i, line in enumerate(_NOT_XML.sub(" ", text).replace("\r\n", "\n").replace("\r", "\n").split("\n")):
        if i:
            out.append("<w:br/>")
        for j, piece in enumerate(line.split("\t")):
            if j:
                out.append("<w:tab/>")
            if piece:
                out.append(f'<w:t xml:space="preserve">{escape(piece)}</w:t>')
    return f"<w:r>{''.join(out)}</w:r>" if out else ""


def _paragraph_xml(text: str, spaced: bool = True) -> str:
    spacing = '<w:pPr><w:spacing w:after="160"/></w:pPr>' if spaced else ""
    return f"<w:p>{spacing}{_runs(text)}</w:p>"


def _table_xml(rows: list[list[str]]) -> str:
    border = '<w:{0} w:val="single" w:sz="4" w:space="0" w:color="808080"/>'
    borders = "".join(border.format(side) for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
    body = "".join("<w:tr>" + "".join(f"<w:tc><w:tcPr/>{_paragraph_xml(cell, spaced=False)}</w:tc>" for cell in row) + "</w:tr>"
                   for row in rows)
    return f'<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>{borders}</w:tblBorders></w:tblPr>{body}</w:tbl>'


def _zip(parts: dict[str, str]) -> bytes:
    """A package with fixed dates and no properties part: nothing about who made it or when."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name, content in parts.items():
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            package.writestr(info, content.encode("utf-8"))
    return out.getvalue()


class DocxWriter:
    """Word document built from the redacted text: paragraphs and tables in order."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "docx",
              header: str | None = None) -> bytes:
        body = [_paragraph_xml(header)] if header else []
        for kind, content in _blocks(doc, result):
            if kind == "paragraph":
                body.append(_paragraph_xml(content))
            else:
                body.append(_table_xml(content))
                body.append("<w:p/>")       # Word needs a paragraph between two tables
        if not body or body[-1].startswith("<w:tbl"):
            body.append("<w:p/>")
        section = ('<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
                   '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" '
                   'w:footer="720" w:gutter="0"/></w:sectPr>')
        document = _XML_DECL + f'<w:document xmlns:w="{_W}"><w:body>{"".join(body)}{section}</w:body></w:document>'
        return _zip({**_DOCX_PARTS, "word/document.xml": document})


# Helvetica advance widths (1/1000 em) for printable ASCII; other characters use a wide default
# so that lines never run past the margin.
_HELV = dict(zip(
    " !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~",
    [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
     556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278,
     500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469,
     556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500,
     278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]))
_PDF_W, _PDF_H, _PDF_MARGIN, _PDF_SIZE, _PDF_LEAD = 612, 792, 72, 10.5, 14


def _pdf_width(text: str) -> float:
    return sum(_HELV.get(ch, 667) for ch in text) * _PDF_SIZE / 1000


def _pdf_wrap(text: str, width: float) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        raw = raw.replace("\t", "    ")
        if not raw.strip():
            lines.append("")
            continue
        line = ""
        for word in re.findall(r"\S+\s*", raw):
            if line and _pdf_width((line + word).rstrip()) > width:
                lines.append(line.rstrip())
                line = ""
            while _pdf_width(word.rstrip()) > width:       # a very long word: break it
                cut = len(word)
                while cut > 1 and _pdf_width(word[:cut]) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line += word
        lines.append(line.rstrip())
    return lines


def _pdf_string(text: str) -> bytes:
    try:
        data = text.encode("cp1252")
    except UnicodeEncodeError:
        raise ExportNotPossible("characters the PDF font cannot show") from None
    return data.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


class PdfWriter:
    """PDF built from the redacted text with the built-in Helvetica font: one page or more per
    source page, table rows as lines with cells separated by " | ". No document information
    dictionary, so no title, author or dates."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "pdf",
              header: str | None = None) -> bytes:
        width = _PDF_W - 2 * _PDF_MARGIN
        pages: list[list[bytes]] = [[]]
        y = _PDF_H - _PDF_MARGIN

        def new_page() -> None:
            nonlocal y
            pages.append([])
            y = _PDF_H - _PDF_MARGIN

        def paragraph(text: str) -> None:
            nonlocal y
            for line in _pdf_wrap(text, width):
                if y < _PDF_MARGIN + _PDF_LEAD:
                    new_page()
                if line:
                    pages[-1].append(b"BT /F1 %.1f Tf %d %.1f Td (" % (_PDF_SIZE, _PDF_MARGIN, y)
                                     + _pdf_string(line) + b") Tj ET")
                y -= _PDF_LEAD
            y -= _PDF_LEAD / 2                           # space between paragraphs

        if header:
            paragraph(header)
        page_now = None
        for kind, content, page in _paged_blocks(doc, result):
            if page is not None and page_now is not None and page != page_now and pages[-1]:
                new_page()
            page_now = page if page is not None else page_now
            if kind == "paragraph":
                paragraph(content)
            else:
                for row in content:
                    paragraph(" | ".join(re.sub(r"\s+", " ", cell).strip() for cell in row))
        objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
                   b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
        kids = []
        for ops in pages:
            stream = b"\n".join(ops)
            kids.append(len(objects) + 1)
            objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /Font << /F1 3 0 R >> >> "
                           b"/Contents %d 0 R >>" % (_PDF_W, _PDF_H, len(objects) + 2))
            objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        objects[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for index, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % index + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
        out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
        out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
        return bytes(out)


_SHEET_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_XL_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PLAIN_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d{1,15})?")


def _column_letters(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _xml_text(text: str) -> str:
    return (_NOT_XML.sub("", text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


class XlsxWriter:
    """Excel workbook built from the redacted cells (contract 0.4.0): one worksheet per visible source
    sheet, cells in their rows and columns. Never an edited copy of the source, so no formula,
    comment, hidden sheet, defined name, property, picture or macro can carry over; sheets are named
    Sheet1, Sheet2 and so on, not with the source names. Plain numbers stay numbers; everything
    else is text. No styles, so a date reduced to its year shows as that year."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "xlsx") -> bytes:
        tables = [content for kind, content in _blocks(doc, result) if kind == "table"]
        paragraphs = [[content] for kind, content in _blocks(doc, result) if kind == "paragraph"]
        if paragraphs:
            tables.append(paragraphs)
        if not tables:
            tables = [[]]
        sheets = {}
        for n, rows in enumerate(tables, 1):
            body = []
            for r, row in enumerate(rows, 1):
                cells = []
                for c, value in enumerate(row):
                    if not value:
                        continue
                    ref = f"{_column_letters(c)}{r}"
                    if _PLAIN_NUMBER.fullmatch(value):
                        cells.append(f'<c r="{ref}"><v>{value}</v></c>')
                    else:
                        cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{_xml_text(value)}</t></is></c>')
                body.append(f'<row r="{r}">{"".join(cells)}</row>')
            sheets[f"xl/worksheets/sheet{n}.xml"] = (
                _XML_DECL + f'<worksheet xmlns="{_XL_NS}"><sheetData>{"".join(body)}</sheetData></worksheet>')
        overrides = "".join(f'<Override PartName="/{name}" ContentType="{_SHEET_CT}.worksheet+xml"/>' for name in sheets)
        parts = {
            "[Content_Types].xml": (
                _XML_DECL + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                f'<Override PartName="/xl/workbook.xml" ContentType="{_SHEET_CT}.sheet.main+xml"/>{overrides}</Types>'),
            "_rels/.rels": (
                _XML_DECL + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                'officeDocument" Target="xl/workbook.xml"/></Relationships>'),
            "xl/workbook.xml": (
                _XML_DECL + f'<workbook xmlns="{_XL_NS}" xmlns:r="{_REL_NS}"><sheets>'
                + "".join(f'<sheet name="Sheet{n}" sheetId="{n}" r:id="rId{n}"/>' for n in range(1, len(sheets) + 1))
                + "</sheets></workbook>"),
            "xl/_rels/workbook.xml.rels": (
                _XML_DECL + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + "".join(f'<Relationship Id="rId{n}" Type="{_REL_NS}/worksheet" Target="worksheets/sheet{n}.xml"/>'
                          for n in range(1, len(sheets) + 1)) + "</Relationships>"),
            **sheets,
        }
        return _zip(parts)


class DocumentWriter:
    """Implements contracts.ExportWriter: picks the writer for the requested format."""

    def __init__(self) -> None:
        self._writers = {"md": MarkdownWriter(), "txt": TextWriter(), "csv": CsvWriter(),
                         "docx": DocxWriter(), "pdf": PdfWriter(), "xlsx": XlsxWriter()}

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str, header: str | None = None) -> bytes:
        """`header` (R5.5) is the caller's first line, from contracts.export_header_text(): an HTML
        comment in Markdown, plain text in .txt, the first paragraph in .docx and .pdf, never in CSV
        (the columns stay as in the source). Raises ExportNotPossible when this document cannot be
        written in this format."""
        if fmt not in self._writers:
            raise ValueError("format must be one of " + ", ".join(EXPORT_EXTENSIONS))
        if fmt not in EXPORT_FORMATS.get(doc.source_type, ()):
            raise ValueError("this format is not available for this kind of file")
        if header is not None:
            if fmt in ("csv", "xlsx"):
                raise ValueError("a spreadsheet download has no header line")
            if not header or "\n" in header or "\r" in header or "--" in header:
                raise ValueError("the header must be one line of plain text")
        if fmt in ("docx", "pdf"):
            return self._writers[fmt].write(doc, result, fmt, header=header)
        body = self._writers[fmt].write(doc, result, fmt)
        if header is None:
            return body
        line = f"<!-- {header} -->" if fmt == "md" else header
        return (line + "\n").encode("utf-8") + body
