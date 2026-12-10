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
from dataclasses import dataclass, field
from datetime import date

from contracts import CATEGORIES, CanonicalDocument, Cancelled, ContentUnit, DocumentResult, Finding, WordingRefused
from contracts.tables import column_categories, find_header_row, known_header, label_like, measure_like

from . import __version__
from .columns import CLINICAL, SCAN, SKIP, WHOLE, ColumnPlan, header_plan, plan_columns, split_csv_cells
from .models import records as model_records
from .names import (
    NAME_TYPES,
    NameIndex,
    alias_context,
    initials_of,
    labelled_context,
    name_key,
    promotable,
    relative_context,
    written_like_a_name,
)
from .pipeline import DeidConfig, Deidentifier, _trim, normalize_text
from .recognizers import _STATE_ABBR
from . import risk
from .release import release_gate
from .taxonomy import CLINICAL_TERMS, PAYER_NAMES, RESTRICTED_ZIP3, SAFE_HARBOR_PERMITTED
from .vault import InMemoryTokenVault

_REVIEW_REASON = {"near_miss": "low_confidence", "lowercase_name": "lowercase_name"}
# The reviewer decides on review items and, since D-41, on automatic replacements too: the reviewer
# attests to the whole file, so a word replaced by mistake ("insurance", a pet's name) can be put back.
_DECIDABLE = ("auto", "review", "removed_by_user", "kept_by_user")
_LINKABLE = ("auto", "added_by_user", "removed_by_user")     # findings whose text is replaced
_PLACEHOLDER = re.compile(r"\[[A-Z_]+(?:-[0-9A-HJKMNP-TV-Z]{6})?\]")     # tag or token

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
    "bucket|category|flag|stage|queue|tier|source|financial|class|cpt|icd|modifier|place|pos|units|charge")
# The words may be joined by spaces, underscores or other separators ("Member ID", "member_id").
_COLUMN_LABEL = re.compile(rf"(?i)^\s*(?:(?:{_LABEL_WORDS})(?![a-z0-9])[\s_\-/#.:()]*)+$")
# A machine-style column name ("tebra_status_mixed", "lineCount"): never a person's name or code.
_MACHINE_LABEL = re.compile(r"^(?:[a-z][a-z0-9]*(?:_[a-z0-9]+)+|[a-z]+(?:[A-Z][a-z0-9]+)+)$")


def _label_text(text: str) -> bool:
    text = text.strip()
    return bool(text) and bool(_COLUMN_LABEL.match(text) or _MACHINE_LABEL.fullmatch(text))


_TABLE_CELLS = ("csv_cell", "xlsx_cell")      # a CSV file, or a sheet of a workbook (contract 0.3.0)


def _column(loc) -> tuple[int, int] | None:
    """(sheet, column) of a table cell; a CSV file is sheet 0."""
    if loc.kind not in _TABLE_CELLS or loc.col is None:
        return None
    return (loc.table or 0, loc.col)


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
_AGE = re.compile(r"\d{1,3}")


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
    index_map: list[int]         # normalized offset -> offset in the original unit text
    failed: bool = False         # detector error or timeout: nothing from this unit is released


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
    labels: set[str] = field(default_factory=set)               # unit ids of known column or row names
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
    progress: Callable[[int, int], bool] | None = None
    done: int = 0
    total: int = 0
    never: frozenset[str] = frozenset()                         # the clinic's never-list when checked (D-47)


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


def never_word_ok(text: str) -> bool:
    """A word or name for the never-list: some letters, no more than three digits, and not an
    email, a web address or a date."""
    words = " ".join(str(text).split())
    if not 2 <= len(words) <= 200 or not any(ch.isalpha() for ch in words):
        return False
    if "@" in words or "://" in words or words.lower().startswith("www.") or sum(ch.isdigit() for ch in words) > 3:
        return False
    return not re.search(r"\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}", words)


class EditCutsItem(ValueError):
    """Typed wording that would cut through an item (contract 0.8.0, D-46)."""


