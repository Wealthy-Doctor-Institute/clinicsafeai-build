"""Service regressions from the 2026-12-08 run of the clinic's test plan (QA-013, QA-022, QA-026 to
QA-033 of that run; spec R2, R5.4, R7, section 9.4; contract 0.6.0). Synthetic data only."""
import io
import zipfile

import pytest
from starlette.testclient import TestClient

from app.engine.main import create_app, default_registry
from app.engine.service import MAX_TEXT_CHARACTERS
from deid.engine import ClinicPrivacyEngine
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore
from documents import ocr
from tests.fixtures.synthetic import generate

from .conftest import NOTE, TOKEN, upload

PIN, OTHER = "246813", "000000"
needs_ocr = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")


@pytest.fixture()
def client(make_client):
    return make_client(registry=default_registry())


def send(client, name, data):
    return client.post("/v1/jobs", files={"file": (name, data, "application/octet-stream")})


def refused(response, status, code):
    body = response.json()
    assert response.status_code == status and body["code"] == code, body
    return body["message"]


def no_task(client):
    return client.get("/v1/history").json()["items"] == []


# -- QA-031, QA-026, QA-027: files that are refused when they are added, with the reason and no task --
@pytest.mark.parametrize("name", ["synthetic_macro.docm", "synthetic_macro.xlsm", "TEMPLATE.DOTM"])
def test_qa031_a_file_that_can_hold_macros_is_refused_with_the_reason(client, name):
    message = refused(send(client, name, b"PK\x03\x04 synthetic"), 415, "macro_file")
    assert "macros" in message and "can't be shared" in message and no_task(client)


def test_qa031_another_unsupported_type_still_lists_the_supported_types(client):
    message = refused(send(client, "notes.epub", b"PK synthetic"), 415, "unsupported_type")
    assert "Word" in message and "PDF" in message and no_task(client)


@pytest.mark.parametrize("data", [b"", b"   \r\n\n \t\n"])
def test_qa031_an_empty_text_file_is_refused_as_empty(client, data):
    message = refused(send(client, "empty.txt", data), 422, "empty_file")
    assert "empty" in message and no_task(client)


