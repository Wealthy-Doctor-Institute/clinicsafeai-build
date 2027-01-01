"""A column of numbers is skipped only when a whole word of its header names an amount or a count
(review of 2026-12-30, finding F-01; the reviewer's own cases, D-71).

Until then the header was matched by its letters: "account" ends in "count", "discharge" in "charge",
and "County", "Number", "Num" and "Line" begin with a counting word. Such a column was planned
"amount_or_count", so its cells were neither detected nor checked again in the download, and a file
of hospital account numbers passed the checks unchanged. Whole numbers a spreadsheet wrote as
"4482913.0" or "1,000,200" were skipped the same way, as if they were money.

Every name and number here is invented.
"""

import re

import pytest

from deid.columns import SCAN, SKIP, WHOLE, plan_column, plan_columns
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents.csv_adapter import CsvAdapter, header_category

ROWS = 30
NAMES = [f"{given} {family}" for given, family in zip(
    ["Maria", "Daniel", "Priya", "Tomas", "Aisha", "Henrik"] * 5,
    ["Gonzalez", "Okafor", "Raman", "Novak", "Haddad", "Lindqvist", "Moreau"] * 5, strict=False)][:ROWS]

IDENTIFIER_HEADERS = [
    "Hospital Account", "Patient Account", "Guarantor Account", "Visit Account", "hospital_account", "HospitalAccount",
    "Account", "Acct", "Number", "Num", "Line", "Line Number", "Min ID", "Max ID", "County", "County ZIP", "Discharge",
    "Hospital MRN", "Clinic MRN", "CSN", "HAR", "Chart", "Numero de expediente", "Encounter", "Recount",
]
SHAPES = {
    "fixed width": [str(40012345 + 7 * i) for i in range(ROWS)],
    "mixed width": [str(1000 + 977 * i) for i in range(ROWS)],
    "written as a float": [f"{4482913 + 11 * i}.0" for i in range(ROWS)],
    "thousands separators": [f"{1000200 + 13 * i:,}" for i in range(ROWS)],
    "a date as digits": [f"2024{1 + i % 12:02d}{1 + i % 27:02d}" for i in range(ROWS)],
}


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("header", IDENTIFIER_HEADERS)
def test_f01_a_number_column_is_not_skipped_for_letters_inside_its_header(header, shape):
    plan = plan_column(header, SHAPES[shape])
    assert plan.action != SKIP, f"{header!r} with numbers of {shape} was planned {plan.reason!r}"


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("header", IDENTIFIER_HEADERS)
def test_f01_the_table_plan_does_not_skip_it_either(header, shape):
    columns = {0: NAMES, 1: SHAPES[shape]}
    plans = plan_columns(["Name", header], columns, {c: header_category(h) for c, h in enumerate(["Name", header])})
    assert plans[1].action != SKIP, f"{header!r} with numbers of {shape} was planned {plans[1].reason!r}"


@pytest.mark.parametrize("header", ["Hospital Account", "Patient Account", "Acct", "Number", "Hospital MRN", "CSN", "Chart"])
@pytest.mark.parametrize("shape", ["fixed width", "mixed width", "written as a float", "thousands separators"])
def test_f01_a_column_its_header_names_as_an_identifier_is_replaced_whole(header, shape):
    plan = plan_column(header, SHAPES[shape])
    assert plan.action == WHOLE and plan.category in ("ID", "MRN", "ACCOUNT"), plan


