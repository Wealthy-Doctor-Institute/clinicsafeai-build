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

Whatever the plan, two numbers that can be a date with its month ("3/14", "11-02", "2024-03") are one, unless the
header names a measurement written like that ("Pain 6/10", a range) or the whole column shows that it holds no dates
(F-15). Where neither says it, the reviewer is asked. A number under "Specimen" or "Order" is a record number.

Columns that the adapter already classified from the header (`ContentUnit.column_category`)
keep that rule; a plan never weakens it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from contracts.tables import (
    SCORE_HEADERS,
    Pair,
    clinical_header,
    column_categories,
    has_year,
    label_like,
    measure_like,
    names_month,
    number_pairs,
)

from .precision import SCALE_TOTALS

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
    "ID": "number numbers num no id ids csn encounter visit claim claims case episode admission discharge specimen sample accession order requisition "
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
_LAB_RANGE = re.compile(r"\d{1,3}(?:\.\d+)?\s*[-\u2013]\s*\d{1,3}(?:\.\d+)?|[<>]\s*\d+(?:\.\d+)?")
# Public codes of a drug, a test or a service: long numbers that name nobody.
_PUBLIC = frozenset("ndc snomed sctid rxnorm rxcui cpt hcpcs icd icd9 icd10 loinc cvx drg taxonomy".split())
# What a header or the name of a row says of two numbers under it, by the last of its words that names a measurement.
MEASURE, DATED, UNCLEAR = "measure", "dated", "unclear"
_PRESSURES = frozenset({"bp", "pressure"})                                    # the first number is the larger
_SCORES = frozenset(
    "score scores scored scale rating pain intensity severity level index strength power motor mmt grip reflex reflexes dtr dtrs pulses "
    "murmur edema grade apgar apgars morse nprs mood anxiety fatigue appetite fraction fractions joints".split()) | SCORE_HEADERS | frozenset(SCALE_TOTALS)
# The totals a score is out of, where they are fixed: "Pain 3/14" and "MoCA 3/14" are no scores.
_TOTALS = {**SCALE_TOTALS, **dict.fromkeys(("pain", "nprs", "mood", "anxiety", "fatigue", "appetite", "apgar", "apgars"), (5, 10, 100)),
           **dict.fromkeys(("strength", "power", "motor", "grip", "reflex", "reflexes", "dtr", "dtrs", "pulses", "edema", "murmur"), (3, 4, 5, 6)),
           "gcs": (15,), "nyha": (4,)}
_VISIONS = frozenset("vision acuity va od os ou".split())                      # "20/12", "6/9"
_HEIGHTS = frozenset({"height", "ht"})                                        # "5-11": feet and inches
_RANGES = frozenset("range ranges reference ref normal limit limits interval".split())
_COUNTED = frozenset("dose doses dosage tablet tablets tab tabs pill pills capsule capsules quantity qty amount sig frequency freq duration "
                     "reps sets stage bucket band bracket group hpf lpf".split())
_MEASURED = _PRESSURES | _SCORES | _VISIONS | _HEIGHTS | _RANGES | _COUNTED | {"ratio"}
# Words after the name of a measurement that leave it one: a side, a posture, a moment.
_STATES = frozenset("right left r l both bilateral bilat arm leg hand eye ue le rue lue rle lle upper lower sitting standing supine lying rest "
                    "now today current worst best average avg corrected uncorrected combined initial final baseline pre post am pm min mins "
                    "minute minutes total raw value result".split())
_INDEXED = frozenset({"day", "week", "month", "visit", "hour"})               # "Pain day 2": which pain, not when
_EVENTS = frozenset("start stop end begin begun onset visit exam appointment appt admission discharge due given drawn draw taken seen done held "
                    "sent collection refill fill expires expiry when since until time day month year followup follow birth death".split())
