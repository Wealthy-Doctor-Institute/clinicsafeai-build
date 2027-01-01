"""Downloads in the upload's own type and Restore names in a file (contract 0.4.0, decision D-33).
Synthetic data only."""

import io
import json
import zipfile

import pytest
from PIL import Image

from contracts import TOKEN_PATTERN, DocumentResult, ExportWriter, FileRestorer, Finding
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from deid.vault.tokens import TOKEN_RE
from documents import (
    DocumentWriter, DocxAdapter, FileRestore, ImageAdapter, JsonAdapter, PageDownloadWriter, XlsxAdapter, ocr, pages,
)
from documents.json_writer import _Refused
from tests.fixtures.synthetic import generate

needs_ocr = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")
WRITER = DocumentWriter()
RESTORE = FileRestore()


def checked(fixture, adapter, vault=None):
    vault = vault or InMemoryTokenVault()
    doc = adapter.read(fixture.data, "job-s")
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    return doc, result, vault


def lookup_in(vault):
    def lookup(token):
        text, count, _ = vault.restore(token)
        return text if count == 1 else None
    return lookup


def test_d33_contracts():
    assert TOKEN_RE.pattern == TOKEN_PATTERN
    assert isinstance(WRITER, ExportWriter) and isinstance(RESTORE, FileRestorer)
    assert set(RESTORE.kinds) == {"txt", "md", "csv", "json", "docx", "xlsx", "pdf", "png", "jpg", "tiff"}


# -- Word download ------------------------------------------------------------------------------------
def test_d33_a_word_upload_downloads_as_word_with_its_tables_headers_and_footers():
    fixture = generate.docx_note()
    doc, result, _ = checked(fixture, DocxAdapter())
    data = WRITER.write(doc, result, "docx")
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        names = set(package.namelist())
        body = package.read("word/document.xml").decode()
    assert names == {"[Content_Types].xml", "_rels/.rels", "word/_rels/document.xml.rels", "word/document.xml",
                     "word/header1.xml", "word/footer1.xml"}               # no comments, properties, media
    assert "<w:tbl>" in body
    back = DocxAdapter().read(data, "back")
    assert not back.unsupported and not [u for u in back.units if u.hidden]
    text = "\n".join(u.text for u in back.units)
    assert not [v for v in fixture.values() if v in text]                 # visible and hidden values alike
    assert "methotrexate" in text.lower() or "rheumatology" in text.lower()
    assert [p for p in WRITER.read_back(data, "docx")] and WRITER.read_back(data, "docx")[0][0] is None


def test_d33_a_word_download_uses_redacted_text_only():
    fixture = generate.docx_note()
    doc = DocxAdapter().read(fixture.data, "job-1")
    marked = DocumentResult(doc.job_id, [], {u.unit_id: f"R{i}" for i, u in enumerate(doc.units)}, "PASS")
    text = "\n".join(u.text for u in DocxAdapter().read(WRITER.write(doc, marked, "docx"), "b").units)
    assert set(text.split()) <= {f"R{i}" for i in range(len(doc.units))}


def test_d33_own_type_downloads_exist_only_for_that_type():
    doc, result, _ = checked(generate.txt_note(), generate_adapter("txt"))
    for fmt in ("docx", "json", "xlsx", "csv"):
        with pytest.raises(ValueError):
            WRITER.write(doc, result, fmt, source=generate.txt_note().data)
    with pytest.raises(ValueError):
        WRITER.write(*checked(generate.docx_note(), DocxAdapter())[:2], "docx", header="Safe Harbor candidate")


def generate_adapter(kind):
    from documents import TxtAdapter
    return TxtAdapter()


