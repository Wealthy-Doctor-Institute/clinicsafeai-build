"""Column plans for CSV tables (R3.3, D-27).

A claims or billing export is mostly structured values: amounts, counts, flags, status codes and
payer names repeated on every row. Sending each of those cells to the name and clinical models
is slow (a 1,500-row export took hours) and wrong (amounts were tagged as ZIP codes and IP
addresses, an aging bucket "120+" as an age over 89, which then hid every date in the file).

`plan_columns` looks at each column once, from its header and all of its values, and decides:

- ``whole``: every cell is one identifier of a category. Used for day counts measured from an
  event ("days_since_dos"), which give the exact date back once the export date is known, and
  for code-like identifiers that no header rule names ("patient_ref", a column of 6-digit codes).
- ``skip``: no identifier can be in the column, so its cells are neither detected nor verified:
  true/false flags, numbers that a whole word of the header or their format (cents, a sign) names
  as amounts or counts, and
  operational fields such as a status or the payer, when the column has few distinct values.
  The engine checks each distinct operational value once before it trusts the column
  (`ClinicPrivacyEngine._confirm_skips`). Every skipped value must keep that shape in the
  download, or the download re-scan checks it like any other text.
- ``clinical``: the header names clinical values (vital signs, lab results, doses; D-45). A cell
  with the shape of a measurement ("128/82", "7.4", "15 mg weekly") is left as written and is not
  sent to the models, which read such numbers as ZIP codes and record numbers when they see a cell
  alone; any other cell of the column is detected as free text.
- ``scan``: everything else, detected as before. Identical cells are detected once.

Columns that the adapter already classified from the header (`ContentUnit.column_category`)
keep that rule; a plan never weakens it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from contracts.tables import clinical_header, column_categories, measure_like

SCAN, SKIP, WHOLE, CLINICAL = "scan", "skip", "whole", "clinical"

_BOOLEAN = frozenset({"true", "false", "yes", "no", "y", "n", "t", "f"})
_NUMBER = re.compile(r"[-+]?\$?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?|[-+]?\$?\.\d+")
_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-./]{3,}")
# Normalized headers (letters and digits only, lower case).
_DERIVED_DATE = re.compile(
    r"^(?:days?|weeks?|months?|hours?|hrs?)(?:since|ago|elapsed|old|outstanding|open|aged)"
    r"|^(?:age|aged)(?:in)?(?:days|weeks|months)$"
    r"|(?:since|ago)(?:dos|service|visit|admit|admission|discharge|birth|dob|appointment|encounter|claim|bill(?:ed|ing)?)?$"
)
_ID_HEADER = re.compile(r"(?:id|ids|ref|reference|number|num|nbr|no|key|uuid|guid|identifier)$")
_PERSON_HEADER = re.compile(r"^(?:patient|pt|person|member|subscriber|client|subject|resident|guarantor)")
# A header names an amount or a count by its whole words, never by letters inside a word: "account"
# ends in "count", "discharge" in "charge", and "county" and "number" begin with a counting word,
# and each of those columns holds identifiers (review of 2026-12-30).
_HEADER_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_MEASURE_LAST = frozenset({
    "count", "total", "amount", "amt", "charge", "charges", "balance", "bal", "adjustment", "adjustments", "receipt",
    "receipts", "payment", "payments", "paid", "fee", "fees", "cost", "price", "qty", "quantity", "units", "lines",
    "percent", "pct", "rate", "score", "days", "minutes", "hours"})
_MEASURE_FIRST = frozenset({"total", "line", "num", "number", "count", "sum", "avg", "mean", "min", "max"})
# A header written as one word ("totalcharges", "patientbalance") is an amount only when it is one of
# these words followed by one of the words above.
_MEASURE_JOINED_FIRST = frozenset({
    "total", "sum", "avg", "mean", "net", "gross", "billed", "allowed", "paid", "expected", "patient", "insurance",
    "claim", "line", "visit", "service", "unit", "copay", "open", "due"})
# Words that name an identifier. As the last word of a header they are stronger than a counting
# first word ("Min ID", "Line Number"); a column they name is replaced whole when its values are codes.
_ID_WORDS = frozenset({
    "id", "ids", "ref", "reference", "number", "num", "nbr", "no", "key", "uuid", "guid", "identifier", "account",
    "acct", "mrn", "csn", "har", "chart", "record", "ssn", "npi", "phone", "fax", "zip", "code"})
_FLOAT_EXPORT = re.compile(r"\.0$")           # a whole number a spreadsheet wrote as "4482913.0"
_OPERATIONAL_HEADER = re.compile(
    r"(?:status|statusmixed|bucket|priority|escalation|escalationlevel|level|tier|type|category|flag|ambiguous|"
    r"mixed|stage|workflow|queue|payer|payor|payername|payercanonical|insurer|insurername|carrier|carriername|"
    r"financialclass|lineofbusiness|lob)$"
    r"|^(?:payer|payor|insurer|carrier|financialclass|workflow|aging)"
)
MAX_OPERATIONAL_VALUES = 50
MIN_CODE_VALUES = 20


@dataclass(frozen=True)
class ColumnPlan:
    action: str                                # scan | skip | whole
    reason: str                                # shown in the report and the decision log
    category: str | None = None                # for whole
    shape: str | None = None                   # for skip: "boolean" | "number" | "values"
    values: frozenset[str] = field(default_factory=frozenset)   # for skip by values

    def allows(self, value: str) -> bool:
        """A skipped column's exported value still has the profiled shape (download re-scan)."""
        text = value.strip()
        if not text:
            return True
        if self.shape == "boolean":
            return text.casefold() in _BOOLEAN
        if self.shape == "number":
            return bool(_NUMBER.fullmatch(text))
        if self.shape == "values":
            return text in self.values
        if self.shape == "measure":
            return measure_like(text)
        return False


