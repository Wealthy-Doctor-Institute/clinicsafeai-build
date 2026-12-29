"""What ends a line on a screen ends it for the rules, in every type of file (R3.2 to R3.5, D-65). The rules know "\\n"
only: a lone "\\r" in a form, a sheet or a JSON value joined two lines, and the name at the end of the first went out
unmarked. Synthetic data only."""

import json

import pytest

from documents import CsvAdapter, DocumentWriter, DocxAdapter, JsonAdapter, TxtAdapter, XlsxAdapter
from documents.pdf_adapter import PdfAdapter
from tests.fixtures.synthetic import generate

from .test_form_values import form
from .test_pdf_layout import checked

BREAKS = {"cr": "\r", "crlf": "\r\n", "line": "\u2028", "paragraph": "\u2029", "next line": "\x85", "tab": "\v", "page": "\f"}
IN_XML = {k: v for k, v in BREAKS.items() if v not in "\v\f"}         # XML has no place for the other two
NOTE = "Seen today{0}Emergency contact: Rosa Delgado{0}Address: 12 Lake Road"
LINES = NOTE.format("\n")


def _sheet(text: str) -> bytes:
    """A workbook whose one cell holds `text`, written as it stands."""
    cell = f'<c r="A1" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'
    return generate.build_xlsx([("Notes", generate._xl_sheet([(1, [cell], False)]), False)])


def _as_xml(text: str) -> str:
    return text.replace("\r", "&#13;").replace("\n", "&#10;")


def _pdf_text(text: str) -> str:
    return "<FEFF" + text.encode("utf-16-be").hex() + ">"


def _hides_the_name(data: bytes, adapter, fmt: str) -> None:
    fixture = generate.Fixture(f"note.{fmt}", data, [])
    doc, result, _, _ = checked(fixture, adapter)
    assert "Rosa Delgado" not in " ".join(result.redacted_units.values())
    if fmt != "pdf":
        out = DocumentWriter().write(doc, result, fmt, source=data)
        assert b"Delgado" not in out


@pytest.mark.parametrize("sep", BREAKS.values(), ids=BREAKS)
@pytest.mark.parametrize("fmt", ["txt", "csv", "json"])
def test_r3_2_r3_3_a_line_break_of_any_kind_ends_a_line_of_text(fmt, sep):
    text = NOTE.format(sep)
    data = {"txt": text, "csv": f'note\r\n"{text}"\r\n', "json": json.dumps({"note": text})}[fmt].encode()
    adapter = {"txt": TxtAdapter, "csv": CsvAdapter, "json": JsonAdapter}[fmt]()
    assert LINES in adapter.read(data, "job-b").units[-1].text
    _hides_the_name(data, adapter, fmt)


@pytest.mark.parametrize("sep", IN_XML.values(), ids=IN_XML)
def test_r3_4_a_line_break_of_any_kind_ends_a_line_of_a_word_paragraph(sep):
    text = NOTE.format(sep)
    run = f'<w:r><w:t xml:space="preserve">{_as_xml(text)}</w:t></w:r>'
    data = generate.minimal_docx(run)
    unit = DocxAdapter().read(data, "job-b").units[0]
    assert [line.rstrip() for line in unit.text.split("\n")] == LINES.split("\n") and len(unit.text) == len(text)
    _hides_the_name(data, DocxAdapter(), "docx")


@pytest.mark.parametrize("sep", [*map(_as_xml, IN_XML.values()), "_x000D_", "_x000D_\n", "_x000d__x000a_", "_x000B_"])
def test_r3_3_a_line_break_of_any_kind_ends_a_line_of_a_sheet_cell(sep):
    """Excel writes a break that XML would lose as "_x000D_"."""
    data = _sheet(NOTE.format(sep))
    assert [u.text for u in XlsxAdapter().read(data, "job-b").units if not u.hidden] == [LINES]
    _hides_the_name(data, XlsxAdapter(), "xlsx")


