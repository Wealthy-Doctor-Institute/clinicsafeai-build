"""Plain PDF built from the redacted text of a PDF that has a text layer (D-25, D-40).

The page download (documents/page_writer.py, D-32) keeps the look of the pages, and its re-scan
reads the written pages back with OCR. On a computer where pictures cannot be read (no Tesseract:
a Mac without Homebrew, a build made without `--tesseract`), a page download is refused. This
writer is the fallback the engine service uses there, so a PDF upload still gives a PDF download:
a new file with the built-in Helvetica font, one page or more per source page, table rows as lines.
Nothing is copied from the source file, and the result has no document information (no title,
author or dates). It reads `DocumentResult.redacted_units` only, never original text. Characters the
font cannot show raise `contracts.ExportNotPossible`; the physician then chooses .md or .txt.
"""

from __future__ import annotations

import re

from contracts import CanonicalDocument, DocumentResult, ExportNotPossible


def _paged_blocks(doc: CanonicalDocument, result: DocumentResult) -> list[tuple[str, object, int | None]]:
    """Visible content in document order with its source page: ("paragraph", text, page) or
    ("table", rows of cell texts, page)."""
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


class PdfTextWriter:
    """PDF built from the redacted text with the built-in Helvetica font: one page or more per
    source page, table rows as lines with cells separated by " | ". No document information
    dictionary, so no title, author or dates."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "pdf") -> bytes:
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


def read_back_pdf_text(data: bytes) -> list[tuple[int | None, bytes]]:
    """Text of a PDF written by PdfTextWriter, read as an upload is, for the download re-scan
    (R5.4). Anything the adapter cannot read, hides or reports as unsupported raises, so the
    download is not released."""
    from .pdf_adapter import PdfAdapter

    written = PdfAdapter().read(data, "export")
    if written.unsupported or written.validate() or any(u.hidden for u in written.units):
        raise ValueError("the download holds content that cannot be checked")
    return [(None, "\n".join(u.text for u in written.units).encode("utf-8"))]