def normalize_header(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.casefold())


def plan_column(header: str, values: list[str]) -> ColumnPlan:
    """Plan for one column without a header rule. `values` are the cells below the header."""
    key = normalize_header(header)
    filled = [v.strip() for v in values if v.strip()]
    distinct = set(filled)
    if not filled:
        return ColumnPlan(SKIP, "empty", shape="values", values=frozenset())
    if key and _DERIVED_DATE.search(key) and all(_NUMBER.fullmatch(v) for v in filled):
        return ColumnPlan(WHOLE, "days_from_a_date", category="DATE")
    if _is_code_column(header, key, filled, distinct):
        category = "MRN" if _PERSON_HEADER.match(key) else "ID"
        return ColumnPlan(WHOLE, "code_like_identifier", category=category)
    if all(v.casefold() in _BOOLEAN for v in filled):
        return ColumnPlan(SKIP, "true_false", shape="boolean")
    if all(_NUMBER.fullmatch(v) for v in filled) and _is_measure(header, filled):
        return ColumnPlan(SKIP, "amount_or_count", shape="number")
    if key and _OPERATIONAL_HEADER.search(key) and len(distinct) <= MAX_OPERATIONAL_VALUES:
        return ColumnPlan(SKIP, "operational_field", shape="values", values=frozenset(distinct))
    return ColumnPlan(SCAN, "free_text")


def _header_words(header: str) -> list[str]:
    return [w.lower() for w in _HEADER_WORD.findall(header or "")]


def _measure_header(header: str) -> bool:
    """Whether the header names an amount or a count: its last word does ("patient_balance",
    "Visit Count"), or its first word does and the last word names no identifier ("total_cents",
    "num_claims", but not "Min ID" and never "Number" alone)."""
    words = _header_words(header)
    if not words:
        return False
    if words[-1] in _ID_WORDS:
        return False
    if words[-1] in _MEASURE_LAST:
        return True
    if len(words) > 1:
        return words[0] in _MEASURE_FIRST
    word = words[0]                              # one word: "totalcharges", never "account" or "discharge"
    return any(word.startswith(first) and word[len(first):] in _MEASURE_LAST for first in _MEASURE_JOINED_FIRST)


def _id_header(header: str, key: str) -> bool:
    words = _header_words(header)
    return bool(key and _ID_HEADER.search(key)) or bool(words and words[-1] in _ID_WORDS)


