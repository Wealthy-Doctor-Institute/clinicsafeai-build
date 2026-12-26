"""Work done once instead of for every step (NFR-002, D-58): the same answers, fewer times. Synthetic data only."""

import gc
import threading
import time

import pytest
from starlette.testclient import TestClient

from app.engine import desktop
from app.engine.late import EngineNotReady, LateEngine
from app.engine.main import create_app, default_registry
from deid import models
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import _page_work, ocr, pdf_layout
from tests.app.conftest import PIN, TOKEN, ReferenceTxtAdapter, ReferenceWriter
from tests.fixtures.synthetic import generate

NOTE = b"Patient: Maria Gonzalez  MRN: 4482913\nSeen with her daughter alicia.\nPlan: labs weekly.\n"


def client_of(engine, registry=None, **kw) -> TestClient:
    vault = engine.vault if isinstance(engine, ClinicPrivacyEngine) else InMemoryTokenVault()
    app = create_app(engine=engine, vault=vault, registry=registry or default_registry(), token=TOKEN,
                     pin_check=lambda pin: pin == PIN, **kw)
    return TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})


def rules_engine() -> ClinicPrivacyEngine:
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


@pytest.fixture()
def client():
    return client_of(rules_engine())


def add(client, name: str, data: bytes, query: str = "") -> dict:
    return client.post(f"/v1/jobs{query}", files={"file": (name, data)}).json()


def decide_all(client, url: str) -> None:
    while True:
        held = [h for u in client.get(url + "/view").json()["units"] for h in u["highlights_original"] if h["status"] == "review"]
        if not held:
            return
        client.post(f"{url}/findings/{held[0]['finding_id']}", json={"action": "remove"})


# -- the check of a download (R5.4) ----------------------------------------------------------------
def counted(monkeypatch, target, name: str) -> list:
    calls, real = [], getattr(target, name)
    monkeypatch.setattr(target, name, lambda *a, **k: (calls.append(a), real(*a, **k))[1])
    return calls


def test_r5_4_the_bytes_checked_before_the_approval_are_not_read_a_second_time(client, monkeypatch):
    rescans = counted(monkeypatch, client.app.state.service.engine, "rescan_export")
    url = "/v1/jobs/" + add(client, "note.txt", NOTE)["job_id"]
    decide_all(client, url)
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    assert len(rescans) == 1
    first = client.post(url + "/export", json={"format": "txt"})
    assert first.status_code == 200 and len(rescans) == 1
    assert client.post(url + "/export", json={"format": "md"}).status_code == 200 and len(rescans) == 2   # other bytes
    # A decision, even one that is taken back, means the next approval checks the file again.
    client.delete(url + "/approve")
    item = client.get(url + "/view").json()["units"][0]["highlights_original"][0]["finding_id"]
    client.post(f"{url}/findings/{item}", json={"action": "keep"})
    client.post(url + "/approve", json={"attestation": True})
    assert len(rescans) == 3


def test_r5_4_other_bytes_for_the_same_review_are_always_read(monkeypatch):
    """A writer that puts something else in the file the second time is caught, as before."""
    registry = default_registry()
    registry.register(ReferenceTxtAdapter())
    registry.writer = ReferenceWriter(leak="Call (419) 555-0182 with results.\n", leak_after=1)
    client = client_of(rules_engine(), registry)
    url = "/v1/jobs/" + add(client, "note.txt", NOTE)["job_id"]
    decide_all(client, url)
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    assert client.post(url + "/export", json={"format": "txt"}).status_code == 409