_ORDINALS = frozenset("last next first second third previous prior 1st 2nd 3rd booster".split())
_DATES = frozenset({"date", "dates", "dated"})
_PLACING = frozenset("at on of for in to by per from with without before after during".split())     # "Score at discharge" is a score
_IN_BRACKETS = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
# A number under the name of a record: of three digits for what a laboratory numbers, of four elsewhere. A year is none.
_LAB_RECORDS = frozenset({"specimen", "sample", "accession", "order", "requisition"})
_NO_RECORD = frozenset({"reference", "ref", "claims", "accounts", "numbers", "admission", "discharge"})
_NUMBER_WORDS = frozenset({"number", "num", "nbr", "no", "id"})
_SHORT_RECORD = re.compile(r"(?!(?:19|20)\d\d$)(?!(?:19|20)\d\d[-/.]\d{1,2}[-/.]\d{1,2}$|\d{1,2}[-/.]\d{1,2}[-/.](?:\d\d|(?:19|20)\d\d)$)\d{3,}(?:[-/.]\d+)*|[A-Za-z]{1,4}[-#]?\d{4,}(?:-\d+)?|[A-Za-z]{1,2}\d{2}-\d{3,}")
# Four digits under "Started" that are no year, no time of day ("1430") and no round amount ("2500") number something.
_ODD_NUMBER = re.compile(r"(?!(?:19|20)\d\d)(?!(?:[01]\d|2[0-3])[0-5]\d)(?!\d\d[05]0)\d{4}")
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
    event: bool = False                        # the header names an event or a time ("Started")
    happened: bool = False                     # an event and nothing measured: "Started", not "Dose given"
    record: tuple[str, int] | None = None      # the type of a number in the column, and its fewest digits ("Specimen")
    # Cells of two numbers that are a measurement here, and those the reviewer is asked about; any other is a date.
    measures: frozenset[tuple[Pair, ...]] = frozenset()
    asked: frozenset[tuple[Pair, ...]] = frozenset()

    def identifies(self, value: str) -> tuple[str, bool] | None:
        """
        What a cell identifies by its place in the table alone; the first check and the re-scan both ask here.

        Args:
            value (str): The cell.

        Returns:
            tuple[str, bool] | None: Its type and whether that is sure (else the reviewer is asked); None when its place
                does not make it an identifier.
        """
        text = value.strip()
        pairs = number_pairs(text)
        if pairs and all(names_month(pair, self.event) for pair in pairs):
            return None if pairs in self.measures else ("DATE", pairs not in self.asked)
        if self.record and _SHORT_RECORD.fullmatch(_plain(text)) and sum(ch.isdigit() for ch in _plain(text)) >= self.record[1]:
            return self.record[0], True
        return ("ID", True) if self.happened and _ODD_NUMBER.fullmatch(text) else None

    def allows(self, value: str) -> bool:
        """A skipped column's exported value still has the profiled shape (download re-scan)."""
        text = value.strip()
        if not text or number_pairs(text) in self.measures:
            return True
        if self.identifies(text):
            return False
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


def _name_words(header: str) -> list[str]:
    """The words of a header or a row's name up to "at", "on", "of"..., without brackets; "PHQ-9" is one word."""
    words = header_words(_IN_BRACKETS.sub(" ", header))
    words = words[:next((i for i, word in enumerate(words) if i and word in _PLACING), None)]
    for i in range(len(words) - 1, 0, -1):
        if words[i - 1] + words[i] in _SCORES:
            words[i - 1:i + 1] = [words[i - 1] + words[i]]
    return words


def _zero_first(pair: Pair) -> bool:
    """A number of the pair is written with a zero in front, as in a date: "03/14", "11-02"."""
    return any(len(number) > 1 and number[0] == "0" for number in (pair[0], pair[2]))


def _written_like(word: str, pair: Pair) -> bool:
    """A pair of numbers has the shape of the measurement a word names: "12/8" of a blood pressure, "3/14" not."""
    first, sign, second = pair
    a, b = int(first), int(second)
    natural = a < b and not _zero_first(pair)                   # "2-3", "5-10"; not "03-05"
    if word in _PRESSURES:
        return a > b > 3 and not _zero_first(pair)
    if word in _VISIONS:
        return sign == "/" and a in (6, 20)
    if word in _HEIGHTS:
        return 3 <= a <= 7 and b <= 11
    if word == "ratio":
        return not _zero_first(pair)
    if word in _RANGES:
        return sign == "-"
    if sign == "-":
        return natural
    if word in _SCORES:
        return a <= b and b in _TOTALS.get(word, (b,))
    return natural and b in (2, 3, 4, 8)                        # "1/2 tablet"


