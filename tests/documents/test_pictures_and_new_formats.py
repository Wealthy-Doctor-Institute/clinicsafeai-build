"""Text in pictures (OCR), picture files, workbooks, JSON and Markdown (contract 0.3.0, D-32).
Synthetic data only. Tests that read pictures need Tesseract and are skipped without it."""

import io
import zipfile

import pytest

from contracts import DocumentAdapter
from documents import DocxAdapter, ImageAdapter, JsonAdapter, PdfAdapter, XlsxAdapter, ocr
from documents.inventory import IMAGES_NOT_INCLUDED
from tests.fixtures.synthetic import generate

needs_ocr = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")


def text_of(doc, kind=None) -> str:
    return "\n".join(u.text for u in doc.units if kind is None or u.locator.kind == kind)


def no_ocr(monkeypatch):
    monkeypatch.setattr(ocr, "available", lambda: False)


def test_new_adapters_implement_the_contract():
    for adapter in (ImageAdapter(), XlsxAdapter(), JsonAdapter()):
        assert isinstance(adapter, DocumentAdapter)


# -- PDF pages and pictures ------------------------------------------------------------------------
@needs_ocr
def test_d32_a_scanned_page_is_read_and_each_character_has_its_box():
    fixture = generate.pdf_scan()
    doc = PdfAdapter().read(fixture.data, "j")
    assert doc.unsupported == []
    pictures = [u for u in doc.units if u.locator.kind == "picture"]
    assert pictures and all(u.locator.page == 2 and not u.hidden for u in pictures)
    for value in ("Harriet Vance", "7730215", "(614) 555-0193"):
        assert value in text_of(doc, "picture")
    for u in doc.units:
        if u.locator.kind in ("page_block", "picture"):
            assert u.char_boxes is not None and len(u.char_boxes) == len(u.text)
    assert [p.number for p in doc.pages] == [1, 2] and doc.pages[1].pictures == ((0.0, 0.0, 612.0, 792.0),)


@needs_ocr
def test_d32_a_name_pasted_as_a_picture_on_a_typed_page_is_read():
    doc = PdfAdapter().read(generate.pdf_pasted_label().data, "j")
    assert "Referred by Ottoline Varga" in text_of(doc, "picture")
    assert len(doc.pages[0].pictures) == 1


@needs_ocr
def test_d32_a_picture_without_text_gets_the_painted_over_warning():
    doc = PdfAdapter().read(generate.pdf_note().data, "j")
    assert any("Page 2 has pictures with no readable text" in w for w in doc.warnings)
    assert IMAGES_NOT_INCLUDED not in doc.warnings


def test_d32_a_word_the_text_layer_has_at_the_same_place_is_not_read_twice():
    from documents.pdf_adapter import _compared, _own_words

    def word(text: str, left: float, top: float) -> ocr.Word:
        return ocr.Word(text, (left, top, left + 160, top + 50), 95, 1, 1, 1)

    boxes = [(100.0 + 8 * i, 200.0, 108.0 + 8 * i, 212.0) for i in range(6)]
    own = _own_words([(200.0, 100.0, "Vance,", boxes, (100.0, 200.0, 148.0, 212.0))])
    # pixels at 300 dpi: 410, 830 is about (98, 199)
    same, places, other = _compared([word("Vance", 410, 830)], 72 / 300, (0.0, 0.0), own)
    assert same == {0} and other == [] and [round(v, 1) for v in places[own[0]]] == [98.4, 199.2, 136.8, 211.2]
    same, places, other = _compared([word("Harriet", 410, 830)], 72 / 300, (0.0, 0.0), own)
    assert same == set() and places == {} and other == [({0}, {own[0]})]                       # a picture that says something else
    assert _compared([word("Vance", 1400, 2000)], 72 / 300, (0.0, 0.0), own) == (set(), {}, [])   # a second copy at another place
    assert _compared([word("vance", 410, 830)], 72 / 300, (0.0, 0.0), own)[0] == set()             # the checks tell Will from will
    cut = [ocr.Word("Van", (410, 830, 490, 880), 95, 1, 1, 1), ocr.Word("ce", (500, 830, 570, 880), 95, 1, 1, 1)]
    assert _compared(cut, 72 / 300, (0.0, 0.0), own)[0] == {0, 1}                                  # one word, cut in two