def test_qa031_a_damaged_word_file_is_refused_and_leaves_no_task(client):
    whole = generate.docx_note().data
    message = refused(send(client, "corrupt.docx", whole[: len(whole) // 2]), 415, "unreadable_file")
    assert message.endswith("This file can't be checked or shared.") and no_task(client)


def test_qa031_a_word_file_with_text_and_a_macro_part_is_opened_and_blocked(client):
    source = zipfile.ZipFile(io.BytesIO(generate.docx_note().data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            target.writestr(info, source.read(info))
        target.writestr("word/vbaProject.bin", b"synthetic macro part")
    job = send(client, "note.docx", out.getvalue()).json()
    assert job["state"] == "BLOCKED" and any("macro" in reason.lower() for reason in job["unsupported"])


def test_qa027_too_much_text_is_refused_before_it_is_checked_with_a_message_that_says_so(make_client):
    class Unused:
        def __getattr__(self, name):
            raise AssertionError("the detectors must not run on text that is refused for its length")

    client = make_client(registry=default_registry())
    client.app.state.service.engine = Unused()
    line = "Follow-up visit. Labs reviewed, plan unchanged.\n"
    text = line * (MAX_TEXT_CHARACTERS // len(line) + 1)
    message = refused(client.post("/v1/jobs", data={"origin": "paste"},
                                  files={"file": ("pasted.txt", text.encode(), "text/plain")}), 413, "text_too_long")
    assert "1,000,000 characters" in message and "split" in message and no_task(client)


def test_qa027_text_under_the_limit_is_checked(client):
    assert upload(client, NOTE * 40, "long.txt").status_code == 201


@needs_ocr
def test_qa026_a_scan_in_which_no_text_can_be_read_is_refused(client):
    from PIL import Image

    blank = Image.new("RGB", (1240, 1754), "white")
    builder = generate.PdfBuilder()
    builder.page(generate.SCAN_STREAM, image=builder.picture(blank))
    message = refused(send(client, "blank_scan.pdf", builder.build()), 422, "nothing_read")
    assert "No text could be read" in message and "can't be checked or shared" in message and no_task(client)
    picture = io.BytesIO()
    blank.save(picture, format="PNG")
    refused(send(client, "blank.png", picture.getvalue()), 422, "nothing_read")


# -- QA-041: text under an area the reviewer covered never leaves in a text download ------------------
def _cover_line(client, jid, containing):
    view = client.get(f"/v1/jobs/{jid}/view").json()
    unit = next(u for u in view["units"] if containing in u["original"])
    box = unit["locator"]["bbox"]
    done = client.post(f"/v1/jobs/{jid}/areas", json={"page": unit["locator"]["page"], "box": box})
    assert done.status_code == 200, done.text
    return done.json()


def test_qa041_text_under_a_covered_area_stops_a_text_download_and_copy(client):
    jid = send(client, "note.pdf", generate.pdf_note().data).json()["job_id"]
    _cover_line(client, jid, "Assessment")
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    for fmt in ("md", "txt"):
        message = refused(client.post(f"/v1/jobs/{jid}/export", json={"format": fmt}), 409, "covered_text")
        assert "covered" in message and "PDF or picture" in message
    job = client.get(f"/v1/jobs/{jid}").json()
    assert job["state"] == "APPROVED"                       # nothing was written; the PDF can still be chosen


def test_qa041_an_area_over_nothing_but_replaced_items_does_not_stop_a_text_download(client):
    jid = send(client, "note.pdf", generate.pdf_note().data).json()["job_id"]
    view = client.get(f"/v1/jobs/{jid}/view").json()
    box = next(b for b in view["page_boxes"])               # the first replaced item on a page
    assert client.post(f"/v1/jobs/{jid}/areas", json={"page": box["page"], "box": box["box"]}).status_code == 200
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    assert client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}).status_code == 200


@needs_ocr
def test_qa041_the_page_download_paints_the_covered_text_over(client):
    jid = send(client, "note.pdf", generate.pdf_note().data).json()["job_id"]
    _cover_line(client, jid, "Assessment")
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    done = client.post(f"/v1/jobs/{jid}/export", json={"format": "pdf"})
    assert done.status_code == 200, done.text
    from documents import pages
    read = ocr.read_back(pages.render_pdf_page(done.content, 1, 300))
    assert "methotrexate" not in read.lower() and "Assessment" not in read


# -- QA-013, QA-014: codes a page download cannot show ------------------------------------------------
def test_qa013_the_job_says_how_many_codes_a_page_download_shows_by_type_only(client):
    short = generate.PdfBuilder()
    short.page(generate.text_stream(["Patient: Grace Liu  MRN: 4482913  DOB: 03/14/1961"]))
    job = send(client, "short.pdf", short.build()).json()
    assert job["page_codes_short"] == 2                     # the name and the record number: no room for a code
    roomy = generate.PdfBuilder()
    roomy.page(generate.text_stream(["Patient: Grace Liu", "MRN: 4482913", "DOB: 03/14/1961"]))
    assert send(client, "roomy.pdf", roomy.build()).json()["page_codes_short"] == 0
    assert "page_codes_short" not in upload(client).json()  # a file without pages


def test_qa013_the_count_is_worked_out_again_only_after_a_decision(client, monkeypatch):
    from documents import PageDownloadWriter
    calls, real = [], PageDownloadWriter.codes_not_shown
    monkeypatch.setattr(PageDownloadWriter, "codes_not_shown", lambda self, doc, result: calls.append(1) or real(self, doc, result))
    short = generate.PdfBuilder()
    short.page(generate.text_stream(["Patient: Grace Liu  MRN: 4482913  DOB: 03/14/1961"]))
    jid = send(client, "short.pdf", short.build()).json()["job_id"]
    for _ in range(3):
        assert client.get(f"/v1/jobs/{jid}").json()["page_codes_short"] == 2
    assert len(calls) == 1                                  # 0.3 s for a 100-page file: not for every answer
    view = client.get(f"/v1/jobs/{jid}/view").json()
    name = next(h for unit in view["units"] for h in unit["highlights_original"] if h["category"] == "PATIENT")
    kept = client.post(f"/v1/jobs/{jid}/findings/{name['finding_id']}", json={"action": "keep"})
    assert kept.status_code == 200 and kept.json()["page_codes_short"] == 1 and len(calls) == 2
    assert client.get(f"/v1/jobs/{jid}").json()["page_codes_short"] == 1 and len(calls) == 2


# -- QA-029, QA-028, QA-033: the vault through the service ---------------------------------------------
@pytest.fixture()
def api(tmp_path):
    access = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    engine = ClinicPrivacyEngine(vault=access, engines=("rules",), verify_engines=())
    app = create_app(engine=engine, vault=access, registry=default_registry(), token=TOKEN, vault_access=access)
    yield TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})
    access.lock()


def test_qa029_the_fifth_wrong_password_says_so_and_the_status_carries_the_wait(api):
    api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 30})
    api.app.state.service.access.close()                                       # the app was closed and opened
    for _ in range(4):
        assert api.post("/v1/vault/sign-in", json={"password": OTHER}).json()["code"] == "wrong_password"
    assert "wait_seconds" not in api.get("/v1/vault").json()
    fifth = api.post("/v1/vault/sign-in", json={"password": OTHER})
    assert fifth.status_code == 423 and fifth.json()["code"] == "password_locked" and 0 < fifth.json()["retry_after_seconds"] <= 300
    status = api.get("/v1/vault").json()
    assert status["state"] == "locked" and 0 < status["wait_seconds"] <= 300
    assert api.post("/v1/vault/sign-in", json={"password": PASSWORD}).json()["code"] == "password_locked"


