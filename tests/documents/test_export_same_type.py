"""Same file type out (R5.2, D-25): Word and PDF downloads are new files built from the redacted
text. Each is read back with the upload adapter, as the engine service does before release (R5.4).
Synthetic data only."""

import io
import zipfile

import pytest

from contracts import EXPORT_FORMATS, DocumentResult, ExportNotPossible
from documents import DocumentWriter, DocxAdapter, PdfAdapter, TxtAdapter
from tests.fixtures.synthetic import generate

HEADER = "Safe Harbor candidate, 2026-11-24, engine 1.1.0"


def marked(doc) -> DocumentResult:
    """Every unit's redacted text is a marker, so original text in a download shows a leak."""
    return DocumentResult(doc.job_id, [], {u.unit_id: f"R{i} plan" for i, u in enumerate(doc.units)}, "PASS")


def visible_markers(doc):
    return [f"R{i} plan" for i, u in enumerate(doc.units) if not u.hidden]


def test_r5_2_d25_word_in_word_out_with_paragraphs_and_tables_in_order():
    fixture = generate.docx_note()
    doc = DocxAdapter().read(fixture.data, "job-w")
    data = DocumentWriter().write(doc, marked(doc), "docx")
    again = DocxAdapter().read(data, "check")
    assert again.unsupported == [] and again.validate() == []
    assert not any(u.hidden for u in again.units)                      # no comment, property or author
    text = "\n".join(u.text for u in again.units)
    for marker in visible_markers(doc):
        assert marker in text
    for value in fixture.values():
        assert value not in text
    assert any(u.locator.table is not None for u in again.units) == any(u.locator.table is not None
                                                                       for u in doc.units if not u.hidden)


def test_r5_2_d25_word_download_carries_no_part_of_the_source():
    doc = DocxAdapter().read(generate.docx_note().data, "job-w")
    with zipfile.ZipFile(io.BytesIO(DocumentWriter().write(doc, marked(doc), "docx"))) as package:
        names = sorted(package.namelist())
        assert names == ["[Content_Types].xml", "_rels/.rels", "word/_rels/document.xml.rels", "word/document.xml",
                         "word/footer1.xml", "word/header1.xml"]          # documents/docx_writer.py (D-33)
        assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in package.infolist())
        assert b"comment" not in package.read("word/document.xml").lower()


def test_r5_2_d25_pdf_in_pdf_out_one_page_per_source_page():
    fixture = generate.pdf_note()
    doc = PdfAdapter().read(fixture.data, "job-p")
    data = DocumentWriter().write(doc, marked(doc), "pdf")
    assert data.startswith(b"%PDF-1.4") and b"/Info" not in data and b"/Author" not in data
    again = PdfAdapter().read(data, "check")
    assert again.unsupported == [] and not any(u.hidden for u in again.units)
    text = " ".join(" ".join(u.text.split()) for u in again.units)
    for marker in visible_markers(doc):
        assert marker in text
    for value in fixture.values():
        assert value not in text
    source_pages = {u.locator.page for u in doc.units if not u.hidden}
    assert {u.locator.page for u in again.units} == set(range(1, len(source_pages) + 1))


def test_r5_2_d25_long_text_wraps_and_flows_onto_new_pages():
    doc = TxtAdapter().read(b"Plan: continue.", "job-l")
    doc.source_type = "pdf"         # one unit without a page, as a PDF source may give
    long = " ".join(["Continue the current plan and review in two weeks."] * 400)
    data = DocumentWriter().write(doc, DocumentResult("job-l", [], {doc.units[0].unit_id: long}, "PASS"), "pdf")
    again = PdfAdapter().read(data, "check")
    assert len({u.locator.page for u in again.units}) > 3
    assert " ".join(" ".join(u.text.split()) for u in again.units).count("two weeks") == 400


def test_r5_5_d33_word_and_pdf_downloads_take_no_header_line():
    for make, adapter, fmt in ((generate.docx_note, DocxAdapter, "docx"), (generate.pdf_note, PdfAdapter, "pdf")):
        doc = adapter().read(make().data, "job-h")
        with pytest.raises(ValueError):
            DocumentWriter().write(doc, marked(doc), fmt, header=HEADER)


def test_r5_2_d25_pdf_refuses_characters_its_font_cannot_show():
    doc = PdfAdapter().read(generate.pdf_note().data, "job-u")
    result = marked(doc)
    result.redacted_units[doc.units[0].unit_id] = "Follow-up in 2 weeks \u2192 \u5f20 clinic"
    with pytest.raises(ExportNotPossible):
        DocumentWriter().write(doc, result, "pdf")
    assert "pdf" in EXPORT_FORMATS["pdf"] and "txt" in EXPORT_FORMATS["pdf"]
    assert "\u5f20" in DocumentWriter().write(doc, result, "txt").decode("utf-8")   # text keeps every character


def test_r5_2_d25_word_keeps_tabs_line_breaks_and_escapes_markup():
    doc = TxtAdapter().read(b"Plan: continue.", "job-x")
    text = "Dose:\t5 mg <b>daily</b> & more\nSecond line"
    doc.source_type = "docx"
    data = DocumentWriter().write(doc, DocumentResult("job-x", [], {doc.units[0].unit_id: text}, "PASS"), "docx")
    again = DocxAdapter().read(data, "check")
    assert again.units[0].text.replace("\n", " ") .split() == text.replace("\n", " ").split()
