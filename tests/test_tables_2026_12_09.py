"""Tables read by column (D-45, R3.3, R4.2): found while checking formatted clinic files on
2026-12-09. The models saw each table cell alone and replaced vital signs, lab results and column
names; a title row above a sheet's header hid the header. Rules only, with a model's findings
injected where a case depends on one. Synthetic data only."""
import hashlib

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from contracts.tables import clinical_header, find_header_row, header_category, label_like, measure_like
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from tests.test_review_2026_12_08 import inject, tokens

BANNER = "SYNTHETIC TEST DATA - fictional"


def doc_of(units, source="docx", job_id="job-tables"):
    digest = hashlib.sha256("|".join(u.text for u in units).encode()).hexdigest()
    return CanonicalDocument(job_id, source, digest, units)


def docx_table(rows, table=0, first_paragraph=0, part="body"):
    units, p = [], first_paragraph
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            if text:
                units.append(ContentUnit(f"t{table}r{r}c{c}", text, Locator("docx_part", part=part, paragraph=p,
                                                                             table=table, row=r, col=c)))
            p += 1
    return units


def sheet(rows, table=0):
    return [ContentUnit(f"s{table}r{r}c{c}", text, Locator("xlsx_cell", table=table, row=r, col=c))
            for r, row in enumerate(rows) for c, text in enumerate(row) if text]


@pytest.fixture()
def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def shared(result, unit_id):
    return result.redacted_units[unit_id]


# -- the shared vocabulary ----------------------------------------------------------------------
@pytest.mark.parametrize("value", ["128/82", "76", "36.8 C", "71 kg", "18", "7.4", "1.12", "<0.5", "15 mg weekly",
                                   "1 mg daily", "2+", "positive", "98 %", "120 bpm", "4.2 mmol/L", "N/A"])
def test_d45_measurements_have_the_measure_shape(value):
    assert measure_like(value)


@pytest.mark.parametrize("value", ["4482913", "Maria Gonzalez", "(419) 555-0182", "43604", "1450 Maple Ridge Road",
                                   "03/14/1961", "maria.g@examplemail.com"])
def test_d45_identifiers_never_have_the_measure_shape(value):
    assert not measure_like(value)


def test_d45_headers_name_identifier_and_clinical_columns():
    assert header_category("Patient name") == "PATIENT"
    assert header_category("Date of birth") == "DATE"
    assert header_category("Ordering physician") == "DOCTOR"
    assert header_category("MRN") == "MRN"
    assert all(clinical_header(h) for h in ("BP", "Pulse", "Temp", "Weight", "Result", "Dose", "Unit"))
    assert not clinical_header("Notes") and not clinical_header("Patient name")
    assert label_like("Address 2") and not label_like("4482913") and not label_like("128/82")


def test_d45_a_title_row_above_the_header_is_not_the_header():
    rows = {0: {0: BANNER}, 1: {0: "Patient name", 1: "MRN", 2: "Result"}, 2: {0: "Maria Gonzalez", 1: "4482913", 2: "18"}}
    assert find_header_row(rows) == 1
    assert find_header_row({0: {0: "Maria Gonzalez", 1: "18"}, 1: {0: "Daniel Okafor", 1: "42"}}) is None


# -- Word table of vital signs -------------------------------------------------------------------
VITALS = [["BP", "Pulse", "Temp", "Weight"], ["128/82", "76", "36.8 C", "71 kg"]]
MODEL_ON_VITALS = dict(spans=[("128/82", "ZIP", 0.9), ("76", "ZIP", 0.8), ("BP", "ORGANIZATION", 0.7)],
                       review=[("Pulse", "PERSON", "near_miss"), ("Temp", "PERSON", "near_miss"),
                               ("36.8 C", "STREET", "near_miss")])


def test_d45_vital_signs_in_a_word_table_keep_their_values_and_names(engine, monkeypatch):
    inject(engine, monkeypatch, **MODEL_ON_VITALS)
    result = engine.process_document(doc_of(docx_table(VITALS)))
    assert [f for f in result.findings] == []
    for r, row in enumerate(VITALS):
        for c, text in enumerate(row):
            assert shared(result, f"t0r{r}c{c}") == text