@pytest.mark.skipif(not ocr.available(), reason="page downloads need Tesseract")
def test_nfr_002_a_pdf_is_read_and_drawn_once_however_often_it_is_written(client, monkeypatch):
    read, drawn = counted(monkeypatch, pdf_layout, "char_styles"), counted(monkeypatch, pdf_layout, "_painted")
    planned = counted(monkeypatch, pdf_layout._Plan, "finish")
    pdf = generate.PdfBuilder()
    for n in range(3):
        pdf.page(generate.text_stream([f"Page {n + 1}", "Patient: Morgan Ellis   MRN: 8634211", "Plan: labs weekly."]))
    url = "/v1/jobs/" + add(client, "chart.pdf", pdf.build())["job_id"]
    pages = [client.get(f"{url}/pages/{n}?version=download").content for n in (1, 2, 3)]
    assert (len(read), len(drawn), len(planned)) == (0, 3, 3)
    item = next(h for u in client.get(url + "/view").json()["units"] for h in u["highlights_original"])
    client.post(f"{url}/findings/{item['finding_id']}", json={"action": "keep"})
    after = [client.get(f"{url}/pages/{n}?version=download").content for n in (1, 2, 3)]
    assert (len(read), len(drawn), len(planned)) == (0, 3, 4) and after[0] != pages[0] and after[1:] == pages[1:]
    # The preview is the page of the file that is downloaded, whichever way it was written.
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    whole = client.post(url + "/export", json={"format": "pdf"}).content
    assert [client.get(f"{url}/pages/{n}?version=download").content for n in (1, 2, 3)] == after
    assert pdf_layout.text_layer(whole)[0].startswith("Page 1") and len(pdf_layout.text_layer(whole)) == 3


@pytest.mark.skipif(not ocr.available(), reason="page downloads need Tesseract")
def test_d45_the_preview_shows_pictures_when_any_page_makes_the_download_pictures(client):
    """One page with a sign the built-in fonts lack makes the whole download pictures (D-32); the preview
    of the other pages says so too, though each page is written on its own now (D-58)."""
    pdf = generate.PdfBuilder()
    pdf.page(generate.text_stream(["Patient: Morgan Ellis   MRN: 8634211"]))
    pdf.page(generate.text_stream(["Plan: labs weekly."]))
    url = "/v1/jobs/" + add(client, "chart.pdf", pdf.build())["job_id"]
    typed = client.get(f"{url}/pages/1?version=download").content
    unit = client.get(url + "/view").json()["units"][-1]
    start = unit["original"].index("weekly")
    changed = client.post(url + "/edits", json={"unit_id": unit["unit_id"], "start": start, "end": start + 6, "text": "κ λ"})
    assert changed.status_code == 200
    preview = client.get(f"{url}/pages/1?version=download").content
    assert preview != typed
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    whole = client.post(url + "/export", json={"format": "pdf"}).content
    assert "Morgan" not in "".join(pdf_layout.text_layer(whole)) and not "".join(pdf_layout.text_layer(whole)).strip()
    assert client.get(f"{url}/pages/1?version=download").content == preview

@pytest.mark.skipif(not ocr.available(), reason="page downloads need Tesseract")
def test_nfr_002_what_was_kept_of_the_pages_goes_with_the_file(client):
    url = "/v1/jobs/" + add(client, "note.pdf", generate.pdf_note().data)["job_id"]
    client.get(f"{url}/pages/1?version=download")
    assert any(work.sheets for _, work in _page_work._kept.values())
    assert client.delete(url).status_code == 204
    gc.collect()
    assert _page_work._kept == {}


# -- restoring names (R7.2) ----------------------------------------------------------------------------
@pytest.mark.parametrize("name, fmt", [("note.txt", "txt"), ("letter.docx", "docx"), ("list.xlsx", "xlsx"), ("list.csv", "csv")])
def test_nfr_002_the_codes_of_a_file_are_asked_for_together(client, monkeypatch, name, fmt):
    made = {"txt": lambda: NOTE, "docx": lambda: generate.minimal_docx(*NOTE.decode().splitlines()),
            "xlsx": lambda: generate.xlsx_table().data, "csv": lambda: generate.csv_table().data}
    url = "/v1/jobs/" + add(client, name, made[fmt]())["job_id"]
    decide_all(client, url)
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    shared = client.post(url + "/export", json={"format": fmt}).content + (b" [PATIENT-ZZZZZZ]" if fmt == "txt" else b"")
    asked = counted(monkeypatch, client.app.state.service.vault, "restore")
    done = client.post("/v1/restore/file", files={"file": (f"answer.{fmt}", shared)}, data={"pin": PIN})
    assert done.status_code == 200 and int(done.headers["X-Restored-Count"]) >= 3
    assert int(done.headers["X-Unknown-Count"]) == (1 if fmt == "txt" else 0)
    assert len(asked) <= 6                                   # was one for each code


