"""Excel adapter and writer (contract 0.4.0; R3.1, R3.3, R3.6, R3.7, R5.2). Synthetic data only."""

import io
import sys
import zipfile
from pathlib import Path

import pytest

from contracts import DocumentResult
from documents.export import DocumentWriter
from documents.inventory import MACROS, UNREADABLE_FILE
from documents.xlsx_adapter import HIDDEN_PARTS, XlsxAdapter, classify_part, serial_to_text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"))
import generate  # noqa: E402


def units_with(doc, value):
    return [u for u in doc.units if value in u.text]


def test_r3_6_every_seeded_identifier_is_a_unit_and_hidden_ones_are_hidden():
    fixture = generate.xlsx_workbook()
    doc = XlsxAdapter().read(fixture.data, "job-x")
    assert doc.validate() == [] and doc.unsupported == []
    for gold in fixture.gold:
        found = units_with(doc, gold["value"])
        assert found, gold
        assert any(u.hidden == gold["hidden"] for u in found), gold


def test_r3_3_header_names_give_columns_a_category_below_the_header_only():
    doc = XlsxAdapter().read(generate.xlsx_workbook().data, "job-x")
    by_text = {u.text: u for u in doc.units if not u.hidden}
    assert by_text["Maria Gonzalez"].column_category == "PATIENT"
    assert by_text["4482913"].column_category == "MRN"
    assert by_text["(419) 555-0182"].column_category == "PHONE"
    assert by_text["Name"].column_category is None                       # the header itself stays readable
    assert by_text["Rheumatoid arthritis"].column_category is None        # free-text column: scanned


def test_a_number_shown_as_a_date_is_read_as_that_date():
    doc = XlsxAdapter().read(generate.xlsx_workbook().data, "job-x")
    cell = next(u for u in doc.units if u.text == "1961-03-14")
    assert cell.column_category == "DATE" and not cell.hidden
    assert serial_to_text(22354, False) == "1961-03-14"
    assert serial_to_text(0, True) == "1904-01-01"
    assert serial_to_text(45000.5, False) == "2023-03-15 12:00:00"
    assert serial_to_text(-1, False) is None


def test_hidden_rows_sheets_comments_formulas_and_names_are_hidden_with_a_warning():
    doc = XlsxAdapter().read(generate.xlsx_workbook().data, "job-x")
    assert HIDDEN_PARTS in doc.warnings
    for value in ("Hidden Row Person", "(419) 555-0123", "Gonzalez follow-up", "Pharmacy Phone",
                  "Dana Whitfield", "Alan Reyes", "Lead_Contact", '"Email: owen.bradley@example.org"'):
        assert units_with(doc, value) and all(u.hidden for u in units_with(doc, value)), value
    authors = [u for u in doc.units if u.text in ("Dana Whitfield", "Alan Reyes")]
    assert all(u.column_category == "PERSON" for u in authors)


def test_r3_7_macros_and_embedded_objects_block_release():
    assert MACROS in XlsxAdapter().read(generate.xlsx_with_macros().data, "j").unsupported
    assert classify_part("xl/embeddings/oleObject1.bin") == "unsupported"
    assert classify_part("xl/activeX/activeX1.xml") == "unsupported"
    assert classify_part("xl/pivotCache/pivotCacheRecords1.xml") == "sweep"   # cached copies of cells are read
    assert classify_part("xl/charts/chart1.xml") == "sweep"


@pytest.mark.parametrize("data", [b"not a zip file", b"PK\x03\x04 broken", b"\xd0\xcf\x11\xe0 password-protected"])
def test_an_unreadable_workbook_is_blocked(data):
    doc = XlsxAdapter().read(data, "j")
    assert doc.unsupported == [UNREADABLE_FILE] and doc.units == []


def test_a_cell_pointing_at_a_missing_shared_string_blocks_the_file():
    sheets, extra, _ = generate.xlsx_parts()
    data = generate.build_xlsx(sheets, extra, shared=[])            # B2 points at string 0, which is missing
    assert XlsxAdapter().read(data, "j").unsupported == [UNREADABLE_FILE]


def _redacted(doc, replace):
    return DocumentResult(doc.job_id, [], {u.unit_id: replace(u.text) for u in doc.units}, "PASS")


def test_r5_2_xlsx_download_is_a_new_workbook_from_redacted_cells_only():
    doc = XlsxAdapter().read(generate.xlsx_workbook().data, "job-x")
    result = _redacted(doc, lambda text: "R" if any(ch.isalpha() for ch in text) else text)
    data = DocumentWriter().write(doc, result, "xlsx")
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        names = set(package.namelist())
        everything = b"".join(package.read(n) for n in names)
    assert names == {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels",
                     "xl/worksheets/sheet1.xml"}                     # hidden sheet, comments, properties: gone
    for value in (b"Gonzalez", b"Whitfield", b"Reyes", b"Hidden Row", b"555-0123", b"Lead_Contact", b"<f>"):
        assert value not in everything
    assert b'name="Sheet1"' in everything
    back = XlsxAdapter().read(data, "export")
    assert back.unsupported == []
    hidden = [u for u in back.units if u.hidden]
    assert [(u.locator.field, u.text) for u in hidden] == [("sheet_name", "Sheet1")]   # the only hidden text
    assert "4482913" in [u.text for u in back.units]                  # a plain number stays a number


def test_r5_5_a_spreadsheet_download_has_no_header_line():
    doc = XlsxAdapter().read(generate.xlsx_workbook().data, "job-x")
    with pytest.raises(ValueError):
        DocumentWriter().write(doc, _redacted(doc, str), "xlsx", header="Safe Harbor candidate, 2026-11-25, engine 1")


def test_xlsx_can_also_be_downloaded_as_text_and_markdown():
    doc = XlsxAdapter().read(generate.xlsx_workbook().data, "job-x")
    result = _redacted(doc, str.upper)
    text = DocumentWriter().write(doc, result, "txt").decode()
    assert "RHEUMATOID ARTHRITIS" in text and "HIDDEN ROW PERSON" not in text
    assert "| MRN | NAME |" in DocumentWriter().write(doc, result, "md").decode()


def test_r3_6_a_worksheet_the_workbook_does_not_list_is_still_read_as_hidden_content():
    sheets, extra, shared = generate.xlsx_parts()
    orphan = generate._xl_sheet([(1, [generate._xl_cell("A1", "Orphan contact Phone: (419) 555-0166")], False)])
    extra["xl/worksheets/sheet9.xml"] = orphan
    doc = XlsxAdapter().read(generate.build_xlsx(sheets, extra, shared), "j")
    found = units_with(doc, "(419) 555-0166")
    assert found and all(u.hidden for u in found)


def test_a_chart_sheet_is_read_as_hidden_content_not_refused():
    assert classify_part("xl/chartsheets/sheet1.xml") == "sweep"
    assert classify_part("xl/macrosheets/sheet1.xml") == "unsupported"      # Excel 4 macros block release