def _is_code_column(header: str, key: str, filled: list[str], distinct: set[str]) -> bool:
    """Codes that identify a record: no spaces, a digit in each, many distinct values. Named by
    the header ("patient_ref", "account_no", "Hospital Account"), or, without a telling header,
    fixed-width numbers of five or more digits (a 6-digit patient code is never an amount), also
    when a spreadsheet wrote them as "4482913.0"."""
    if len(distinct) < min(MIN_CODE_VALUES, len(filled)):
        return False
    if _measure_header(header):
        return False                            # "total_cents" of equal width is still an amount
    if _id_header(header, key):
        return all(_CODE.fullmatch(v) and any(ch.isdigit() for ch in v) for v in filled)
    plain = [_FLOAT_EXPORT.sub("", v) for v in filled]
    widths = {len(v) for v in plain}
    return len(widths) == 1 and min(widths) >= 5 and all(v.isdigit() for v in plain)


def _written_as_money(value: str) -> bool:
    """A sign, a currency sign, or cents. A thousands separator alone, or ".0" after a whole number,
    is how a spreadsheet writes any number, a record number included."""
    if value[0] in "+-$":
        return True
    _, dot, cents = value.rstrip("%").partition(".")
    return bool(dot) and (len(cents) == 2 or bool(cents.strip("0")))


def _is_measure(header: str, filled: list[str]) -> bool:
    """An amount or count, never an identifier: the header says so, or the values are written as
    money (cents, signs). Short whole numbers under any other header are checked: an unlabelled
    column of 92s and 97s can be ages. A header that names an identifier is never an amount."""
    if _measure_header(header):
        return True
    words = _header_words(header)
    if words and words[-1] in _ID_WORDS:
        return False
    return sum(_written_as_money(v) for v in filled) >= max(1, len(filled) // 10)


def plan_columns(header: list[str], columns: dict[int, list[str]],
                 schema: dict[int, str | None]) -> dict[int, ColumnPlan]:
    """Plans for every column. A column with a header rule (`schema[col]` is a category) keeps it;
    so does a column whose header the shared vocabulary names (`contracts.tables`, D-45)."""
    plans: dict[int, ColumnPlan] = {}
    width = max([len(header), *(c + 1 for c in columns)], default=0)
    categories = column_categories([header[c] if c < len(header) else "" for c in range(width)], columns)
    for col, values in columns.items():
        if schema.get(col):
            plans[col] = ColumnPlan(WHOLE, "header", category=schema[col])
            continue
        name = header[col] if col < len(header) else ""
        named = header_plan(name, values, categories.get(col))
        if named is not None and named.action == WHOLE:
            plans[col] = named                  # an identifier column: never weakened
            continue
        plan = plan_column(name, values)
        plans[col] = named if named is not None and plan.action == SCAN else plan
    return plans


_UNDECIDED = object()


def header_plan(name: str, values: list[str], category=_UNDECIDED) -> ColumnPlan | None:
    """The plan a column header gives: an identifier column replaced whole, or a clinical column whose
    measurements are kept (D-45). None when the header says neither. `category` is the table's own
    decision for the column (`contracts.tables.column_categories`, contract 0.10.0); without it the
    header is judged alone: "Name" is then a person only when the values look like people's names."""
    if category is _UNDECIDED:
        category = column_categories([name], {0: values}).get(0)
    if category:
        return ColumnPlan(WHOLE, "header", category=category)
    if clinical_header(name):
        return ColumnPlan(CLINICAL, "clinical_values", shape="measure")
    return None


def split_csv_cells(text: str) -> list[list[tuple[int, int]]]:
    """Offsets (start, end) of every field of a CSV text, row by row, without the quotes around a
    quoted field. Used by the download re-scan to map a hit back to its column."""
    rows: list[list[tuple[int, int]]] = []
    row: list[tuple[int, int]] = []
    i, n = 0, len(text)
    while i <= n:
        if i < n and text[i] == '"':
            start = i + 1
            i += 1
            while i < n:
                if text[i] == '"' and i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                if text[i] == '"':
                    break
                i += 1
            end = i
            i += 1                                   # the closing quote
            while i < n and text[i] not in ",\r\n":
                i += 1                               # stray text after a closing quote
        else:
            start = i
            while i < n and text[i] not in ",\r\n":
                i += 1
            end = i
        row.append((start, end))
        if i >= n:
            rows.append(row)
            break
        if text[i] == ",":
            i += 1
            continue
        if text[i] == "\r" and i + 1 < n and text[i + 1] == "\n":
            i += 1
        i += 1
        rows.append(row)
        row = []
        if i >= n:
            break
    return [r for r in rows if r != [(r[0][0], r[0][0])] or len(r) > 1]
