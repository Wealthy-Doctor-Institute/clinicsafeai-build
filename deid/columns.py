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
  true/false flags, numbers that the header or their format names as amounts or counts, and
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
# Words of a header (D-71). A header is read word by word: "Account", "Discharge" and "County" hold the letters of
# "count" and "charge", and a pattern over the letters took the record numbers under them for amounts.
_AMOUNTS = frozenset(
    "count counts total totals subtotal amount amounts amt charge charges balance bal adjustment adjustments adj receipts payment payments pmt "
    "paid unpaid prepaid fee fees cost costs price qty quantity units lines percent pct rate score days minutes mins hours hrs cents dollars".split())
_AMOUNT_FIRST = frozenset({"total", "line", "count", "sum", "avg", "average", "mean", "min", "max"})
_LABELS = frozenset("status bucket priority escalation level tier type category flag ambiguous mixed stage workflow queue lob".split())
_PAYERS = frozenset({"payer", "payor", "insurer", "carrier"})
_OF_A_PAYER = _LABELS | frozenset("name names canonical class code id plan product parent clean raw mapped normalized original".split())
_HEADER_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[^\W\d_A-Z]+|\d+")
# Words of a header that names a record or a way to reach somebody, by the type its numbers get. They count only where
# numbers stand below them: "Chart" can also head "reviewed".
_RECORDS = {word: category for category, words in {
    "ACCOUNT": "account accounts acct har fin invoice receipt", "MRN": "chart record patient pt mrn mpi empi",
    "PHONE": "phone telephone tel mobile cell beeper pager fax callback",
    "HEALTH_PLAN": "policy member subscriber insured medicaid medicare",
    "ID": "number numbers num no id ids csn encounter visit claim claims case episode admission discharge specimen accession order requisition "
          "referral auth authorization confirmation ticket file reference ref badge county contact emergency guarantor hospital",
}.items() for word in words.split()}
# A last word that makes the header the name of a number: "Line Number" and "Min ID" are no amounts.
_NUMBER_OF = frozenset("id ids no num nbr number account acct record chart patient member card file mrn csn har ref reference identifier key "
                       "phone fax zip".split())
# What a header written as one word is taken apart into: "totalcents", "hospitalaccount".
_PARTS = _AMOUNTS | _AMOUNT_FIRST | _LABELS | _PAYERS | frozenset(_RECORDS) | frozenset(
    "billed allowed expected net gross copay insurance service unit name canonical financial class aging visits line business".split())
_RECORD = re.compile(r"[A-Za-z]{0,4}[-#]?\d{4,}(?:-\d+)?")
_SEPARATED = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.0)?")        # "1,000,213": how a spreadsheet can show any whole number
# Public codes of a drug, a test or a service: long numbers that name nobody.
_PUBLIC = frozenset("ndc snomed sctid rxnorm rxcui cpt hcpcs icd icd9 icd10 loinc cvx drg taxonomy".split())
MIN_RECORD_WIDTH = 7                               # whole numbers this long, all alike, are records, phones or dates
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


def _known_pieces(word: str) -> list[str] | None:
    """A word written together from words this module knows ("totalcents" -> total, cents); None when it is not one."""
    if word in _PARTS:
        return [word]
    for cut in range(3, len(word) - 2):
        if word[:cut] in _PARTS and (rest := _known_pieces(word[cut:])) is not None:
            return [word[:cut], *rest]
    return None


def header_words(header: str) -> list[str]:
    """
    A column header in words, lower case.

    Args:
        header (str): As written: "HospitalAccount", "total_cents", "TOTALCENTS".

    Returns:
        list[str]: Its words: ["hospital", "account"], ["total", "cents"]. A word that only holds the letters of
            another ("Account", "County") stays one word.
    """
    return [piece for word in _HEADER_WORD.findall(header) for piece in _known_pieces(word.lower()) or [word.lower()]]


def _plain(value: str) -> str:
    """A whole number without what a spreadsheet adds to it: "4482913.0" and "4,482,913" are 4482913."""
    if _SEPARATED.fullmatch(value):
        value = value.replace(",", "")
    return re.sub(r"(?<=\d)\.0+$", "", value)


def _names_amounts(header: str) -> bool:
    """The header says that amounts or counts stand below it: "Total paid", "num_lines", "Number of visits"."""
    words = header_words(header)
    if not words:
        return False
    if words[-1] in _AMOUNTS:
        return True
    if len(words) == 1 and words[0] in ("line", "num", "number"):       # alone, each can head the numbers of people
        return False
    return words[0] in _AMOUNT_FIRST | {"num", "number"} and words[-1] not in _NUMBER_OF


