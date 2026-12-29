"""Re-identification risk of a table (contract 0.9.0, decision D-47).

Safe Harbor replaces the 18 identifiers, but a row of a table can still point to one person
through details that stay: an age, sex, a three-digit ZIP, a year, race or ethnicity, a rare
diagnosis. This module counts, on the version to share, how many rows share their combination of
such details with fewer than `k` rows (k-anonymity), and which coarsening of a column helps most:
ages in ten-year bands, years as decades, or the column left out.

Advice for the reviewer only: it never blocks a download (Safe Harbor does not require it), and a
coarsening the reviewer applies becomes their own wording in each cell (category WORDING).

Columns are found by their header (`contracts.tables`); values are read from the redacted text.
Nothing here is logged or kept.
"""

from __future__ import annotations

import re

from contracts import CanonicalDocument, DocumentResult
from contracts.tables import find_header_row, label_columns, normalize_header

K = 5
KINDS: dict[str, tuple[str, ...]] = {
    "age": ("age", "patientage", "ptage", "ageyears", "ageinyears", "ageyrs", "currentage", "ageatvisit",
            "ageatservice", "ageatadmission", "ageatencounter", "ageatdeath", "memberage"),
    "sex": ("sex", "gender", "sexatbirth", "genderidentity", "mf"),
    "zip": ("zip", "zipcode", "postalcode", "postcode", "zip3"),
    "year": ("dob", "dateofbirth", "birthdate", "birthyear", "yearofbirth", "yob", "admissiondate", "admitdate",
             "dischargedate", "dateofdeath", "dod", "deathdate", "admissionyear", "dischargeyear"),
    "race": ("race", "ethnicity", "raceethnicity", "ethnicgroup"),
    "diagnosis": ("diagnosis", "dx", "primarydiagnosis", "principaldiagnosis", "condition", "icd10", "icd",
                  "icdcode", "diagnosiscode", "problem"),
}
ACTION_FOR = {"age": "age_band", "year": "decade", "zip": "drop", "race": "drop", "diagnosis": "drop"}
_BY_HEADER = {name: kind for kind, names in KINDS.items() for name in names}
_NUMBER = re.compile(r"\d+")
_YEAR = re.compile(r"(?<!\d)(1[89]\d\d|20\d\d)(?!\d)")


def column_kind(header: str) -> str | None:
    return _BY_HEADER.get(normalize_header(header))


def _tables(doc: CanonicalDocument) -> dict[int, dict[int, dict[int, object]]]:
    """sheet -> row -> column -> unit, for the cells of a CSV file or a workbook."""
    out: dict[int, dict[int, dict[int, object]]] = {}
    for unit in doc.units:
        loc = unit.locator
        if unit.hidden or loc.kind not in ("csv_cell", "xlsx_cell") or loc.row is None or loc.col is None:
            continue
        sheet = (loc.table or 0) if loc.kind == "xlsx_cell" else 0
        out.setdefault(sheet, {}).setdefault(loc.row, {})[loc.col] = unit
    return out


def columns(doc: CanonicalDocument) -> list[dict]:
    """The quasi-identifier columns: sheet, column, header and kind, with the header's row."""
    found = []
    for sheet, rows in sorted(_tables(doc).items()):
        texts = {r: {c: u.text for c, u in cells.items()} for r, cells in rows.items()}
        header = find_header_row(texts)
        if header is None or label_columns(texts):      # labels down the side: its columns are not kinds of values
            continue
        for col, unit in sorted(rows[header].items()):
            kind = column_kind(unit.text)
            if kind:
                found.append({"sheet": sheet, "column": col, "name": unit.text.strip(), "kind": kind, "header": header})
    return found


