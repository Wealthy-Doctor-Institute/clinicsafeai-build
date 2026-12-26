"""Editing in the document's own layout and checks in the background, through the engine service
(contract 0.8.0, D-46). Synthetic data only; rules detector."""

import io
import threading
import time

import pytest
from PIL import Image

from app.engine.main import default_registry
from documents import PdfAdapter, ocr
from tests.app.conftest import NOTE, REVIEW_NOTE, ReferenceTxtAdapter, upload
from tests.fixtures.synthetic import generate

needs_ocr = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")


def view(client, jid):
    return client.get(f"/v1/jobs/{jid}/view").json()


def highlight(client, jid, text):
    for u in view(client, jid)["units"]:
        for h in u["highlights_original"]:
            if u["original"][h["start"]:h["end"]] == text:
                return u, h
    raise AssertionError(text)


def test_d46_an_item_is_given_another_type_and_taken_back(client):
    jid = upload(client).json()["job_id"]
    unit, name = highlight(client, jid, "Maria Gonzalez")
    answer = client.post(f"/v1/jobs/{jid}/findings/{name['finding_id']}", json={"action": "retype", "category": "PERSON"})
    assert answer.status_code == 200, answer.text
    _, retyped = highlight(client, jid, "Maria Gonzalez")
    assert retyped["category"] == "PERSON"
    assert next(u for u in view(client, jid)["units"] if u["unit_id"] == unit["unit_id"])["redacted"].startswith("Patient: [PERSON-")
    bad = client.post(f"/v1/jobs/{jid}/findings/{name['finding_id']}", json={"action": "retype", "category": "WORDING"})
    assert bad.status_code == 422 and bad.json()["code"] == "unknown_category"
    missing = client.post(f"/v1/jobs/{jid}/findings/{name['finding_id']}", json={"action": "retype"})
    assert missing.status_code == 422
    back = client.post(f"/v1/jobs/{jid}/findings/{name['finding_id']}", json={"action": "reopen"})
    assert back.status_code == 200
    assert highlight(client, jid, "Maria Gonzalez")[1]["category"] == name["category"]


def test_d46_a_decision_is_undone_and_done_again(client):
    jid = upload(client, REVIEW_NOTE).json()["job_id"]
    _, item = highlight(client, jid, "alicia")
    assert item["status"] == "review"
    assert client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "keep"}).status_code == 200
    assert client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "reopen"}).status_code == 200
    assert highlight(client, jid, "alicia")[1]["status"] == "review"
    assert client.get(f"/v1/jobs/{jid}").json()["gate"] == "REVIEW"


def test_d46_the_reviewer_types_over_the_shared_wording(client):
    jid = upload(client, REVIEW_NOTE).json()["job_id"]
    unit = next(u for u in view(client, jid)["units"] if "daughter" in u["original"])
    start, end = unit["original"].index("her daughter"), unit["original"].index(" who")
    answer = client.post(f"/v1/jobs/{jid}/edits", json={"unit_id": unit["unit_id"], "start": start, "end": end,
                                                         "text": "a family member"})
    assert answer.status_code == 200, answer.text
    again = next(u for u in view(client, jid)["units"] if u["unit_id"] == unit["unit_id"])
    assert again["redacted"] == "Spoke with a family member who manages meds."
    edit = next(h for h in again["highlights_original"] if h["category"] == "WORDING")
    assert edit["status"] == "added_by_user"
    refused = client.post(f"/v1/jobs/{jid}/edits", json={"unit_id": unit["unit_id"], "start": 0, "end": 5,
                                                          "text": "Call (419) 555-0182"})
    assert refused.status_code == 422 and refused.json()["code"] == "wording_has_identifier"
    assert refused.json()["reasons"] == {"PHONE": 1}
    first = view(client, jid)["units"][0]
    cut = client.post(f"/v1/jobs/{jid}/edits", json={"unit_id": first["unit_id"], "start": 0,
                                                     "end": first["original"].index("Gonzalez"), "text": "Name"})
    assert cut.status_code == 422 and cut.json()["code"] == "edit_cuts_item"
    assert client.post(f"/v1/jobs/{jid}/findings/{edit['finding_id']}", json={"action": "undo"}).status_code == 200
    assert "her daughter" in next(u for u in view(client, jid)["units"] if u["unit_id"] == unit["unit_id"])["redacted"]


@pytest.fixture()
def pdf_client(make_client):
    return make_client(registry=default_registry())


def send(client, fixture, wait=True):
    url = "/v1/jobs" if wait else "/v1/jobs?wait=false"
    return client.post(url, files={"file": (fixture.name, fixture.data, "application/octet-stream")})


