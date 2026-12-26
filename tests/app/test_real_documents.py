"""The engine service with the real documents/ adapters and writer (milestone M2). Synthetic data only."""

import json
import re

import pytest

from app.engine.jobs import JobStore
from app.engine.main import default_registry
from app.engine.registry import EXPORT_FORMATS
from contracts import DocumentAdapter, ExportWriter, PageWriter
from deid.vault.tokens import TOKEN_RE
from tests.fixtures.synthetic import generate

# A file name full of identifiers: it must never reach a response, a download name or the audit log.
NAME = "gonzalez_maria_4482913"
READY = [
    (generate.txt_note, "txt", "md"), (generate.txt_note, "txt", "txt"), (generate.csv_table, "csv", "csv"),
    (generate.docx_note, "docx", "md"), (generate.pdf_note, "pdf", "md"), (generate.pdf_scan_with_text_layer, "pdf", "txt"),
]


@pytest.fixture()
def client(make_client):
    return make_client(registry=default_registry())


def send(client, fixture, extension):
    return client.post("/v1/jobs", files={"file": (f"{NAME}.{extension}", fixture.data, "application/octet-stream")})


def test_m2_default_registry_has_an_adapter_for_every_file_type_and_a_writer():
    registry = default_registry()
    for extension, source_type in ((".txt", "txt"), (".md", "txt"), (".csv", "csv"), (".docx", "docx"),
                                   (".pdf", "pdf"), (".xlsx", "xlsx"), (".json", "json"), (".png", "image"),
                                   (".jpg", "image"), (".jpeg", "image"), (".tif", "image"), (".tiff", "image")):
        adapter = registry.adapter_for("note" + extension.upper())
        assert isinstance(adapter, DocumentAdapter) and adapter.source_type == source_type
    assert set(EXPORT_FORMATS) == {"txt", "csv", "docx", "pdf", "xlsx", "json", "image"}
    assert isinstance(registry.writer, ExportWriter) and isinstance(registry.page_writer, PageWriter)
    assert registry.adapter_for("note.doc") is None and registry.adapter_for("scan.gif") is None


@pytest.mark.parametrize("make, extension, fmt", READY, ids=lambda value: getattr(value, "__name__", value))
def test_m2_upload_review_approve_download_with_real_files(client, make, extension, fmt):
    fixture = make()
    created = send(client, fixture, extension)
    assert created.status_code == 201, created.text
    job = created.json()
    assert job["source_type"] == extension and job["state"] == "NEEDS_REVIEW" and job["unsupported"] == []
    jid = job["job_id"]
    view = client.get(f"/v1/jobs/{jid}/view")
    assert view.status_code == 200 and len(view.json()["units"]) == job["unit_count"]
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    download = client.post(f"/v1/jobs/{jid}/export", json={"format": fmt})
    assert download.status_code == 200, download.text
    assert re.search(rf'filename="deidentified_\d{{4}}-\d{{2}}-\d{{2}}_\d{{4}}\.{fmt}"',
                     download.headers["content-disposition"])
    text = TOKEN_RE.sub("", download.text)
    for value in fixture.values():
        assert value not in text
    assert "methotrexate" in download.text.lower() or "Methotrexate" in download.text
    for response in (created, download):
        assert NAME not in response.text and NAME not in json.dumps(dict(response.headers))


def test_r5_4_technical_pdf_download_preserves_tools_but_hides_contact_details(client, monkeypatch):
    from presidio_analyzer import RecognizerResult

    from deid import pipeline
    from documents import ocr
    from documents.pdf_layout import text_layer

    if not ocr.available():
        pytest.skip("PDF page verification needs Tesseract")

    real = pipeline.raw_results
    rescanned = []

    def raw(analyzer, text):
        hits = list(real(analyzer, text))
        # The joined page, unlike its individual blocks, triggers a new model guess.
        if "[PHONE-" in text and "MLflow" in text:
            rescanned.append(True)
            start = text.index("MLflow")
            hits.append(RecognizerResult("ORGANIZATION", start, start + 6, 0.85,
                                         recognition_metadata={"engine": "openmed"}))
        return hits

    monkeypatch.setattr(pipeline, "raw_results", raw)
    pdf = generate.PdfBuilder()
    pdf.page(generate.text_stream(["Patient: Morgan Ellis   MRN: 8634211", "Phone: (419) 555-0172",
                                   "Latency p90 fell from 12.4 s to 3.6 s.", "Tools: AWS (Bedrock, S3), Spark, MLflow"]))
    job = client.post("/v1/jobs", files={"file": ("tools.pdf", pdf.build(), "application/pdf")}).json()
    url = "/v1/jobs/" + job["job_id"]
    # The download is written and re-scanned before the approval stands (D-51); the same bytes are then
    # downloaded without being read a second time (D-58).
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    response = client.post(url + "/export", json={"format": "pdf"})
    assert response.status_code == 200 and rescanned
    text = "\n".join(text_layer(response.content))
    assert all(term in text for term in ("p90", "12.4 s", "3.6 s", "S3", "MLflow"))
    assert not any(term in text for term in ("Morgan", "Ellis", "8634211", "555-0172"))


