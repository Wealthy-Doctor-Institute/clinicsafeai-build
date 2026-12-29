"""Sheets with their labels down the side (R3.3, R4.2, D-45): a form ("Patient name | ...", "MRN | ...") and a lab
flowsheet with the dates across the top. The first row was taken for the header there, so every label under "Patient
name" became a code of a patient, and every test under "Date" a date. Synthetic data only."""
import io

import openpyxl
import pytest

from contracts.tables import label_columns
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import CsvAdapter, XlsxAdapter
from documents.export import DocumentWriter
from tests.test_tables_2026_12_09 import doc_of, docx_table

FORM = [["Patient name", "Marisol Etxeberria"], ["DOB", "07/08/1949"], ["MRN", "4182"], ["Diagnosis", "Rheumatoid arthritis"],
        ["Hgb", 12.1], ["Phone", "419-555-0133"], ["Plan", "start sulfasalazine"]]
FLOWSHEET = [["Date", "2024-01-08", "2024-03-08", "2024-05-08", "2024-07-08"], ["CRP", 22, 14, 9, 5], ["ESR", 40, 30, 22, 18],
             ["DAS28", 5.1, 4, 3.3, 2.9], ["MTX", "15 mg", "20 mg", "20 mg", "20 mg"]]
SIDE_BY_SIDE = [["Patient", "Marisol Etxeberria", "Tobias Wren", "Bo Li", "Ana Ruiz"], ["MRN", "4182", "4183", "4184", "4185"],
                ["CRP", 22, 14, 9, 5], ["ESR", 40, 30, 22, 18]]
PAIRS = [["Name:", "Marisol Etxeberria", None, "MRN:", "4182"], ["Date of birth:", "07/08/1949", None, "Provider:", "Lena Hart"],
         ["Weight:", "71 kg", None, "Pulse:", 76]]
FIELD_VALUE = [["Field", "Value"], ["Patient name", "Marisol Etxeberria"], ["MRN", "4182"], ["Weight", "71 kg"]]


@pytest.fixture()
def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def workbook(rows) -> bytes:
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def shared(engine, rows, kind="xlsx"):
    """The rows of the version to share, as text, and the findings of the re-scan of the download."""
    if kind == "xlsx":
        data, adapter = workbook(rows), XlsxAdapter()
    else:
        data = "\n".join(",".join("" if v is None else str(v) for v in row) for row in rows).encode()
        adapter = CsvAdapter()
    doc = adapter.read(data, "job-labels")
    result = engine.process_document(doc)
    out = [[""] * max(len(r) for r in rows) for _ in rows]
    for u in doc.units:
        if not u.hidden:
            out[u.locator.row][u.locator.col] = result.redacted_units[u.unit_id]
    writer = DocumentWriter()
    written = writer.write(doc, result, kind, source=data)
    hits = [f for table, text in writer.read_back(written, kind) for f in engine.rescan_export(text, result, table)]
    return out, hits


@pytest.mark.parametrize("kind", ["xlsx", "csv"])
def test_r4_2_a_form_keeps_its_labels_and_hides_what_stands_beside_them(engine, kind):
    out, hits = shared(engine, FORM, kind)
    assert [row[0] for row in out] == [row[0] for row in FORM]
    assert out[0][1].startswith("[PATIENT-") and out[1][1] == "1949" and out[2][1].startswith("[MRN-")
    assert out[3][1] == "Rheumatoid arthritis" and out[4][1] == "12.1" and out[5][1].startswith("[PHONE-")
    assert out[6][1] == "start sulfasalazine" and hits == []


@pytest.mark.parametrize("kind", ["xlsx", "csv"])
def test_r4_2_a_flowsheet_with_the_dates_across_keeps_the_names_of_its_tests(engine, kind):
    out, hits = shared(engine, FLOWSHEET, kind)
    assert [row[0] for row in out] == ["Date", "CRP", "ESR", "DAS28", "MTX"] and hits == []
    assert out[0][1:] == ["2024"] * 4 and out[1][1:] == ["22", "14", "9", "5"] and out[4][1:] == ["15 mg", "20 mg", "20 mg", "20 mg"]


def test_r4_2_patients_side_by_side_are_hidden_and_the_labels_kept(engine):
    out, hits = shared(engine, SIDE_BY_SIDE)
    assert [row[0] for row in out] == ["Patient", "MRN", "CRP", "ESR"] and hits == []
    assert all(v.startswith("[PATIENT-") for v in out[0][1:]) and all(v.startswith("[MRN-") for v in out[1][1:])
    assert out[2][1:] == ["22", "14", "9", "5"]