def _says(name: str, pair: Pair) -> str | None:
    """
    What the name of a column or a row says of two numbers under it.

    Args:
        name (str): The header, or the cell that names the row.
        pair (Pair): The two numbers, which can be a date.

    Returns:
        str | None: MEASURE ("Pain", "Visit BP", "Strength R"), DATED ("Started", "Last dose", "BP taken"), UNCLEAR ("Pain
            consult"), or None when it says neither ("Result").
    """
    if _DATES & set(header_words(name)):
        return DATED
    words = _name_words(name)
    at = max((i for i, word in enumerate(words) if word in _MEASURED), default=None)
    after = words[0 if at is None else at + 1:]
    after = [word for word, following in zip(after, [*after[1:], ""], strict=False) if word not in _STATES and not word.isdigit()
             and not (at is not None and word in _INDEXED and following.isdigit())]
    happens = _EVENTS | _ORDINALS if at is None else _EVENTS
    if any(word in happens or len(word) > 4 and word.endswith("ed") for word in after):
        return DATED
    if at is None:
        return None
    if words[at] in _COUNTED and any(word in _EVENTS | _ORDINALS or word.isdigit() for word in words):
        return DATED                                            # "Last dose", "Dose 1"
    if not _written_like(words[at], pair):
        return None
    return UNCLEAR if after else MEASURE


def _by_column(pair: Pair, siblings: set[Pair], numbers: bool, clinical: bool) -> str:
    """
    What the whole column says of two numbers, when no name does.

    Args:
        pair (Pair): The two numbers, which can be a date.
        siblings (set[Pair]): Every pair of the column with the same sign.
        numbers (bool): The column also holds other numbers ("7.4").
        clinical (bool): Its header names clinical values ("Result").

    Returns:
        str: MEASURE for scores out of one total ("28/30", "9/30") and for ranges beside one that is no date ("0-2",
            "3-5"); UNCLEAR when the column holds something else than dates too; otherwise DATED.
    """
    if _zero_first(pair):
        return DATED                                            # nobody writes a score as "03/14"
    sign = pair[1]
    others = any(not names_month(p) for p in siblings)
    rising = all(int(a) <= int(b) for a, _, b in siblings)
    one_total = rising and len(siblings) > 2 and len({b for _, _, b in siblings}) == 1
    if sign == "/" and one_total and (others or clinical) or sign == "-" and rising and others:
        return MEASURE
    return UNCLEAR if one_total or others or numbers else DATED