class ClinicPrivacyEngine:
    """Detection, transformation, verification and gate for one CanonicalDocument per job."""

    def __init__(self, vault=None, engines: tuple[str, ...] = ("rules", "gliner2"),
                 verify_engines: tuple[str, ...] = ("openmed",), threshold: float = 0.30,
                 timeout_s: float | None = 120.0, models: list[dict] | None = None):
        # timeout_s: per-document limit (R4.6). 120 s is provisional until the spec sets a value.
        self.vault = vault if vault is not None else InMemoryTokenVault()
        self.timeout_s = timeout_s
        self.threshold = threshold       # shown in the report's accuracy evidence (R6.3)
        self.models = models             # None: report the models verified and loaded in this process
        self._deid = Deidentifier(DeidConfig(
            engines=tuple(engines), mode="tokenize", threshold=threshold, secret="not-used-by-tokenize",
            verify_engines=tuple(verify_engines), vault=self.vault, allow_list=tuple(CLINICAL_TERMS)))
        self._jobs: dict[str, _Job] = {}
        self._always: list[tuple[re.Pattern, str]] = []      # the clinic's word lists (D-47)
        self._never: frozenset[str] = frozenset()

    # -- the clinic's word lists (contract 0.9.0, D-47) ---------------------------------------
    def set_word_lists(self, always: list[tuple[str, str]], never: list[str]) -> None:
        """Words always replaced (with their type) and words never replaced on their own, used for
        every file checked afterwards. A never-list word may not be a number, a date, an email or
        a web address. Raises ValueError for an entry that cannot be used."""
        patterns = []
        for text, category in always:
            words = " ".join(str(text).split())
            if category not in CATEGORIES or category == "WORDING" or len(words) < 2 or len(words) > 200 \
                    or not any(ch.isalnum() for ch in words):
                raise ValueError("an always-list entry needs a type and some text")
            body = r"\s+".join(re.escape(w) for w in words.split())
            patterns.append((re.compile(r"(?<![\w])" + body + r"(?![\w])", re.IGNORECASE), category))
        kept = set()
        for text in never:
            words = " ".join(str(text).split())
            if not never_word_ok(words):
                raise ValueError("a never-list entry must be a word or name, not a number, date or address")
            kept.add(words.lower())
        if kept & {" ".join(t.split()).lower() for t, _ in always}:
            raise ValueError("a word cannot be on both lists")
        self._always, self._never = patterns, frozenset(kept)

    def _from_lists(self, job: _Job, unit_id: str, findings: list[Finding]) -> None:
        """The always-list words in a unit that no item covers yet."""
        if not self._always:
            return
        u = job.units[unit_id]
        for pattern, category in self._always:
            for m in pattern.finditer(u.text):
                mine = [f for f in findings if f.unit_id == unit_id]
                touched = [f for f in mine if job.spans[f.finding_id][0] < m.end() and m.start() < job.spans[f.finding_id][1]]
                if any(not (m.start() <= job.spans[f.finding_id][0] and job.spans[f.finding_id][1] <= m.end())
                       for f in touched):
                    continue                    # a wider item already covers part of it
                for f in touched:               # the list's whole phrase and type take the place of a part found
                    findings.remove(f)
                findings.append(self._finding(job, unit_id, m.start(), m.end(), category, 1.0, ["clinic_list"], "auto"))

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
        for unit in doc.units:
            text, _, index_map = normalize_text(unit.text)
            job.units[unit.unit_id] = _Unit(text, index_map)
        job.progress, job.total = progress, 2 * len(doc.units)
        job.never = self._never
        self._jobs[doc.job_id] = job
        if progress is not None and progress(0, job.total) is False:
            raise Cancelled()
        unreadable = len(doc.unsupported) + len(doc.validate())
        if unreadable:
            job.blocks["unsupported_content"] = unreadable

        findings: list[Finding] = []
        deadline = None if self.timeout_s is None else time.monotonic() + self.timeout_s
        detected: dict[str, tuple] = {}             # identical cells are detected once
        if doc.source_type in ("csv", "xlsx"):
            job.table_source = True
            self._plan_columns(job, doc)
            detected = self._confirm_skips(job)
        self._plan_cell_tables(job, doc)
        for n, unit in enumerate(doc.units):
            if n:
                self._tick(job)                     # the unit before this one is done
            u = job.units[unit.unit_id]
            if deadline is not None and time.monotonic() >= deadline:
                job.blocks["timeout"] = 1
                u.failed = True
                continue
            category = unit.column_category
            plan = self._plan(job, unit)
            if plan is not None and plan.action == WHOLE and category is None:
                category = plan.category
            if category in CATEGORIES and category not in SAFE_HARBOR_PERMITTED:
                # Schema rule: the whole cell of a known identifier column is one finding.
                start, end = len(u.text) - len(u.text.lstrip()), len(u.text.rstrip())
                if end > start:
                    findings.append(self._finding(job, unit.unit_id, start, end, category, 1.0, ["schema"], "auto"))
                continue
            if plan is not None and plan.action == SKIP:
                job.skipped.add(unit.unit_id)
                continue
            if plan is not None and plan.action == CLINICAL and plan.allows(u.text):
                job.skipped.add(unit.unit_id)       # a measurement in a clinical column (D-45)
                job.left.add(u.text.strip())
                continue
            if self._column_label(job, unit):
                job.skipped.add(unit.unit_id)       # a column name: neither detected nor checked again
                if known_header(u.text):
                    job.left.add(u.text.strip())
                continue
            try:
                if u.text not in detected:
                    detected[u.text] = self._deid.detect_with_review(u.text)
                spans, review = detected[u.text]
            except Exception:                       # fail closed; the message may quote document text
                self._fail(job, u)
                continue
            if any(item["kind"] == "detector_error" for item in review):
                self._fail(job, u)
                continue
            for s in spans:
                findings.append(self._finding(job, unit.unit_id, s.start, s.end, s.entity, s.score,
                                              sorted(s.sources), "auto"))
            for item in review:
                findings.append(self._finding(job, unit.unit_id, item["start"], item["end"], item["entity"],
                                              item["score"], list(item["sources"]), "review",
                                              _REVIEW_REASON.get(item["kind"], "low_confidence")))
            self._from_lists(job, unit.unit_id, findings)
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
                    values.setdefault(c, []).append(unit.text)
                    if unit.column_category:
                        schema[c] = unit.column_category
            job.header[table] = [names.get(c, "") for c in range(max([*names, *values], default=-1) + 1)]
            for col, plan in plan_columns(job.header[table], values, schema).items():
                job.plans[(table, col)] = plan

    @staticmethod
    def _plan_cell_tables(job: _Job, doc: CanonicalDocument) -> None:
        """Tables in Word files and tables found on PDF pages (D-45). A table with a header row
        gets one plan per column, as a sheet does. A table without one whose first column holds
        labels ("MRN", "Weight") is read row by row: each label plans the cells to its right."""
        tables: dict[tuple, dict[int, dict[int, ContentUnit]]] = {}
        for unit in doc.units:
            loc = unit.locator
            if unit.hidden or loc.kind not in ("docx_part", "page_block") or None in (loc.table, loc.row, loc.col):
                continue
            key = (loc.kind, loc.part, loc.page, loc.table)
            tables.setdefault(key, {}).setdefault(loc.row, {})[loc.col] = unit
        for rows in tables.values():
            texts = {r: {c: u.text for c, u in row.items()} for r, row in rows.items()}
            header = find_header_row(texts)
            if header is not None:
                names = texts[header]
                width = max([c for row in rows.values() for c in row], default=-1) + 1
                values = {c: [t for r, row in texts.items() if r > header for cc, t in row.items() if cc == c]
                          for c in range(width)}
                plans = plan_columns([names.get(c, "") for c in range(width)], values, {})
                for r, row in rows.items():
                    for c, unit in row.items():
                        if r == header:
                            if known_header(unit.text) or _label_text(unit.text):
                                job.labels.add(unit.unit_id)
                        elif r > header and plans.get(c) is not None and plans[c].action != SCAN:
                            job.cell_plans[unit.unit_id] = plans[c]
                continue
            # label | value rows: the labels of one table decide together ("Name" beside "MRN" is a person)
            pairs = [(min(row), row) for row in rows.values() if len(row) >= 2]
            labels = [row[first].text for first, row in pairs]
            decided = column_categories(labels, {i: [u.text for c, u in row.items() if c != first]
                                                 for i, (first, row) in enumerate(pairs)})
            for i, (first, row) in enumerate(pairs):
                label = row[first].text
                if not (label_like(label) and (known_header(label) or _label_text(label) or decided.get(i))):
                    continue
                job.labels.add(row[first].unit_id)
                others = [u for c, u in row.items() if c != first]
                plan = header_plan(label, [u.text for u in others], decided.get(i))
                for unit in others if plan is not None else []:
                    job.cell_plans[unit.unit_id] = plan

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
        for col, plan in list(job.plans.items()):
            if plan.action != SKIP or plan.shape != "values":
                continue
            for value in sorted(plan.values):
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
                    job.plans[col] = ColumnPlan(SCAN, "operational_field_with_identifier")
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

    def apply_decision(self, result: DocumentResult, finding_id: str, action: str) -> DocumentResult:
        job = self._job(result.job_id)
        if action not in ("remove", "keep", "undo", "reopen"):
            raise ValueError("action must be 'remove', 'keep', 'undo' or 'reopen'")
        findings = copy.deepcopy(result.findings)
        finding = next((f for f in findings if f.finding_id == finding_id), None)
        if finding is None or finding_id not in job.spans:
            raise ValueError(f"unknown finding {finding_id!r}")
        if action == "undo":
            return self._undo(job, result, findings, finding)
        if action == "reopen":
            return self._reopen(job, result, findings, finding)
        if finding.status not in _DECIDABLE:
            raise ValueError("only replaced words and review items can be hidden or shown")
        finding.status = "removed_by_user" if action == "remove" else "kept_by_user"
        redacted = dict(result.redacted_units)
        changed = [finding.unit_id]
        if finding.category in NAME_TYPES and self._link_names(job, findings):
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

    def reword_many(self, doc: CanonicalDocument, result: DocumentResult, edits: list[tuple[str, int, int, str]],
                    checked: bool = True) -> DocumentResult:
        """Several wordings at once, each unit worked out again once. With `checked` False the texts
        were made by the engine from a fixed pattern (a coarsening, D-47) and are not checked. Earlier
        wording wholly inside a new span gives way to it."""
        job = self._job(result.job_id)
        findings = copy.deepcopy(result.findings)
        seen: dict[str, str | None] = {}
        planned: list[tuple[str, int, int, str]] = []
        for unit_id, start, end, text in edits:
            u = job.units.get(unit_id)
            if u is None or u.failed:
                raise ValueError(f"unknown unit {unit_id!r}")
            if not 0 <= start < end <= u.index_map[-1] or len(text) > 2000:
                raise ValueError("selection is outside the unit text")
            kept = u.index_map[:-1]
            ns, ne = bisect.bisect_left(kept, start), bisect.bisect_left(kept, end)
            if ne <= ns:
                raise ValueError("selection contains no text")
            for f in findings:
                if f.unit_id != unit_id:
                    continue
                a, b = job.spans[f.finding_id]
                if a < ne and ns < b and not (ns <= a and b <= ne):
                    raise EditCutsItem("the wording cuts through an item")
            if checked:
                if text not in seen:
                    seen[text] = self._identifier_in(text)
                if seen[text] is not None:
                    raise WordingRefused(seen[text])
            planned.append((unit_id, ns, ne, text))
        changed = []
        for unit_id, ns, ne, text in planned:
            for f in list(findings):
                if f.unit_id != unit_id:
                    continue
                a, b = job.spans[f.finding_id]
                if ns <= a and b <= ne:
                    if f.category == "WORDING":
                        findings.remove(f)                  # the new wording takes its place
                        job.wording.pop(f.finding_id, None)
                    elif f.status == "review":
                        f.status = "removed_by_user"        # the reviewer's words take its place
            edit = self._finding(job, unit_id, ns, ne, "WORDING", 1.0, ["reviewer"], "added_by_user")
            job.wording[edit.finding_id] = text
            findings.append(edit)
            changed.append(unit_id)
        redacted = dict(result.redacted_units)
        self._refresh(job, result.job_id, findings, list(dict.fromkeys(changed)), redacted)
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

    def _undo(self, job: _Job, result: DocumentResult, findings: list[Finding], finding: Finding) -> DocumentResult:
        """Take back an item the reviewer added (contract 0.3.0). For a name, the other mentions
        that only that name found ("propagation") go with it; the rest of the file is worked out
        again, as the name or an age over 89 can change every unit."""
        if finding.status != "added_by_user":
            raise ValueError("only items the reviewer added can be taken back")
        findings.remove(finding)
        job.wording.pop(finding.finding_id, None)
        if finding.category in NAME_TYPES:
            index = NameIndex()
            for f in findings:
                if f.status in _LINKABLE and "propagation" not in f.detectors:
                    start, end = job.spans[f.finding_id]
                    index.add(f.category, job.units[f.unit_id].text[start:end])

            def still_known(f: Finding) -> bool:
                start, end = job.spans[f.finding_id]
                return bool(index) and index.owner(f.category, job.units[f.unit_id].text[start:end]) is not None

            findings[:] = [f for f in findings if "propagation" not in f.detectors or still_known(f)]
            self._link_names(job, findings)
        redacted = dict(result.redacted_units)
        self._refresh(job, result.job_id, findings, list(job.units), redacted)
        return self._result(job, result.job_id, findings, redacted)

    def add_finding(self, doc: CanonicalDocument, result: DocumentResult, unit_id: str,
                    start: int, end: int, category: str) -> DocumentResult:
        job = self._job(result.job_id)
        if category not in CATEGORIES:
            raise ValueError(f"unknown category {category!r}")
        u = job.units.get(unit_id)
        if u is None or u.failed:
            raise ValueError(f"unknown unit {unit_id!r}")
        if not 0 <= start < end <= u.index_map[-1]:
            raise ValueError("selection is outside the unit text")
        kept = u.index_map[:-1]
        ns, ne = bisect.bisect_left(kept, start), bisect.bisect_left(kept, end)
        if ne <= ns or not any(ch.isalnum() for ch in u.text[ns:ne]):
            raise ValueError("selection contains no text")
        findings = copy.deepcopy(result.findings)
        age_before = self._age_over_89(job, findings)
        findings.append(self._finding(job, unit_id, ns, ne, category, 1.0, ["reviewer"], "added_by_user"))
        redacted = dict(result.redacted_units)
        changed = [unit_id] if self._age_over_89(job, findings) == age_before else list(job.units)
        if category in NAME_TYPES and self._link_names(job, findings):
            changed = list(job.units)       # the name was propagated to, or relinked in, other units
        self._refresh(job, result.job_id, findings, changed, redacted)
        return self._result(job, result.job_id, findings, redacted)

    def warm_up(self) -> None:
        """Load every detector and the second check once on a fixed synthetic sentence, so the first
        file does not wait for the models (launcher start-up, R1.2). Issues no code and keeps nothing."""
        text = "Synthetic warm-up note: Jane Roe, seen 01/02/2020 at Springfield General Hospital."
        self._deid.detect_with_review(text)
        self._deid.residual(text, [])

    def rescan_export(self, data: bytes, result: DocumentResult | None = None,
                      table: int | None = None) -> list[Finding]:
        """Final scan of the written download (R5.4). With `result`, text the reviewer kept is
        permitted where it appears whole (D-25), and a CSV export, or one sheet of a workbook read
        back as CSV (`table`), is checked cell by cell under that job's column plans (D-27).
        Everything else that is found blocks the save."""
        job_id = result.job_id if result is not None else None
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("export is not valid UTF-8") from exc
        text, _, index_map = normalize_text(text)
        protected = [m.span() for m in _PLACEHOLDER.finditer(text)]
        left = self.left_as_written(job_id) if job_id else []
        for value in self._kept_values(result) + [v for v in left if measure_like(v) or known_header(v)]:
            pattern = re.compile(r"(?<![\w])" + re.escape(value) + r"(?![\w])")
            protected.extend(m.span() for m in pattern.finditer(text))
        protected.sort()
        findings: list[Finding] = []
        taken: list[tuple[int, int]] = []
        this_year = date.today().year
        job = self._jobs.get(job_id) if job_id else None
        if job is not None and table is None and job.table_source and set(job.header) == {0}:
            table = 0                               # a CSV download of a CSV file
        hits = (self._rescan_csv(job, text, protected, table) if job is not None and table is not None
                else self._deid.residual(text, protected))
        for hit in hits:
            span = (hit["start"], hit["end"])
            if _subtract(span, taken) != [span]:
                continue                            # same text reported by a second recognizer
            if _permitted_year(text[span[0]:span[1]], this_year):
                continue                            # a year left by the date rule (dates to year)
            if _permitted_generalized(text, *span):
                continue                            # "087**" or "90+" left by the ZIP and age rules
            taken = sorted(taken + [span])
            findings.append(Finding(f"export-f{len(findings):03d}", "export", index_map[span[0]],
                                    index_map[span[1] - 1] + 1, hit["entity"], float(hit["score"]),
                                    [hit["engine"]], "review", f"[{hit['entity']}]", review_reason="verifier"))
        return findings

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
    def _rescan_csv(self, job: _Job, text: str, protected: list[tuple[int, int]], table: int) -> list[dict]:
        """Download re-scan of a CSV export, or of one sheet of a workbook read back as CSV, cell by
        cell. A cell of a skipped column is passed only while it keeps the profiled shape (a number,
        true/false, one of the column's values); any other cell, and every cell of a scanned column,
        is checked as before. Identical cells are checked once. Offsets are those of the text."""
        rows = split_csv_cells(text)
        first = job.header_row.get(table, 0)
        header = [text[a:b] for a, b in rows[first]] if len(rows) > first else []
        planned = job.header.get(table, [])
        # Rows keep their own width, so the header may be shorter than the widest row; the columns
        # it leaves out have no name in the source either.
        if not rows or header != planned[:len(header)] or any(planned[len(header):]):
            return list(self._deid.residual(text, protected))    # not the table we planned: check it all
        cache: dict[tuple, list[dict]] = {}
        hits: list[dict] = []
        for r, row in enumerate(rows):
            for c, (start, end) in enumerate(row):
                cell = text[start:end]
                plan = job.plans.get((table, c)) if r > first else None
                if plan is not None and plan.action in (SKIP, CLINICAL) and plan.allows(cell):
                    continue
                if r == first and (_label_text(cell) or (label_like(cell) and known_header(cell))):
                    continue                        # a column name, as in the source header

                inside = [(a - start, b - start) for a, b in protected if start <= a and b <= end]
                if not _unprotected_text(cell, inside):
                    continue
                key = (cell, tuple(inside))
                if key not in cache:
                    cache[key] = list(self._deid.residual(cell, inside))
                hits.extend({**h, "start": h["start"] + start, "end": h["end"] + start} for h in cache[key])
        return hits

    # -- job state ---------------------------------------------------------------------------
    def forget(self, job_id: str) -> None:
        """Drop the in-memory text of a job (job deleted or engine closing)."""
        self._jobs.pop(job_id, None)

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
        if status in ("auto", "review") and job.never and \
                " ".join(job.units[unit_id].text[start:end].split()).lower() in job.never:
            status, reason = "kept_by_user", "clinic_list"      # the clinic's never-list (D-47), shown to the reviewer
        job.first[finding_id] = (category, status)
        index_map = job.units[unit_id].index_map
        return Finding(finding_id, unit_id, index_map[start], index_map[end - 1] + 1, category,
                       round(float(score), 3), detectors, status, "", review_reason=reason)

    # -- names (spec 9.2) ------------------------------------------------------------------------
    def _link_names(self, job: _Job, findings: list[Finding]) -> bool:
        """Link name variants across the whole document to one full name, and add findings for
        capitalized mentions of known name parts that no detector reported (deid/names.py).
        Returns True when anything changed."""
        for f in findings:                   # a name after "daughter", "husband", ... is a relative
            if f.category == "PATIENT":
                start, _ = job.spans[f.finding_id]
                if relative_context(job.units[f.unit_id].text, start):
                    f.category = "PERSON"
        changed = False
        named = []
        for f in findings:                   # names the detectors found; linked mentions are not names of their own
            if f.status in _LINKABLE and f.category in NAME_TYPES and "propagation" not in f.detectors:
                start, end = job.spans[f.finding_id]
                named.append((f, job.units[f.unit_id].text[start:end]))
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
                    changed = True
        index = NameIndex()
        for f, value in sorted(named, key=lambda item: -len(name_key(item[1]))):   # the fullest form of a name first
            index.add(f.category, value)
        if not index:
            return changed
        patients = index.patients()
        the_patient = next(iter(patients)) if len(patients) == 1 else None
        changed = self._join_pieces(job, findings, index) or changed
        for f in findings:
            if f.category not in NAME_TYPES:
                continue
            start, end = job.spans[f.finding_id]
            text = job.units[f.unit_id].text
            value = text[start:end]
            weak = (f.status == "review" and f.review_reason in ("low_confidence", "verifier")
                    and promotable(value, text, start))
            # A lower-case form of a whole name already found in this file ("grace liu", "g. liu") is the
            # same person: replaced like the capitalised form, not asked about (QA-018).
            lower = (f.status == "review" and f.review_reason == "lowercase_name" and written_like_a_name(value))
            if not (weak or lower or f.status in _LINKABLE):
                continue
            key = index.owner(f.category, value)
            if key is None and initials_of(value):
                key = index.owner("PERSON", value)               # "DCO" guessed as a clinician: the patient's initials
            if key is None and the_patient and f.category != "DOCTOR" and alias_context(text, start) \
                    and not relative_context(text, start):
                key = the_patient                                 # "prefers to be called Majo" (QA-005)
                weak = weak or (f.status == "review" and value[:1].isupper())
            if key is None:
                continue
            if weak or lower:                # a detector's low-confidence guess on a known name
                f.status, f.review_reason = "auto", None
                f.detectors = sorted(set(f.detectors) | {"propagation"})
                changed = True
            category, canonical = index.resolve(key)
            if (f.category, job.canonical.get(f.finding_id)) != (category, canonical):
                f.category, job.canonical[f.finding_id] = category, canonical
                changed = True
        taken: dict[str, list[tuple[int, int]]] = {}
        for f in findings:
            taken.setdefault(f.unit_id, []).append(job.spans[f.finding_id])
        for unit_id, u in job.units.items():
            if u.failed:
                continue
            for start, end, review_only in index.mentions(u.text):
                if any(a < end and start < b for a, b in taken.get(unit_id, ())):
                    continue
                key = index.owner("PERSON", u.text[start:end])
                category, canonical = index.resolve(key) if key else ("PERSON", None)
                f = self._finding(job, unit_id, start, end, category, 0.25 if review_only else 0.8,
                                  ["propagation"], "review" if review_only else "auto",
                                  "low_confidence" if review_only else None)
                if canonical:
                    job.canonical[f.finding_id] = canonical
                findings.append(f)
                taken.setdefault(unit_id, []).append((start, end))
                changed = True
        return changed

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
            index_map = job.units[unit_id].index_map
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
                first.start, first.end = index_map[a], index_map[d - 1] + 1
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
            if f.category == "AGE":
                start, end = job.spans[f.finding_id]
                match = _AGE.search(job.units[f.unit_id].text[start:end])
                if match and int(match.group()) > 89:
                    return True
        return False

    def _refresh(self, job: _Job, job_id: str, findings: list[Finding], unit_ids: list[str],
                 redacted: dict[str, str]) -> None:
        age = self._age_over_89(job, findings)
        job.verified = {}                              # identical cells are checked once per pass
        by_unit = self._by_unit(findings)
        for unit_id in unit_ids:
            redacted[unit_id] = self._refresh_unit(job, job_id, unit_id, findings, age, by_unit)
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
    def _by_unit(findings: list[Finding]) -> dict[str, list[Finding]]:
        out: dict[str, list[Finding]] = {}
        for f in findings:
            out.setdefault(f.unit_id, []).append(f)
        return out

    def _refresh_unit(self, job: _Job, job_id: str, unit_id: str, findings: list[Finding], age: bool,
                      by_unit: dict[str, list[Finding]] | None = None) -> str:
        """Replace, verify the output, hide anything verification finds, and repeat."""
        if by_unit is None:
            by_unit = self._by_unit(findings)
        mine = by_unit.setdefault(unit_id, [])
        for round_no in range(_VERIFY_ROUNDS + 1):
            output, segments, protected = self._render(job, job_id, unit_id, mine, age)
            if round_no == _VERIFY_ROUNDS or unit_id in job.skipped:
                break
            before = [job.spans[f.finding_id] for f in mine]
            new = self._verify(job, unit_id, output, segments, protected, mine)
            if not new and before == [job.spans[f.finding_id] for f in mine]:
                break                               # nothing new and no town widened (D-40)
            findings.extend(new)
            mine.extend(new)
        return output

    def _render(self, job: _Job, job_id: str, unit_id: str, findings: list[Finding], age: bool):
        """Redacted text of one unit. Review items are shown as a category tag until decided, so a
        suspected identifier never appears in redacted text; kept items show the original text."""
        u = job.units[unit_id]
        if u.failed:
            return "", [], []
        items = sorted((f for f in findings if f.unit_id == unit_id),      # the reviewer's wording first (D-46)
                       key=lambda f: (job.spans[f.finding_id][0], f.category != "WORDING", job.spans[f.finding_id][1]))
        out, segments, protected = [], [], []
        cursor = pos = 0
        for f in items:
            start, end = job.spans[f.finding_id]
            start = max(start, cursor)
            if end <= start:
                f.replacement = ""              # inside an earlier finding
                continue
            out.append(u.text[cursor:start])
            pos += start - cursor
            value = u.text[start:end]
            if f.category == "WORDING":
                # Checked when it was typed; the download re-scan reads it like any other text.
                new, shield = job.wording.get(f.finding_id, ""), True
                f.replacement = new
            elif f.status == "kept_by_user":
                # The reviewer's Keep is final (D-25): the kept text is shown as it is and is not
                # scanned again, so the second check never sends it back to review.
                new, shield, f.replacement = value, True, ""
            else:
                new, shield = f"[{f.category}]", True
                if f.status != "review":
                    try:
                        rep = self._deid.transformer.replace(f.category, job.canonical.get(f.finding_id, value),
                                                             job_id, age, job_id)
                        new, shield = rep.new_text, rep.action != "keep"
                    except ValueError:
                        pass                    # no usable value for a token: keep the tag
                f.replacement = new
            out.append(new)
            segments.append((pos, pos + len(new), start, end))
            if shield:
                protected.append((pos, pos + len(new)))
            pos += len(new)
            cursor = end
        out.append(u.text[cursor:])
        return "".join(out), segments, protected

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
        key = (output, tuple(protected))
        if key not in job.verified:
            job.verified[key] = list(self._deid.residual(output, protected))
        for hit in job.verified[key]:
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
                index_map = job.units[unit_id].index_map
                f.start, f.end = index_map[a], index_map[b - 1] + 1
                if hit["engine"] not in f.detectors:
                    f.detectors = [*f.detectors, hit["engine"]]
                return True
        return False

    # -- result ------------------------------------------------------------------------------
    def _result(self, job: _Job, job_id: str, findings: list[Finding], redacted: dict[str, str]) -> DocumentResult:
        order = {unit_id: n for n, unit_id in enumerate(job.units)}
        findings.sort(key=lambda f: (order[f.unit_id], f.start, f.end))
        reasons: dict[str, int] = {}
        for f in findings:
            if f.status == "review":
                key = f.review_reason or "low_confidence"
                reasons[key] = reasons.get(key, 0) + 1
        reasons.update(job.blocks)
        gate = release_gate(reasons, job.blocks)
        models = model_records() if self.models is None else list(self.models)
        return DocumentResult(job_id, findings, redacted, gate.value, reasons, __version__, models)