def test_r4_2_a_form_with_two_labels_on_a_line(engine):
    out, hits = shared(engine, PAIRS)
    assert [(row[0], row[3]) for row in out] == [("Name:", "MRN:"), ("Date of birth:", "Provider:"), ("Weight:", "Pulse:")]
    assert out[0][1].startswith("[PATIENT-") and out[0][4].startswith("[MRN-") and out[1][4].startswith("[DOCTOR-")
    assert (out[1][1], out[2][1], out[2][4]) == ("1949", "71 kg", "76") and hits == []


def test_r4_2_a_short_record_number_beside_its_label_under_value_is_hidden(engine):
    out, _ = shared(engine, FIELD_VALUE)
    assert out[1][1].startswith("[PATIENT-") and out[2][1].startswith("[MRN-") and out[3][1] == "71 kg"


@pytest.mark.parametrize("colon", [":", ""])
def test_r4_2_a_flowsheet_under_the_lines_that_name_the_patient(engine, colon):
    rows = [["Name", "Marisol Etxeberria", None, "MRN", "4182"], ["DOB", "07/08/1949", None, "Provider", "Lena Hart"],
            ["Date", "2024-01-08", "2024-03-08", "2024-05-08", "2024-07-08"], ["CRP", 22, 14, 9, 5], ["DAS28", 5.1, 4, 3.3, 2.9],
            ["Physician", "Lena Hart", "Lena Hart", "Ana Ruiz", "Ana Ruiz"], ["MTX", "15 mg", "20 mg", "20 mg", "20 mg"]]
    rows = [[v + colon if c in (0, 3) and r < 2 else v for c, v in enumerate(row)] for r, row in enumerate(rows)]
    out, hits = shared(engine, rows)
    assert [row[0] for row in out] == [row[0] for row in rows] and hits == []
    assert out[0][1].startswith("[PATIENT-") and out[0][3] == "MRN" + colon and out[0][4].startswith("[MRN-")
    assert out[1][3] == "Provider" + colon and out[1][4].startswith("[DOCTOR-") and out[3][1:] == ["22", "14", "9", "5"]
    assert all(v.startswith("[DOCTOR-") for v in out[5][1:])


def test_r4_2_a_surname_that_is_a_label_word_is_still_a_name(engine):
    out, _ = shared(engine, [["MRN", "4182"], ["Patient name", "Street"], ["Weight", "71 kg"]])
    assert out[1][1].startswith("[PATIENT-")


@pytest.mark.parametrize("rows", [
    [["Test", "Patient name", "Result"], ["CRP", "Marisol Etxeberria", "12"], ["ESR", "Bo Li", "40"]],
    [["Test", "Result", "Units", "Ref"], ["CRP", "12", "mg/L", "<5"], ["ESR", "40", "mm/h", "0-20"]],
    [["Patient name", "MRN", "CRP"], ["Marisol Etxeberria", "4182", "12"], ["Bo Li", "4183", "3"]],
    [["Date", "Patient name", "Contact"], ["2024-01-08", "Marisol Etxeberria", "Phone"], ["2024-01-09", "Bo Li", "Email"]],
    [["Contact", "Patient name", "Notes"], ["Phone", "Marisol Etxeberria", "refill"], ["Email", "Bo Li", "lab"]],
    [["Patient name"], ["Marisol Etxeberria"], ["Bo Li"]],
    [["Marisol Etxeberria", "4182"], ["Bo Li", "4183"]],
])
def test_r4_2_a_table_with_its_labels_on_top_is_read_as_before(rows):
    assert label_columns({r: dict(enumerate(row)) for r, row in enumerate(rows)}) == set()


@pytest.mark.parametrize("rows", [PAIRS, SIDE_BY_SIDE])
def test_r4_2_a_word_table_with_its_labels_beside_the_values(engine, rows):
    rows = [["" if v is None else str(v) for v in row] for row in rows]
    result = engine.process_document(doc_of(docx_table(rows)))
    out = [[result.redacted_units.get(f"t0r{r}c{c}", "") for c in range(len(row))] for r, row in enumerate(rows)]
    assert [row[0] for row in out] == [row[0] for row in rows]
    if rows[0][0] == "Name:":
        assert [row[3] for row in out] == ["MRN:", "Provider:", "Pulse:"] and out[0][4].startswith("[MRN-")
    assert "4182" not in str(out) and "Etxeberria" not in str(out)
