"""CSV column plans (R3.3, D-27): claims and billing exports. Synthetic data only.

Found with the synthetic claims export (claims-for-import.csv, 1,492 rows): every cell went to the
models, which took about 6 s per row (the 120 s limit blocked the file after ~19 rows), tagged
amounts as ZIP codes and IP addresses, and read the aging bucket "120+" as an age over 89, which
then hid every date. The patient code column kept a value per patient ("500**"), and the day count
since the date of service gave the exact date back.
"""

import csv
import io

import pytest

from contracts import CanonicalDocument
from deid.columns import SCAN, SKIP, WHOLE, plan_column, plan_columns, split_csv_cells
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents.csv_adapter import CsvAdapter, header_category

HEADER = ("claim_id,patient_ref,date_of_service,payer_name,payer_ambiguous,provider_name,line_count,"
          "total_charges,total_receipts,patient_balance,tebra_status,tebra_status_mixed,priority,"
          "escalation_level,days_since_dos,aging_bucket")
STATUSES = ["Completed", "Pending", "Ready", "Error - No Response"]
PAYERS = ["Health Net Direct Network", "Caremore Senior Anthem", "Blue Shield Senior"]
PROVIDERS = ['"Dr. Lena Ferraro, DO"', '"Dr. Adrian Kessler, MD"']
BUCKETS = ["0-30", "31-60", "61-90", "91-120", "120+"]