# -- JSON download ------------------------------------------------------------------------------------
def test_d33_a_json_upload_downloads_as_json_with_the_same_structure_and_types():
    fixture = generate.json_record()
    doc, result, _ = checked(fixture, JsonAdapter())
    data = WRITER.write(doc, result, "json", source=fixture.data)
    out = json.loads(data)
    original = json.loads(fixture.data)
    assert list(out) == list(original) and list(out["patient"]) == list(original["patient"])
    assert out["active"] is True and out["visits"][0]["reason"] == original["visits"][0]["reason"]
    assert out["visits"][0]["date"] == "2026"                             # a date generalized to its year
    assert TOKEN_RE.fullmatch(out["patient"]["name"]) and TOKEN_RE.fullmatch(out["patient"]["mrn"])
    assert not [v for v in fixture.values() if v in data.decode()]
    assert WRITER.read_back(data, "json")[0][1].decode().startswith("patient/name: [PATIENT-")


def test_d33_json_keeps_numbers_duplicates_and_redacts_a_key_with_a_name_in_it():
    source = json.dumps({"count": 3, "ratio": 0.5, "none": None, "list": [1, 2], "empty": {},
                         "notes": {"Maria Gonzalez": "seen today"}}).encode()
    source = source[:-1] + b', "count": 4}'                               # a duplicate key
    doc = JsonAdapter().read(source, "j")
    name_unit = next(u for u in doc.units if "Maria" in u.text)
    start = name_unit.text.index("Maria Gonzalez")
    finding = Finding("f1", name_unit.unit_id, start, start + 14, "PATIENT", 1.0, ["test"], "auto", "[PATIENT-7K3Q9F]")
    redacted = {u.unit_id: u.text for u in doc.units}
    redacted[name_unit.unit_id] = name_unit.text.replace("Maria Gonzalez", "[PATIENT-7K3Q9F]")
    result = DocumentResult(doc.job_id, [finding], redacted, "PASS")
    text = WRITER.write(doc, result, "json", source=source).decode()
    assert "Maria" not in text and '"[PATIENT-7K3Q9F]": "seen today"' in text
    assert text.count('"count"') == 2 and '"ratio": 0.5' in text and '"none": null' in text and '"empty": {}' in text
    assert json.loads(text)["list"] == [1, 2]


def test_d33_a_json_download_is_refused_when_key_and_value_cannot_be_told_apart():
    source = b'{"patient": "Maria"}'
    doc = JsonAdapter().read(source, "j")
    unit = doc.units[0]                                                   # "patient: Maria"
    finding = Finding("f1", unit.unit_id, 3, 10, "PATIENT", 1.0, ["test"], "auto", "[PATIENT-7K3Q9F]")
    result = DocumentResult(doc.job_id, [finding], {unit.unit_id: "pat[PATIENT-7K3Q9F]aria"}, "PASS")
    with pytest.raises(_Refused):
        WRITER.write(doc, result, "json", source=source)


# -- picture downloads ----------------------------------------------------------------------------------
@needs_ocr
def test_d33_a_jpeg_downloads_as_a_jpeg_without_its_photo_details():
    fixture = generate.jpg_photo_of_note()
    doc, result, _ = checked(fixture, ImageAdapter())
    data = PageDownloadWriter().write(fixture.data, doc, result, [], "jpg")
    picture = Image.open(io.BytesIO(data))
    assert picture.format == "JPEG" and not picture.getexif() and "exif" not in picture.info
    text = PageDownloadWriter().read_back(data, "jpg").decode()
    assert not [v for v in fixture.values() if v.lower() in text.lower()]


@needs_ocr
def test_d33_a_tiff_holds_every_page_and_a_one_picture_format_needs_one_page():
    fixture = generate.pdf_scan()
    from documents import PdfAdapter
    doc, result, _ = checked(fixture, PdfAdapter())
    data = PageDownloadWriter().write(fixture.data, doc, result, [], "tiff")
    assert getattr(Image.open(io.BytesIO(data)), "n_frames", 1) == len(doc.pages) == 2
    with pytest.raises(ValueError):
        PageDownloadWriter().write(fixture.data, doc, result, [], "jpg")


# -- Restore names in a file ------------------------------------------------------------------------------
@pytest.fixture()
def vault_and_token():
    vault = InMemoryTokenVault()
    return vault, vault.token_for("PATIENT", 'Maria "Mia" Gonzalez, Jr.', "doc"), vault.token_for("PHONE", "(419) 555-0182", "doc")