def test_d45_kept_table_values_do_not_stop_the_download(engine, monkeypatch):
    inject(engine, monkeypatch, **MODEL_ON_VITALS)
    result = engine.process_document(doc_of(docx_table(VITALS)))
    protected = engine.left_as_written(result.job_id)
    assert {"BP", "Pulse", "Temp", "Weight", "128/82", "76", "36.8 C", "71 kg"} <= set(protected)


def test_d45_a_name_in_a_vitals_table_header_is_still_found(engine, monkeypatch):
    # Only labels the app knows are skipped; any other header cell is checked like text.
    rows = [["Maria Gonzalez", "Pulse"], ["128/82", "76"]]
    inject(engine, monkeypatch, spans=[("Maria Gonzalez", "PERSON", 0.95)])
    result = engine.process_document(doc_of(docx_table(rows)))
    assert tokens(shared(result, "t0r0c0"), "PERSON") or tokens(shared(result, "t0r0c0"), "PATIENT")
    assert shared(result, "t0r1c1") == "76"


def test_d45_a_key_value_table_takes_each_row_label(engine, monkeypatch):
    rows = [["Patient", "Maria Gonzalez"], ["MRN", "4482913"], ["Weight", "71 kg"], ["Pulse", "76"]]
    inject(engine, monkeypatch, spans=[("76", "ZIP", 0.8)])
    result = engine.process_document(doc_of(docx_table(rows)))
    assert tokens(shared(result, "t0r0c1"), "PATIENT")
    assert tokens(shared(result, "t0r1c1"), "MRN")
    assert shared(result, "t0r2c1") == "71 kg" and shared(result, "t0r3c1") == "76"
    assert shared(result, "t0r0c0") == "Patient" and shared(result, "t0r1c0") == "MRN"


def test_d45_a_free_text_cell_in_a_clinical_column_is_still_checked(engine, monkeypatch):
    rows = [["Test", "Result"], ["CRP", "18"], ["Comment", "called Maria Gonzalez at (419) 555-0182"]]
    result = engine.process_document(doc_of(docx_table(rows)))
    assert tokens(shared(result, "t0r2c1"), "PHONE")
    assert shared(result, "t0r1c1") == "18"


# -- workbook with a title row ------------------------------------------------------------------
LAB = [[BANNER], ["Patient name", "MRN", "Date of birth", "Test", "Result", "Unit", "Collected", "Ordering physician"],
       ["Maria Gonzalez", "4482913", "1961-03-14", "CRP", "18", "mg/L", "2026-10-28", "Helen Park"],
       ["Maria Gonzalez", "4482913", "1961-03-14", "ESR", "42", "mm/h", "2026-10-28", "Helen Park"],
       ["Daniel Okafor", "5531208", "1958-07-02", "HbA1c", "7.4", "%", "2026-10-30", "Priya Raman"],
       ["Grace Liu", "6620417", "1933-01-09", "Creatinine", "1.12", "mg/dL", "2026-11-01", "Priya Raman"]]
MODEL_ON_LAB = dict(spans=[("42", "ZIP", 0.8), ("7.4", "ZIP", 0.8), ("1.12", "IP", 0.8), ("5531208", "PHONE", 0.9),
                           ("6620417", "PHONE", 0.9), ("Daniel Okafor", "PERSON", 0.9), ("Grace Liu", "PERSON", 0.9)])


def test_d45_a_sheet_with_a_title_row_is_planned_from_its_real_header(engine, monkeypatch):
    inject(engine, monkeypatch, **MODEL_ON_LAB)
    result = engine.process_document(doc_of(sheet(LAB), source="xlsx"))
    for r in (2, 3, 4, 5):
        assert tokens(shared(result, f"s0r{r}c0"), "PATIENT"), r          # every patient is a patient
        assert tokens(shared(result, f"s0r{r}c1"), "MRN"), r              # every record number is an MRN
        assert tokens(shared(result, f"s0r{r}c7"), "DOCTOR"), r
        assert shared(result, f"s0r{r}c4") == LAB[r][4]                   # results kept
        assert shared(result, f"s0r{r}c3") == LAB[r][3]
        assert shared(result, f"s0r{r}c5") == LAB[r][5]
    assert shared(result, "s0r2c2") == "1961"                             # dates to the year
    assert "1933" not in shared(result, "s0r5c2")                         # a year that shows an age over 89
    assert all(shared(result, f"s0r1c{c}") == LAB[1][c] for c in range(8))
    plans = {p["header"]: p for p in engine.column_plans(result.job_id)}
    assert plans["Result"]["action"] in ("clinical", "skip") and plans["MRN"]["category"] == "MRN"
    assert plans["Unit"]["action"] == "clinical"


