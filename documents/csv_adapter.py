"""CSV adapter (R3.3). Every cell is a unit with its row and column; row 0 is the header row.
A column whose header names a known identifier is classified as that category for every row
below the header (schema rule); other columns are scanned as free text by the privacy engine."""

from __future__ import annotations

import csv
import io
import re

from contracts import CanonicalDocument, Locator
from contracts.tables import column_categories, label_columns
from contracts.tables import header_category as _header_category

from ._text import decode, plain_breaks
from .inventory import BINARY_CONTENT, UNREADABLE_ENCODING, Inventory

# Normalized header (letters and digits only, lower case) -> category.
# The header vocabulary is shared with the engine (contracts.tables, contract 0.7.0).
# The most cells one CSV file may have. Every cell becomes a unit that is detected, reviewed and
# checked again in the download; a larger export is split into smaller files first (D-31).
MAX_CELLS = 1_000_000
TOO_MANY_CELLS = (f"This file has more than {MAX_CELLS:,} cells, more than the app checks in one file. "
                  "Split it into smaller files.")
_DELIMITERS = ",;\t|"


def header_category(header: str) -> str | None:
    return _header_category(header)


def _delimiter(text: str) -> str:
    """The separator used most often in the first line, outside quotation marks; comma by default. When the first line
    has none but commas, it can be a title: another separator that every line below it has equally often is the one.
    A line of tabs alone counts: it is what stays of a line whose fields are all in quotation marks."""
    lines = [line for line in re.split(r"[\r\n]+", re.sub(r'"[^"]*"', "", text[:65536])) if line.strip(" ")][:21] or [""]
    if len(text) > 65536 and len(lines) > 2:
        lines = lines[:-1]                              # perhaps cut short
    best = max(_DELIMITERS, key=lines[0].count)
    if lines[0].count(best) > lines[0].count(","):
        return best
    below = lines[1:]
    even = [d for d in _DELIMITERS if len(below) > 1 and below[0].count(d) and len({line.count(d) for line in below}) == 1]
    return max(even, key=below[0].count) if even and "," not in even else ","


class CsvAdapter:
    """Implements contracts.DocumentAdapter for .csv files."""

    source_type = "csv"

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        inv = Inventory(job_id, self.source_type, data)
        text, warnings = decode(data)
        if text is None:
            inv.block(BINARY_CONTENT if b"\x00" in data else UNREADABLE_ENCODING)
            return inv.document()
        for warning in warnings:
            inv.warn(warning)
        rows: list[list[str]] = []
        cells = 0
        try:
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text)):
                cells += len(row)
                if cells > MAX_CELLS:
                    inv.block(TOO_MANY_CELLS)
                    return inv.document()
                rows.append([plain_breaks(cell) for cell in row])
        except csv.Error:
            inv.block("The rows and columns of this file could not be read.")
            return inv.document()
        # One decision per column, from its header, the other headers and its values (contract 0.10.0):
        # "Name" over a drug list is no person; "fname" or "emergencyContactName" always is.
        width = max((len(row) for row in rows), default=0)
        found = column_categories(rows[0], {c: [row[c] for row in rows[1:] if c < len(row)] for c in range(width)}) \
            if rows else {}
        if label_columns({r: dict(enumerate(row)) for r, row in enumerate(rows)}):
            found = {}                                      # labels down the side: each row has its own
        categories = [found.get(c) for c in range(len(rows[0]))] if rows else []
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                category = categories[c] if r > 0 and c < len(categories) else None
                inv.add(cell, Locator("csv_cell", row=r, col=c), category=category)
        return inv.document()
