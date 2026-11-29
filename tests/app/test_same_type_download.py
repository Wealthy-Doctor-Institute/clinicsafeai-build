"""Same file type out through the engine service (R5.2, R5.4, D-25). Synthetic data only."""

import re

import pytest

from app.engine.main import default_registry
from contracts import EXPORT_FORMATS
from deid.vault.tokens import TOKEN_RE
from documents import CsvAdapter, DocxAdapter, PdfAdapter, TxtAdapter
from tests.fixtures.synthetic import generate

READERS = {"txt": TxtAdapter(), "csv": CsvAdapter(), "docx": DocxAdapter(), "pdf": PdfAdapter()}
CASES = [(generate.txt_note, "txt"), (generate.csv_table, "csv"), (generate.docx_note, "docx"),
         (generate.pdf_note, "pdf"), (generate.pdf_scan_with_text_layer, "pdf")]


@pytest.fixture()
def client(make_client):
    return make_client(registry=default_registry())


def approved(client, fixture, extension):
    created = client.post("/v1/jobs", files={"file": (f"note.{extension}", fixture.data, "application/octet-stream")})
    assert created.status_code == 201, created.text
    jid = created.json()["job_id"]
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    return jid


def text_of(data: bytes, fmt: str) -> str:
    return " ".join(" ".join(u.text.split()) for u in READERS[fmt].read(data, "check").units)


@pytest.mark.parametrize("make, extension", CASES, ids=lambda value: getattr(value, "__name__", value))
def test_r5_2_d25_the_default_download_is_the_same_type_as_the_file(client, make, extension):
    fixture = make()
    jid = approved(client, fixture, extension)
    fmt = EXPORT_FORMATS[extension][0]
    assert fmt == extension
    download = client.post(f"/v1/jobs/{jid}/export", json={"format": fmt})
    assert download.status_code == 200, download.text
    assert re.search(rf'filename="deidentified_\d{{4}}-\d{{2}}-\d{{2}}_\d{{4}}\.{fmt}"', download.headers["content-disposition"])
    text = TOKEN_RE.sub("", text_of(download.content, fmt))
    for value in fixture.values():
        assert value not in text
    assert "methotrexate" in text.lower() or extension == "csv"
    assert client.get(f"/v1/jobs/{jid}").json()["state"] == "EXPORTED"


def test_r5_2_d25_word_and_pdf_media_types(client):
    for make, extension, media in ((generate.docx_note, "docx", "wordprocessingml"), (generate.pdf_note, "pdf", "pdf")):
        jid = approved(client, make(), extension)
        download = client.post(f"/v1/jobs/{jid}/export", json={"format": extension})
        assert media in download.headers["content-type"]


def test_r5_5_d33_header_line_only_on_text_and_markdown(client):
    """Word and PDF downloads keep the shape of the source, so they take no header line (D-33)."""
    for make, extension in ((generate.docx_note, "docx"), (generate.pdf_note, "pdf")):
        jid = approved(client, make(), extension)
        refused = client.post(f"/v1/jobs/{jid}/export", json={"format": extension, "header": True})
        assert refused.status_code == 422 and refused.json()["code"] == "header_not_available"
        with_header = client.post(f"/v1/jobs/{jid}/export", json={"format": "txt", "header": True})
        assert with_header.status_code == 200 and with_header.text.startswith("Safe Harbor candidate, ")


def _no_text_recognition(client):
    """As on a computer without Tesseract: a typed PDF is then written as a plain PDF (D-40)."""
    client.app.state.service.registry.ocr_available = lambda: False


def test_r5_2_d40_a_pdf_that_cannot_be_written_asks_for_another_format(client, monkeypatch):
    from contracts import ExportNotPossible
    from documents.pdf_text_writer import PdfTextWriter

    def refuse(self, doc, result, fmt="pdf"):
        raise ExportNotPossible("characters the PDF font cannot show")

    _no_text_recognition(client)
    jid = approved(client, generate.pdf_note(), "pdf")
    monkeypatch.setattr(PdfTextWriter, "write", refuse)
    refused = client.post(f"/v1/jobs/{jid}/export", json={"format": "pdf"})
    assert refused.status_code == 422 and refused.json()["code"] == "format_not_possible"
    assert client.get(f"/v1/jobs/{jid}").json()["state"] == "APPROVED"          # nothing changed
    assert client.post(f"/v1/jobs/{jid}/export", json={"format": "txt"}).status_code == 200


def test_r5_4_d40_a_download_that_cannot_be_read_back_is_not_released(client, monkeypatch):
    from documents.pdf_text_writer import PdfTextWriter
    _no_text_recognition(client)
    jid = approved(client, generate.pdf_note(), "pdf")
    monkeypatch.setattr(PdfTextWriter, "write", lambda self, doc, result, fmt="pdf": b"%PDF-1.4 broken")
    stopped = client.post(f"/v1/jobs/{jid}/export", json={"format": "pdf"})
    assert stopped.status_code == 409 and stopped.json()["code"] == "export_blocked"
    assert client.get(f"/v1/jobs/{jid}").json()["state"] == "NEEDS_REVIEW"