def test_qa028_wrong_recovery_passphrases_are_limited(api):
    passphrase = api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 30}).json()["recovery_passphrase"]
    api.post("/v1/vault/lock")
    wrong = {"recovery_passphrase": "0000-0000-0000-0000-0000-0000-0000-0000", "new_password": PASSWORD, "new_pin": "135790"}
    for _ in range(4):
        assert api.post("/v1/vault/recover", json=wrong).json()["code"] == "recovery_failed"
    fifth = api.post("/v1/vault/recover", json=wrong)
    assert fifth.status_code == 423 and fifth.json()["code"] == "recovery_locked"
    assert 0 < fifth.json()["retry_after_seconds"] <= 300 and "passphrases" in fifth.json()["message"]
    right = api.post("/v1/vault/recover", json={"recovery_passphrase": passphrase, "new_password": PASSWORD, "new_pin": "135790"})
    assert right.json()["code"] == "recovery_locked" and passphrase not in right.text


@pytest.mark.parametrize("days, accepted", [(1, True), (365, True), (3650, True), (3651, False), (99999, False), (0, False)])
def test_qa033_the_days_to_keep_records_have_an_upper_limit(api, days, accepted):
    api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 30})
    response = api.put("/v1/vault/retention", json={"retention_days": days})
    if accepted:
        assert response.status_code == 200 and response.json()["retention_days"] == days
    else:
        assert response.status_code == 422 and response.json()["code"] == "invalid_retention"
        assert "from 1 to 3650" in response.json()["message"] and api.get("/v1/vault").json()["retention_days"] == 30
    assert api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 99999}).json()["code"] in ("vault_exists",)


def test_qa033_setup_refuses_a_period_over_the_limit(api):
    response = api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 99999})
    assert response.status_code == 422 and response.json()["code"] == "invalid_retention"
    assert api.get("/v1/vault").json()["state"] == "not_set_up"


def test_qa022_restore_reads_a_lower_case_code_and_reports_a_damaged_one(api):
    api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 30})
    jid = upload(api).json()["job_id"]
    units = api.get(f"/v1/jobs/{jid}/view").json()["units"]
    code = next(u["redacted"][h["start"]:h["end"]] for u in units for h in u["highlights_redacted"]
                if h["category"] == "PATIENT")
    lower = api.post("/v1/restore", json={"text": f"Plan for {code.lower()}: continue.", "pin": PIN}).json()
    assert lower == {"text": "Plan for Maria Gonzalez: continue.", "restored": 1, "unknown_tokens": []}
    broken = api.post("/v1/restore", json={"text": f"Plan for {code[1:]}: continue.", "pin": PIN}).json()
    assert broken == {"text": f"Plan for {code[1:]}: continue.", "restored": 0, "unknown_tokens": [code[1:]]}


# -- QA-032: History search by the words on screen ------------------------------------------------------
def test_qa032_history_search_finds_a_type_by_the_word_the_screen_shows(client):
    send(client, "note.docx", generate.docx_note().data)
    upload(client)
    client.post("/v1/jobs", data={"origin": "paste"}, files={"file": ("pasted.txt", NOTE.encode(), "text/plain")})
    found = lambda q: sorted(r["source"] for r in client.get("/v1/history", params={"q": q}).json()["items"])  # noqa: E731
    assert found("Word") == ["docx"] and found("docx") == ["docx"]
    assert found("Text") == ["paste", "txt"] and found("Pasted") == ["paste"]
    assert found("Excel") == [] and len(found("")) == 3