@pytest.mark.parametrize("header,values", [
    ("Total", [str(100 + 13 * i) for i in range(ROWS)]),
    ("Visit Count", [str(i) for i in range(ROWS)]),
    ("visit_count", [str(i) for i in range(ROWS)]),
    ("line_count", [str(1 + i % 3) for i in range(ROWS)]),
    ("total_charges", [str(100 + 13 * i) for i in range(ROWS)]),
    ("total_cents", [str(10000 + 37 * i) for i in range(ROWS)]),          # equal width, still an amount
    ("totalcharges", [str(100 + 13 * i) for i in range(ROWS)]),
    ("patientbalance", [str(100 + 13 * i) for i in range(ROWS)]),
    ("patient_balance", [f"{(i * 3.17) % 50:.2f}" for i in range(ROWS)]),
    ("Account Balance", [str(100 + 13 * i) for i in range(ROWS)]),         # the last word decides
    ("Record Count", [str(i) for i in range(ROWS)]),
    ("Claim Charge", [str(100 + 13 * i) for i in range(ROWS)]),
    ("num_claims", [str(i % 9) for i in range(ROWS)]),
    ("Number of Visits", [str(i % 9) for i in range(ROWS)]),
    ("Days", [str(i) for i in range(ROWS)]),
    ("value", ["12.50", "8", "-3.20"] * 10),                               # no telling header: written as money
    ("value", [f"{100 + i}.00" for i in range(ROWS)]),                     # whole amounts with their cents
    ("value", [f"${100 + i}" for i in range(ROWS)]),
])
def test_f01_amounts_and_counts_are_still_skipped(header, values):
    plan = plan_column(header, values)
    assert (plan.action, plan.reason, plan.shape) == (SKIP, "amount_or_count", "number"), plan


@pytest.mark.parametrize("values", [
    [f"{4482913 + 11 * i}.0" for i in range(ROWS)],
    [f"{1000200 + 13 * i:,}" for i in range(ROWS)],
    [f"{1000 + 977 * i}.0" for i in range(ROWS)],
])
def test_f01_a_whole_number_written_by_a_spreadsheet_is_not_money(values):
    assert plan_column("value", values).action in (SCAN, WHOLE)
    assert plan_column("", values).action in (SCAN, WHOLE)


def test_f01_record_numbers_written_as_floats_are_one_code_each():
    plan = plan_column("value", [f"{4482913 + 11 * i}.0" for i in range(ROWS)])
    assert (plan.action, plan.category) == (WHOLE, "ID")


@pytest.mark.parametrize("header", ["hospitalaccount", "PATIENTACCOUNT", "acctnumber", "minaccount", "casenumber", "patientphone"])
@pytest.mark.parametrize("shape", ["mixed width", "thousands separators"])
def test_f01_a_header_written_as_one_word_names_the_record_too(header, shape):
    assert plan_column(header, SHAPES[shape]).action == WHOLE


@pytest.mark.parametrize("header", ["accountbalance", "visitcount", "claimcharges", "ordertotal", "unitprice", "insurancepaid"])
def test_f01_an_amount_of_a_record_written_as_one_word_is_still_an_amount(header):
    assert plan_column(header, [str(100 + 13 * i) for i in range(ROWS)]).action == SKIP


@pytest.mark.parametrize("header", ["Revenue", "value"])
def test_f01_money_with_separators_and_cents_is_still_money(header):
    assert plan_column(header, [f"{1200 + 977 * i:,}.{i % 100:02d}" for i in range(ROWS)]).action == SKIP


def _table(result, doc):
    cells = {(u.locator.row, u.locator.col): result.redacted_units[u.unit_id] for u in doc.units}
    rows, cols = max(r for r, _ in cells) + 1, max(c for _, c in cells) + 1
    return [[cells.get((r, c), "") for c in range(cols)] for r in range(rows)]


@pytest.mark.parametrize("header", ["Hospital Account", "Patient Account", "Number", "Hospital MRN", "CSN"])
@pytest.mark.parametrize("shape", ["fixed width", "mixed width", "written as a float", "thousands separators"])
def test_f01_no_account_number_reaches_the_version_to_share(header, shape):
    numbers = SHAPES[shape]
    lines = [f"Name,{header},Total"] + [f'{name},"{number}",{100 + 13 * i}'
                                        for i, (name, number) in enumerate(zip(NAMES, numbers, strict=True))]
    doc = CsvAdapter().read(("\n".join(lines) + "\n").encode(), "job-f01")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    shared = _table(result, doc)
    left = [row[1] for row in shared[1:] if row[1] in numbers]
    assert not left, f"{len(left)} of {len(numbers)} numbers under {header!r} were left as written"
    whole = re.sub(r"\[[A-Z_]+-\w{6}\]", "", " ".join(cell for row in shared for cell in row))      # a code may hold any digits
    assert not [n for n in numbers if n.removesuffix(".0") in whole]
    assert [row[2] for row in shared[1:]] == [str(100 + 13 * i) for i in range(ROWS)]   # the amounts are kept