# -- the PIN screen before the models (R1.2) -----------------------------------------------------------
class Gate:
    """Stands for loading the models: ends when the test says so."""

    def __init__(self, failure: Exception | None = None) -> None:
        self.go, self.failure = threading.Event(), failure

    def __call__(self):
        assert self.go.wait(30)
        if self.failure is not None:
            raise self.failure
        return rules_engine()


def until(check, seconds: float = 20.0):
    deadline = time.monotonic() + seconds
    while not (out := check()):
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return out


def test_r1_2_a_file_added_before_the_models_are_ready_waits_and_is_then_checked():
    gate = Gate()
    engine = LateEngine(gate)
    client = client_of(engine, models_verified=lambda: engine.ready)
    starting = client.get("/v1/health").json()                                # said as it is until then
    assert starting["status"] == "degraded" and starting["models_loading"] is True
    url = "/v1/jobs/" + add(client, "note.txt", NOTE, "?wait=false")["job_id"]
    time.sleep(0.5)
    waiting = client.get(url).json()
    assert waiting["state"] == "PROCESSING" and waiting["progress"]["done"] == 0
    assert client.get("/v1/history").status_code == 200                       # nothing else waits
    gate.go.set()
    until(lambda: client.get(url).json()["state"] == "NEEDS_REVIEW")
    ready = client.get("/v1/health").json()
    assert ready["status"] == "ok" and ready["models_loading"] is False
    assert "Gonzalez" not in "".join(u["redacted"] for u in client.get(url + "/view").json()["units"])


def test_r1_2_a_waiting_file_can_be_discarded():
    gate = Gate()
    client = client_of(LateEngine(gate))
    url = "/v1/jobs/" + add(client, "note.txt", NOTE, "?wait=false")["job_id"]
    assert client.delete(url).status_code == 204
    gate.go.set()
    assert client.get(url).status_code == 404


def test_sec2_no_file_is_opened_when_a_model_cannot_be_verified():
    gate = Gate(models.ModelIntegrityError("model gliner2 failed its integrity check"))
    engine = LateEngine(gate)
    client = client_of(engine, models_verified=lambda: engine.ready)
    url = "/v1/jobs/" + add(client, "note.txt", NOTE, "?wait=false")["job_id"]
    gate.go.set()
    refused = until(lambda: (r := client.get(url)).status_code != 200 and r)
    assert "models could not be loaded" in refused.json()["message"] and "gliner2" not in refused.text
    assert client.get(url + "/view").status_code == 404
    assert client.post("/v1/jobs", files={"file": ("note.txt", NOTE)}).status_code == 500    # nor a later one
    stopped = client.get("/v1/health").json()
    assert stopped["models_verified"] is False and stopped["models_loading"] is False
    with pytest.raises(EngineNotReady):
        engine.wait()


def test_sec2_the_window_is_told_which_start_up_problem_it_was(monkeypatch):
    engine = LateEngine(Gate(models.ModelIntegrityError("no integrity manifest")))
    engine._load.go.set()
    desk = desktop.Desktop(app=None, access=None, engine=engine, token="t")
    with pytest.raises(desktop.StartError) as raised:
        desk.wait_ready()
    assert raised.value.code == 3 and "models" in raised.value.message


def test_locking_before_the_models_are_ready_does_not_wait():
    engine = LateEngine(Gate())
    engine.set_word_lists([], [])
    engine.forget("job")
    assert not engine.ready


# -- word lists while the models load (D-47, SEC-6) --------------------------------------------------------------------
def test_d58_the_word_lists_need_no_model_and_wait_for_none():
    """Settings can save a word, and refuse one, before the models are there, without waiting for them."""
    release = threading.Event()
    engine = LateEngine(lambda: release.wait(30))
    started = time.monotonic()
    engine.set_word_lists([("Zorblax", "PERSON")], ["Heberden"])
    with pytest.raises(ValueError):
        engine.set_word_lists([("Zorblax", "NOTHING")], [])
    with pytest.raises(ValueError):
        engine.set_word_lists([("Zorblax", "PERSON")], ["zorblax"])
    assert time.monotonic() - started < 1
    release.set()
