"""Export writers (R5.2, R5.3). They write the redacted text from DocumentResult.redacted_units
and use the CanonicalDocument only for order and position (locators). The original text of a
unit is never read here. Hidden units (properties, comments, tracked changes) are not exported.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date

from contracts import CanonicalDocument, DocumentResult

EXPORT_EXTENSIONS = ("md", "txt", "csv")


def neutral_name(number: int, extension: str, day: date | None = None) -> str:
    """`deidentified_YYYY-MM-DD_NNNN.<ext>`: the only source of export file names (invariant 9).
    Nothing from the original file goes into the name."""
    if extension not in EXPORT_EXTENSIONS:
        raise ValueError("extension must be md, txt or csv")
    if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= 9999:
        raise ValueError("number must be between 1 and 9999")
    return f"deidentified_{(day or date.today()).isoformat()}_{number:04d}.{extension}"


def _blocks(doc: CanonicalDocument, result: DocumentResult) -> list[tuple[str, object]]:
    """Visible content in document order: ("paragraph", text) or ("table", rows of cell texts)."""
    if result.job_id != doc.job_id:
        raise ValueError("result does not belong to this document")
    blocks: list[tuple[str, object]] = []
    key = None
    cells: dict[tuple[int, int], list[str]] = {}

    def close() -> None:
        if cells:
            rows = max(r for r, _ in cells) + 1
            cols = max(c for _, c in cells) + 1
            blocks.append(("table", [[" ".join(cells.get((r, c), [])) for c in range(cols)] for r in range(rows)]))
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
            cells.setdefault((loc.row, loc.col), []).append(text)
        else:
            close()
            key = None
            if text.strip():
                blocks.append(("paragraph", text))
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


class DocumentWriter:
    """Implements contracts.ExportWriter: picks the writer for the requested format."""

    def __init__(self) -> None:
        self._writers = {"md": MarkdownWriter(), "txt": TextWriter(), "csv": CsvWriter()}

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str, header: str | None = None) -> bytes:
        """`header` (R5.5) is the caller's first line, from contracts.export_header_text(): an HTML
        comment in Markdown, plain text in .txt, never in CSV (the columns stay as in the source)."""
        if fmt not in self._writers:
            raise ValueError("format must be md, txt or csv")
        if (fmt == "csv") != (doc.source_type == "csv"):
            raise ValueError("this format is not available for this kind of file")
        body = self._writers[fmt].write(doc, result, fmt)
        if header is None:
            return body
        if fmt == "csv":
            raise ValueError("a CSV download has no header line")
        if not header or "\n" in header or "\r" in header or "--" in header:
            raise ValueError("the header must be one line of plain text")
        line = f"<!-- {header} -->" if fmt == "md" else header
        return (line + "\n").encode("utf-8") + body