def test_d33_text_keeps_its_line_endings_and_encoding_and_reports_unknown_codes(vault_and_token):
    vault, patient, phone = vault_and_token
    data = f"Seen {patient}.\r\nCall {phone} or [PATIENT-ZZZZZZ].\r\n".encode("utf-8-sig")
    out, restored, unknown = RESTORE.restore(data, "txt", lookup_in(vault))
    assert out == 'Seen Maria "Mia" Gonzalez, Jr..\r\nCall (419) 555-0182 or [PATIENT-ZZZZZZ].\r\n'.encode("utf-8-sig")
    assert (restored, unknown) == (2, ["[PATIENT-ZZZZZZ]"])
    windows = f"Café visit for {patient}".encode("cp1252")
    assert RESTORE.restore(windows, "md", lookup_in(vault))[0] == 'Café visit for Maria "Mia" Gonzalez, Jr.'.encode("cp1252")
    with pytest.raises(ValueError):
        RESTORE.restore(b"\x00\x01binary", "txt", lookup_in(vault))


def test_d33_csv_keeps_a_restored_value_with_a_comma_in_its_cell(vault_and_token):
    vault, patient, phone = vault_and_token
    data = f"Patient,Phone,Note\r\n{patient},{phone},ok\r\n".encode()
    out, restored, _ = RESTORE.restore(data, "csv", lookup_in(vault))
    import csv
    rows = list(csv.reader(io.StringIO(out.decode())))
    assert rows[1] == ['Maria "Mia" Gonzalez, Jr.', "(419) 555-0182", "ok"] and restored == 2
    assert out.endswith(b"\r\n")


def test_d33_json_stays_valid_with_quotes_in_a_restored_value(vault_and_token):
    vault, patient, _ = vault_and_token
    data = json.dumps({"patient": {"name": patient}, "n": 3}, indent=4).encode()
    out, restored, _ = RESTORE.restore(data, "json", lookup_in(vault))
    assert json.loads(out)["patient"]["name"] == 'Maria "Mia" Gonzalez, Jr.' and restored == 1
    assert out.decode().startswith('{\n    "patient"')                       # the layout is kept


def _docx(body_xml: str, extra: dict | None = None) -> bytes:
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                               '<Default Extension="xml" ContentType="application/xml"/></Types>',
        "word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                             'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
                             f'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="w14">'
                             f'<w:body>{body_xml}</w:body></w:document>',
        "word/styles.xml": '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>',
        **(extra or {}),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name, text in parts.items():
            package.writestr(name, text)
    return out.getvalue()


def test_d33_word_restores_a_code_split_over_runs_and_copies_everything_else(vault_and_token):
    vault, patient, phone = vault_and_token
    half = len(patient) // 2
    body = (f'<w:p><w:r><w:t xml:space="preserve">Seen {patient[:half]}</w:t></w:r><w:proofErr w:type="spellStart"/>'
            f'<w:r><w:rPr><w:b/></w:rPr><w:t>{patient[half:]} today</w:t></w:r></w:p>'
            f'<w:p><w:r><w:t>{phone}</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>[PATIENT-</w:t></w:r></w:p><w:p><w:r><w:t>ZZZZZZ]</w:t></w:r></w:p>')
    data = _docx(body)
    out, restored, unknown = RESTORE.restore(data, "docx", lookup_in(vault))
    with zipfile.ZipFile(io.BytesIO(out)) as package, zipfile.ZipFile(io.BytesIO(data)) as before:
        xml = package.read("word/document.xml").decode()
        assert package.read("word/styles.xml") == before.read("word/styles.xml")
        assert package.namelist() == before.namelist()
    assert "Seen Maria &quot;Mia&quot; Gonzalez, Jr.</w:t>" in xml and "(419) 555-0182" in xml
    assert "<w:rPr><w:b/></w:rPr><w:t> today</w:t>" in xml                  # the text after the code keeps its own look
    assert 'mc:Ignorable="w14"' in xml and 'xmlns:w14=' in xml               # prefixes kept: Word opens it
    assert "[PATIENT-</w:t>" in xml                                         # never joined across paragraphs
    assert restored == 2 and unknown == []
    text = "\n".join(u.text for u in DocxAdapter().read(out, "b").units)
    assert 'Maria "Mia" Gonzalez, Jr.' in text


