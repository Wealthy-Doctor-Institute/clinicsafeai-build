"""Excel adapter: a workbook with every kind of hidden content, and the parts added when the two
lines of work were joined (D-32, D-38, D-40; R3.1, R3.3, R3.6, R3.7). The adapter and writer
themselves are covered in tests/documents/test_pictures_and_new_formats.py. Synthetic data only."""

import sys
from pathlib import Path

import pytest

from documents.inventory import MACROS, UNREADABLE_FILE
from documents.xlsx_adapter import XlsxAdapter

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


def test_d32_cells_in_hidden_rows_and_sheets_are_read_like_any_other_cell():
    doc = XlsxAdapter().read(generate.xlsx_workbook().data, "job-x")
    for value in ("Hidden Row Person", "(567) 555-0199", "(419) 555-0123"):
        assert units_with(doc, value) and not any(u.hidden for u in units_with(doc, value)), value


def test_formulas_comments_names_and_properties_are_hidden_content():
    doc = XlsxAdapter().read(generate.xlsx_workbook().data, "job-x")
    for value in ("Gonzalez follow-up", "Pharmacy Phone", "Dana Whitfield", "Alan Reyes", "Lead_Contact",
                  '"Email: owen.bradley@example.org"', "Patient: Maria Gonzalez"):
        assert units_with(doc, value) and all(u.hidden for u in units_with(doc, value)), value
    authors = [u for u in doc.units if u.text in ("Dana Whitfield", "Alan Reyes")]
    assert all(u.column_category == "PERSON" for u in authors)


def test_r3_7_macros_block_release():
    assert MACROS in XlsxAdapter().read(generate.xlsx_with_macros().data, "j").unsupported


def test_r3_7_an_excel_4_macro_sheet_blocks_release():
    sheets, extra, shared = generate.xlsx_parts()
    extra["xl/macrosheets/sheet1.xml"] = (
        '<?xml version="1.0"?><xm:macrosheet xmlns:xm="http://schemas.microsoft.com/office/excel/2006/main">'
        '<xm:sheetData/></xm:macrosheet>')
    assert MACROS in XlsxAdapter().read(generate.build_xlsx(sheets, extra, shared), "j").unsupported


def test_r3_6_a_worksheet_the_workbook_does_not_list_is_still_read_as_hidden_content():
    sheets, extra, shared = generate.xlsx_parts()
    extra["xl/worksheets/sheet9.xml"] = generate._xl_sheet(
        [(1, [generate._xl_cell("A1", "Orphan contact Phone: (419) 555-0166")], False)])
    doc = XlsxAdapter().read(generate.build_xlsx(sheets, extra, shared), "j")
    found = units_with(doc, "(419) 555-0166")
    assert found and all(u.hidden for u in found)


def test_r3_6_the_account_behind_a_threaded_comment_is_hidden_content():
    sheets, extra, shared = generate.xlsx_parts()
    extra["xl/persons/person.xml"] = (
        '<?xml version="1.0"?><personList xmlns="http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments">'
        '<person displayName="Dana Whitfield" id="{1}" userId="dana.whitfield@example.org" providerId="AD"/>'
        '</personList>')
    doc = XlsxAdapter().read(generate.build_xlsx(sheets, extra, shared), "j")
    account = units_with(doc, "dana.whitfield@example.org")
    assert account and all(u.hidden for u in account)


def test_r3_6_link_tips_and_picture_descriptions_are_hidden_content():
    sheets, extra, shared = generate.xlsx_parts()
    name, sheet_xml, hidden = sheets[0]
    sheet_xml = sheet_xml.replace("</worksheet>", '<hyperlinks><hyperlink ref="B2" location="Old!A1" '
                                  'display="Chart of Maria Gonzalez" tooltip="Call (419) 555-0177"/></hyperlinks></worksheet>')
    sheets[0] = (name, sheet_xml, hidden)
    extra["xl/drawings/drawing1.xml"] = (
        '<?xml version="1.0"?><xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing">'
        '<xdr:pic><xdr:nvPicPr><xdr:cNvPr id="2" name="Picture 1" descr="Wound photo of Owen Bradley" '
        'title="Seen with Dr. Priya Nair"/></xdr:nvPicPr></xdr:pic></xdr:wsDr>')
    doc = XlsxAdapter().read(generate.build_xlsx(sheets, extra, shared), "j")
    for value in ("Call (419) 555-0177", "Chart of Maria Gonzalez", "Wound photo of Owen Bradley", "Dr. Priya Nair"):
        found = units_with(doc, value)
        assert found and all(u.hidden for u in found), value


@pytest.mark.parametrize("data", [b"not a zip file", b"PK\x03\x04 broken", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1 encrypted"])
def test_an_unreadable_workbook_is_blocked(data):
    doc = XlsxAdapter().read(data, "j")
    assert doc.unsupported == [UNREADABLE_FILE] and doc.units == []


def test_a_cell_pointing_at_a_missing_shared_string_blocks_the_file():
    sheets, extra, _ = generate.xlsx_parts()
    data = generate.build_xlsx(sheets, extra, shared=[])            # B2 points at string 0, which is missing
    assert XlsxAdapter().read(data, "j").unsupported == [UNREADABLE_FILE]
