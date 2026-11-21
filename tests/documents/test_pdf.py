"""PDF adapter (R3.5, R3.6, R3.7): text pages, scanned pages and mixed pages. Synthetic data only."""

import logging

from contracts import DocumentAdapter
from documents import PdfAdapter, collect_hidden
from tests.fixtures.synthetic import generate
from tests.fixtures.synthetic.generate import PdfBuilder, text_stream


def read(data: bytes):
    doc = PdfAdapter().read(data, "job-1")
    assert doc.validate() == []
    return doc


def test_r3_5_text_pages_become_blocks_with_page_and_position():
    fixture = generate.pdf_note()
    doc = read(fixture.data)
    assert isinstance(PdfAdapter(), DocumentAdapter)
    assert doc.source_type == "pdf" and doc.unsupported == []
    visible = [u for u in doc.units if not u.hidden]
    assert all(u.locator.kind == "page_block" and u.locator.page in (1, 2) for u in visible)
    assert visible[0].text == "Rheumatology follow-up" and visible[0].locator.page == 1
    assert visible[-1].text == "Email: maria.gonzalez@example.org" and visible[-1].locator.page == 2
    left, top, right, bottom = visible[0].locator.bbox           # measured from the top-left corner
    assert left == 72.0 and 55 < top < bottom < 80 and right > left
    tops = [u.locator.bbox[1] for u in visible if u.locator.page == 1 and u.text != "Prior MRN: 5519027"]
    assert tops == sorted(tops)                                    # reading order, top to bottom


def test_r3_5_every_seeded_identifier_is_in_a_unit():
    fixture = generate.pdf_note()
    doc = read(fixture.data)
    for item in fixture.gold:
        holders = [u for u in doc.units if item["value"] in u.text]
        assert holders, f"{item['where']} value is missing from the adapter output"
        assert any(u.hidden == item["hidden"] for u in holders), item["where"]


def test_r3_5_values_typed_into_form_fields_are_visible_units():
    doc = read(generate.pdf_note().data)
    value = [u for u in doc.units if u.text == "Prior MRN: 5519027"]
    assert len(value) == 1 and not value[0].hidden and value[0].locator.page == 1
    names = [u.text for u in doc.units if u.locator.field == "form_field_name"]
    assert names == ["prior_mrn", "Prior chart number"]


def test_r3_6_notes_links_properties_bookmarks_and_xmp_are_hidden_units():
    doc = read(generate.pdf_note().data)
    hidden = collect_hidden(doc)
    note = [u for u in hidden if "(419) 555-0147" in u.text][0]
    assert note.locator.kind == "page_block" and note.locator.page == 1 and note.locator.bbox is not None
    link = [u for u in hidden if u.column_category == "URL"][0]
    assert link.text == "https://portal.example.org/patients/4482913"
    fields = {u.locator.field: u for u in hidden if u.locator.kind == "metadata"}
    assert fields["Author"].text == "Alan Reyes" and fields["Author"].column_category == "PERSON"
    assert fields["annotation_author"].column_category == "PERSON"
    assert fields["CreationDate"].text == "2026-02-03" and fields["CreationDate"].column_category == "DATE"
    assert fields["Title"].text == "Follow-up for MRN: 4482913"
    assert fields["bookmark"].text == "Pharmacy Phone: (419) 555-0111"
    assert "Email: m.gonzalez@example.org" in [u.text for u in hidden if u.locator.field == "xmp"]


def no_ocr(monkeypatch):
    from documents import ocr

    monkeypatch.setattr(ocr, "available", lambda: False)


def test_r3_5_scanned_page_without_text_recognition_is_unsupported_and_names_the_page(monkeypatch):
    no_ocr(monkeypatch)
    doc = read(generate.pdf_scanned().data)
    assert len(doc.unsupported) == 1 and "Page 2" in doc.unsupported[0] and "scan" in doc.unsupported[0]
    assert any("Maria Gonzalez" in u.text for u in doc.units)      # the text page is still shown for review


def test_r3_5_text_drawn_as_shapes_without_text_recognition_is_unsupported(monkeypatch):
    no_ocr(monkeypatch)
    doc = read(generate.pdf_outlined_text().data)
    assert doc.units == [] and len(doc.unsupported) == 1 and "Page 1" in doc.unsupported[0]


