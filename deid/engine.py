"""Privacy engine over canonical documents: implements contracts.PrivacyEngine (R4, spec section 5).

Reuses the v1.1.0 pipeline (`Deidentifier`) for detection, replacement and verification, and adds:

- unit-aware processing with offsets that refer to each unit's original text (R4.3, R4.4);
- `tokenize` replacements from the token vault, with one age-over-89 decision per document (R4.2, SEC-6);
- review items that stay hidden behind a category tag until the reviewer decides (R2.6), and
  reviewer-added findings (R2.7);
- CSV schema rules: a cell in a known identifier column is one finding (R3.3);
- the BLOCK gate state for unsupported content, detector errors and timeouts (R3.7, R4.5, R4.6);
- the final scan of exported bytes (R5.4).

The engine keeps the normalized unit text of each job in memory only, until `forget(job_id)`.
"""

from __future__ import annotations

import bisect
import copy
import re
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import date
from functools import wraps

from contracts import CATEGORIES, TOKENIZED_CATEGORIES, CanonicalDocument, Cancelled, ContentUnit, DocumentResult, Finding, WordingRefused
from contracts.tables import (
    column_categories,
    column_texts,
    find_header_row,
    known_header,
    label_columns,
    label_like,
    measure_like,
    normalize_header,
    pair_spans,
    row_labels,
)

from . import __version__, deadline as time_up
from .ages import over_89
from .columns import CLINICAL, SCAN, SKIP, WHOLE, ColumnPlan, header_plan, plan_columns, read_by_place, split_csv_cells
from .models import records as model_records
from .names import (
    LABELLED,
    NAME_TYPES,
    Named,
    NameIndex,
    initials_of,
    known_as_person,
    labelled_context,
    name_key,
    promotable,
    written_like_a_name,
)
from .people import Place, whole_mention, mention_of, never_the_patient, number_beside, place_of, with_numbers
from .pipeline import DeidConfig, Deidentifier, _trim
from .plain_text import Places, normalize_text, stored_form
from .precision import clinical_ranges, inside
from .recognizers import _STATE_ABBR
from . import groups, names, risk
from .release import release_gate
from .spans import Covered
from .taxonomy import CLINICAL_TERMS, PAYER_NAMES, RESTRICTED_ZIP3, SAFE_HARBOR_PERMITTED
from .vault import TOKEN_RE, InMemoryTokenVault, normalize_value
from .word_senses import another_meaning
from .wordlists import AlwaysWords, usable_word_lists

def _codes_a_letter_off(text: str, result: DocumentResult) -> list[tuple[int, int]]:
    """Where a download read back from its picture has a code of this very file with one character too many, too few or another
    ("MRN-75HX611" for "MRN-75HX61"), also in its type ("MRI-75HX61") or without its dash. The code is random, so nothing of the patient can hide behind it; mostly figures, it
    was taken for a number of the patient's and stopped the download (D-66)."""
    codes: dict[str, set[str]] = {}
    for unit in result.redacted_units.values():
        for m in TOKEN_RE.finditer(unit):
            codes.setdefault(m[1], set()).add(m[2])
    return [m.span() for m in _CODE_READ.finditer(text) if any(
        names._edits(kind, m[1]) <= 1 and any(names._edits(code.translate(_LOOK_ALIKE), m[2].translate(_LOOK_ALIKE)) <= 1 for code in known)
        for kind, known in codes.items())]


PAGE_CHARACTERS = 3000           # a page of clinical text, for the time a file may take (R4.6, D-56)
_REVIEW_REASON = {"near_miss": "low_confidence", "lowercase_name": "lowercase_name"}
# The reviewer decides on review items and, since D-41, on automatic replacements too: the reviewer
# attests to the whole file, so a word replaced by mistake ("insurance", a pet's name) can be put back.
_DECIDABLE = ("auto", "review", "removed_by_user", "kept_by_user")
_LINKABLE = ("auto", "added_by_user", "removed_by_user")     # findings whose text is replaced
_PLACEHOLDER = re.compile(r"\[[A-Z_]+(?:-[0-9A-HJKMNP-TV-Z]{6})?\]")     # tag or token
_CODE_READ = re.compile(r"(?<![0-9A-Za-z])([A-Z][A-Z_]+)[-~. ]([0-9A-Z]{5,7})(?![0-9A-Za-z])")     # a code as text recognition may read it
_LOOK_ALIKE = str.maketrans("OILSBZG", "0115826")            # what it takes for one another: no mistake by itself

# A CSV header cell made only of column-label words ("Email", "Member ID", "Date of birth") names a
# column; it is not an identifier, so it is not sent to the detectors (R3.3). Any other header text
# is checked like every other cell.
_LABEL_WORDS = (
    "patient|patients|member|subscriber|policy|account|insurance|insured|medical|record|records|chart|first|last|"
    "full|middle|given|family|maiden|preferred|date|dates|of|birth|visit|admission|admit|discharge|encounter|"
    "service|appointment|home|work|mobile|cell|primary|secondary|emergency|contact|street|postal|zip|zipcode|"
    "e-?mail|phone|telephone|tel|fax|name|names|surname|dob|address|addr|city|town|state|county|country|mrn|ssn|"
    "id|ids|number|num|no|code|diagnosis|dx|notes?|comments?|provider|physician|doctor|clinician|age|sex|gender|"
    "plan|group|year|month|day|time|status|type|reason|medication|medications|allergies|unit|room|bed|npi|"
    "license|device|serial|ip|url|website|web|employer|occupation|relationship|guardian|caregiver|next|kin|and|or|the|"
    # billing and claims exports
    "claim|claims|ref|reference|payer|payor|insurer|carrier|canonical|ambiguous|mixed|line|lines|count|total|"
    "charge|charges|adjustment|adjustments|receipt|receipts|payment|payments|paid|balance|amount|due|billed|"
    "allowed|workflow|priority|escalation|level|has|is|unreviewed|reviewed|change|changes|days|since|dos|aging|"
    "bucket|category|flag|stage|queue|tier|source|financial|class|cpt|icd|modifier|place|pos|units|charge|"
    "hospital|clinic|facility|visits|acct|guarantor")
# The words may be joined by spaces, underscores or other separators ("Member ID", "member_id").
_COLUMN_LABEL = re.compile(rf"(?i)^\s*(?:(?:{_LABEL_WORDS})(?![a-z0-9])[\s_\-/#.:()]*)+$")
# A machine-style column name ("tebra_status_mixed", "lineCount"): never a person's name or code.
_MACHINE_LABEL = re.compile(r"^(?:[a-z][a-z0-9]*(?:_[a-z0-9]+)+|[a-z]+(?:[A-Z][a-z0-9]+)+)$")


def _label_text(text: str) -> bool:
    text = text.strip()
    return bool(text) and bool(_COLUMN_LABEL.match(text) or _MACHINE_LABEL.fullmatch(text))


_ASK = "ask"                                  # the place of a cell makes it a likely identifier: the reviewer decides
_NO_PLAN = ColumnPlan(SCAN, "no_header")      # a cell outside the columns: a title, a header, a table without names
_COLUMN_NAME = "column name"                  # beside the plans of deid/columns.py: left as written
_TABLE_CELLS = ("csv_cell", "xlsx_cell")      # a CSV file, or a sheet of a workbook (contract 0.3.0)


def _column(loc) -> tuple[int, int] | None:
    """(sheet, column) of a table cell; a CSV file is sheet 0."""
    if loc.kind not in _TABLE_CELLS or loc.col is None:
        return None
    return (loc.table or 0, loc.col)


def _in_table(unit: ContentUnit) -> bool:
    """A cell of a CSV file, a sheet, or a table in a Word file or on a PDF page that the reader sees."""
    loc = unit.locator
    return not unit.hidden and (loc.kind in _TABLE_CELLS or loc.kind in ("docx_part", "page_block") and None not in (loc.table, loc.row, loc.col))


def _by_place(plan: ColumnPlan | None, cell: str, start: int, kept: frozenset[str]) -> list[dict]:
    """What the place of a cell of the download makes an identifier, as the first check read it, without what the reviewer kept."""
    found = (plan or _NO_PLAN).identifies(cell) if plan is None or plan.action != WHOLE else None
    if found is None:
        return []
    spans = pair_spans(cell) or [(len(cell) - len(cell.lstrip()), len(cell.rstrip()))]
    return [{"start": start + a, "end": start + b, "entity": found[0], "score": 1.0, "engine": "schema"}
            for a, b in spans if cell[a:b] not in kept]


def _plan_row_labels(job: "_Job", rows: dict[int, dict[int, ContentUnit]], beside: set[int]) -> dict[str, ColumnPlan | None]:
    """
    Plan a table whose labels stand at the left of what they name, row by row.

    Args:
        job (_Job): The job; takes the labels and a plan for each cell beside one.
        rows (dict[int, dict[int, ContentUnit]]): The filled cells, by row and column.
        beside (set[int]): The columns that hold labels (`contracts.tables.label_columns`).

    Returns:
        dict[str, ColumnPlan | None]: The plan each label gives, by the label without case and marks.
    """
    pairs: list[tuple[ContentUnit, list[ContentUnit]]] = []
    for row in rows.values():
        units = [row[c] for c in sorted(row)]
        for unit, label in zip(units, row_labels([(c, row[c].text) for c in sorted(row)], beside), strict=True):
            if label:
                pairs.append((unit, []))
            else:
                pairs[-1][1].append(unit)
    pairs = [(label, others) for label, others in pairs if others]
    # The labels of one table decide together ("Name" beside "MRN" is a person).
    decided = column_categories([label.text for label, _ in pairs], {i: [u.text for u in others] for i, (_, others) in enumerate(pairs)})
    plans: dict[str, ColumnPlan | None] = {}
    for i, (unit, others) in enumerate(pairs):
        label, values = unit.text, [u.text for u in others]
        known = label_like(label) and (known_header(label) or _label_text(label) or decided.get(i))
        if known:
            job.labels.add(unit.unit_id)
        plan = plans[normalize_header(label)] = read_by_place(header_plan(label, values, decided.get(i)) if known else None, label, values)
        for other in others:
            job.cell_plans[other.unit_id] = plan
    return plans


_EDGE = " \t()[]{}<>.,;:'\"/\\-"   # punctuation a detector may take with the words


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _in_approved(value: str, approved: str) -> bool:
    """True when the value appears whole, word for word, in the approved version (D-51)."""
    value = _collapse(value)
    if not value or not any(ch.isalnum() for ch in value):
        return False
    return re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", approved) is not None


def _permitted_year(text: str, today_year: int) -> bool:
    """A bare year is allowed under Safe Harbor (C), except a year that points to an age over 89."""
    if not re.fullmatch(r"(?:19|20)\d{2}", text):
        return False
    year = int(text)
    return today_year - 89 <= year <= today_year + 1


_STATE = re.compile(_STATE_ABBR)
_ADDRESS_TOKEN_BEFORE = re.compile(r"\[(?:CITY|STREET|ADDRESS|LOCATION)[A-Z_]*-[0-9A-Z]{6}\],? ?$")
_LABEL = re.compile(r"(?i)(?:mrn|mr#|dob|ssn|npi|dea|acct|account|member|id|phone|tel|cell|fax|e-?mail|"
                    r"policy|chart|claim|encounter|license|serial|plan|group)")
_TOKEN_AFTER = re.compile(r"[ \t]*(?:#|no\.?)?[ \t]*:?[ \t]*\[[A-Z_]+-[0-9A-Z]{6}\]")