def claims_csv(rows: int = 60) -> bytes:
    lines = [HEADER]
    for i in range(rows):
        days = 20 + i * 9
        lines.append(",".join([
            str(700001 + i), str(500100 + (i * 7) % 300), f"2025-{1 + i % 12:02d}-{1 + i % 27:02d}",
            PAYERS[i % 3], "true" if i % 5 == 0 else "false", PROVIDERS[i % 2], str(1 + i % 3),
            str(100 + i * 13), f"-{(i * 7.31) % 400:.2f}", f"{(i * 3.17) % 50:.2f}", STATUSES[i % 4],
            "false", "Normal", "None", str(days),
            BUCKETS[min(4, days // 30)],
        ]))
    return ("\n".join(lines) + "\n").encode()


def rules_engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def table(result, doc):
    cells = {}
    for u in doc.units:
        cells[(u.locator.row, u.locator.col)] = result.redacted_units[u.unit_id]
    rows = max(r for r, _ in cells) + 1
    cols = max(c for _, c in cells) + 1
    return [[cells.get((r, c), "") for c in range(cols)] for r in range(rows)]


def test_claims_columns_get_the_expected_plan():
    rows = list(csv.reader(io.StringIO(claims_csv().decode())))
    header, body = rows[0], rows[1:]
    plans = plan_columns(header, {c: [r[c] for r in body] for c in range(len(header))},
                         {c: header_category(h) for c, h in enumerate(header)})
    got = {header[c]: (p.action, p.category) for c, p in plans.items()}
    assert got["claim_id"] == (WHOLE, "ID")
    assert got["patient_ref"] == (WHOLE, "MRN")              # code-like identifier, linked per patient
    assert got["date_of_service"] == (WHOLE, "DATE")
    assert got["days_since_dos"] == (WHOLE, "DATE")         # gives the exact date back
    assert got["provider_name"] == (WHOLE, "DOCTOR")
    for name in ("payer_name", "payer_ambiguous", "line_count", "total_charges", "total_receipts",
                 "patient_balance", "tebra_status", "tebra_status_mixed", "priority", "escalation_level",
                 "aging_bucket"):
        assert got[name][0] == SKIP, name


def test_claims_file_keeps_amounts_statuses_and_years_and_codes_identifiers():
    data = claims_csv()
    doc = CsvAdapter().read(data, "job-claims")
    result = rules_engine().process_document(doc)
    t = table(result, doc)
    header = t[0]
    assert header == HEADER.split(",")                       # no header label is replaced
    col = {h: i for i, h in enumerate(header)}
    first = t[1]
    assert first[col["date_of_service"]] == "2025"           # the year is kept (Safe Harbor C)
    assert first[col["days_since_dos"]] == "[DATE]"
    assert first[col["total_charges"]] == "100" and first[col["aging_bucket"]] == "0-30"
    assert first[col["payer_name"]] == "Health Net Direct Network"
    assert first[col["tebra_status"]] == "Completed"
    assert first[col["patient_ref"]].startswith("[MRN-") and first[col["claim_id"]].startswith("[ID-")
    # One code per patient: rows of the same patient share it, other patients do not.
    refs = [r[col["patient_ref"]] for r in t[1:]]
    raw = [line.split(",")[1] for line in data.decode().splitlines()[1:]]
    assert len(set(refs)) == len(set(raw))
    assert "120+" in [r[col["aging_bucket"]] for r in t[1:]]  # an aging bucket is not an age
    assert not [r for r in t[1:] if "90+" in r]
    assert result.gate == "PASS", result.gate_reasons


def test_identical_cells_are_detected_once(monkeypatch):
    engine = rules_engine()
    seen = []
    real = engine._deid.detect_with_review
    monkeypatch.setattr(engine._deid, "detect_with_review", lambda text: seen.append(text) or real(text))
    doc = CsvAdapter().read(b"note\nSeen in clinic today\nSeen in clinic today\nSeen in clinic today\n", "j")
    engine.process_document(doc)
    assert seen.count("Seen in clinic today") == 1


def test_each_operational_value_is_checked_once_and_flags_never(monkeypatch):
    engine = rules_engine()
    seen = []
    real = engine._deid.detect_with_review
    monkeypatch.setattr(engine._deid, "detect_with_review", lambda text: seen.append(text) or real(text))
    doc = CsvAdapter().read(claims_csv(30), "j")
    engine.process_document(doc)
    for value in STATUSES + PAYERS + BUCKETS:
        assert seen.count(value) == 1, value
    assert not [t for t in seen if t in ("true", "false")]


@pytest.mark.parametrize("header,values,expected", [
    ("account_no", [f"AC{10000 + i}" for i in range(40)], (WHOLE, "ID")),
    ("member_ref", [f"{900000 + i}" for i in range(40)], (WHOLE, "MRN")),
    ("ref", [f"{120000 + i * 3}" for i in range(40)], (WHOLE, "ID")),
    ("unlabelled", [f"{4400000 + i}" for i in range(40)], (WHOLE, "ID")),     # fixed-width codes
    ("weeks_since_visit", [str(i) for i in range(40)], (WHOLE, "DATE")),
    ("amount", ["12.50", "8", "-3.20"] * 10, (SKIP, None)),
    ("total_cents", [str(10000 + i * 37) for i in range(40)], (SKIP, None)),   # equal width, still an amount
    ("visit_count", [str(i) for i in range(40)], (SKIP, None)),
    ("status", ["Open", "Closed"] * 20, (SKIP, None)),
    ("status", [f"Called Mr. Name{i}" for i in range(60)], (SCAN, None)),   # too many values to skip
    ("comments", ["Spoke with Maria Gonzalez"] * 30, (SCAN, None)),
    ("code", ["99213", "99214"] * 20, (SCAN, None)),        # five-digit numbers: checked (once each)
])
def test_plan_column(header, values, expected):
    plan = plan_column(header, values)
    assert (plan.action, plan.category) == expected, plan


def test_a_number_column_without_a_telling_header_is_not_skipped_when_it_could_be_a_code():
    # Six-digit values of mixed width are not fixed-width codes, but they are not amounts either.
    plan = plan_column("value", [str(10000 + i * 997) for i in range(40)])
    assert plan.action in (SCAN, WHOLE)


def test_split_csv_cells_handles_quotes_and_line_endings():
    text = 'a,"b, c",d\r\n"x ""y""",,z\n'
    rows = split_csv_cells(text)
    assert [[text[s:e] for s, e in row] for row in rows] == [["a", "b, c", "d"], ['x ""y""', "", "z"]]


def test_download_rescan_passes_skipped_columns_only_while_they_keep_their_shape(monkeypatch):
    engine = rules_engine()
    doc = CsvAdapter().read(claims_csv(30), "job-r")
    result = engine.process_document(doc)

    def residual(text, protected):            # a verifier that tags every number, as the models did
        import re
        return [{"start": m.start(), "end": m.end(), "entity": "ZIP", "score": 0.5, "engine": "openmed"}
                for m in re.finditer(r"\d{3,}", text) if not any(a <= m.start() < b for a, b in protected)]

    monkeypatch.setattr(engine._deid, "residual", residual)
    out = io.StringIO()
    rows = table(result, doc)
    csv.writer(out, lineterminator="\n").writerows(rows)
    assert engine.rescan_export(out.getvalue().encode(), job_id="job-r") == []
    # A value that no longer has the column's shape is checked again (here: a code in an amount column).
    rows[3][rows[0].index("total_charges")] = "MRN 4482913"
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    found = engine.rescan_export(out.getvalue().encode(), job_id="job-r")
    assert [out.getvalue()[f.start:f.end] for f in found] == ["4482913"]
    # Without the job the whole text is checked, as before.
    assert engine.rescan_export(out.getvalue().encode()) != []


def test_snake_case_headers_are_column_labels(monkeypatch):
    from deid.pipeline import Span

    engine = rules_engine()
    real = engine._deid.detect_with_review

    def eager(text):                          # GLiNER2 tagged "payer_ambiguous" as a user name
        spans, review = real(text)
        return [Span(0, len(text), "USERNAME", 0.9, {"gliner2"}, {"gliner2": 0.9})] + spans, review

    monkeypatch.setattr(engine._deid, "detect_with_review", eager)
    doc = CsvAdapter().read(b"payer_ambiguous,tebra_status_mixed,Member ID,lineCount\n1,2,3,4\n", "j")
    result = engine.process_document(doc)
    assert [result.redacted_units[u.unit_id] for u in doc.units if u.locator.row == 0] == [
        "payer_ambiguous", "tebra_status_mixed", "Member ID", "lineCount"]


def test_big_claims_file_runs_within_the_time_limit():
    import time

    engine = rules_engine()
    doc = CsvAdapter().read(claims_csv(1500), "job-big")
    t0 = time.monotonic()
    result = engine.process_document(doc)
    assert time.monotonic() - t0 < 30 and "timeout" not in result.gate_reasons


def test_column_plans_are_reported_without_values():
    engine = rules_engine()
    doc = CsvAdapter().read(claims_csv(30), "job-p")
    engine.process_document(doc)
    plans = engine.column_plans("job-p")
    assert {p["header"]: p["action"] for p in plans}["patient_ref"] == WHOLE
    assert all(set(p) == {"column", "header", "action", "reason", "category"} for p in plans)


def test_a_document_without_csv_cells_has_no_plans():
    from contracts import ContentUnit, Locator

    engine = rules_engine()
    doc = CanonicalDocument("job-t", "txt", "0" * 64, [ContentUnit("u0", "Amount 207", Locator("text", paragraph=0))])
    engine.process_document(doc)
    assert engine.column_plans("job-t") == []


def test_column_names_are_not_checked_again_after_replacement(monkeypatch):
    # Found with the models: the second check (OpenMed) tagged 9 snake_case column names as user
    # names, so the claims file could not be approved.
    engine = rules_engine()

    def residual(text, protected):
        return [{"start": 0, "end": len(text), "entity": "USERNAME", "score": 0.6, "engine": "openmed"}] \
            if "_" in text else []

    monkeypatch.setattr(engine._deid, "residual", residual)
    doc = CsvAdapter().read(claims_csv(25), "job-h")
    result = engine.process_document(doc)
    assert result.gate == "PASS", result.gate_reasons
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(table(result, doc))
    assert engine.rescan_export(out.getvalue().encode(), job_id="job-h") == []


@pytest.mark.parametrize("values", [
    ["Called Mr. Gonzalez back", "Open"] * 30,
    ["Sent to (419) 555-0182", "Open"] * 30,
    ["Open", "Waiting on the patient to bring her insurance card and ID to the clinic desk"] * 30,
])
def test_an_operational_column_with_identifier_like_values_is_checked(values):
    engine = rules_engine()
    lines = ["status,total_charges"] + [f"{v},{i}" for i, v in enumerate(values)]
    doc = CsvAdapter().read(("\n".join(lines) + "\n").encode(), "job-s")
    result = engine.process_document(doc)
    assert engine.column_plans("job-s")[0]["action"] == SCAN
    redacted = " ".join(result.redacted_units[u.unit_id] for u in doc.units)
    assert "555-0182" not in redacted


def test_a_payer_named_like_a_facility_keeps_the_payer_column_skipped():
    # The pattern rules read "United Healthcare" as a hospital; a payer is not the patient's identifier.
    engine = rules_engine()
    lines = ["payer_name,total_charges"] + [f"{p},{i}" for i, p in
                                            enumerate(["United Healthcare Senior", "Aetna Senior"] * 20)]
    doc = CsvAdapter().read(("\n".join(lines) + "\n").encode(), "job-u")
    result = engine.process_document(doc)
    assert engine.column_plans("job-u")[0]["action"] == SKIP
    assert "United Healthcare Senior" in result.redacted_units.values()


# -- Security review 2026-11-21, finding 1: ages and people in skipped columns ---------------------

def _download(engine, data: bytes, job_id: str) -> list[list[str]]:
    """The CSV a reviewer downloads: every review item removed, then the export the desktop writes."""
    from documents.export import CsvWriter

    doc = CsvAdapter().read(data, job_id)
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    out = CsvWriter().write(doc, result)
    assert engine.rescan_export(out, job_id=job_id) == [], "the download re-scan passes"
    return list(csv.reader(io.StringIO(out.decode("utf-8-sig"))))


@pytest.mark.parametrize("header", ["age", "Age", "patient_age", "Age (years)", "age_at_visit"])
def test_ages_over_89_in_a_csv_download_are_written_as_90_plus(header):
    rows = [f"{a},{i}" for i, a in enumerate([34, 89, 90, 92, 97, 101] * 5)]
    data = ("\n".join([f"{header},line_count"] + rows) + "\n").encode()
    got = [r[0] for r in _download(rules_engine(), data, "job-age")[1:]]
    assert got[:6] == ["34", "89", "90+", "90+", "90+", "90+"]


def test_short_whole_numbers_under_an_unknown_header_are_checked():
    plan = plan_column("yrs", [str(n) for n in [34, 92, 97, 45] * 10])
    assert plan.action == SCAN, plan


def test_an_aging_bucket_is_not_an_age():
    assert header_category("aging_bucket") is None and header_category("age_bucket") is None


def _person_finder(engine, monkeypatch, names):
    """The models' answer for names, without loading them: rules plus a person tag on `names`."""
    from deid.pipeline import Span

    real = engine._deid.detect_with_review

    def detect(text):
        spans, review = real(text)
        for name in names:
            at = text.find(name)
            if at >= 0:
                spans = spans + [Span(at, at + len(name), "PERSON", 0.99, {"gliner2"}, {"gliner2": 0.99})]
        return spans, review

    monkeypatch.setattr(engine._deid, "detect_with_review", detect)


def test_a_person_in_an_operational_field_is_not_in_the_download(monkeypatch):
    engine = rules_engine()
    _person_finder(engine, monkeypatch, ["Harriet Vance", "Molina"])
    statuses = ["Completed", "Pending", "Harriet Vance"]
    lines = ["claim_status,payer_name,total_charges"] + [
        f"{statuses[i % 3]},{'Molina' if i % 2 else 'Health Net Direct Network'},{100 + i}" for i in range(30)]
    rows = _download(engine, ("\n".join(lines) + "\n").encode(), "job-op")
    text = "\n".join(",".join(r) for r in rows)
    assert "Harriet" not in text and "Vance" not in text
    plans = {p["header"]: p["action"] for p in engine.column_plans("job-op")}
    assert plans == {"claim_status": SCAN, "payer_name": SKIP, "total_charges": SKIP}
    assert {r[1] for r in rows[1:]} == {"Molina", "Health Net Direct Network"}    # a known payer stays
    assert {r[0] for r in rows[1:]} >= {"Completed", "Pending"}