def test_d32_words_read_with_low_confidence_are_left_out_and_counted():
    words = [ocr.Word("Plan:", (0, 0, 50, 20), 96, 1, 1, 1), ocr.Word("H4rr1et", (60, 0, 130, 20), 31, 1, 1, 1),
             ocr.Word("rest", (140, 0, 180, 20), 91, 1, 1, 1)]
    readings, dropped = ocr.blocks(words, 0.5, (10.0, 20.0))
    assert dropped == 1 and [r.text for r in readings] == ["Plan: rest"]
    reading = readings[0]
    assert len(reading.char_boxes) == len(reading.text) and reading.char_boxes[5] is None
    assert reading.char_boxes[0] == (10.0, 20.0, 15.0, 30.0)


# -- picture files ---------------------------------------------------------------------------------
@needs_ocr
@pytest.mark.parametrize("make", [generate.png_scan, generate.jpg_photo_of_note], ids=lambda m: m.__name__)
def test_d32_a_picture_file_is_read_as_one_page(make):
    doc = ImageAdapter().read(make().data, "j")
    assert doc.unsupported == [] and len(doc.pages) == 1
    assert "Harriet Vance" in text_of(doc, "picture") and "7730215" in text_of(doc, "picture")
    assert doc.pages[0].pictures == ((0.0, 0.0, doc.pages[0].width, doc.pages[0].height),)


@needs_ocr
def test_d32_exif_fields_of_a_photo_are_hidden_content():
    doc = ImageAdapter().read(generate.jpg_photo_of_note().data, "j")
    fields = {(u.text, u.column_category) for u in doc.units if u.hidden}
    assert ("Dana Whitfield", "PERSON") in fields and ("2026-02-03", "DATE") in fields


def test_d32_a_picture_file_without_text_recognition_is_unsupported(monkeypatch):
    no_ocr(monkeypatch)
    doc = ImageAdapter().read(generate.png_scan().data, "j")
    assert doc.units == [] and len(doc.unsupported) == 1 and "text recognition" in doc.unsupported[0]


def test_d32_damaged_and_oversized_pictures_are_unsupported():
    from PIL import Image

    assert ImageAdapter().read(b"\x89PNG\r\n\x1a\nnot a picture", "j").unsupported
    huge = io.BytesIO()
    Image.new("1", (9000, 9000)).save(huge, format="PNG")         # 81 million pixels
    doc = ImageAdapter().read(huge.getvalue(), "j")
    assert doc.units == [] and doc.unsupported == ["This file is too large to check."]


# -- pictures in Word files ------------------------------------------------------------------------
@needs_ocr
def test_d32_text_in_a_word_picture_is_read():
    doc = DocxAdapter().read(generate.docx_with_picture().data, "j")
    assert "Harriet Vance" in text_of(doc, "picture") and IMAGES_NOT_INCLUDED not in doc.warnings


def test_d32_a_word_picture_that_cannot_be_read_gets_the_warning(monkeypatch):
    data = generate.minimal_docx("Letter.", **{"word/media/image1.emf": b"\x01\x00\x00\x00 EMF"})
    doc = DocxAdapter().read(data, "j")
    assert IMAGES_NOT_INCLUDED in doc.warnings and doc.unsupported == []


# -- Excel workbooks -------------------------------------------------------------------------------
def test_d32_a_workbook_cell_is_a_unit_with_sheet_row_and_column():
    doc = XlsxAdapter().read(generate.xlsx_table().data, "j")
    assert doc.unsupported == []
    cells = {(u.locator.table, u.locator.row, u.locator.col): u for u in doc.units if u.locator.kind == "xlsx_cell"}
    assert cells[(0, 0, 0)].text == "Patient name" and cells[(0, 0, 0)].column_category is None
    assert (cells[(0, 1, 0)].text, cells[(0, 1, 0)].column_category) == ("Maria Gonzalez", "PATIENT")
    assert (cells[(0, 1, 1)].text, cells[(0, 1, 1)].column_category) == ("4482913", "MRN")
    assert cells[(0, 1, 2)].text == "1961-03-14"                 # a date style: shown as a date, not 22354
    assert cells[(0, 1, 4)].text == "120.5"