def _permitted_generalized(text: str, start: int, end: int) -> bool:
    """Text the Safe Harbor rules leave in the output on purpose (Safe Harbor B, C): a three-digit
    ZIP followed by "**" (000 for restricted areas, so a restricted prefix is never permitted), "90+",
    a state after an address token, and a field label ("MRN") right before a code."""
    hit = text[start:end]
    if re.fullmatch(r"\d{3}(?:\*\*)?", hit) and re.match(r"\d{3}\*\*", text[start:start + 5]):
        return (start == 0 or not text[start - 1].isdigit()) and (hit[:3] == "000" or hit[:3] not in RESTRICTED_ZIP3)
    if re.fullmatch(r"90\+?", hit) and text[start:start + 3] == "90+":
        return True
    if _STATE.fullmatch(hit):     # a state is kept; after an address token it cannot be initials
        return bool(_ADDRESS_TOKEN_BEFORE.search(text, max(0, start - 24), start))
    return bool(_LABEL.fullmatch(hit)) and bool(_TOKEN_AFTER.match(text, end))


_VERIFY_ROUNDS = 3
_ORGANIZATIONS = frozenset({"HOSPITAL", "ORGANIZATION"})
_TITLE = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof)\.?\s+[A-Z]")
_NAME_WORD = re.compile(r"[^\s,]+")


def _is_label(value: str, spans: list, review: list[dict]) -> bool:
    """A value of an operational column that may stay as it is (`_confirm_skips`)."""
    if any(item["kind"] == "detector_error" for item in review):
        return False
    for s in spans:
        if s.entity in NAME_TYPES:
            if value[s.start:s.end].strip().casefold() not in PAYER_NAMES:
                return False
        elif "rules" in s.sources and CATEGORIES.get(s.entity) and s.entity not in _ORGANIZATIONS:
            return False                # a pattern the rules report: phone, MRN, date, ...
    return not any(item["entity"] in NAME_TYPES for item in review)


@dataclass
class _Unit:
    text: str                    # normalized text; internal offsets refer to it
    places: Places               # where its characters stand in the unit's text as the file wrote it
    failed: bool = False         # detector error or timeout: nothing from this unit is released
    hidden: bool = False         # hidden content: never shown in the version to share, never approved
    order: int = 0               # its place in the file
    first_line: int = 0          # the number of its first line, counted over the file
    breaks: list[int] = field(default_factory=list)      # where its lines end


@dataclass
class _Job:
    units: dict[str, _Unit]
    spans: dict[str, tuple[int, int]] = field(default_factory=dict)   # finding_id -> normalized offsets
    canonical: dict[str, str] = field(default_factory=dict)  # finding_id -> full name looked up in the vault
    blocks: dict[str, int] = field(default_factory=dict)
    counter: int = 0
    plans: dict[tuple[int, int], ColumnPlan] = field(default_factory=dict)  # (sheet, column) -> plan (deid/columns.py)
    header: dict[int, list[str]] = field(default_factory=dict)  # sheet -> header row; a CSV file is sheet 0
    table_source: bool = False                                  # a CSV file or a workbook
    header_row: dict[int, int] = field(default_factory=dict)    # sheet -> row of its header (a title may be above)
    # Tables in Word files and on PDF pages (D-45): the plan of each value cell, and the column and
    # row names that are left as written.
    cell_plans: dict[str, ColumnPlan] = field(default_factory=dict)   # unit_id -> plan
    # sheet with its labels down the side -> (its label columns, label -> plan of what stands beside it)
    side: dict[int, tuple[set[int], dict[str, ColumnPlan | None]]] = field(default_factory=dict)
    labels: set[str] = field(default_factory=set)               # unit ids of known column or row names
    listed: set[str] = field(default_factory=set)               # unit ids of cells under a header: each names one person (D-70)
    # Text left as written by a table plan: known column names and measurements in clinical
    # columns. Permitted where it appears whole in the download re-scan (D-45).
    left: set[str] = field(default_factory=set)
    skipped: set[str] = field(default_factory=set)              # units in skipped columns: not detected or verified
    # Second-check results of the current pass by (rendered text, protected ranges).
    verified: dict[tuple, list[dict]] = field(default_factory=dict)
    # Contract 0.8.0 (D-46): the type and state the check gave each item (for "reopen"), the
    # reviewer's own wording by item, and the progress callback of a running check.
    first: dict[str, tuple[str, str]] = field(default_factory=dict)
    wording: dict[str, str] = field(default_factory=dict)
    steps: dict[str, tuple[str, ...]] = field(default_factory=dict)   # added item -> the items added with it (D-56)
    progress: Callable[[int, int], bool] | None = None
    done: int = 0
    total: int = 0
    never: dict[str, str] = field(default_factory=dict)         # the clinic's never-list when checked (D-47)
    # Contract 0.12.0 (D-53): finding_id -> (finding_id, status before) of each item the last group
    # decision on it changed, so one Undo takes the whole decision back.
    group_last: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    # Words remembered as shown from a review (D-53): left as written only where the check asks.
    asked: dict[str, str] = field(default_factory=dict)
    # Which list entries this file used, as (lower-case text, "replace" or "keep"), for retention.
    hits: set[tuple[str, str]] = field(default_factory=set)
    # Items a list of the clinic left as written -> whether it still does; False once `_ask_again` took one back (F-13).
    by_list: dict[str, bool] = field(default_factory=dict)
    # D-55: the name index of the last linking pass and the mentions it found in each line, reused
    # while the names the file holds are unchanged.
    name_index: tuple[tuple, NameIndex] | None = None
    mentions: dict[str, list[tuple[int, int, bool]]] = field(default_factory=dict)
    clinical: dict[str, list[tuple[int, int]]] = field(default_factory=dict)    # unit_id -> its proven clinical text
    places: dict[tuple[str, int, int], Place] = field(default_factory=dict)     # what stands around a name (F-07)
    # How the file writes what it holds (F-03): whether any unit differs from its plain form, a name's word and a
    # (type, value) in the plain form -> as the file writes it where it stands first.
    rewritten: bool = False
    words: dict[str, str] = field(default_factory=dict)
    values: dict[tuple[str, str], str] = field(default_factory=dict)


def _unprotected_text(text: str, protected: list[tuple[int, int]]) -> bool:
    """Whether any letter or digit lies outside the protected (replaced) ranges."""
    pos = 0
    for start, end in sorted(protected):
        if any(ch.isalnum() for ch in text[pos:start]):
            return True
        pos = max(pos, end)
    return any(ch.isalnum() for ch in text[pos:])