def read_by_place(plan: ColumnPlan | None, name: str, values: Iterable[str],
                  rows: dict[str, list[str]] | None = None) -> ColumnPlan:
    """
    Adds to a plan what its cells identify by their place (`ColumnPlan.identifies`, F-15).

    Args:
        plan (ColumnPlan | None): The plan of a column, or of what stands beside a row's name; None for none yet.
        name (str): The column's header, or the row's name.
        values (Iterable[str]): Every cell the name stands for.
        rows (dict[str, list[str]] | None): For a column of results, the names of the rows each value stands in.

    Returns:
        ColumnPlan: The plan, which an identifier column keeps as it is.
    """
    plan = plan or ColumnPlan(SCAN, "free_text")
    if plan.action == WHOLE:
        return plan
    event = _says(name, ("1", "/", "2")) == DATED
    clock = "time" in header_words(name)                        # "Time given" over "0314"
    cells = {text: number_pairs(text) for text in {v.strip() for v in values if v.strip()}}
    siblings = {pair for pairs in cells.values() for pair in pairs}
    numbers = any(not pairs and measure_like(text) and re.search(r"\d", text) for text, pairs in cells.items())
    verdicts: dict[tuple[Pair, ...], set[str]] = {}
    for text, pairs in cells.items():
        if not pairs or not all(names_month(pair, event) for pair in pairs):
            continue
        for pair in pairs:
            alike = {p for p in siblings if p[1] == pair[1]}
            if has_year(pair):
                said = DATED
            elif event:                                         # "2.15" beside "2.40", "0830" beside "1430": no dates
                plain = pair[1] in (".", "") and not all(names_month(p, True) for p in alike) or pair[1] == "" and clock
                said = MEASURE if plain else UNCLEAR if pair[1] == "" else DATED
            else:
                named = {_says(row, pair) for row in (rows or {}).get(text, ())}
                said = _says(name, pair) or (DATED if DATED in named else MEASURE if named == {MEASURE} else None) or _by_column(
                    pair, alike, numbers, clinical_header(name))
            verdicts.setdefault(pairs, set()).add(said)
    return replace(plan, event=event, happened=event and not _MEASURED & set(header_words(name)), record=_numbered(name),
                   measures=frozenset(pairs for pairs, said in verdicts.items() if said == {MEASURE}),
                   asked=frozenset(pairs for pairs, said in verdicts.items() if UNCLEAR in said and DATED not in said))


def _numbered(header: str) -> tuple[str, int] | None:
    """The type and the fewest digits of a record number under a header that ends with the name of a record: "Specimen",
    "Order no."; None for "Order status", "Sample size" and amounts."""
    words = header_words(header)
    while words and (words[-1] in _NUMBER_WORDS or words[-1].isdigit()):
        words.pop()
    if not words or words[-1] not in _RECORDS or words[-1] in _NO_RECORD or _names_amounts(header) or _PUBLIC & set(words):
        return None
    return _RECORDS[words[-1]], 3 if words[-1] in _LAB_RECORDS else 4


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
        if normalize_header(header) == "reference" and all(_LAB_RANGE.fullmatch(v) for v in filled):
            return False                        # "Reference" over "3.5-5.1": what is normal, no number of a record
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


def plan_columns(header: list[str], columns: dict[int, list[str]], schema: dict[int, str | None],
                 rows: Iterable[dict[int, str]] = ()) -> dict[int, ColumnPlan]:
    """
    Plans for every column of a table.

    Args:
        header (list[str]): The column names.
        columns (dict[int, list[str]]): The cells below each.
        schema (dict[int, str | None]): The type of a column with a header rule, which it keeps; so does a column whose
            header the shared vocabulary names (`contracts.tables`, D-45).
        rows (Iterable[dict[int, str]]): The same cells row by row: in a column of results, the row names the test.

    Returns:
        dict[int, ColumnPlan]: The plan of each column.
    """
    plans: dict[int, ColumnPlan] = {}
    width = max([len(header), *(c + 1 for c in columns)], default=0)
    names = [header[c] if c < len(header) else "" for c in range(width)]
    categories = column_categories(names, columns)
    rows = list(rows)
    for col, values in columns.items():
        if schema.get(col):
            plans[col] = ColumnPlan(WHOLE, "header", category=schema[col])
            continue
        name = names[col]
        named = header_plan(name, values, categories.get(col))
        if named is not None and named.action == WHOLE:
            plans[col] = named                  # an identifier column: never weakened
            continue
        plan = plan_column(name, values)
        plan = named if named is not None and plan.action == SCAN else plan
        plans[col] = read_by_place(plan, name, values, _row_names(rows, col) if clinical_header(name) else None)
    return plans


def _row_names(rows: list[dict[int, str]], col: int) -> dict[str, list[str]]:
    """For each value of a column, the names of the rows it stands in: the nearest label to its left ("Pain | 6/10")."""
    found: dict[str, list[str]] = {}
    for row in rows:
        text = (row.get(col) or "").strip()
        if number_pairs(text):
            left = (row[c] for c in sorted(row, reverse=True) if c < col and label_like(row[c]) and not measure_like(row[c]))
            found.setdefault(text, []).append(next(left, ""))
    return found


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