def _names_labels(header: str) -> bool:
    """The header names a label of the business: a status, a level, or the payer itself, not a person or a number there."""
    words = header_words(header)
    if not words:
        return False
    if words[0] in _PAYERS:
        return all(word in _OF_A_PAYER for word in words[1:])
    return words[-1] in _LABELS | _PAYERS or words[0] in ("workflow", "aging") and len(words) <= 2 and words[-1] in _OF_A_PAYER | {"aging"} \
        or words[-2:] == ["financial", "class"] or words[-3:] == ["line", "of", "business"] or words[-1] == "name" and words[-2:-1] and words[-2] in _PAYERS


def _record_category(header: str, filled: list[str]) -> str | None:
    """
    The type of the record numbers a column holds, by its header and its values together (D-71).

    Args:
        header (str): The column's header.
        filled (list[str]): Its values, without blanks.

    Returns:
        str | None: "ACCOUNT" for "Hospital Account" over 48291 and 551234, "MRN" for "Chart"; None when the header names no
            record, names an amount of it ("Account balance"), or the values are not such numbers.
    """
    words, numbers = header_words(header), [_plain(v) for v in filled]
    if _names_amounts(header) or _PUBLIC & set(words) or not all(_RECORD.fullmatch(v) for v in numbers):
        return None
    if not any(re.search(r"\d{5}", v) for v in numbers):         # "Visit" over 2025 and 2026: years
        return None
    found = {_RECORDS[word] for word in words if word in _RECORDS}
    return next((category for category in ("ACCOUNT", "PHONE", "HEALTH_PLAN", "MRN", "ID") if category in found), None)


def _record_like(header: str, filled: list[str]) -> bool:
    """Whole numbers of seven or more digits, all equally long: record numbers, phone numbers, dates without signs ("4482913.0"
    is one that a program exported). Under a header that says amounts they are that too when nearly all differ."""
    whole = [_plain(v) for v in filled]
    widths = {len(v) for v in whole}
    if not all(v.isdigit() for v in whole) or len(widths) != 1 or min(widths) < MIN_RECORD_WIDTH:
        return False
    return not _names_amounts(header) or len(set(whole)) * 5 >= len(whole) * 4


def plan_column(header: str, values: list[str]) -> ColumnPlan:
    """Plan for one column without a header rule. `values` are the cells below the header."""
    key = normalize_header(header)
    filled = [v.strip() for v in values if v.strip()]
    distinct = set(filled)
    if not filled:
        return ColumnPlan(SKIP, "empty", shape="values", values=frozenset())
    if key and _DERIVED_DATE.search(key) and all(_NUMBER.fullmatch(v) for v in filled):
        return ColumnPlan(WHOLE, "days_from_a_date", category="DATE")
    if _is_code_column(header, filled, distinct):
        category = "MRN" if _PERSON_HEADER.match(key) else "ID"
        return ColumnPlan(WHOLE, "code_like_identifier", category=category)
    if category := _record_category(header, filled):
        return ColumnPlan(WHOLE, "record_numbers", category=category)
    if all(v.casefold() in _BOOLEAN for v in filled):
        return ColumnPlan(SKIP, "true_false", shape="boolean")
    if all(_NUMBER.fullmatch(v) for v in filled) and _is_measure(header, filled):
        return ColumnPlan(SKIP, "amount_or_count", shape="number")
    if _names_labels(header) and len(distinct) <= MAX_OPERATIONAL_VALUES:
        return ColumnPlan(SKIP, "operational_field", shape="values", values=frozenset(distinct))
    return ColumnPlan(SCAN, "free_text")


def _is_code_column(header: str, filled: list[str], distinct: set[str]) -> bool:
    """Codes that identify a record: no spaces, a digit in each, many distinct values. Named by
    the header ("patient_ref", "account_no"), or, without a telling header, fixed-width numbers of
    five or more digits (a 6-digit patient code is never an amount)."""
    if _PUBLIC & set(header_words(header)):
        return False                            # an NDC or a SNOMED code names a medicine or a finding, not a person
    if _record_like(header, filled):
        return True                             # even under "Total": seven digits each, all different (D-71)
    if len(distinct) < min(MIN_CODE_VALUES, len(filled)):
        return False
    if _names_amounts(header):
        return False                            # "total_cents" of equal width is still an amount
    if _ID_HEADER.search(normalize_header(header)):
        return all(_CODE.fullmatch(v) and any(ch.isdigit() for ch in v) for v in filled)
    widths = {len(v) for v in filled}
    return len(widths) == 1 and min(widths) >= 5 and all(v.isdigit() for v in filled)


def _is_measure(header: str, filled: list[str]) -> bool:
    """An amount or count, never an identifier: the header says so, or the values are written as
    money (decimals, signs, thousands separators). Short whole numbers under any other header are
    checked: an unlabelled column of 92s and 97s can be ages. So are whole numbers of five or more digits
    among them: a few decimals do not make record numbers amounts (D-71)."""
    if _names_amounts(header):
        return True
    if any(re.fullmatch(r"\d{5,}", _plain(v)) for v in filled):
        return False
    return sum(("." in v) or v[0] in "+-$" or "," in v for v in filled) >= max(1, len(filled) // 10)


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