def coarsen(value: str, action: str) -> str:
    """A shared value made coarser: an age as its ten-year band, a year as its decade; nothing when
    the column is left out. A value that cannot be read keeps its text."""
    text = value.strip()
    if action == "drop":
        return ""
    if action == "age_band":
        if "+" in text or "90" in text and ">" in text:
            return text                                 # "90+" is already as coarse as Safe Harbor makes it
        m = _NUMBER.search(text)
        if not m:
            return text
        low = int(m.group()) // 10 * 10
        return "90+" if low >= 90 else f"{low}-{low + 9}"
    if action == "decade":
        m = _YEAR.search(text)
        return f"{int(m.group()) // 10 * 10}s" if m else text
    raise ValueError("unknown action")


def _rows(doc: CanonicalDocument, result: DocumentResult, cols: list[dict]) -> dict[int, list[dict[int, str]]]:
    """sheet -> one {column: shared value} per data row (below the header) that has any of the columns."""
    tables = _tables(doc)
    out: dict[int, list[dict[int, str]]] = {}
    for sheet in {c["sheet"] for c in cols}:
        header = next(c["header"] for c in cols if c["sheet"] == sheet)
        mine = [c["column"] for c in cols if c["sheet"] == sheet]
        for row, cells in sorted(tables[sheet].items()):
            if row <= header:
                continue
            values = {col: result.redacted_units.get(cells[col].unit_id, "").strip().lower() if col in cells else ""
                      for col in mine}
            if any(values.values()):
                out.setdefault(sheet, []).append(values)
    return out


def _at_risk(rows: list[dict[int, str]], k: int) -> tuple[int, int | None]:
    groups: dict[tuple, int] = {}
    for values in rows:
        key = tuple(sorted(values.items()))
        groups[key] = groups.get(key, 0) + 1
    if not groups:
        return 0, None
    return sum(n for n in groups.values() if n < k), min(groups.values())


def table_risk(doc: CanonicalDocument, result: DocumentResult, k: int = K) -> dict:
    """The contract's TableRisk for a document (applies only to CSV files and workbooks)."""
    empty = {"applies": False, "k": k, "rows": 0, "at_risk": 0, "smallest_group": None, "columns": [], "suggestions": []}
    if doc.source_type not in ("csv", "xlsx"):
        return empty
    cols = columns(doc)
    if not cols:
        return empty
    by_sheet = _rows(doc, result, cols)
    rows = sum(len(r) for r in by_sheet.values())
    at_risk, smallest = 0, None
    for sheet_rows in by_sheet.values():
        n, least = _at_risk(sheet_rows, k)
        at_risk += n
        smallest = least if smallest is None or (least is not None and least < smallest) else smallest
    suggestions = []
    for c in cols:
        action = ACTION_FOR.get(c["kind"])
        if action is None or c["sheet"] not in by_sheet:
            continue
        after = 0
        for sheet, sheet_rows in by_sheet.items():
            if sheet != c["sheet"]:
                after += _at_risk(sheet_rows, k)[0]
                continue
            changed = [{col: (coarsen(v, action) if col == c["column"] else v) for col, v in r.items()} for r in sheet_rows]
            after += _at_risk(changed, k)[0]
        if after < at_risk:
            suggestions.append({"sheet": c["sheet"], "column": c["column"], "name": c["name"], "action": action,
                                "at_risk_after": after})
    suggestions.sort(key=lambda s: (s["at_risk_after"], s["action"] == "drop"))
    return {"applies": True, "k": k, "rows": rows, "at_risk": at_risk, "smallest_group": smallest,
            "columns": [{key: c[key] for key in ("sheet", "column", "name", "kind")} for c in cols],
            "suggestions": suggestions}


def column_cells(doc: CanonicalDocument, sheet: int, column: int) -> list:
    """The data cells of one column (below its header), for a coarsening."""
    cols = [c for c in columns(doc) if c["sheet"] == sheet and c["column"] == column]
    if not cols:
        return []
    header = cols[0]["header"]
    rows = _tables(doc).get(sheet, {})
    return [cells[column] for row, cells in sorted(rows.items()) if row > header and column in cells]
