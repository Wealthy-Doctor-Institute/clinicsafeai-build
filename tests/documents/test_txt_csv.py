"""TXT and CSV adapters (R3.2, R3.3). Synthetic data only."""

import codecs
import hashlib

from contracts import CATEGORIES, DocumentAdapter
from documents import CsvAdapter, TxtAdapter
from documents.csv_adapter import header_category
from tests.fixtures.synthetic import generate


def test_r3_2_txt_units_are_paragraphs_with_exact_text():
    fixture = generate.txt_note()
    doc = TxtAdapter().read(fixture.data, "job-1")
    assert isinstance(TxtAdapter(), DocumentAdapter)
    assert doc.validate() == [] and doc.unsupported == [] and doc.warnings == []
    assert doc.source_type == "txt" and doc.sha256 == hashlib.sha256(fixture.data).hexdigest()
    assert [u.text for u in doc.units] == [
        "Patient: Maria Gonzalez  MRN: 4482913\nDOB: 03/14/1961  Phone: (419) 555-0182",
        "Assessment: seropositive RA; methotrexate 15 mg weekly.\nPlan: recheck CBC and LFTs in 8 weeks.",
        "Email: maria.gonzalez@example.org",
    ]
    assert [u.locator.paragraph for u in doc.units] == [0, 1, 2]
    assert all(u.locator.kind == "text" and not u.hidden for u in doc.units)


def test_r3_2_txt_byte_order_mark_and_windows_line_ends():
    data = codecs.BOM_UTF8 + generate.TXT_NOTE.replace("\n", "\r\n").encode("utf-8")
    doc = TxtAdapter().read(data, "job-1")
    assert doc.units[0].text.startswith("Patient: Maria Gonzalez") and "\r" not in doc.units[0].text
    assert doc.warnings == []


def test_r3_2_txt_windows_1252_fallback_warns():
    doc = TxtAdapter().read(generate.txt_cp1252().data, "job-1")
    assert "Sjögren’s syndrome – stable" in doc.units[1].text
    assert len(doc.warnings) == 1 and doc.unsupported == []


def test_r3_2_txt_utf16_with_mark_is_read_with_a_warning():
    doc = TxtAdapter().read(generate.TXT_NOTE.encode("utf-16"), "job-1")
    assert doc.units[0].text.startswith("Patient: Maria Gonzalez") and len(doc.warnings) == 1


def test_r3_7_txt_binary_data_is_unsupported_not_guessed():
    for data in (b"Patient: Maria\x00Gonzalez", generate.TXT_NOTE.encode("utf-16-le")):
        doc = TxtAdapter().read(data, "job-1")
        assert doc.units == [] and len(doc.unsupported) == 1
        assert "Maria" not in doc.unsupported[0]


def test_txt_empty_file_has_no_units():
    doc = TxtAdapter().read(b"", "job-1")
    assert doc.units == [] and doc.unsupported == [] and doc.validate() == []


def test_r3_3_csv_every_cell_is_a_unit_with_row_and_column():
    fixture = generate.csv_table()
    doc = CsvAdapter().read(fixture.data, "job-1")
    assert isinstance(CsvAdapter(), DocumentAdapter)
    assert doc.validate() == [] and doc.unsupported == []
    assert len(doc.units) == sum(len(row) for row in generate.CSV_ROWS)
    cells = {(u.locator.row, u.locator.col): u for u in doc.units}
    for r, row in enumerate(generate.CSV_ROWS):
        for c, value in enumerate(row):
            assert cells[(r, c)].text == value and cells[(r, c)].locator.kind == "csv_cell"


def test_r3_3_csv_known_headers_classify_their_columns():
    doc = CsvAdapter().read(generate.csv_table().data, "job-1")
    by_row = {}
    for u in doc.units:
        by_row.setdefault(u.locator.row, []).append(u.column_category)
    assert by_row[0] == [None] * 9                                  # the header row itself is free text
    expected = ["MRN", "PATIENT", "DATE", "PHONE", "EMAIL", "STREET", "HEALTH_PLAN", None, None]
    assert by_row[1] == expected and by_row[2] == expected


def test_r3_3_header_names_are_matched_loosely_and_map_to_known_categories():
    assert header_category(" Date of Birth ") == "DATE"
    assert header_category("member_id") == "HEALTH_PLAN"
    assert header_category("E-mail") == "EMAIL"
    assert header_category("Diagnosis") is None
    for header in ("MRN", "DOB", "Name", "Phone", "Email", "Address", "Member ID"):
        assert header_category(header) in CATEGORIES


def test_r3_3_csv_semicolon_separator_and_quoted_cells():
    doc = CsvAdapter().read(generate.csv_table(";").data, "job-1")
    cells = {(u.locator.row, u.locator.col): u.text for u in doc.units}
    assert cells[(2, 5)] == "88 Harbor Road, Apt 4" and cells[(1, 0)] == "4482913"


def test_r3_3_csv_rows_longer_than_the_header_are_kept_as_free_text():
    doc = CsvAdapter().read(b"MRN,Notes\n4482913,stable,Phone: (419) 555-0182\n", "job-1")
    extra = [u for u in doc.units if u.locator.row == 1 and u.locator.col == 2]
    assert extra[0].text == "Phone: (419) 555-0182" and extra[0].column_category is None
    assert doc.validate() == []


def test_r3_7_csv_binary_data_is_unsupported():
    doc = CsvAdapter().read(b"MRN,Name\n\x00\x01\x02", "job-1")
    assert doc.units == [] and len(doc.unsupported) == 1