def _subtract(span: tuple[int, int], taken: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Parts of `span` not covered by the sorted ranges in `taken`."""
    start, end = span
    parts = []
    for a, b in taken:
        if b <= start or a >= end:
            continue
        if a > start:
            parts.append((start, a))
        start = max(start, b)
    if start < end:
        parts.append((start, end))
    return parts


@dataclass
class CacheArgs:
    """
    Sizes of the caches a job keeps between passes (NFR-002, D-55).

    A decision works the file out again, but most lines read the same as before. Like a model's key
    and value cache across decoding steps, what was worked out for an unchanged input is kept and
    only the changed part is computed. Every cache is held in memory for one job and dropped with it.

    Attributes:
        verified_max (int): Second-check results kept, by (shared text, protected ranges).
        mentions_max (int): Name mentions kept, by line text, while the file's names are unchanged.
    """
    verified_max: int = 50_000
    mentions_max: int = 50_000


class EditCutsItem(ValueError):
    """Typed wording that would cut through an item (contract 0.8.0, D-46)."""


# What a change to a review writes into its job. The rest is fixed by the check, or only kept to save time.
_REVIEW_STATE = ("spans", "canonical", "counter", "first", "wording", "steps", "group_last", "hits", "by_list")


def _all_or_nothing(change):
    """A change to a review that cannot be finished (the vault's disk is full, another program holds its file) leaves the
    job as it was: the result the reviewer sees is still the one from before, and the next change starts from it."""
    @wraps(change)
    def whole(self, *args, **kw):
        result = next(a for a in (*args, *kw.values()) if isinstance(a, DocumentResult))
        job = self._job(result.job_id)
        before = {name: copy.copy(getattr(job, name)) for name in _REVIEW_STATE}
        try:
            return change(self, *args, **kw)
        except BaseException:
            for name, value in before.items():
                setattr(job, name, value)
            raise
    return whole


class ClinicPrivacyEngine:
    """Detection, transformation, verification and gate for one CanonicalDocument per job."""

    def __init__(self, vault=None, engines: tuple[str, ...] = ("rules", "gliner2"),
                 verify_engines: tuple[str, ...] = ("openmed",), threshold: float = 0.30,
                 timeout_s: float | None = 120.0, models: list[dict] | None = None):
        # timeout_s: seconds for each page of text a document holds (R4.6, `time_limit`); None: no limit.
        self.vault = vault if vault is not None else InMemoryTokenVault()
        self.timeout_s = timeout_s
        self.threshold = threshold       # shown in the report's accuracy evidence (R6.3)
        self.models = models             # None: report the models verified and loaded in this process
        self._deid = Deidentifier(DeidConfig(
            engines=tuple(engines), mode="tokenize", threshold=threshold, secret="not-used-by-tokenize",
            verify_engines=tuple(verify_engines), vault=self.vault, allow_list=tuple(CLINICAL_TERMS)))
        self._jobs: dict[str, _Job] = {}
        self.cache = CacheArgs()
        self._always = AlwaysWords()                          # the clinic's word lists (D-47)
        self._never: dict[str, str] = {}                     # plain words -> the key the vault holds them by
        self._asked: dict[str, str] = {}                     # words remembered as shown (D-53)

    # -- the clinic's word lists (contract 0.9.0, D-47) ---------------------------------------
    def set_word_lists(self, always: list[tuple[str, str]], never: list[str], asked: list[str] = ()) -> None:
        """
        The clinic's word lists, used for every file checked afterwards (D-47, D-53).

        Args:
            always (list[tuple[str, str]]): Words always replaced, with their type.
            never (list[str]): Words never replaced on their own.
            asked (list[str]): Words remembered as shown from a review: left as written only where
                the check asks about them, never where a detector is sure (contract 0.12.0).

        Raises:
            ValueError: For an entry that cannot be used: a never or asked word may not be a
                number, a date, an email or a web address, and no word is on two lists.
        """
        self._always, self._never, self._asked = usable_word_lists(always, never, asked)

    def list_hits(self, job_id: str) -> set[tuple[str, str]]:
        """
        The list entries a file used (D-53), so the vault can keep the ones in use.

        Args:
            job_id (str): The job.

        Returns:
            set[tuple[str, str]]: (lower-case text, "replace" or "keep") of each entry used.
        """
        return set(self._job(job_id).hits)

    def _with_lists(self, job: _Job, unit_id: str, found: list[Finding]) -> list[Finding]:
        """
        The items of a unit with the always-list words added, in every kind of cell: a word the
        clinic always replaces is replaced in a status or clinical column and in a column name too
        (D-56; before, those cells were passed over).

        Args:
            job (_Job): The job; entries used are noted in `job.hits`.
            unit_id (str): The unit.
            found (list[Finding]): Its items so far.

        Returns:
            list[Finding]: The items; a list word takes the place of the items inside it, and gives
            way to an item that reaches past it.
        """
        text = job.units[unit_id].text
        for pattern, category, key in self._always.in_text(text):
            for m in pattern.finditer(text):
                spans = [(f, *job.spans[f.finding_id]) for f in found]
                touched = [(f, start, end) for f, start, end in spans if start < m.end() and m.start() < end]
                if any(start < m.start() or end > m.end() for _, start, end in touched):
                    continue
                inside = {f.finding_id for f, _, _ in touched}
                job.hits.add((key, "replace"))
                found = [f for f in found if f.finding_id not in inside]
                found.append(self._finding(job, unit_id, m.start(), m.end(), category, 1.0, ["clinic_list"], "auto"))
        return found

    # -- table risk (contract 0.9.0, D-47) ----------------------------------------------------
    def table_risk(self, doc: CanonicalDocument, result: DocumentResult) -> dict:
        return risk.table_risk(doc, result)

    def coarsen_column(self, doc: CanonicalDocument, result: DocumentResult, sheet: int, column: int,
                       action: str) -> DocumentResult:
        """Each cell of a quasi-identifier column made coarser (ages in bands, years as decades, or
        left out), as the reviewer's wording. Raises ValueError for another column or action."""
        if action not in ("age_band", "decade", "drop"):
            raise ValueError("unknown action")
        cells = risk.column_cells(doc, sheet, column)
        if not cells:
            raise ValueError("not a column of age, sex, ZIP, year, race or diagnosis")
        edits = []
        for unit in cells:
            shown = result.redacted_units.get(unit.unit_id, "")
            coarse = risk.coarsen(shown, action)
            if coarse != shown.strip() and unit.text:
                edits.append((unit.unit_id, 0, len(unit.text), coarse))
        return self.reword_many(doc, result, edits, checked=False) if edits else result

    # -- contracts.PrivacyEngine -------------------------------------------------------------
    def process_document(self, doc: CanonicalDocument,
                         progress: Callable[[int, int], bool] | None = None) -> DocumentResult:
        """Contract 0.8.0: `progress(done, total)` after each unit is detected and each is checked
        again; when it returns False the check stops, nothing of it is kept, and Cancelled is
        raised (D-46)."""
        try:
            return self._process(doc, progress)
        except Cancelled:
            self._jobs.pop(doc.job_id, None)
            raise
        finally:
            job = self._jobs.get(doc.job_id)
            if job is not None:
                job.progress = None

    def _tick(self, job: _Job) -> None:
        if job.progress is None:
            return
        job.done = min(job.total, job.done + 1)
        if job.progress(job.done, job.total) is False:
            raise Cancelled()

    def _process(self, doc: CanonicalDocument, progress) -> DocumentResult:
        job = _Job({})
        lines = 0
        for n, unit in enumerate(doc.units):
            text, _, places = normalize_text(unit.text)
            breaks = [m.start() for m in re.finditer("\n", text)]
            job.units[unit.unit_id] = _Unit(text, places, hidden=unit.hidden, order=n, first_line=lines, breaks=breaks)
            lines += len(breaks) + 1
        job.progress, job.total = progress, 2 * len(doc.units)
        job.never, job.asked = self._never, self._asked
        self._jobs[doc.job_id] = job
        if progress is not None and progress(0, job.total) is False:
            raise Cancelled()
        unreadable = len(doc.unsupported) + len(doc.validate())
        if unreadable:
            job.blocks["unsupported_content"] = unreadable
        job.rewritten = any(u.text is not u.places.written for u in job.units.values())
        # Column names and cells are compared in the plain form too; what is shared is made from `places`.
        doc = replace(doc, units=[u if (text := job.units[u.unit_id].text) is u.text else
                                  replace(u, text=text, char_boxes=None) for u in doc.units])

        findings: list[Finding] = []
        limit = self.time_limit(doc)
        deadline = None if limit is None else time.monotonic() + limit
        detected: dict[str, tuple] = {}             # identical cells are detected once
        if doc.source_type in ("csv", "xlsx"):
            job.table_source = True
            self._plan_columns(job, doc)
            detected = self._confirm_skips(job)
        self._plan_cell_tables(job, doc)
        to_read = [job.units[u.unit_id].text for u in doc.units if self._treatment(job, u)[0] == SCAN]
        with self._deid.sharing(t for t in to_read if t not in detected):
            for n, unit in enumerate(doc.units):
                if n:
                    self._tick(job)                 # the unit before this one is done
                if deadline is not None and time.monotonic() >= deadline:
                    job.blocks["timeout"] = 1
                    job.units[unit.unit_id].failed = True
                    continue
                try:
                    with time_up.until(deadline):       # one unit can be a whole file (F-37)
                        found = self._detect_unit(job, unit, detected)
                except time_up.TimedOut:
                    job.blocks["timeout"] = 1
                    job.units[unit.unit_id].failed = True
                    continue
                if not job.units[unit.unit_id].failed:
                    findings += self._with_lists(job, unit.unit_id, found)
        if doc.units:
            self._tick(job)
        job.done = len(doc.units)                  # the second half: each unit checked again
        self._link_names(job, findings)
        redacted: dict[str, str] = {}
        self._refresh(job, doc.job_id, findings, list(job.units), redacted)
        if job.progress is not None:
            job.done = job.total
            job.progress(job.done, job.total)
        return self._result(job, doc.job_id, findings, redacted)

    def time_limit(self, doc: CanonicalDocument) -> float | None:
        """
        How long the check of a document may take (R4.6).

        `timeout_s` is the time for one page of text, so a long record gets more time than a short
        note. One limit for every file stopped a 20-page record after two minutes on a clinic
        computer (D-56); a check that runs long shows its progress and can be stopped (D-46).

        Args:
            doc (CanonicalDocument): The document.

        Returns:
            float | None: Seconds, at least `timeout_s`; None for no limit.
        """
        if self.timeout_s is None:
            return None
        characters = sum(len(unit.text) for unit in doc.units)
        return self.timeout_s * max(1.0, characters / PAGE_CHARACTERS)

    def _treatment(self, job: _Job, unit: ContentUnit) -> tuple[str, str | None]:
        """
        What the place of a unit decides about it, before any detector reads it.

        Args:
            job (_Job): The job, with its column plans.
            unit (ContentUnit): The unit.

        Returns:
            tuple[str, str | None]: WHOLE with a type (a cell of a known identifier column is one
            item), _ASK with a type (it may be one: F-15), SKIP (an operational column), CLINICAL (a measurement, D-45),
            _COLUMN_NAME or SCAN (the detectors read it).
        """
        text = job.units[unit.unit_id].text
        category = unit.column_category
        plan = self._plan(job, unit)
        if plan is not None and plan.action == WHOLE and category is None:
            category = plan.category
        if category in CATEGORIES and category not in SAFE_HARBOR_PERMITTED:
            return WHOLE, category
        if _in_table(unit) and (found := (plan or _NO_PLAN).identifies(text)):
            return WHOLE if found[1] else _ASK, found[0]
        if plan is not None and (plan.action == SKIP or plan.allows(text)):
            return SKIP if plan.action == SKIP else CLINICAL, None
        return (_COLUMN_NAME if self._column_label(job, unit) else SCAN), None

    def _detect_unit(self, job: _Job, unit: ContentUnit, detected: dict[str, tuple]) -> list[Finding]:
        """
        The items of one unit, before the clinic's lists and before names are linked.

        Args:
            job (_Job): The job; units left unchecked are noted in `job.skipped`, failed ones marked.
            unit (ContentUnit): The unit.
            detected (dict[str, tuple]): Detections by text, so identical cells are detected once.

        Returns:
            list[Finding]: The items; none for a cell its column plan leaves as written.
        """
        u = job.units[unit.unit_id]
        treatment, category = self._treatment(job, unit)
        if treatment in (WHOLE, _ASK):
            start, end = len(u.text) - len(u.text.lstrip()), len(u.text.rstrip())
            state = ("auto",) if treatment == WHOLE else ("review", "low_confidence")
            spans = (pair_spans(u.text) if category == "DATE" else []) or [(start, end)] * (end > start)
            return [self._finding(job, unit.unit_id, a, b, category, 1.0, ["schema"], *state) for a, b in spans]
        if treatment != SCAN:
            job.skipped.add(unit.unit_id)           # neither detected nor checked again
            if treatment == CLINICAL or treatment == _COLUMN_NAME and known_header(u.text):
                job.left.add(u.text.strip())
            return []
        try:
            if u.text not in detected:
                detected[u.text] = self._deid.detect_with_review(u.text)
            spans, review = detected[u.text]
        except Exception:                           # fail closed; the message may quote document text
            self._fail(job, u)
            return []
        if any(item["kind"] == "detector_error" for item in review):
            self._fail(job, u)
            return []
        sure = [self._finding(job, unit.unit_id, s.start, s.end, s.entity, s.score, sorted(s.sources), "auto")
                for s in spans]
        asked = [self._finding(job, unit.unit_id, item["start"], item["end"], item["entity"], item["score"],
                               list(item["sources"]), "review", _REVIEW_REASON.get(item["kind"], "low_confidence"))
                 for item in review]
        return sure + asked

    @staticmethod
    def _plan_columns(job: _Job, doc: CanonicalDocument) -> None:
        """One plan per column of each table: the CSV file, or each sheet of a workbook. The header
        is the first row that reads as one (`contracts.tables.find_header_row`); a sheet often has
        a title row above it (D-45). Without such a row the first row is taken, as before."""
        cells: dict[int, dict[int, dict[int, ContentUnit]]] = {}
        for unit in doc.units:
            key = _column(unit.locator)
            if key is None or unit.hidden:
                continue
            table, col = key
            cells.setdefault(table, {}).setdefault(unit.locator.row or 0, {})[col] = unit
        for table, rows in sorted(cells.items()):
            texts = {r: {c: u.text for c, u in row.items()} for r, row in rows.items()}
            beside = label_columns(texts)
            if beside:                              # labels down the side: no column has one kind of value
                job.header_row[table], job.header[table] = min(rows), []
                job.side[table] = (beside, _plan_row_labels(job, rows, beside))
                continue
            found = find_header_row(texts)
            first = found if found is not None else min(rows)
            job.header_row[table] = first
            names = texts.get(first, {})
            values: dict[int, list[str]] = {}
            schema: dict[int, str | None] = {}
            for r, row in rows.items():
                if r <= first:
                    continue
                for c, unit in row.items():
                    job.listed.add(unit.unit_id)
                    values.setdefault(c, []).append(unit.text)
                    if unit.column_category:
                        schema[c] = unit.column_category
            job.header[table] = [names.get(c, "") for c in range(max([*names, *values], default=-1) + 1)]
            below = [row for r, row in texts.items() if r > first]
            for col, plan in plan_columns(job.header[table], values, schema, below).items():
                job.plans[(table, col)] = plan

    @staticmethod
    def _plan_cell_tables(job: _Job, doc: CanonicalDocument) -> None:
        """Tables in Word files and tables found on PDF pages (D-45). A table with a header row
        gets one plan per column, as a sheet does. A table without one whose first column holds
        labels ("MRN", "Weight") is read row by row: each label plans the cells to its right."""
        tables: dict[tuple, dict[int, dict[int, ContentUnit]]] = {}
        for unit in doc.units:
            loc = unit.locator
            if loc.kind in _TABLE_CELLS or not _in_table(unit):
                continue
            key = (loc.kind, loc.part, loc.page, loc.table)
            tables.setdefault(key, {}).setdefault(loc.row, {})[loc.col] = unit
        for rows in tables.values():
            texts = {r: {c: u.text for c, u in row.items()} for r, row in rows.items()}
            beside = label_columns(texts)
            header = None if beside else find_header_row(texts)
            if header is not None:
                names = texts[header]
                values = column_texts(texts, header)
                below = [row for r, row in texts.items() if r > header]
                plans = plan_columns([names.get(c, "") for c in range(len(values))], values, {}, below)
                for r, row in rows.items():
                    for c, unit in row.items():
                        if r == header:
                            if known_header(unit.text) or _label_text(unit.text):
                                job.labels.add(unit.unit_id)
                        elif r > header:
                            job.listed.add(unit.unit_id)
                            if plans.get(c) is not None:
                                job.cell_plans[unit.unit_id] = plans[c]
                continue
            _plan_row_labels(job, rows, beside)

    def _column_label(self, job: _Job, unit) -> bool:
        """A column or row name that is left as written: a cell of the header row of a CSV file or
        sheet that reads as a label, or a known label in a Word or PDF table."""
        if unit.unit_id in job.labels:
            return True
        loc = unit.locator
        if loc.kind not in _TABLE_CELLS:
            return False
        key = _column(loc)
        first = job.header_row.get(key[0], 0) if key else 0
        return loc.row == first and (_label_text(unit.text) or (label_like(unit.text) and known_header(unit.text)))

    def _confirm_skips(self, job: _Job) -> dict[str, tuple]:
        """An operational column (status, payer, bucket) is skipped only while every one of its
        values is a label. Each distinct value is detected once, like any cell; it is a label when
        it has at most six words, no title before a name, nothing the pattern rules report, and no
        name the models report. The models' other answers are not used here: they read aging
        buckets as ages and ZIP codes ("120+", "91-120") and payer names as hospitals. A model name
        hit that is exactly a known payer ("Molina") is the payer. One value that is not a label
        puts the whole column back to detection (D-27, D-31). Returns the detections made, so the
        cells are not detected twice."""
        detected: dict[str, tuple] = {}
        operational = {col: sorted(plan.values) for col, plan in job.plans.items()
                       if plan.action == SKIP and plan.shape == "values"}
        with self._deid.sharing(value for values in operational.values() for value in values):
            for col, values in operational.items():
                for value in values:
                    if len(value.split()) > 6 or _TITLE.search(value):
                        labels = False
                    else:
                        try:
                            if value not in detected:
                                detected[value] = self._deid.detect_with_review(value)
                        except Exception:       # noqa: BLE001 - the cell loop detects it again and fails closed
                            labels = False
                        else:
                            labels = _is_label(value, *detected[value])
                    if not labels:
                        job.plans[col] = replace(job.plans[col], action=SCAN, reason="operational_field_with_identifier", shape=None,
                                                 values=frozenset())
                        break
        return detected

    @staticmethod
    def _plan(job: _Job, unit) -> ColumnPlan | None:
        if unit.unit_id in job.cell_plans:
            return job.cell_plans[unit.unit_id]
        key = _column(unit.locator)
        if not job.plans or key is None or unit.hidden or (unit.locator.row or 0) <= job.header_row.get(key[0], 0):
            return None
        return job.plans.get(key)

    def left_as_written(self, job_id: str) -> list[str]:
        """Column names and clinical measurements a table plan left as written (D-45), longest
        first. The download re-scan permits them where they appear whole. In memory only."""
        job = self._jobs.get(job_id)
        return sorted(job.left, key=len, reverse=True) if job is not None else []

    def column_plans(self, job_id: str) -> list[dict]:
        """The decision for each column, for the report and the decision log (no cell values). A
        workbook's columns also name their sheet (0-based)."""
        job = self._job(job_id)
        out = []
        for (table, c), p in sorted(job.plans.items()):
            names = job.header.get(table, [])
            row = {"column": c, "header": names[c] if c < len(names) else "", "action": p.action,
                   "reason": p.reason, "category": p.category}
            out.append({"sheet": table, **row} if len(job.header) > 1 or table else row)
        return out

    @_all_or_nothing
    def apply_decision(self, result: DocumentResult, finding_id: str, action: str,
                       scope: str = "one") -> DocumentResult:
        """
        Decides one item, or with scope "same" every item of its group still to check (D-53).

        Args:
            result (DocumentResult): The job's current result.
            finding_id (str): The item the reviewer decided.
            action (str): "remove", "keep", "undo" or "reopen".
            scope (str): "one", or "same" for the item's group. "reopen" with "same" takes back
                what the last group decision on this item changed, and "undo" with "same" every
                item the reviewer added in the same step (contract 0.14.0).

        Returns:
            DocumentResult: The new result; the file is worked out again once.

        Raises:
            ValueError: For an unknown action, scope or item, or an item that cannot be decided.
        """
        job = self._job(result.job_id)
        if action not in ("remove", "keep", "undo", "reopen"):
            raise ValueError("action must be 'remove', 'keep', 'undo' or 'reopen'")
        if scope not in ("one", "same"):
            raise ValueError("scope must be 'one' or 'same'")
        findings = copy.deepcopy(result.findings)
        finding = next((f for f in findings if f.finding_id == finding_id), None)
        if finding is None or finding_id not in job.spans:
            raise ValueError(f"unknown finding {finding_id!r}")
        if action == "undo":
            step = set(job.steps.get(finding_id, ())) if scope == "same" else {finding_id}
            return self._undo(job, result, findings, [f for f in findings if f.finding_id in step | {finding_id}
                                                      and (f is finding or f.status == "added_by_user")])
        if action == "reopen":
            if scope == "same" and finding_id in job.group_last:
                return self._reopen_group(job, result, findings, job.group_last.pop(finding_id))
            return self._reopen(job, result, findings, finding)
        if finding.status not in _DECIDABLE:
            raise ValueError("only replaced words and review items can be hidden or shown")
        targets = groups.still_open(findings, finding) if scope == "same" else [finding]
        status = "removed_by_user" if action == "remove" else "kept_by_user"
        if scope == "same":
            job.group_last[finding_id] = [(f.finding_id, f.status) for f in targets]
        for f in targets:
            f.status = status
        return self._decided(job, result, findings, targets)

    def _reopen_group(self, job: _Job, result: DocumentResult, findings: list[Finding],
                      before: list[tuple[str, str]]) -> DocumentResult:
        """
        Gives each item of a group decision back the state it had before it (D-53).

        Args:
            job (_Job): The job.
            result (DocumentResult): The job's current result.
            findings (list[Finding]): A copy of its findings, changed in place.
            before (list[tuple[str, str]]): (finding_id, status before) of each item changed.

        Returns:
            DocumentResult: The new result.
        """
        by_id = {f.finding_id: f for f in findings}
        targets = [by_id[fid] for fid, _ in before if fid in by_id]
        for fid, status in before:
            if fid in by_id:
                by_id[fid].status = status
        return self._decided(job, result, findings, targets)

    def _decided(self, job: _Job, result: DocumentResult, findings: list[Finding],
                 targets: list[Finding]) -> DocumentResult:
        """Works out again the units of the items whose state changed, once for all of them."""
        redacted = dict(result.redacted_units)
        changed = list(dict.fromkeys(f.unit_id for f in targets))
        if any(f.category in NAME_TYPES for f in targets) and self._link_names(job, findings):
            changed = list(job.units)       # linked to a full name, or the name was propagated
        self._refresh(job, result.job_id, findings, changed, redacted)
        return self._result(job, result.job_id, findings, redacted)

    def _reopen(self, job: _Job, result: DocumentResult, findings: list[Finding], finding: Finding) -> DocumentResult:
        """Return a decided item to the type and state the check gave it (contract 0.8.0, D-46)."""
        category, status = job.first.get(finding.finding_id, (finding.category, finding.status))
        if status == "added_by_user" or finding.category == "WORDING":
            raise ValueError("an item the reviewer added is taken back with undo")
        old = finding.category
        finding.category, finding.status = category, status
        finding.safe_harbor_ref = CATEGORIES[category]
        return self._changed(job, result, findings, finding, old)

    def _changed(self, job: _Job, result: DocumentResult, findings: list[Finding], finding: Finding,
                 old_category: str) -> DocumentResult:
        """Work the file out again after an item's type or state changed."""
        if old_category != finding.category:
            job.canonical.pop(finding.finding_id, None)     # a full name belongs to a name type
        redacted = dict(result.redacted_units)
        names = old_category in NAME_TYPES or finding.category in NAME_TYPES
        ages = "AGE" in (old_category, finding.category)
        changed = [finding.unit_id]
        if (names and self._link_names(job, findings)) or ages:
            changed = list(job.units)
        self._refresh(job, result.job_id, findings, changed, redacted)
        return self._result(job, result.job_id, findings, redacted)

    @_all_or_nothing
    def retype_finding(self, result: DocumentResult, finding_id: str, category: str) -> DocumentResult:
        """Give an item another type (contract 0.8.0, D-46): it gets the code of that type and is
        replaced; it counts as decided by the reviewer."""
        job = self._job(result.job_id)
        if category not in CATEGORIES or category == "WORDING":
            raise ValueError(f"unknown category {category!r}")
        findings = copy.deepcopy(result.findings)
        finding = next((f for f in findings if f.finding_id == finding_id), None)
        if finding is None or finding_id not in job.spans or finding.category == "WORDING":
            raise ValueError(f"unknown finding {finding_id!r}")
        old = finding.category
        finding.category, finding.safe_harbor_ref = category, CATEGORIES[category]
        if finding.status != "added_by_user":
            finding.status = "removed_by_user"
        return self._changed(job, result, findings, finding, old)

    def reword(self, doc: CanonicalDocument, result: DocumentResult, unit_id: str, start: int, end: int,
               text: str) -> DocumentResult:
        """The reviewer's own wording in place of characters start..end of a unit (contract 0.8.0,
        D-46). The span holds items whole or none; review items inside it are decided by the
        wording. The typed text is checked first: WordingRefused names what it contains."""
        return self.reword_many(doc, result, [(unit_id, start, end, text)])

    @_all_or_nothing
    def reword_many(self, doc: CanonicalDocument, result: DocumentResult, edits: list[tuple[str, int, int, str]],
                    checked: bool = True) -> DocumentResult:
        """Several wordings at once, each unit worked out again once. With `checked` False the texts
        were made by the engine from a fixed pattern (a coarsening, D-47) and are not checked. Earlier
        wording wholly inside a new span gives way to it."""
        job = self._job(result.job_id)
        findings = copy.deepcopy(result.findings)
        in_unit: dict[str, list[Finding]] = {}
        for f in findings:
            in_unit.setdefault(f.unit_id, []).append(f)
        seen: dict[str, str | None] = {}
        planned: list[tuple[str, int, int, str]] = []
        for unit_id, start, end, text in edits:
            u = job.units.get(unit_id)
            if u is None or u.failed:
                raise ValueError(f"unknown unit {unit_id!r}")
            if not 0 <= start < end <= len(u.places.written) or len(text) > 2000:
                raise ValueError("selection is outside the unit text")
            ns, ne = u.places.normalized(start, end)
            if ne <= ns:
                raise ValueError("selection contains no text")
            for f in in_unit.get(unit_id, ()):
                a, b = job.spans[f.finding_id]
                if a < ne and ns < b and not (ns <= a and b <= ne):
                    raise EditCutsItem("the wording cuts through an item")
            if checked:
                if text not in seen:
                    seen[text] = self._identifier_in(text)
                if seen[text] is not None:
                    raise WordingRefused(seen[text])
            planned.append((unit_id, ns, ne, text))
        made: list[Finding] = []
        gone: set[str] = set()
        for unit_id, ns, ne, text in planned:
            for f in in_unit.get(unit_id, ()):
                a, b = job.spans[f.finding_id]
                if ns <= a and b <= ne:
                    if f.category == "WORDING":
                        gone.add(f.finding_id)              # the new wording takes its place
                        job.wording.pop(f.finding_id, None)
                    elif f.status == "review":
                        f.status = "removed_by_user"        # the reviewer's words take its place
            edit = self._finding(job, unit_id, ns, ne, "WORDING", 1.0, ["reviewer"], "added_by_user")
            job.wording[edit.finding_id] = text
            made.append(edit)
        self._one_step(job, made)
        findings = [f for f in findings if f.finding_id not in gone] + made
        redacted = dict(result.redacted_units)
        self._refresh(job, result.job_id, findings, list(dict.fromkeys(f.unit_id for f in made)), redacted)
        return self._result(job, result.job_id, findings, redacted)

    def _identifier_in(self, text: str) -> str | None:
        """The type of the first identifier in text the reviewer typed, or None."""
        if not any(ch.isalnum() for ch in text):
            return None
        spans, review = self._deid.detect_with_review(text)
        hits = [s.entity for s in spans] + [r["entity"] for r in review if r.get("kind") != "detector_error"]
        hits += [h["entity"] for h in self._deid.residual(text, [])]
        if any(r.get("kind") == "detector_error" for r in review):
            return "ID"                             # fail closed: typed text that cannot be checked is refused
        for entity in hits:
            if entity in CATEGORIES and entity not in SAFE_HARBOR_PERMITTED and entity != "AGE":
                return entity
        return None

    def _undo(self, job: _Job, result: DocumentResult, findings: list[Finding],
              targets: list[Finding]) -> DocumentResult:
        """Take back items the reviewer added (contract 0.3.0). For a name, the other mentions that
        only that name found ("propagation") go with it; the rest of the file is worked out again,
        as a name or an age over 89 can change every unit."""
        if not targets or any(f.status != "added_by_user" for f in targets):
            raise ValueError("only items the reviewer added can be taken back")
        gone = {f.finding_id for f in targets}
        named = any(f.category in NAME_TYPES for f in targets)
        before = self._known_names(job, findings) if named else None
        findings[:] = [f for f in findings if f.finding_id not in gone]
        for finding_id in gone:
            job.wording.pop(finding_id, None)
            job.steps.pop(finding_id, None)
        if before is not None:
            after = self._known_names(job, findings)

            def found_by_them(f: Finding) -> bool:
                """Known by the names taken back alone. One known by neither was found by a name the reviewer has decided since."""
                value = self._value(job, f)
                return before.owner(f.category, value) is not None and after.owner(f.category, value) is None

            findings[:] = [f for f in findings if "propagation" not in f.detectors or not found_by_them(f)]
            self._link_names(job, findings)
        redacted = dict(result.redacted_units)
        self._refresh(job, result.job_id, findings, list(job.units), redacted)
        return self._result(job, result.job_id, findings, redacted)

    def _known_names(self, job: _Job, findings: list[Finding]) -> NameIndex:
        """The names these findings replace, without those found only because the file names somebody so."""
        names = self._named(job, findings)
        return self._names(job, [names[f.finding_id] for f in findings if f.status in _LINKABLE and f.category in NAME_TYPES
                                 and self._of_its_own(f, names)])

    def add_finding(self, doc: CanonicalDocument, result: DocumentResult, unit_id: str,
                    start: int, end: int, category: str) -> DocumentResult:
        """Mark text the check missed (R2.7), in one place."""
        return self.add_findings(doc, result, [(unit_id, start, end)], category)

    @_all_or_nothing
    def add_findings(self, doc: CanonicalDocument, result: DocumentResult, places: list[tuple[str, int, int]],
                     category: str) -> DocumentResult:
        """
        Marks text the check missed in one or many places, and works the file out again once
        (contract 0.14.0, D-56: one pass for each place took minutes on a sheet of a thousand rows).

        Args:
            doc (CanonicalDocument): The document.
            result (DocumentResult): The job's current result.
            places (list[tuple[str, int, int]]): (unit_id, start, end) in the unit's own text.
            category (str): The type of the marked text.

        Returns:
            DocumentResult: The new result. The items are one step: `apply_decision` with "undo" and
            scope "same" takes them back together.

        Raises:
            ValueError: For an unknown type, no place, or a place without text; nothing is marked.
        """
        job = self._job(result.job_id)
        if category not in CATEGORIES:
            raise ValueError(f"unknown category {category!r}")
        if not places:
            raise ValueError("nothing to mark")
        findings = copy.deepcopy(result.findings)
        by_unit = self._by_unit(findings)
        spans = [self._whole_items(job, by_unit, *self._selection(job, *place)) for place in places]
        age_before = self._age_over_89(job, findings)
        added = [self._finding(job, unit_id, start, end, category, 1.0, ["reviewer"], "added_by_user")
                 for unit_id, start, end in spans]
        findings += added
        self._one_step(job, added)
        changed = list(dict.fromkeys(f.unit_id for f in added))
        if self._age_over_89(job, findings) != age_before:
            changed = list(job.units)
        if category in NAME_TYPES and self._link_names(job, findings):
            changed = list(job.units)       # the name was propagated to, or relinked in, other units
        redacted = dict(result.redacted_units)
        self._refresh(job, result.job_id, findings, changed, redacted)
        return self._result(job, result.job_id, findings, redacted)

    @staticmethod
    def _selection(job: _Job, unit_id: str, start: int, end: int) -> tuple[str, int, int]:
        """A place the reviewer selected, in the offsets of the unit's normalized text. Raises
        ValueError for an unknown unit, or a selection outside it or without a letter or digit."""
        u = job.units.get(unit_id)
        if u is None or u.failed:
            raise ValueError(f"unknown unit {unit_id!r}")
        if not 0 <= start < end <= len(u.places.written):
            raise ValueError("selection is outside the unit text")
        ns, ne = u.places.normalized(start, end)
        if ne <= ns or not any(ch.isalnum() for ch in u.text[ns:ne]):
            raise ValueError("selection contains no text")
        return unit_id, ns, ne

    @staticmethod
    def _whole_items(job: _Job, by_unit: dict[str, list[Finding]], unit_id: str, start: int, end: int) -> tuple[str, int, int]:
        """A mark that cuts through an item takes it whole, as a change of the wording does: two items that overlap would
        each be written, and the screen shows one."""
        for a, b in sorted(job.spans[f.finding_id] for f in by_unit.get(unit_id, ())):
            if a < end and start < b:
                start, end = min(start, a), max(end, b)
        return unit_id, start, end

    @staticmethod
    def _one_step(job: _Job, added: list[Finding]) -> None:
        """Items the reviewer added together, so one Undo takes them back together (D-56)."""
        step = tuple(f.finding_id for f in added)
        job.steps.update(dict.fromkeys(step, step))

    def warm_up(self) -> None:
        """Load every detector and the second check once on a fixed synthetic sentence, so the first
        file does not wait for the models (launcher start-up, R1.2). Issues no code and keeps nothing."""
        text = "Synthetic warm-up note: Jane Roe, seen 01/02/2020 at Springfield General Hospital."
        self._deid.detect_with_review(text)
        self._deid.residual(text, [])

    def rescan_export(self, data: bytes, result: DocumentResult | None = None,
                      table: int | None = None, permit_approved: bool = True) -> list[Finding]:
        """Final scan of the written download (R5.4). With `result`, text the reviewer kept is
        permitted where it appears whole (D-25), and a CSV export, or one sheet of a workbook read
        back as CSV (`table`), is checked cell by cell under that job's column plans (D-27).
        Everything else that is found blocks the save. With `permit_approved` (D-51), words of the
        approved version are not reported either; the service asks for them unpermitted so that
        it can turn them into review items (`review_export_hits`)."""
        job_id = result.job_id if result is not None else None
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("export is not valid UTF-8") from exc
        text, _, places = normalize_text(text)
        protected = [m.span() for m in _PLACEHOLDER.finditer(text)]
        left = self.left_as_written(job_id) if job_id else []
        kept = self._kept_values(result)
        for value in kept + [v for v in left if measure_like(v) or known_header(v)]:
            pattern = re.compile(r"(?<![\w])" + re.escape(value) + r"(?![\w])")
            protected.extend(m.span() for m in pattern.finditer(text))
        if result is not None:
            protected.extend(_codes_a_letter_off(text, result))
        protected.sort()
        findings: list[Finding] = []
        taken: list[tuple[int, int]] = []
        this_year = date.today().year
        job = self._jobs.get(job_id) if job_id else None
        if job is not None and table is None and job.table_source and set(job.header) == {0}:
            table = 0                               # a CSV download of a CSV file
        hits = (self._rescan_csv(job, text, protected, table, frozenset(kept), places) if job is not None and table is not None
                else self._deid.residual(text, protected))
        approved = self._approved_text(job, result) if permit_approved else ""
        for hit in hits:
            span = (hit["start"], hit["end"])
            if _subtract(span, taken) != [span]:
                continue                            # same text reported by a second recognizer
            if approved and _in_approved(text[span[0]:span[1]], approved):
                continue                            # words of the approved version in a new context (D-51)
            if _permitted_year(text[span[0]:span[1]], this_year):
                continue                            # a year left by the date rule (dates to year)
            if _permitted_generalized(text, *span):
                continue                            # "087**" or "90+" left by the ZIP and age rules
            taken = sorted(taken + [span])
            findings.append(Finding(f"export-f{len(findings):03d}", "export", *places.original(*span), hit["entity"],
                                    float(hit["score"]), [hit["engine"]], "review", f"[{hit['entity']}]", review_reason="verifier"))
        return findings

    @staticmethod
    def _approved_text(job: "_Job | None", result: DocumentResult | None) -> str:
        """The version to share the reviewer approved, one line per visible unit, spaces collapsed.

        D-51: the download is this text laid out again. A word of it that a detector reads
        differently beside new neighbours (a code where a city was, a joined line) was seen and
        attested by the reviewer; only text that is not in it is a leak. Hidden and failed units
        are left out, so their text never counts as approved. In memory only."""
        if job is None or result is None:
            return ""
        lines = []
        for uid, text in result.redacted_units.items():
            unit = job.units.get(uid)
            if unit is None or unit.hidden or unit.failed:
                continue
            lines.append(_collapse(normalize_text(text)[0]))
        return "\n".join(lines)

    def in_approved_version(self, value: str, result: DocumentResult | None) -> bool:
        """Whether these words appear whole in the version the reviewer approved (D-51)."""
        approved = self._approved_text(self._jobs.get(result.job_id) if result else None, result)
        return bool(approved) and _in_approved(normalize_text(value)[0], approved)

    @_all_or_nothing
    def review_export_hits(self, doc: CanonicalDocument, result: DocumentResult,
                           hits: list[tuple[str, Finding]]) -> DocumentResult:
        """Give a new R5.4 hit a normal review item when it matches unchanged source text.

        Export positions belong to a different document. Only match whole, literal values in
        visible text outside existing decisions. Never treat an unmatched hit as permission to
        release the file. Bound the work for large or noisy OCR results.
        """
        job = self._job(result.job_id)
        candidates = {}
        for value, hit in hits:
            # D-51: the download can join lines and space words differently; a value that runs over
            # a line break is also looked for line by line.
            value = normalize_text(value)[0]
            for piece in [value] + (value.splitlines() if "\n" in value or "\r" in value else []):
                piece = _collapse(piece).strip(_EDGE)
                if 0 < len(piece) <= 200 and sum(c.isalnum() for c in piece) >= 2 \
                        and not _PLACEHOLDER.search(piece):
                    candidates.setdefault(piece, hit)
            if len(candidates) >= 64:
                break
        if not candidates:
            return result
        choices = "|".join(r"\s+".join(re.escape(w) for w in v.split(" "))
                           for v in sorted(candidates, key=len, reverse=True))
        pattern = re.compile(r"(?<!\w)(?:" + choices + r")(?!\w)")
        findings = copy.deepcopy(result.findings)
        by_unit = self._by_unit(findings)
        added, asked = [], []
        for unit in doc.units:
            uid = unit.unit_id
            if unit.hidden or job.units[uid].failed:
                continue
            source = job.units[uid].text
            mine = [(job.spans[f.finding_id], f) for f in by_unit.get(uid, ())]
            taken = sorted(span for span, _ in mine)
            shown = _collapse(normalize_text(result.redacted_units[uid])[0])
            for m in pattern.finditer(source):
                words = _collapse(m.group())
                if not _in_approved(words, shown):
                    continue                        # not visible in the version to share
                hit = candidates[words]
                if _subtract(m.span(), taken) == [m.span()]:
                    added.append(self._finding(job, uid, *m.span(), hit.category, hit.score, hit.detectors,
                                               "review", "download_check"))
                    taken = sorted(taken + [m.span()])
                    continue
                # An item the engine left as written (a state, a year) that the download reads as
                # another type: the reviewer decides it now. Decisions of the reviewer stand.
                inside = [f for (a, b), f in mine if a < m.end() and m.start() < b]
                if len(inside) == 1 and inside[0].status == "auto" and inside[0] not in asked \
                        and inside[0].category in CATEGORIES and hit.category in CATEGORIES:
                    a, b = job.spans[inside[0].finding_id]
                    if a <= m.start() and m.end() <= b and _in_approved(_collapse(source[a:b]), shown):
                        f = inside[0]
                        f.category, f.safe_harbor_ref = hit.category, CATEGORIES[hit.category]
                        f.status, f.review_reason = "review", "download_check"
                        asked.append(f)
                if len(added) + len(asked) >= 100:
                    break
            if len(added) + len(asked) >= 100:
                break
        if not added and not asked:
            return result
        findings += added
        redacted = dict(result.redacted_units)
        units = list(dict.fromkeys(f.unit_id for f in added + asked))
        self._refresh(job, result.job_id, findings, units, redacted)
        return self._result(job, result.job_id, findings, redacted)

    def _kept_values(self, result: DocumentResult | None) -> list[str]:
        """Normalized text of every item the reviewer kept, longest first. In memory only."""
        if result is None:
            return []
        job = self._jobs.get(result.job_id)
        if job is None:
            return []
        values = set()
        for f in result.findings:
            if f.status == "kept_by_user" and f.finding_id in job.spans and f.unit_id in job.units:
                start, end = job.spans[f.finding_id]
                value = job.units[f.unit_id].text[start:end].strip()
                if any(ch.isalnum() for ch in value):
                    values.add(value)
        return sorted(values, key=len, reverse=True)

    def _rescan_csv(self, job: _Job, text: str, protected: list[tuple[int, int]], table: int, kept: frozenset[str],
                    places: Places) -> list[dict]:
        """Download re-scan of a CSV export, or of one sheet of a workbook read back as CSV, cell by
        cell. A cell of a skipped column is passed only while it keeps the profiled shape (a number,
        true/false, one of the column's values); any other cell, and every cell of a scanned column,
        is checked as before. Identical cells are checked once, and a cell that reads exactly as the second
        check read it, with the same ranges protected, keeps that answer (`job.verified`, D-55, D-58). What the first
        check replaced or asked about for its place alone ("11-02" under "Started") is reported here for its place too,
        unless the reviewer `kept` it (F-15).
        Offsets are those of the text."""
        # The cells are where the file's own commas and quotes are: “ and ， are signs inside a cell.
        rows = split_csv_cells("".join(c if c.isalnum() or c == "\n" else places.written[at]
                                       for c, at in zip(text, places.starts, strict=True)))
        if table in job.side:
            return self._rescan_side(job, text, rows, protected, table, kept)
        first = job.header_row.get(table, 0)
        header = [text[a:b] for a, b in rows[first]] if len(rows) > first else []
        planned = job.header.get(table, [])
        # Rows keep their own width, so the header may be shorter than the widest row; the columns
        # it leaves out have no name in the source either.
        if not rows or header != planned[:len(header)] or any(planned[len(header):]):
            return list(self._deid.residual(text, protected))    # not the table we planned: check it all
        hits: list[dict] = []
        for r, row in enumerate(rows):
            for c, (start, end) in enumerate(row):
                cell = text[start:end]
                plan = job.plans.get((table, c)) if r > first else None
                if found := _by_place(plan, cell, start, kept):
                    hits.extend(found)
                    continue
                if plan is not None and plan.allows(cell):
                    continue
                if r == first and (_label_text(cell) or (label_like(cell) and known_header(cell))):
                    continue                        # a column name, as in the source header

                inside = [(a - start, b - start) for a, b in protected if start <= a and b <= end]
                if not _unprotected_text(cell, inside):
                    continue
                hits.extend({**h, "start": h["start"] + start, "end": h["end"] + start}
                            for h in self._second_check(job, cell, inside))
        return hits

    def _rescan_side(self, job: _Job, text: str, rows: list[list[tuple[int, int]]], protected: list[tuple[int, int]],
                     table: int, kept: frozenset[str]) -> list[dict]:
        """As `_rescan_csv`, for a sheet with its labels down the side: a label is a name of a row as in the source, and
        a measurement beside a clinical one keeps its shape; any other cell is checked."""
        beside, plans = job.side[table]
        hits: list[dict] = []
        for row in rows:
            plan = None
            filled = [(c, text[a:b]) for c, (a, b) in enumerate(row) if text[a:b].strip()]
            named = {c for (c, _), label in zip(filled, row_labels(filled, beside), strict=True) if label}
            for c, (start, end) in enumerate(row):
                cell = text[start:end]
                if c in named:
                    plan = plans.get(normalize_header(cell))
                    if known_header(cell):
                        continue
                if found := _by_place(plan, cell, start, kept):
                    hits.extend(found)
                    continue
                if plan is not None and plan.allows(cell):
                    continue
                inside = [(a - start, b - start) for a, b in protected if start <= a and b <= end]
                if _unprotected_text(cell, inside):
                    hits.extend({**h, "start": h["start"] + start, "end": h["end"] + start}
                                for h in self._second_check(job, cell, inside))
        return hits

    # -- job state ---------------------------------------------------------------------------
    def forget(self, job_id: str) -> None:
        """Drop the in-memory text of a job (job deleted or engine closing). With the last one go the
        name spellings compared for it (D-55), which no longer have a file to serve (invariant 4)."""
        self._jobs.pop(job_id, None)
        if not self._jobs:
            for compared in (names._edits, names._translit):
                compared.cache_clear()

    def _job(self, job_id: str) -> _Job:
        job = self._jobs.get(job_id)
        if job is None:
            raise ValueError(f"unknown job {job_id!r}")
        return job

    @staticmethod
    def _fail(job: _Job, unit: _Unit) -> None:
        job.blocks["detector_error"] = job.blocks.get("detector_error", 0) + 1
        unit.failed = True

    @staticmethod
    def _finding(job: _Job, unit_id: str, start: int, end: int, category: str, score: float,
                 detectors: list[str], status: str, reason: str | None = None) -> Finding:
        """New finding from normalized offsets; the public offsets refer to the original unit text."""
        finding_id = f"{unit_id}-f{job.counter:03d}"
        job.counter += 1
        job.spans[finding_id] = (start, end)
        words = " ".join(job.units[unit_id].text[start:end].split()).lower()
        if status in ("auto", "review") and words in job.never:
            status, reason = "kept_by_user", "clinic_list"      # the clinic's never-list (D-47), shown to the reviewer
            job.hits.add((job.never[words], "keep"))
        elif status == "review" and words in job.asked:
            status, reason = "kept_by_user", "remembered"       # shown as written in an earlier review (D-53)
            job.hits.add((job.asked[words], "keep"))
        if status == "kept_by_user":
            job.by_list[finding_id] = True
        job.first[finding_id] = (category, status)
        return Finding(finding_id, unit_id, *job.units[unit_id].places.original(start, end), category,
                       round(float(score), 3), detectors, status, "", review_reason=reason)

    # -- names (spec 9.2) ------------------------------------------------------------------------
    def _link_names(self, job: _Job, findings: list[Finding]) -> bool:
        """
        Link name variants across the whole document to one full name, and add findings for
        capitalized mentions of known name parts that no detector reported (deid/names.py).

        Args:
            job (_Job): The job.
            findings (list[Finding]): Its findings, changed in place.

        Returns:
            bool: True only when a finding's type, state, place or full name changed, or one was
            added. A pass can move a mention there and back (a relative's name that is also the
            patient's), which is no change: before D-55 that was reported as one, and every
            decision worked the whole file out twice.
        """
        before = self._name_state(job, findings)
        self._link_pass(job, findings)
        return self._name_state(job, findings) != before

    @staticmethod
    def _name_state(job: _Job, findings: list[Finding]) -> tuple:
        return tuple((f.finding_id, f.category, f.status, f.review_reason, job.spans.get(f.finding_id),
                      job.canonical.get(f.finding_id)) for f in findings)

    def _named(self, job: _Job, findings: list[Finding]) -> dict[str, Named]:
        """
        Every name of a file with what the text around it says about it (F-07).

        Args:
            job (_Job): The job.
            findings (list[Finding]): Its findings.

        Returns:
            dict[str, Named]: finding_id -> the name.
        """
        names, numbers = {}, []
        for f in findings:
            start, end = job.spans[f.finding_id]
            u = job.units[f.unit_id]
            text, line = u.text, u.first_line + bisect.bisect_left(u.breaks, start)
            if f.category in NAME_TYPES:
                place = self._place(job, f, start, end)
                listed = f.unit_id in job.listed and text[start:end].strip() == text.strip()
                names[f.finding_id] = (line, start, end, Named(
                    f.category, text[start:end], (u.order, start), listed, place.kin, place.own, place.alias, place.title))
            elif f.status != "kept_by_user" and (number := number_beside(f.category, text, start, end)):
                numbers.append((line, start, number))
        return with_numbers(names, numbers)

    @staticmethod
    def _place(job: _Job, f: Finding, start: int, end: int) -> Place:
        """What stands around a name; a cell of a column of relatives ("Husband") names one, a cell beside "Patient" the patient."""
        key = (f.unit_id, start, end)
        if key not in job.places:
            job.places[key] = place_of(job.units[f.unit_id].text, start, end)
        place = job.places[key]
        if "schema" in f.detectors and f.category == "PERSON" and not place.kin:
            return replace(place, kin=frozenset({"column"}))
        return replace(place, own=True) if "schema" in f.detectors and f.category == "PATIENT" else place

    @staticmethod
    def _clinical(job: _Job, unit_id: str, start: int, end: int) -> bool:
        """Whether the word after a name proves it to be a thing ("Parkinson's clinic"); the name alone proves nothing
        in a file that names a Dr. Parkinson."""
        if unit_id not in job.clinical:
            job.clinical[unit_id] = clinical_ranges(job.units[unit_id].text)
        return inside(job.clinical[unit_id], start, end + 1)

    @staticmethod
    def _of_its_own(f: Finding, names: dict[str, Named]) -> bool:
        """Whether a name says who is in the file. One found only because the file names somebody so does not, except in a
        relative's place: "her husband Anna" of a patient Anna."""
        return "propagation" not in f.detectors or bool(names[f.finding_id].kin)

    @staticmethod
    def _mention(job: _Job, f: Finding, name: Named, place: Place) -> str:
        """How a finding is looked up (`people.mention_of`). The patient's record number beside a name, and a reviewer
        who gave it the type Patient, say who it is like a label does."""
        mention = mention_of(f.category, place, name.value)
        said = f.category == "PATIENT" and (f.status == "added_by_user" or f.status == "removed_by_user"
                                            and job.first.get(f.finding_id, ("PATIENT",))[0] != "PATIENT")
        numbered = mention in ("PATIENT", "PERSON") and any(n.startswith(("mrn ", "dob ")) for n in name.numbers)
        return LABELLED if said or numbered else mention

    @staticmethod
    def _names(job: _Job, named: list[Named]) -> NameIndex:
        """
        The index of the people a file names, built again only when they changed (D-55).

        Args:
            job (_Job): The job; keeps the last index and the mentions it found.
            named (list[Named]): Each name the file replaces. A single word without a label, a title or a family word
                is nobody's name yet and makes no new index (D-58).

        Returns:
            NameIndex: The index.
        """
        key = tuple(n for n in named if n.kin or n.own or n.alias or n.title or len(name_key(n.value)) >= 2)
        if job.name_index is None or job.name_index[0] != key:
            job.name_index, job.mentions = (key, NameIndex.of(key)), {}
        return job.name_index[1]

    def _mentions(self, job: _Job, index: NameIndex, text: str) -> list[tuple[int, int, bool]]:
        """`index.mentions(text)`, kept for the job while the index is the same (D-55)."""
        found = job.mentions.get(text)
        if found is None:
            if len(job.mentions) >= self.cache.mentions_max:
                job.mentions.clear()
            found = job.mentions[text] = index.mentions(text)
        return found

    def _link_pass(self, job: _Job, findings: list[Finding]) -> None:
        """One linking pass; `_link_names` says whether it changed anything."""
        names = self._named(job, findings)
        for f in findings:                   # a name after "daughter", "husband", ... is a relative, after "Dr." a doctor
            if f.category not in NAME_TYPES:
                continue
            place = self._place(job, f, *job.spans[f.finding_id])
            if f.category == "PATIENT" and never_the_patient(place):
                f.category = "PERSON"
            elif place.doctor and f.status in ("auto", "review"):
                f.category = "DOCTOR"
            names[f.finding_id] = replace(names[f.finding_id], category=f.category)
        named = []
        for f in findings:                   # names the detectors found; linked mentions are not names of their own
            if f.status in _LINKABLE and f.category in NAME_TYPES and self._of_its_own(f, names):
                named.append((f, names[f.finding_id].value))
                if job.rewritten:
                    self._note_words(job, f, named[-1][1])
        # One person is named as the patient by a label ("Patient: ..."): any other name a model typed
        # as a patient is another person (QA-020).
        labelled = {name_key(value) for f, value in named if f.category == "PATIENT" and "rules" in f.detectors
                    and len(name_key(value)) >= 2}
        if len(labelled) == 1:
            probe = NameIndex()
            for f, value in named:
                if f.category == "PATIENT" and "rules" in f.detectors:
                    probe.add("PATIENT", value)
            for f, value in named:
                start, _ = job.spans[f.finding_id]
                if f.category == "PATIENT" and probe.owner("PATIENT", value) is None \
                        and not labelled_context(job.units[f.unit_id].text, start):
                    f.category = "PERSON"
                    names[f.finding_id] = replace(names[f.finding_id], category="PERSON")
        index = self._names(job, [names[f.finding_id] for f, _ in named])
        if index:
            self._link_to_names(job, findings, index, names)
        self._ask_again(job, findings, index)

    def _link_to_names(self, job: _Job, findings: list[Finding], index: NameIndex, names: dict[str, Named]) -> None:
        """Links every mention of a full name of the file to it, and adds the mentions no detector reported."""
        patients = index.patients()
        the_patient = next(iter(patients)) if len(patients) == 1 else None
        self._join_pieces(job, findings, index)
        for f in findings:
            start, end = job.spans[f.finding_id]
            text = job.units[f.unit_id].text
            value = text[start:end]
            if known_as_person(f.category, f.detectors, value, text, start, index):
                f.category = "PERSON"            # "MacDougall" read as a town after "Maeve MacDougall"
            if f.category not in NAME_TYPES:
                continue
            weak = (f.status == "review" and f.review_reason in ("low_confidence", "verifier")
                    and f.finding_id not in job.by_list and promotable(value, text, start))
            # A lower-case form of a whole name already found in this file ("grace liu", "g. liu") is the
            # same person: replaced like the capitalised form, not asked about (QA-018).
            lower = (f.status == "review" and f.review_reason == "lowercase_name" and written_like_a_name(value))
            if not (weak or lower or f.status in _LINKABLE):
                continue
            name = names.get(f.finding_id) or Named(f.category, value, (job.units[f.unit_id].order, start))
            place = self._place(job, f, start, end)
            mention = self._mention(job, f, name, place)
            key, unclear = index.who(mention, value, name.at, place.kin)
            if key is None and not unclear and not place.kin and initials_of(value):
                key = index.owner("PERSON", value)                # "DCO" guessed as a clinician: the patient's initials
            if key is None and the_patient and f.category != "DOCTOR" and place.alias:
                key = the_patient                                 # "prefers to be called Majo" (QA-005)
                weak = weak or (f.status == "review" and value[:1].isupper())
            if key is None:
                if job.canonical.pop(f.finding_id, None) is not None and f.category == "PATIENT":
                    f.category = "PERSON"                         # linked before the file named somebody else so
                if unclear and f.status == "auto":
                    f.category, f.status, f.review_reason = "PERSON", "review", "low_confidence"
                continue
            if weak or lower:                # a detector's low-confidence guess on a known name
                f.status, f.review_reason = "auto", None
                f.detectors = sorted(set(f.detectors) | {"propagation"})
            category, canonical = index.resolve(key, mention)
            if (f.category, job.canonical.get(f.finding_id)) != (category, canonical):
                f.category, job.canonical[f.finding_id] = category, canonical
        taken: dict[str, Covered] = {}
        for f in findings:
            taken.setdefault(f.unit_id, Covered()).add(*job.spans[f.finding_id])
        by_unit = self._by_unit(findings)
        for unit_id, u in job.units.items():
            if u.failed:
                continue
            for start, end, review_only in self._mentions(job, index, u.text):
                if unit_id in taken and taken[unit_id].overlaps(start, end):
                    if not review_only and self._one_item(job, findings, by_unit.get(unit_id, ()), start, end):
                        taken[unit_id].add(start, end)
                        continue
                    rest = self._rest(u.text, start, end, taken[unit_id])      # "Robert" of "Robert Heart" was found
                    if rest is None:
                        continue
                    start, end = rest
                elif len(u.text[start:end].split()) == 1:
                    wide = whole_mention(u.text, start, end, index)
                    start, end = wide if not (unit_id in taken and taken[unit_id].overlaps(*wide)) else (start, end)
                place = place_of(u.text, start, end)
                mention = mention_of("PERSON", place, u.text[start:end])
                key, unclear = index.who(mention, u.text[start:end], (u.order, start), place.kin)
                if key and len(name_key(index.resolve(key)[1])) == 1 and self._clinical(job, unit_id, start, end):
                    continue                  # "Parkinson's clinic" after "Dr. Parkinson": the disease
                category, canonical = index.resolve(key, mention) if key else ("PERSON", None)
                review_only = review_only or unclear
                f = self._finding(job, unit_id, start, end, category, 0.25 if review_only else 0.8,
                                  ["propagation"], "review" if review_only else "auto",
                                  "low_confidence" if review_only else None)
                if canonical:
                    job.canonical[f.finding_id] = canonical
                findings.append(f)
                taken.setdefault(unit_id, Covered()).add(start, end)
        self._join_over_a_line(job, findings)

    def _join_over_a_line(self, job: _Job, findings: list[Finding]) -> None:
        """A name whose line ends inside it ("Seen with Fatima" and "Al-Sayed today"), as in any typed letter, is one item."""
        for unit_id, mine in self._by_unit([f for f in findings if f.finding_id in job.canonical]).items():
            text = job.units[unit_id].text
            spans = sorted((*job.spans[f.finding_id], job.canonical[f.finding_id]) for f in mine)
            for (start, a, one), (b, end, other) in zip(spans, spans[1:]):
                if one == other and text[a:b].isspace() and text[a:b].count("\n") == 1:
                    self._one_item(job, findings, mine, start, end)

    @staticmethod
    def _one_item(job: _Job, findings: list[Finding], mine: list[Finding], start: int, end: int) -> bool:
        """
        Makes one item of a name of which the check found a piece or two ("Tomasz Van" of "Tomasz Van der Berg"). Each
        piece has the code of the whole name, so with an item for each, Restore names wrote the name twice.

        Args:
            job (_Job): The job.
            findings (list[Finding]): Its findings, changed in place.
            mine (list[Finding]): Those of the mention's unit.
            start (int): First character of the mention.
            end (int): The character after it.

        Returns:
            bool: False, with nothing changed, when a piece is no name, reaches out of the mention, was decided by the
            reviewer or belongs to somebody else.
        """
        text = job.units[mine[0].unit_id].text[start:end]
        pieces = [f for f in mine if f.finding_id in job.spans
                  and job.spans[f.finding_id][0] < end and start < job.spans[f.finding_id][1]]
        whose = {job.canonical.get(f.finding_id) for f in pieces} - {None}
        if (len(whose) != 1 or name_key(text) != name_key(next(iter(whose)))
                or any(f.status != "auto" or f.category not in NAME_TYPES for f in pieces)
                or any(a < start or b > end or (a, b) == (start, end) for a, b in (job.spans[f.finding_id] for f in pieces))):
            return False
        first, *others = sorted(pieces, key=lambda f: job.spans[f.finding_id])
        job.spans[first.finding_id] = (start, end)
        first.start, first.end = job.units[first.unit_id].places.original(start, end)
        job.canonical[first.finding_id] = next(iter(whose))
        for f in others:
            findings.remove(f)
            job.spans.pop(f.finding_id)
            job.canonical.pop(f.finding_id, None)
        return True

    @staticmethod
    def _rest(text: str, start: int, end: int, taken: Covered) -> tuple[int, int] | None:
        """The capitalised words of a mention that no item covers yet, from the first to the last; None when there are none.
        A word the text proves to be one is none of them: the second "MAY" of "MAY CHEN MAY NEED REPEAT LABS"."""
        free = [(start + m.start(), start + m.end()) for m in _NAME_WORD.finditer(text[start:end])
                if m.group()[:1].isupper() and not taken.overlaps(start + m.start(), start + m.end())
                and not another_meaning(text, start + m.start(), start + m.end())]
        if not free or taken.overlaps(free[0][0], free[-1][1]):
            return free[0] if free else None
        return free[0][0], free[-1][1]

    def _ask_again(self, job: _Job, findings: list[Finding], index: NameIndex) -> None:
        """A list of the clinic turns a question off, never for the name of this file's patient or of a relative: such an
        item is asked about, once; what the reviewer then decides stays (F-13). A clinician's name stays as listed."""
        for f in findings:
            if f.status == "kept_by_user" and job.by_list.get(f.finding_id) and (
                    f.category == "PATIENT" and "rules" in f.detectors
                    or index.names_a_patient(self._value(job, f))):
                f.status, f.review_reason = "review", "low_confidence"
                job.by_list[f.finding_id] = False
                job.first[f.finding_id] = (f.category, f.status)

    @staticmethod
    def _join_pieces(job: _Job, findings: list[Finding], index: NameIndex) -> bool:
        """Two items held for check that stand one space apart and together are a form of a name
        already found in this file ("m." and "gonzalez" in "Signed: m. gonzalez", which the second
        check reports as two user names) are one item: that person's name. The caller then links it
        like any other form of the name. Pieces that match no known person stay as they are."""
        changed = False
        held: dict[str, list[Finding]] = {}
        for f in findings:
            if f.status == "review" and f.review_reason in ("verifier", "low_confidence", "lowercase_name"):
                held.setdefault(f.unit_id, []).append(f)
        for unit_id, items in held.items():
            text = job.units[unit_id].text
            places = job.units[unit_id].places
            items.sort(key=lambda f: job.spans[f.finding_id])
            position = 0
            while position + 1 < len(items):
                first, second = items[position], items[position + 1]
                (a, b), (c, d) = job.spans[first.finding_id], job.spans[second.finding_id]
                joined = text[a:d]
                if text[b:c] != " " or not written_like_a_name(joined) or index.owner("PERSON", joined) is None:
                    position += 1
                    continue
                job.spans[first.finding_id] = (a, d)
                first.start, first.end = places.original(a, d)
                first.category = "PERSON"
                first.review_reason = "lowercase_name" if joined == joined.lower() else "low_confidence"
                first.detectors = sorted(set(first.detectors) | set(second.detectors))
                findings.remove(second)
                job.spans.pop(second.finding_id, None)
                job.canonical.pop(second.finding_id, None)
                items.pop(position + 1)
                changed = True
        return changed

    # -- replacement and verification ----------------------------------------------------------
    @staticmethod
    def _age_over_89(job: _Job, findings: list[Finding]) -> bool:
        for f in findings:
            if f.category == "AGE" and over_89(job.units[f.unit_id].text[slice(*job.spans[f.finding_id])]):
                return True
        return False

    def _refresh(self, job: _Job, job_id: str, findings: list[Finding], unit_ids: list[str],
                 redacted: dict[str, str]) -> None:
        age = self._age_over_89(job, findings)
        if len(job.verified) > self.cache.verified_max:  # kept for the job: only changed lines are checked (D-55)
            job.verified.clear()
        by_unit = self._by_unit(findings)
        with getattr(self.vault, "batch", nullcontext)():      # one transaction for every code, not one for each (D-58)
            written = {unit_id: self._render(job, job_id, unit_id, by_unit.get(unit_id, []), age) for unit_id in unit_ids}
        with self._deid.sharing(self._unchecked(job, written), check=True):
            for unit_id in unit_ids:
                redacted[unit_id] = self._refresh_unit(job, job_id, unit_id, findings, age, by_unit,
                                                       written.pop(unit_id))
                self._tick(job)
        job.progress = None                              # the last passes are short: no more progress
        if self._link_names(job, findings):              # the second check found a known name part
            by_unit = self._by_unit(findings)
            for unit_id in job.units:
                redacted[unit_id] = self._refresh_unit(job, job_id, unit_id, findings, age, by_unit)
        if self._age_over_89(job, findings) != age:      # verification found an age over 89
            by_unit = self._by_unit(findings)
            for unit_id in job.units:
                redacted[unit_id] = self._refresh_unit(job, job_id, unit_id, findings, True, by_unit)

    @staticmethod
    def _unchecked(job: _Job, written: dict[str, tuple]) -> list[str]:
        """The shared texts the second check has not read yet, of `_render` results by unit."""
        return [output for unit_id, (output, _, protected, _) in written.items() if unit_id not in job.skipped
                and (output, tuple(protected)) not in job.verified and _unprotected_text(output, protected)]

    @staticmethod
    def _by_unit(findings: list[Finding]) -> dict[str, list[Finding]]:
        out: dict[str, list[Finding]] = {}
        for f in findings:
            out.setdefault(f.unit_id, []).append(f)
        return out

    def _refresh_unit(self, job: _Job, job_id: str, unit_id: str, findings: list[Finding], age: bool,
                      by_unit: dict[str, list[Finding]] | None = None, written: tuple | None = None) -> str:
        """Replace, verify the output, hide anything verification finds, and repeat. `written` is what
        `_render` has just made of the unit, when the caller already has it."""
        if by_unit is None:
            by_unit = self._by_unit(findings)
        mine = by_unit.setdefault(unit_id, [])
        for round_no in range(_VERIFY_ROUNDS + 1):
            output, segments, protected, shared = written or self._render(job, job_id, unit_id, mine, age)
            written = None
            if round_no == _VERIFY_ROUNDS or unit_id in job.skipped:
                break
            before = [job.spans[f.finding_id] for f in mine]
            new = self._verify(job, unit_id, output, segments, protected, mine)
            if not new and before == [job.spans[f.finding_id] for f in mine]:
                break                               # nothing new and no town widened (D-40)
            findings.extend(new)
            mine.extend(new)
        return shared

    @staticmethod
    def _first(f: Finding, start: int, end: int) -> tuple:
        """Which of two items at one place is written, the other being inside it: the longer one, as on the screen (text.ts
        `segment`) and in the downloads (documents/_styled.py); of two alike the reviewer's wording (D-46), a kept one last."""
        return start, -end, f.category != "WORDING", f.status == "kept_by_user"

    def _render(self, job: _Job, job_id: str, unit_id: str, findings: list[Finding], age: bool):
        """Redacted text of one unit, in the plain form for the second check (with its segments and protected
        ranges), and as it is shared: what is not replaced as the file wrote it (F-03). Review items are shown as
        a category tag until decided, so a suspected identifier never appears in redacted text; kept items show
        the original text."""
        u = job.units[unit_id]
        if u.failed:
            return "", [], [], ""
        items = sorted((f for f in findings if f.unit_id == unit_id), key=lambda f: self._first(f, *job.spans[f.finding_id]))
        out, segments, protected, pieces = [], [], [], []
        cursor = pos = 0
        for f in items:
            start, end = job.spans[f.finding_id]
            start = max(start, cursor)
            if end <= start:
                f.replacement = ""              # inside an earlier finding
                continue
            out.append(u.text[cursor:start])
            pos += start - cursor
            value, kept = u.text[start:end], False
            if f.category == "WORDING":
                # Checked when it was typed; the download re-scan reads it like any other text.
                new, shield = job.wording.get(f.finding_id, ""), True
                f.replacement = new
            elif f.status == "kept_by_user":
                # The reviewer's Keep is final (D-25): the kept text is shown as it is and is not
                # scanned again, so the second check never sends it back to review.
                new, shield, kept, f.replacement = value, True, True, ""
            else:
                new, shield = f"[{f.category}]", True
                if f.status != "review":
                    try:
                        looked_up = self._looked_up(job, f, start, end) if f.category in TOKENIZED_CATEGORIES else value
                        rep = self._deid.transformer.replace(f.category, looked_up, job_id, age, job_id)
                        new, kept = rep.new_text, rep.action == "keep"
                        shield = not kept
                    except ValueError:
                        pass                    # no usable value for a token: keep the tag
                f.replacement = u.places.as_written(start, end) if kept else new
            out.append(new)
            pieces.append((start, end, None if kept else new))
            segments.append((pos, pos + len(new), start, end))
            if shield:
                protected.append((pos, pos + len(new)))
            pos += len(new)
            cursor = end
        out.append(u.text[cursor:])
        output = "".join(out)
        return output, segments, protected, output if u.text is u.places.written else u.places.rewrite(pieces)

    @staticmethod
    def _looked_up(job: _Job, f: Finding, start: int, end: int) -> str:
        """
        The value of an item as the vault gets it: as the file writes it, not in the plain form (F-03). So Restore
        names gives back what the file wrote, and a value an earlier version stored keeps its code.

        Args:
            job (_Job): The job; keeps the first writing of each value, so that all of them get one code.
            f (Finding): The item.
            start (int): Its first character in the plain form of its unit.
            end (int): The character after it.

        Returns:
            str: The value, or the full name of a linked name with each word as the file writes it.
        """
        full = job.canonical.get(f.finding_id)
        if full is not None:
            return _NAME_WORD.sub(lambda m: job.words.get(m.group(), m.group()), full) if job.words else full
        unit = job.units[f.unit_id]
        key = f.category, normalize_value(f.category, unit.text[start:end])
        if key not in job.values:
            job.values[key] = stored_form(unit.places.as_written(start, end))
        return job.values[key]

    @staticmethod
    def _note_words(job: _Job, f: Finding, value: str) -> None:
        """Keeps how the file first writes each word of a name that has more than one writing ("O'Brien", "Muñoz")."""
        places, (start, _) = job.units[f.unit_id].places, job.spans[f.finding_id]
        for m in _NAME_WORD.finditer(value):
            word = m.group()
            if word not in job.words and not (word.isascii() and word.isalnum()):
                job.words[word] = stored_form(places.as_written(start + m.start(), start + m.end()))

    def _verify(self, job: _Job, unit_id: str, output: str, segments, protected,
                findings: list[Finding]) -> list[Finding]:
        """Scan the redacted text; anything found outside existing findings becomes a review item.
        Replacements and kept text are protected, so a kept item stays kept (D-25)."""
        u = job.units[unit_id]
        if u.failed:
            return []

        def source(pos: int, is_end: bool) -> int:
            shift = 0
            for out_start, out_end, start, end in segments:
                if out_start <= pos < out_end and not (is_end and pos == out_start):
                    return end if is_end else start
                if out_end <= pos:
                    shift += (out_end - out_start) - (end - start)
            return pos - shift

        taken = sorted(job.spans[f.finding_id] for f in findings if f.unit_id == unit_id)
        new = []
        if not _unprotected_text(output, protected):
            return new                          # the whole cell is a code or tag: nothing left to check
        for hit in self._second_check(job, output, protected):
            if _permitted_generalized(output, hit["start"], hit["end"]):
                continue                        # same rule as the download re-scan ("MRN" before a code)
            span = (source(hit["start"], False), source(hit["end"], True))
            for start, end in _subtract(span, taken):
                start, end = _trim(u.text, start, end)
                if end <= start or not any(ch.isalnum() for ch in u.text[start:end]):
                    continue
                if self._widen_town(job, unit_id, findings, hit, start, end):
                    taken = sorted(job.spans[f.finding_id] for f in findings if f.unit_id == unit_id)
                    continue
                new.append(self._finding(job, unit_id, start, end, hit["entity"], hit["score"],
                                         [hit["engine"]], "review", "verifier"))
                taken = sorted(taken + [(start, end)])
        return new

    def _second_check(self, job: _Job, text: str, protected: list[tuple[int, int]]) -> list[dict]:
        """`residual` of a shared text, kept for the job by the text and its protected ranges (D-55)."""
        key = (text, tuple(protected))
        if key not in job.verified:
            if len(job.verified) >= self.cache.verified_max:
                job.verified.clear()
            job.verified[key] = list(self._deid.residual(text, protected))
        return job.verified[key]

    @staticmethod
    def _widen_town(job: _Job, unit_id: str, findings: list[Finding], hit: dict, start: int, end: int) -> bool:
        """A town the second check reports one word wider than the town already found ("North"
        next to "Kara" in "North Kara, WA") is one town: the town found grows, instead of a second
        code and a second review item (D-40). Only a town, only one space apart, and never a kept
        item: the reviewer's Keep is final (D-25)."""
        if hit["entity"] != "CITY":
            return False
        text = job.units[unit_id].text
        for f in findings:
            if f.unit_id != unit_id or f.category != "CITY" or f.status in ("kept_by_user", "review"):
                continue
            a, b = job.spans[f.finding_id]
            if text[end:a] == " " or text[b:start] == " ":
                a, b = min(a, start), max(b, end)
                job.spans[f.finding_id] = (a, b)
                f.start, f.end = job.units[unit_id].places.original(a, b)
                if hit["engine"] not in f.detectors:
                    f.detectors = [*f.detectors, hit["engine"]]
                return True
        return False

    # -- result ------------------------------------------------------------------------------
    @staticmethod
    def _value(job: _Job, f: Finding) -> str:
        """The text of an item, as the engine reads it (normalized)."""
        start, end = job.spans[f.finding_id]
        return job.units[f.unit_id].text[start:end]

    def _result(self, job: _Job, job_id: str, findings: list[Finding], redacted: dict[str, str]) -> DocumentResult:
        order = {unit_id: n for n, unit_id in enumerate(job.units)}
        findings.sort(key=lambda f: (order[f.unit_id], f.start, f.end))
        reasons: dict[str, int] = {}
        for f in findings:
            if f.status == "review":
                key = f.review_reason or "low_confidence"
                reasons[key] = reasons.get(key, 0) + 1
        reasons.update(job.blocks)
        values = {f.finding_id: job.canonical.get(f.finding_id) or self._value(job, f) for f in findings}
        groups.assign_groups(findings, values, (uid for uid, u in job.units.items() if u.hidden))
        gate = release_gate(reasons, job.blocks)
        models = model_records() if self.models is None else list(self.models)
        return DocumentResult(job_id, findings, redacted, gate.value, reasons, __version__, models)