def test_d33_excel_restores_shared_strings_and_refuses_a_protected_file(vault_and_token):
    vault, patient, _ = vault_and_token
    fixture = generate.xlsx_table()
    doc, result, xvault = checked(fixture, XlsxAdapter())
    data = WRITER.write(doc, result, "xlsx")
    out, restored, unknown = RESTORE.restore(data, "xlsx", lookup_in(xvault))
    text = "\n".join(u.text for u in XlsxAdapter().read(out, "b").units)
    tokenized = [g["value"] for g in fixture.gold if not g["hidden"] and g["category"] not in ("DATE", "AGE", "ZIP")]
    assert restored >= 1 and unknown == [] and all(v in text for v in tokenized)
    with pytest.raises(ValueError):
        RESTORE.restore(b"PK\x03\x04 not really", "xlsx", lookup_in(vault))
    with pytest.raises(ValueError):
        RESTORE.restore(_docx("<w:p/>"), "xlsx", lookup_in(vault))              # no workbook in it


@needs_ocr
@pytest.mark.parametrize("make, adapter, fmt", [(generate.pdf_scan, "pdf", "pdf"), (generate.png_scan, "image", "png"),
                                                (generate.jpg_photo_of_note, "image", "jpg")])
def test_d33_a_page_download_is_restored_on_its_pages(make, adapter, fmt):
    from documents import PdfAdapter
    fixture = make()
    doc, result, vault = checked(fixture, PdfAdapter() if adapter == "pdf" else ImageAdapter())
    shared = PageDownloadWriter().write(fixture.data, doc, result, [], fmt)
    out, restored, unknown = RESTORE.restore(shared, fmt, lookup_in(vault))
    assert restored >= 1 and restored + len(unknown) >= 2
    if fmt == "pdf":
        assert pages.pdf_page_count(out) == len(doc.pages)
    else:
        assert Image.open(io.BytesIO(out)).format == {"png": "PNG", "jpg": "JPEG"}[fmt]
    text = PageDownloadWriter().read_back(out, fmt).decode().lower()
    tokenized = [g["value"].lower() for g in fixture.gold if not g["hidden"] and g["category"] not in ("DATE", "AGE")]
    assert [v for v in tokenized if v in text]


def test_d33_a_page_file_needs_text_recognition(monkeypatch):
    monkeypatch.setattr(ocr, "available", lambda: False)
    with pytest.raises(ocr.OcrUnavailable):
        RESTORE.restore(generate.png_scan().data, "png", lambda token: None)


def test_d33_an_unknown_kind_is_refused():
    with pytest.raises(ValueError):
        RESTORE.restore(b"x", "rtf", lambda token: None)


@needs_ocr
def test_d33_a_typed_pdf_answer_gets_every_code_restored(vault_and_token):
    """A PDF an AI service writes has clear typed text: its codes are read and restored."""
    from tests.fixtures.synthetic.generate import PdfBuilder, text_stream

    vault, patient, phone = vault_and_token
    mrn = vault.token_for("MRN", "4482913", "doc")
    builder = PdfBuilder()
    builder.page(text_stream(["Summary for the visit", f"Patient {patient} was seen today.",
                              f"Call {phone} about MRN {mrn}.", "Plan: continue methotrexate."]))
    out, restored, unknown = RESTORE.restore(builder.build(), "pdf", lookup_in(vault))
    text = PageDownloadWriter().read_back(out, "pdf").decode()
    # OCR of clear type still adds a letter now and then: that code is reported, never guessed.
    assert restored + len(unknown) == 3 and restored >= 2
    assert "Gonzalez" in text or "555-0182" in text
    assert "methotrexate" in text