def test_d45_the_title_row_itself_is_still_checked(engine, monkeypatch):
    rows = [["Labs for Maria Gonzalez, MRN 4482913"]] + LAB[1:]
    inject(engine, monkeypatch, spans=[("Maria Gonzalez", "PERSON", 0.95)])
    result = engine.process_document(doc_of(sheet(rows), source="xlsx"))
    assert tokens(shared(result, "s0r0c0"), "MRN")


def test_d45_a_name_column_of_drugs_is_not_taken_for_patients(engine):
    rows = [["Name", "Dose", "Route"], ["methotrexate", "15 mg weekly", "oral"], ["folic acid", "1 mg daily", "oral"]]
    result = engine.process_document(doc_of(docx_table(rows)))
    assert shared(result, "t0r1c0") == "methotrexate" and shared(result, "t0r2c1") == "1 mg daily"


def test_d45_a_workbook_download_re_scan_passes_kept_results(engine, monkeypatch):
    inject(engine, monkeypatch, **MODEL_ON_LAB)
    result = engine.process_document(doc_of(sheet(LAB), source="xlsx"))
    csv = "\n".join(",".join(f'"{shared(result, f"s0r{r}c{c}")}"' if f"s0r{r}c{c}" in result.redacted_units else ""
                             for c in range(len(LAB[1]))) for r in range(len(LAB))) + "\n"
    assert engine.rescan_export(csv.encode(), result, table=0) == []


# -- labels and monograms on a PDF page ------------------------------------------------------------
def page_blocks(texts):
    return [ContentUnit(f"b{i}", t, Locator("page_block", page=1, bbox=(72, 72 + 20 * i, 300, 88 + 20 * i)))
            for i, t in enumerate(texts)]


def test_d45_a_column_name_alone_on_a_page_is_not_a_name(engine, monkeypatch):
    inject(engine, monkeypatch, review=[("Dose", "PERSON", "near_miss"), ("Temp", "PERSON", "near_miss")])
    result = engine.process_document(doc_of(page_blocks(["Medication", "Dose", "Started", "Temp"]), source="pdf"))
    assert result.findings == []


def test_d45_a_letterhead_monogram_is_not_a_name(engine, monkeypatch):
    inject(engine, monkeypatch, review=[("LR", "PERSON", "near_miss")])
    result = engine.process_document(doc_of(page_blocks(["Lakeview Rheumatology Associates", "LR"]), source="pdf"))
    assert not [f for f in result.findings if f.unit_id == "b1"]


def test_d45_initials_in_a_sentence_are_still_asked_about(engine, monkeypatch):
    inject(engine, monkeypatch, review=[("JD", "PERSON", "near_miss")])
    result = engine.process_document(doc_of(page_blocks(["JD presented with knee pain."]), source="pdf"))
    assert [f for f in result.findings if f.unit_id == "b0"]


def test_d45_a_table_found_on_a_pdf_page_is_read_by_column(engine, monkeypatch):
    rows = [["Medication", "Dose", "Started"], ["Methotrexate", "15 mg weekly", "2019"], ["Prednisone", "5 mg daily", "Oct 2026"]]
    units = [ContentUnit(f"p{r}{c}", text, Locator("page_block", page=1, bbox=(72 + 150 * c, 300 + 18 * r, 200 + 150 * c, 312 + 18 * r),
                                                     table=0, row=r, col=c))
             for r, row in enumerate(rows) for c, text in enumerate(row)]
    inject(engine, monkeypatch, review=[("Dose", "PERSON", "near_miss")])
    result = engine.process_document(doc_of(units, source="pdf"))
    assert shared(result, "p01") == "Dose" and shared(result, "p11") == "15 mg weekly"
    assert shared(result, "p22") == "2026"                                # a month and year: the year only