def test_d46_text_is_marked_by_a_box_drawn_on_the_page(pdf_client):
    fixture = generate.pdf_note()
    jid = send(pdf_client, fixture).json()["job_id"]
    doc = PdfAdapter().read(fixture.data, "job-x")
    unit = next(u for u in doc.units if "seropositive" in u.text)
    a = unit.text.index("seropositive")
    boxes = [b for b in unit.char_boxes[a:a + len("seropositive")] if b]
    box = [min(b[0] for b in boxes) - 1, min(b[1] for b in boxes) - 1, max(b[2] for b in boxes) + 1, max(b[3] for b in boxes) + 1]
    answer = pdf_client.post(f"/v1/jobs/{jid}/findings", json={"page": unit.locator.page, "box": box, "category": "PERSON"})
    assert answer.status_code == 200, answer.text
    _, marked = highlight(pdf_client, jid, "seropositive")
    assert marked["status"] == "added_by_user" and marked["category"] == "PERSON"
    empty = pdf_client.post(f"/v1/jobs/{jid}/findings", json={"page": 1, "box": [500, 760, 600, 790], "category": "PERSON"})
    assert empty.status_code == 422 and empty.json()["code"] == "nothing_there"
    neither = pdf_client.post(f"/v1/jobs/{jid}/findings", json={"category": "PERSON"})
    assert neither.status_code == 422


@needs_ocr
def test_d46_the_page_of_the_pdf_download_is_shown_before_it_is_written(pdf_client):
    jid = send(pdf_client, generate.pdf_note()).json()["job_id"]
    page = pdf_client.get(f"/v1/jobs/{jid}/pages/1?version=download")
    assert page.status_code == 200 and page.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(page.content)).width > 300
    text_job = send(pdf_client, generate.txt_note()).json()["job_id"]
    assert pdf_client.get(f"/v1/jobs/{text_job}/pages/1?version=download").status_code == 404


def wait_for(client, jid, states=("NEEDS_REVIEW", "BLOCKED"), seconds=30.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        answer = client.get(f"/v1/jobs/{jid}")
        if answer.status_code != 200 or answer.json()["state"] in states:
            return answer
        time.sleep(0.05)
    raise AssertionError("still processing")


def test_d46_files_are_checked_in_the_background_one_after_another(client):
    jobs = []
    for n in range(3):
        answer = client.post("/v1/jobs?wait=false", files={"file": (f"note{n}.txt", NOTE.encode(), "text/plain")})
        assert answer.status_code == 202, answer.text
        assert answer.json()["state"] in ("PROCESSING", "NEEDS_REVIEW")
        jobs.append(answer.json()["job_id"])
    for jid in jobs:
        done = wait_for(client, jid)
        assert done.status_code == 200 and done.json()["state"] == "NEEDS_REVIEW"
        assert "progress" not in done.json()
        assert "[PATIENT-" in view(client, jid)["units"][0]["redacted"]
    assert len(client.get("/v1/history").json()["items"]) >= 3


class SlowAdapter(ReferenceTxtAdapter):
    """Reads slowly, so a file is still being checked when it is stopped."""

    def __init__(self, gate: threading.Event):
        super().__init__()
        self.gate = gate

    def read(self, data, job_id):
        self.gate.wait(5)
        return super().read(data, job_id)


def test_d46_a_file_still_being_checked_shows_progress_and_can_be_stopped(make_client):
    gate = threading.Event()
    client = make_client(adapter=SlowAdapter(gate))
    first = client.post("/v1/jobs?wait=false", files={"file": ("a.txt", NOTE.encode(), "text/plain")}).json()
    second = client.post("/v1/jobs?wait=false", files={"file": ("b.txt", NOTE.encode(), "text/plain")}).json()
    assert first["state"] == "PROCESSING" and "progress" in first
    assert client.get(f"/v1/jobs/{second['job_id']}").json()["progress"]["queued"] >= 1
    assert client.delete(f"/v1/jobs/{first['job_id']}").status_code == 204
    gate.set()
    assert client.get(f"/v1/jobs/{first['job_id']}").status_code == 404
    assert wait_for(client, second["job_id"]).json()["state"] == "NEEDS_REVIEW"
    assert len(client.get("/v1/history").json()["items"]) == 1


def test_d46_a_file_refused_in_the_background_says_why(client):
    answer = client.post("/v1/jobs?wait=false", files={"file": ("empty.txt", b"", "text/plain")})
    assert answer.status_code == 202
    jid = answer.json()["job_id"]
    refused = wait_for(client, jid)
    assert refused.status_code == 422 and refused.json()["code"] == "empty_file"
    assert client.get(f"/v1/jobs/{jid}").json()["code"] == "empty_file"     # said until it is removed
    assert client.delete(f"/v1/jobs/{jid}").status_code == 204
    assert client.get(f"/v1/jobs/{jid}").status_code == 404


@needs_ocr
def test_d46_pages_asked_for_together_do_not_write_the_whole_pdf_download(make_client, monkeypatch):
    """R2.5 (plan rerun of 2026-12-10, NFR-002): after a decision the page view asks for several pages of
    the PDF download at once. Each request wrote the whole download again under the service lock, so on a
    100-page file the next decision waited behind several full writes. Each now writes its own page (D-58)."""
    registry = default_registry()
    client = make_client(registry=registry)
    jid = send(client, generate.pdf_note()).json()["job_id"]
    real, calls = registry.page_writer.write, []

    def slow_write(*args, **kwargs):
        calls.append(1)
        time.sleep(0.4)
        return real(*args, **kwargs)

    monkeypatch.setattr(registry.page_writer, "write", slow_write)
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(client.get(f"/v1/jobs/{jid}/pages/1?version=download").status_code))
               for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert answers == [200] * 4
    assert calls == []
