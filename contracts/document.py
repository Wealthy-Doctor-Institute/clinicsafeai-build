"""Canonical document model (spec section 6). Produced by Dev 2 adapters, consumed by Dev 1.

The privacy engine never parses file formats; it only sees ContentUnits. Every piece of text in
the source file, visible or hidden (metadata, comments, tracked changes, annotations), must
appear as a unit or be listed in `unsupported` (R3.1, R3.6, R3.7).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

from .findings import CATEGORIES

SourceType = Literal["txt", "csv", "docx", "pdf", "xlsx", "json", "image"]
# "picture": text read with OCR from a picture, a scanned page or a picture file (contract 0.3.0):
# `page` and `bbox` for PDF pages and picture files, `part` and `paragraph` for a Word picture.
# "xlsx_cell": a spreadsheet cell; `table` is the sheet (0-based), `row` and `col` as for CSV.
LocatorKind = Literal["text", "page_block", "docx_part", "csv_cell", "xlsx_cell", "picture", "metadata"]
Box = tuple[float, float, float, float]          # left, top, right, bottom; points from the page's top-left


@dataclass(frozen=True)
class Locator:
    """Where a unit came from. Only the fields relevant to `kind` are set."""

    kind: LocatorKind
    page: int | None = None                                   # PDF page or picture file frame, 1-based
    bbox: tuple[float, float, float, float] | None = None     # block or picture position on that page
    part: str | None = None      # DOCX: body, header1, footer1, comments, tracked_insert, tracked_delete, core_props
    paragraph: int | None = None
    # A table: the CSV file (0), a sheet of a workbook, a table of a Word part, or a table found on
    # a PDF page (contract 0.7.0: a "page_block" that is one cell of a grid of blocks).
    table: int | None = None
    row: int | None = None
    col: int | None = None       # CSV column index, sheet column, DOCX or PDF table column
    field: str | None = None     # metadata field name, e.g. "author"


@dataclass(frozen=True)
class ContentUnit:
    unit_id: str                 # stable within the job, e.g. "u0001"
    text: str
    locator: Locator
    hidden: bool = False         # True for metadata, comments, tracked changes, annotations
    # The whole text of this unit is one identifier of this category (a value from CATEGORIES),
    # so the engine replaces all of it. Set by an adapter rule: a CSV cell in a known column
    # (R3.3), and equally any other whole-unit identifier such as an author name, a date in the
    # file properties or a link target. The name is kept from its first use for CSV columns.
    column_category: str | None = None
    # One box per character of `text` (None for a character drawn nowhere, such as an added line
    # break), for units on a page: PDF text and text read from pictures. The page download covers
    # each replaced item at these boxes (contract 0.3.0). Never sent to the review screen.
    char_boxes: tuple[Box | None, ...] | None = None


@dataclass(frozen=True)
class Page:
    """A page of a PDF or a frame of a picture file, for downloads that keep the look of the page."""

    number: int                  # 1-based, as in Locator.page
    width: float                 # points (PDF) or pixels (picture file)
    height: float
    # Areas drawn as pictures (a photo, a scan, a stamp, a signature). In a page download only the
    # words read from them stay visible; the rest of each area is painted over (contract 0.3.0).
    pictures: tuple[Box, ...] = ()
    # Areas drawn as shapes that are not plain lines or boxes (a logo, text drawn as outlines).
    # They are read with OCR like pictures, but a shape cannot hold anything OCR does not read, so
    # in a download only the replaced words in them are painted over (contract 0.7.0, D-45).
    drawings: tuple[Box, ...] = ()
    # Contract 0.9.0 (D-47): what the picture checks found on the page, as (kind, box) with kind
    # "face", "barcode" or "qr". Each is painted over in every page download, whatever was read in
    # it; a code's content, when it can be read, is a hidden unit of the page (field "barcode").
    marks: tuple[tuple[str, Box], ...] = ()
    # Contract 0.18.0 (D-65): the boxes and circles of a PDF form that are ticked. A form keeps its ticks
    # apart from the page, so they are drawn again on the page pictures and in every page download.
    ticks: tuple[Box, ...] = ()


MARK_KINDS = ("face", "barcode", "qr")


@dataclass(frozen=True)
class CoveredArea:
    """An area of a page that the reviewer covered by hand; it is painted over in page downloads."""

    area_id: str
    page: int
    bbox: Box


@dataclass
class CanonicalDocument:
    job_id: str
    source_type: SourceType
    sha256: str                  # of the original bytes
    units: list[ContentUnit]
    unsupported: list[str] = field(default_factory=list)   # descriptions only, never content
    warnings: list[str] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)        # PDF and picture files only

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CanonicalDocument":
        units = []
        for u in data["units"]:
            loc = dict(u["locator"])
            if loc.get("bbox") is not None:
                loc["bbox"] = tuple(loc["bbox"])
            boxes = u.get("char_boxes")
            units.append(ContentUnit(unit_id=u["unit_id"], text=u["text"], locator=Locator(**loc),
                                     hidden=u.get("hidden", False),
                                     column_category=u.get("column_category"),
                                     char_boxes=None if boxes is None else
                                     tuple(None if b is None else tuple(b) for b in boxes)))
        pages = [Page(p["number"], p["width"], p["height"], tuple(tuple(b) for b in p.get("pictures", ())),
                      tuple(tuple(b) for b in p.get("drawings", ())),
                      tuple((m[0], tuple(m[1])) for m in p.get("marks", ())))
                 for p in data.get("pages", [])]
        return cls(job_id=data["job_id"], source_type=data["source_type"], sha256=data["sha256"],
                   units=units, unsupported=list(data.get("unsupported", [])),
                   warnings=list(data.get("warnings", [])), pages=pages)

    def validate(self) -> list[str]:
        """Structural checks every adapter output must pass. Returns problems (empty = valid)."""
        problems = []
        ids = [u.unit_id for u in self.units]
        if len(ids) != len(set(ids)):
            problems.append("duplicate unit_id")
        if len(self.sha256) != 64 or any(c not in "0123456789abcdef" for c in self.sha256):
            problems.append("sha256 must be 64 lowercase hex characters")
        for u in self.units:
            if u.locator.kind == "csv_cell" and (u.locator.row is None or u.locator.col is None):
                problems.append(f"{u.unit_id}: csv_cell locator needs row and col")
            if u.locator.kind == "page_block" and u.locator.page is None:
                problems.append(f"{u.unit_id}: page_block locator needs page")
            if u.locator.kind == "metadata" and u.locator.field is None:
                problems.append(f"{u.unit_id}: metadata locator needs field")
            if u.column_category is not None and u.column_category not in CATEGORIES:
                problems.append(f"{u.unit_id}: column_category must be a contract category")
            if u.locator.kind in ("metadata",) and not u.hidden:
                problems.append(f"{u.unit_id}: metadata units must be hidden=True")
            if u.locator.kind == "xlsx_cell" and None in (u.locator.table, u.locator.row, u.locator.col):
                problems.append(f"{u.unit_id}: xlsx_cell locator needs table, row and col")
            if u.locator.kind == "picture" and u.locator.page is None and u.locator.part is None:
                problems.append(f"{u.unit_id}: picture locator needs page or part")
            if u.char_boxes is not None and len(u.char_boxes) != len(u.text):
                problems.append(f"{u.unit_id}: char_boxes needs one entry per character")
        numbers = [p.number for p in self.pages]
        if len(numbers) != len(set(numbers)):
            problems.append("duplicate page number")
        return problems