def test_d32_workbook_comments_properties_and_sheet_names_are_hidden_content():
    doc = XlsxAdapter().read(generate.xlsx_table().data, "j")
    hidden = {u.text: u for u in doc.units if u.hidden}
    assert "Daughter can be reached at Phone: (419) 555-0147" in hidden
    assert hidden["Alan Reyes"].column_category == "PERSON" and hidden["Dana Whitfield"].column_category == "PERSON"
    assert "Clinic list" in hidden                                # the sheet name


def _workbook(**extra: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(generate.xlsx_table().data)) as source, zipfile.ZipFile(buffer, "w") as out:
        for info in source.infolist():
            out.writestr(info, source.read(info))
        for name, data in extra.items():
            out.writestr(name, data)
    return buffer.getvalue()


def test_d32_workbooks_with_macros_or_embedded_objects_are_unsupported():
    assert XlsxAdapter().read(_workbook(**{"xl/vbaProject.bin": b"\x00"}), "j").unsupported
    assert XlsxAdapter().read(_workbook(**{"xl/embeddings/oleObject1.bin": b"\x00"}), "j").unsupported


def test_d32_password_protected_and_damaged_workbooks_are_unsupported():
    assert XlsxAdapter().read(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512, "j").unsupported
    assert XlsxAdapter().read(b"PK\x03\x04 broken", "j").unsupported


def test_d32_formulas_and_drawing_text_are_hidden_content():
    drawing = (b'<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
               b'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:t>Call Ms Whitfield</a:t></xdr:wsDr>')
    doc = XlsxAdapter().read(_workbook(**{"xl/drawings/drawing1.xml": drawing}), "j")
    assert "Call Ms Whitfield" in [u.text for u in doc.units if u.hidden]


# -- JSON and Markdown -----------------------------------------------------------------------------
def test_d32_json_values_are_read_with_their_keys_in_file_order():
    doc = JsonAdapter().read(generate.json_record().data, "j")
    assert [u.text for u in doc.units][:3] == ["patient/name: Maria Gonzalez", "patient/mrn: 4482913",
                                               "patient/phone: (419) 555-0182"]
    assert "active: true" in text_of(doc)


def test_d32_json_duplicate_keys_are_kept_and_deep_or_broken_files_are_unsupported():
    doc = JsonAdapter().read(b'{"name": "Maria Gonzalez", "name": "Harriet Vance"}', "j")
    assert [u.text for u in doc.units] == ["name: Maria Gonzalez", "name: Harriet Vance"]
    assert JsonAdapter().read(b"[" * 100 + b"]" * 100, "j").unsupported
    assert JsonAdapter().read(b'{"name": ', "j").unsupported
    assert JsonAdapter().read(b"\xff\xfe", "j").unsupported


def test_d32_markdown_is_read_as_text():
    from app.engine.main import default_registry

    adapter = default_registry().adapter_for("note.md")
    doc = adapter.read(generate.md_note().data, "j")
    assert adapter.source_type == "txt" and "Maria Gonzalez" in text_of(doc)


def test_d32_the_built_app_runs_only_its_own_or_an_installed_tesseract(monkeypatch, tmp_path):
    import shutil
    import sys

    planted = tmp_path / "tesseract"
    monkeypatch.setattr(shutil, "which", lambda name: str(planted))
    monkeypatch.delenv("DEID_TESSERACT", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "ClinicSafeAI.exe"))
    candidates = ocr._candidates()
    assert planted not in candidates
    assert candidates[0].parent == tmp_path / "app" / "tesseract"
    monkeypatch.setattr(sys, "frozen", False)
    assert planted in ocr._candidates()
    monkeypatch.setenv("DEID_TESSERACT", str(tmp_path / "named"))
    assert ocr._candidates() == [tmp_path / "named"]