def test_m2_hidden_word_content_is_shown_for_review_but_not_downloaded(client):
    jid = send(client, generate.docx_note(), "docx").json()["job_id"]
    units = client.get(f"/v1/jobs/{jid}/view").json()["units"]
    hidden = [u for u in units if u["hidden"]]
    assert any("(419) 555-0147" in u["original"] for u in hidden)          # the comment, original pane
    assert not any("(419) 555-0147" in u["redacted"] for u in units)
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    download = client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}).text
    assert "Daughter can be reached" not in download and "Pharmacy phone: on file" in download


@pytest.mark.parametrize("make, extension", [
    (generate.pdf_outlined_text, "pdf"), (generate.png_scan, "png"),
], ids=lambda value: getattr(value, "__name__", value))
def test_r3_7_a_file_in_which_nothing_can_be_read_is_refused_with_the_reason(client, make, extension, monkeypatch):
    """Fail closed (invariant 7). Nothing was read, so there is nothing to review or share: the file
    is refused when it is added, with the adapter's own explanation, and no task is made (QA-031)."""
    from documents import ocr

    monkeypatch.setattr(ocr, "available", lambda: False)     # no text recognition on this computer
    response = send(client, make(), extension)
    body = response.json()
    assert response.status_code == 415 and body["code"] == "unreadable_file", body
    assert body["message"].endswith("This file can't be checked or shared.") and len(body["message"]) > 60
    assert client.get("/v1/history").json()["items"] == []


@pytest.mark.parametrize("make, extension", [(generate.pdf_scanned, "pdf"), (generate.docx_with_embedded_object, "docx")],
                         ids=lambda value: getattr(value, "__name__", value))
def test_r3_7_a_file_with_unreadable_content_beside_its_text_cannot_be_approved_or_downloaded(client, make, extension,
                                                                                              monkeypatch):
    from documents import ocr

    monkeypatch.setattr(ocr, "available", lambda: False)     # no text recognition on this computer
    job = send(client, make(), extension).json()
    assert job["state"] == "BLOCKED" and job["gate"] == "BLOCK" and len(job["unsupported"]) == 1
    jid = job["job_id"]
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 409
    assert client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}).status_code == 409


def test_r3_7_a_file_with_the_wrong_extension_is_refused_not_guessed(client):
    for extension in ("pdf", "png", "xlsx", "docx"):
        response = send(client, generate.txt_note(), extension)
        assert response.status_code == 415 and response.json()["code"] == "unreadable_file", extension
    assert send(client, generate.txt_note(), "gif").status_code == 415
    assert client.get("/v1/history").json()["items"] == []


def test_sec3_audit_for_real_files_has_file_type_and_no_content(client, capsys):
    fixture = generate.docx_note()
    jid = send(client, fixture, "docx").json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    client.post(f"/v1/jobs/{jid}/export", json={"format": "md"})
    captured = capsys.readouterr()
    logged = captured.out + captured.err
    assert '"file_type":"docx"' in logged
    for value in fixture.values() + [NAME, "methotrexate"]:
        assert value not in logged


def test_r5_3_download_names_come_from_neutral_name_and_stop_at_the_limit():
    store = JobStore()
    assert re.fullmatch(r"deidentified_\d{4}-\d{2}-\d{2}_0001\.md", store.next_export_name("md"))
    assert store.next_export_name("csv").endswith("_0002.csv")
    store._export_count = 9999
    with pytest.raises(ValueError):
        store.next_export_name("md")
    assert store._export_count == 9999


# -- Excel (contract 0.4.0) ----------------------------------------------------------------------
def test_xlsx_upload_review_approve_and_download_as_a_new_workbook(client):
    from documents.xlsx_adapter import XlsxAdapter
    fixture = generate.xlsx_workbook()
    job = send(client, fixture, "xlsx").json()
    assert job["source_type"] == "xlsx" and job["unsupported"] == [] and job["state"] == "NEEDS_REVIEW", job
    jid = job["job_id"]
    for item in [h for u in client.get(f"/v1/jobs/{jid}/view").json()["units"]
                 for h in u["highlights_original"] if h["status"] == "review"]:
        client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "remove"})
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    download = client.post(f"/v1/jobs/{jid}/export", json={"format": "xlsx"})
    assert download.status_code == 200, download.text
    assert download.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml")
    assert re.search(r'filename="deidentified_\d{4}-\d{2}-\d{2}_\d{4}\.xlsx"', download.headers["content-disposition"])
    back = XlsxAdapter().read(download.content, "read-back")
    text = TOKEN_RE.sub("", " ".join(u.text for u in back.units))
    for gold in fixture.gold:
        assert gold["value"] not in text, gold
    assert "Rheumatoid arthritis" in text and "Gout" in text
    assert NAME not in download.headers["content-disposition"]


def test_xlsx_with_macros_is_blocked(client):
    job = send(client, generate.xlsx_with_macros(), "xlsx").json()
    assert job["state"] == "BLOCKED" and job["gate"] == "BLOCK"


def test_xlsx_download_has_no_header_line(client):
    jid = send(client, generate.xlsx_workbook(), "xlsx").json()["job_id"]
    for item in [h for u in client.get(f"/v1/jobs/{jid}/view").json()["units"]
                 for h in u["highlights_original"] if h["status"] == "review"]:
        client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "remove"})
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    response = client.post(f"/v1/jobs/{jid}/export", json={"format": "xlsx", "header": True})
    assert response.status_code == 422 and response.json()["code"] == "header_not_available"