@pytest.mark.parametrize("with_source", [True, False])
def test_r3_3_a_letter_a_sheet_writes_by_its_number_is_that_letter_and_a_text_like_one_stays(with_source):
    """Before, "R_x006F_sa" was checked as it is stored and shown as "Rosa" once the download was opened."""
    data = _sheet("Contact: R_x006F_sa Delgado, smile _xD83D__xDE00_, code _x005F_x0041_")
    doc, result, _, _ = checked(generate.Fixture("note.xlsx", data, []), XlsxAdapter())
    cell = next(u for u in doc.units if not u.hidden)
    assert cell.text == "Contact: Rosa Delgado, smile \U0001f600, code _x0041_"
    out = DocumentWriter().write(doc, result, "xlsx", source=data if with_source else None)
    back = next(u.text for u in XlsxAdapter().read(out, "job-c").units if not u.hidden)
    assert back == result.redacted_units[cell.unit_id] and "Rosa" not in back


@pytest.mark.parametrize("sep", BREAKS.values(), ids=BREAKS)
@pytest.mark.parametrize("stored", ["string", "stream"])
def test_r3_5_a_line_break_of_any_kind_ends_a_line_of_a_form_value(stored, sep):
    text = NOTE.format(sep)
    field = "/FT /Tx /Ff 4096 /T (history) /V {} /Rect [150 560 460 660]"
    if stored == "string":
        data = form(field.format(_pdf_text(text))).data
    else:
        pdf = generate.PdfBuilder()
        number = pdf.stream("", b"\xfe\xff" + text.encode("utf-16-be"))
        pdf.page(generate.text_stream(["Form"]), ["<< /Type /Annot /Subtype /Widget " + field.format(f"{number} 0 R") + " >>"])
        data = pdf.build()
    unit = next(u for u in PdfAdapter().read(data, "job-b").units if u.locator.field == "form_value")
    assert unit.text == LINES
    assert len({b[1] for b in unit.char_boxes if b}) == 3                       # on three lines of the page
    _hides_the_name(data, PdfAdapter(), "pdf")


def test_r3_6_a_line_break_of_any_kind_ends_a_line_of_a_note():
    pdf = generate.PdfBuilder()
    pdf.page(generate.text_stream(["Form"]), [f"<< /Type /Annot /Subtype /Text /Contents {_pdf_text(NOTE.format(sep))} /Rect [9 9 20 20] >>"
                                              for sep in BREAKS.values()])
    assert [u.text for u in PdfAdapter().read(pdf.build(), "job-b").units if u.hidden] == [LINES] * len(BREAKS)


def test_a_text_with_positions_keeps_its_length():
    from documents._text import same_breaks

    text = "one\r\ntwo\rthree\u2028four"
    assert same_breaks(text) == "one \ntwo\nthree\nfour" and len(same_breaks(text)) == len(text)


def test_r5_2_a_json_value_nothing_was_changed_in_keeps_its_own_line_breaks():
    data = json.dumps({"plan": "Rest.\r\nFluids.", "contact\rname": "Rosa Delgado"}).encode()
    doc, result, _, _ = checked(generate.Fixture("n.json", data, []), JsonAdapter())
    out = json.loads(DocumentWriter().write(doc, result, "json", source=data))
    assert out["plan"] == "Rest.\r\nFluids." and "Delgado" not in str(out)


def test_r3_3_a_csv_file_with_lone_carriage_returns_is_split_by_its_first_line():
    data = b"name;note\rRosa Delgado;one, two, three, four\rAlan Turing;five, six\r"
    doc = CsvAdapter().read(data, "job-b")
    assert [(u.locator.row, u.locator.col) for u in doc.units] == [(r, c) for r in range(3) for c in range(2)]


def test_sec11_a_cell_that_starts_with_a_break_and_a_formula_is_text():
    data = b'note\n"\r=HYPERLINK(""http://example.org"")"\n'
    doc, result, _, _ = checked(generate.Fixture("n.csv", data, []), CsvAdapter())
    assert b"\"'" in DocumentWriter().write(doc, result, "csv", source=data)
