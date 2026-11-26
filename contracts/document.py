"""Canonical document model (spec section 6). Produced by Dev 2 adapters, consumed by Dev 1.

The privacy engine never parses file formats; it only sees ContentUnits. Every piece of text in
the source file, visible or hidden (metadata, comments, tracked changes, annotations), must
appear as a unit or be listed in `unsupported` (R3.1, R3.6, R3.7).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

from .findings import CATEGORIES

SourceType = Literal["txt", "csv", "docx", "pdf", "xlsx"]
LocatorKind = Literal["text", "page_block", "docx_part", "csv_cell", "xlsx_cell", "metadata"]


@dataclass(frozen=True)
class Locator:
    """Where a unit came from. Only the fields relevant to `kind` are set."""

    kind: LocatorKind
    page: int | None = None                                   # PDF, 1-based
    bbox: tuple[float, float, float, float] | None = None     # PDF block coordinates
    part: str | None = None      # DOCX: body, header1, footer1, comments, tracked_insert, tracked_delete, core_props;
                                 # XLSX: "sheet1", "sheet2"... by position, never the sheet name from the file
    paragraph: int | None = None
    table: int | None = None
    row: int | None = None
    col: int | None = None       # CSV column index or DOCX table column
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


@dataclass
class CanonicalDocument:
    job_id: str
    source_type: SourceType
    sha256: str                  # of the original bytes
    units: list[ContentUnit]
    unsupported: list[str] = field(default_factory=list)   # descriptions only, never content
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CanonicalDocument":
        units = []
        for u in data["units"]:
            loc = dict(u["locator"])
            if loc.get("bbox") is not None:
                loc["bbox"] = tuple(loc["bbox"])
            units.append(ContentUnit(unit_id=u["unit_id"], text=u["text"], locator=Locator(**loc),
                                     hidden=u.get("hidden", False),
                                     column_category=u.get("column_category")))
        return cls(job_id=data["job_id"], source_type=data["source_type"], sha256=data["sha256"],
                   units=units, unsupported=list(data.get("unsupported", [])),
                   warnings=list(data.get("warnings", [])))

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
            if u.locator.kind == "xlsx_cell" and (u.locator.row is None or u.locator.col is None
                                                  or u.locator.table is None):
                problems.append(f"{u.unit_id}: xlsx_cell locator needs table (sheet), row and col")
            if u.locator.kind == "page_block" and u.locator.page is None:
                problems.append(f"{u.unit_id}: page_block locator needs page")
            if u.locator.kind == "metadata" and u.locator.field is None:
                problems.append(f"{u.unit_id}: metadata locator needs field")
            if u.column_category is not None and u.column_category not in CATEGORIES:
                problems.append(f"{u.unit_id}: column_category must be a contract category")
            if u.locator.kind in ("metadata",) and not u.hidden:
                problems.append(f"{u.unit_id}: metadata units must be hidden=True")
        return problems