def test_r3_5_scan_with_a_text_layer_without_text_recognition_is_read_with_a_warning(monkeypatch):
    no_ocr(monkeypatch)
    doc = read(generate.pdf_scan_with_text_layer().data)
    assert doc.unsupported == []
    assert any("Maria Gonzalez" in u.text for u in doc.units)
    assert any("Page 1" in w and "text layer" in w for w in doc.warnings)


def test_r3_5_pictures_without_text_recognition_get_the_general_warning(monkeypatch):
    no_ocr(monkeypatch)
    doc = read(generate.pdf_note().data)
    assert len(doc.warnings) == 1 and "pictures" in doc.warnings[0] and "Page" not in doc.warnings[0]


def test_r3_5_blank_page_and_page_with_a_single_rule_are_not_blocked():
    pdf = PdfBuilder()
    pdf.page(text_stream(["Seen today."]))
    pdf.page("")
    pdf.page("72 700 m 540 700 l S")
    doc = read(pdf.build())
    assert doc.unsupported == [] and [u.text for u in doc.units] == ["Seen today."]


def test_r3_7_text_that_comes_out_as_character_codes_is_unsupported():
    pdf = PdfBuilder()
    pdf.page(text_stream(["Patient: (cid:12)(cid:40)(cid:7)"]))
    doc = read(pdf.build())
    assert len(doc.unsupported) == 1 and "page 1" in doc.unsupported[0]


def test_r3_7_attached_files_scripts_and_xfa_forms_are_unsupported():
    pdf = generate.pdf_builder()
    pdf.catalog_extra += " /Names << /EmbeddedFiles << /Names [] >> /JavaScript << /Names [] >> >>"
    doc = read(pdf.build())
    assert len(doc.unsupported) == 2
    pdf = PdfBuilder()
    pdf.page(text_stream(["Seen today."]), ["<< /Type /Annot /Subtype /FileAttachment /Rect [0 0 10 10] >>"])
    pdf.catalog_extra = "/AcroForm << /Fields [] /XFA (x) >>"
    doc = read(pdf.build())
    assert len(doc.unsupported) == 2 and all("Seen" not in d for d in doc.unsupported)


def test_r3_7_password_protected_damaged_and_non_pdf_files_are_unsupported():
    protected = generate.pdf_builder()
    protected.trailer_extra = (" /ID [<00112233445566778899aabbccddeeff> <00112233445566778899aabbccddeeff>] /Encrypt << "
                               "/Filter /Standard /V 1 /R 2 /P -44 /O <" + "ab" * 32 + "> /U <" + "cd" * 32 + "> >>")
    good = generate.pdf_note().data
    for data in (protected.build(), good[:300], b"%PDF-1.7\nnot really", b"Patient: Maria Gonzalez", b""):
        doc = read(data)
        assert doc.units == [] and doc.warnings == [] and len(doc.unsupported) == 1
        assert "could not be opened" in doc.unsupported[0]


def test_r3_7_too_many_pages_are_refused(monkeypatch):
    import documents.pdf_adapter as module
    monkeypatch.setattr(module, "MAX_PAGES", 1)
    doc = read(generate.pdf_note().data)
    assert doc.units == [] and len(doc.unsupported) == 1 and "large" in doc.unsupported[0]


def test_sec_3_the_pdf_library_logs_nothing(caplog):
    with caplog.at_level(logging.DEBUG):
        read(generate.pdf_note().data)
        read(generate.pdf_note().data[:300])
    assert [r for r in caplog.records if r.name.startswith("pdfminer")] == []
    logger = logging.getLogger("pdfminer")
    assert logger.propagate is False and not logger.isEnabledFor(logging.CRITICAL)


def test_sec_4_the_pdf_adapter_does_not_touch_the_file_system(monkeypatch):
    import tempfile

    def refuse(*args, **kwargs):
        raise AssertionError("adapter tried to write a file")
    monkeypatch.setattr(tempfile, "mkstemp", refuse)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", refuse)
    monkeypatch.setattr(tempfile, "TemporaryFile", refuse)
    assert read(generate.pdf_note().data).units
