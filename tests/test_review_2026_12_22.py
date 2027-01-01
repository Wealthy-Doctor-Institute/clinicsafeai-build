"""Failing tests of the independent review of 1.6.0 (2026-12-22). Synthetic data only.

Each test names what a physician would have lost or shared. All fail on 094776b; the three about an approval
that waits pass since f54b706. The lines behind the detection tests, with the models: scripts/review_lines.py.
"""

import threading
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app.engine.late import LateEngine
from app.engine.main import create_app, default_registry
from deid.engine import ClinicPrivacyEngine
from deid.eponyms import eponym_ranges
from deid.precision import clinical_ranges
from deid.proof import HARMLESS, date_verdict, name_verdict, number_verdict
from deid.refine import _cut_name
from deid.vault import InMemoryTokenVault
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore
from documents import ocr, pdf_layout
from tests.fixtures.synthetic import generate

TOKEN = "test-token-" + "x" * 32
CONFIRM = {"attestation": True}


def rules_engine(vault) -> ClinicPrivacyEngine:
    return ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())


def client_of(engine, vault, registry=None, **kw) -> TestClient:
    app = create_app(engine=engine, vault=vault, registry=registry or default_registry(), token=TOKEN,
                     pin_check=lambda pin: True, **kw)
    return TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})


def add(client, name: str, data: bytes) -> str:
    return "/v1/jobs/" + client.post("/v1/jobs", files={"file": (name, data)}).json()["job_id"]


def pdf(*lines: str) -> bytes:
    built = generate.PdfBuilder()
    built.page(generate.text_stream(list(lines)))
    return built.build()


def item_of(client, url: str, words: str) -> str:
    return next(h["finding_id"] for u in client.get(url + "/view").json()["units"] for h in u["highlights_original"]
                if words in u["original"][h["start"]:h["end"]])


class LongFile:
    """A page writer that takes long over one file, as over a chart of 100 pages."""

    def __init__(self, registry) -> None:
        self.job_id, self.started, self.go_on = "", threading.Event(), threading.Event()
        self._write = registry.page_writer.write
        registry.page_writer.write = self

    def __call__(self, source, doc, *rest):
        if doc.job_id == self.job_id:
            self.started.set()
            assert self.go_on.wait(30)
        return self._write(source, doc, *rest)


@pytest.fixture()
def two_files():
    """A long file whose approval is being checked, and a short one whose approval waits behind it."""
    vault, registry = InMemoryTokenVault(), default_registry()
    client, writer = client_of(rules_engine(vault), vault, registry), LongFile(registry)
    long = add(client, "long.pdf", pdf("Patient: Morgan Ellis   MRN: 8634211", "Plan: labs weekly."))
    short = add(client, "short.pdf", pdf("Patient: Maria Gonzalez   MRN: 4482913", "Plan: labs weekly."))
    writer.job_id = long.rsplit("/", 1)[1]
    first = threading.Thread(target=client.post, args=(long + "/approve",), kwargs={"json": CONFIRM})
    first.start()
    assert writer.started.wait(30)

    def approve_while(change) -> None:
        """Approves the short file, and has `change` happen while that approval waits for the long one."""
        second = threading.Thread(target=client.post, args=(short + "/approve",), kwargs={"json": CONFIRM})
        second.start()
        time.sleep(0.5)
        change()
        writer.go_on.set()
        second.join(30)
        first.join(30)

    yield client, short, approve_while
    writer.go_on.set()


@pytest.mark.skipif(not ocr.available(), reason="page downloads need Tesseract")
def test_r5_4_a_name_hidden_again_is_not_in_the_pdf_that_is_saved(two_files):
    """While the short file's approval waited, "Show it as written" was pressed. The PDF was written with the
    name in it and kept under the decisions that hide it; hidden again and approved, it was saved so."""
    client, url, approve_while = two_files
    name = item_of(client, url, "Gonzalez")
    approve_while(lambda: client.post(f"{url}/findings/{name}", json={"action": "keep"}))
    if client.get(url).json()["state"] == "APPROVED":
        client.delete(url + "/approve")
    client.post(f"{url}/findings/{name}", json={"action": "reopen"})
    assert "Gonzalez" not in "".join(u["redacted"] for u in client.get(url + "/view").json()["units"])
    assert client.post(url + "/approve", json=CONFIRM).status_code == 200
    saved = client.post(url + "/export", json={"format": "pdf"})
    assert saved.status_code == 200
    assert "Gonzalez" not in "".join(pdf_layout.text_layer(saved.content))


@pytest.mark.skipif(not ocr.available(), reason="page downloads need Tesseract")
def test_r2_9_an_area_covered_again_is_covered_in_the_pdf_that_is_saved(two_files):
    """The same with a covered area, which no re-scan can miss: a signature or a photo has no words to find."""
    client, url, approve_while = two_files
    box = {"page": 1, "box": [60, 60, 260, 120]}
    client.post(url + "/areas", json=box)
    area = client.get(url + "/view").json()["areas"][0]["area_id"]
    approve_while(lambda: client.delete(f"{url}/areas/{area}"))
    if client.get(url).json()["state"] == "APPROVED":
        client.delete(url + "/approve")
    client.post(url + "/areas", json=box)
    service, job_id = client.app.state.service, url.rsplit("/", 1)[1]
    assert client.post(url + "/approve", json=CONFIRM).status_code == 200
    saved = client.post(url + "/export", json={"format": "pdf"}).content
    job = service.jobs.get(job_id)
    assert saved == service.registry.page_writer.write(job.source, job.doc, job.result, list(job.areas), "pdf")


@pytest.mark.skipif(not ocr.available(), reason="page downloads need Tesseract")
def test_r4_5_a_file_changed_while_its_approval_is_checked_is_not_approved(two_files):
    """The physician confirmed another version than the one that is approved (1.5.1 had the same gap, but only
    for the time of one file's own check; now it also lasts while other files are written)."""
    client, url, approve_while = two_files
    name = item_of(client, url, "Gonzalez")
    approve_while(lambda: client.post(f"{url}/findings/{name}", json={"action": "keep"}))
    assert client.get(url).json()["state"] == "NEEDS_REVIEW"


# -- what is taken for clinical text (R4.4, D-59). 1.5.1 hid or asked about every one of these ----------------
def place(text: str, words: str) -> tuple[int, int]:
    start = text.index(words)
    return start, start + len(words)


@pytest.mark.parametrize("text, surname", [
    ("Allen positive for COVID, moved to isolation", "Allen"), ("Thomas negative for influenza, discharged", "Thomas"),
    ("Murphy positive for MRSA, contact precautions", "Murphy"), ("Harris dressing changed at 0900", "Harris"),
    ("Lewis drain pulled, site dry", "Lewis"), ("Jackson dressing changed twice, wife helps at home", "Jackson"),
    ("Hamilton bypass on Tuesday, consent signed", "Hamilton"), ("Miller tube out, tolerating clears", "Miller"),
    ("Scott splint loose, rewrapped", "Scott"), ("Lynch tumor board Friday, please call wife", "Lynch"),
])
def test_r4_4_an_everyday_surname_in_a_ward_list_is_no_eponym(text, surname):
    start, end = place(text, surname)
    assert not any(a < end and start < b for a, b in eponym_ranges(text))


@pytest.mark.parametrize("text, number", [
    ("Patient 30418827 HR 88 BP 132/78", "30418827"), ("Garcia 30418827 MS clinic", "30418827"),
    ("Pt 30418827 MO resident", "30418827"), ("Garcia 30418827 FT job", "30418827"),
    ("Garcia 30418827 caps refilled", "30418827"), ("Garcia 418827 fx clinic", "418827"),
    ("Garcia, cat 30418827, dog", "30418827"),
])
def test_r4_4_a_record_number_is_no_amount_of_the_word_after_it(text, number):
    """The model finds "30418827" as a record number with a score of 0.76; "HR" is then read as hours."""
    assert number_verdict(text, *place(text, number)) != HARMLESS


@pytest.mark.parametrize("text, name", [
    ("Told NG to stop aspirin before surgery", "NG"), ("Spoke with RAI, her daughter, by phone", "RAI"),
    ("Handoff to TED, night nurse", "TED"), ("Consented by MI on admission", "MI"), ("Seen by Im last week", "Im"),
    ("Consult from Po appreciated", "Po"), ("Carbo called, wants results", "Carbo"),
    ("Pump rate checked by Baxter, RN", "Baxter"), ("Insulin pump site changed by Abbott, no redness", "Abbott"),
])
def test_r4_4_a_person_with_the_name_of_an_abbreviation_a_medicine_or_a_maker(text, name):
    assert name_verdict(text, *place(text, name)) != HARMLESS


@pytest.mark.parametrize("text, name", [("Anna March, 54, presents with cough", "Anna March"), ("Hao Sun 40 here for physical", "Hao Sun"),
                                        ("Li Sun 12 weeks postpartum", "Li Sun")])
def test_r4_4_a_surname_that_is_a_month_or_a_day_stays_with_the_name(text, name):
    """The rest of the name was replaced and the surname left: "[PATIENT-...] March, 54, presents"."""
    start, end = place(text, name)
    assert _cut_name(text, start, end)[1] == end


@pytest.mark.parametrize("text, day", [("Tinetti 6/20 18/28", "6/20"), ("Braden 9/20 14, skin intact", "9/20"), ("Barthel 6/10 improved, home soon", "6/10"),
                                       ("SLUMS 3/30 22/30", "3/30")])
def test_r4_4_the_day_a_scale_was_taken_is_a_date(text, day):
    start, end = place(text, day)
    assert not any(a < end and start < b for a, b in clinical_ranges(text)) and date_verdict(text, start, end) != HARMLESS


# -- behind the PIN screen (R1.2, SEC-6, D-58) ----------------------------------------------------------------
@pytest.fixture()
def while_loading(tmp_path):
    """The app with its models still loading and a word being added in Settings, when Lock is pressed."""
    access, ready = DesktopVault(tmp_path / "vault.db", MemoryKeyStore()), threading.Event()
    made: list[ClinicPrivacyEngine] = []

    def load():
        assert ready.wait(30)
        made.append(rules_engine(access))
        return made[0]

    late = LateEngine(load)
    client = client_of(late, access, vault_access=access)
    assert client.post("/v1/vault/setup", json={"password": PASSWORD, "pin": "246813", "retention_days": 30}).status_code == 201
    lists = {"always": [{"text": "Zorblax", "category": "PERSON"}], "never": []}
    saving = threading.Thread(target=client.put, args=("/v1/wordlists",), kwargs={"json": lists})
    saving.start()
    time.sleep(0.5)
    assert client.post("/v1/vault/lock").status_code == 200
    ready.set()
    saving.join(30)
    late.wait()
    yield client, made[0]
    access.lock()


def test_sec6_the_word_lists_are_not_in_memory_behind_the_pin_screen(while_loading):
    _, engine = while_loading
    assert not engine._always.keys


def test_d47_a_word_added_while_the_models_load_is_not_lost(while_loading):
    client, _ = while_loading
    client.post("/v1/vault/unlock", json={"pin": "246813"})
    assert [e["text"] for e in client.get("/v1/wordlists").json()["always"]] == ["Zorblax"]


# -- what the screen says (spec 7.3, D-61) ----------------------------------------------------------------------
REVIEW = Path(__file__).resolve().parents[1] / "app" / "ui" / "src" / "screens"


def test_r5_4_the_screen_does_not_speak_of_a_check_that_is_not_made():
    """The bytes checked at Approve are saved without another check (D-58)."""
    assert "checking it once more" not in (REVIEW / "Review.tsx").read_text(encoding="utf-8")


def test_r4_5_the_physician_is_asked_to_read_the_version_to_share_where_it_is_approved():
    """1.5.1 said it above the confirmation. 2.2% of the identifiers in unfamiliar notes are still visible."""
    step = (REVIEW / "review" / "ShareStep.tsx").read_text(encoding="utf-8").split("interface Props")[0]
    assert "read the version to share" in step.lower()


# -- found in the fixes (1c852a5) -------------------------------------------------------------------------------
@pytest.mark.parametrize("then", ["a file is added", "a word is saved"])
def test_d47_the_clinics_words_after_lock_and_unlock_while_the_models_load(tmp_path, then):
    """A file added early still waits when the vault is locked and unlocked again. Its check then loaded the
    lists into an engine that was not there yet and noted them as loaded: the words the clinic always replaces
    stayed as written in every file until the next Lock. It also kept the engine's lock, so a word saved in
    Settings waited for the models."""
    access, ready, unlocked = DesktopVault(tmp_path / "vault.db", MemoryKeyStore()), threading.Event(), threading.Event()

    def load():
        assert ready.wait(30)
        return rules_engine(access)

    engine = LateEngine(load)
    client, wait = client_of(engine, access, vault_access=access), engine.wait

    def wakes_late(stop=lambda: False):                      # as while the libraries of the models are imported
        out = wait(stop)
        assert not engine.loading or unlocked.wait(30)
        return out

    engine.wait = wakes_late
    try:
        client.post("/v1/vault/setup", json={"password": PASSWORD, "pin": "246813", "retention_days": 30})
        words = [{"text": "weekly", "category": "ID"}]
        assert client.put("/v1/wordlists", json={"always": words, "never": []}).status_code == 200
        client.post("/v1/jobs?wait=false", files={"file": ("early.txt", b"Plan: labs weekly.\n")})
        time.sleep(0.3)
        client.post("/v1/vault/lock")
        client.post("/v1/vault/unlock", json={"pin": "246813"})
        unlocked.set()
        time.sleep(0.5)
        if then == "a word is saved":
            answer = []
            saving = threading.Thread(target=lambda: answer.append(client.put("/v1/wordlists", json={
                "always": [*words, {"text": "labs", "category": "ID"}], "never": []}).status_code))
            saving.start()
            saving.join(3)
            assert answer == [200], "Settings waits for the models"
            return
        ready.set()
        time.sleep(0.5)
        url = add(client, "next.txt", b"Plan: labs weekly.\n")
        assert "weekly" not in client.get(url + "/view").json()["units"][0]["redacted"]
    finally:
        ready.set()
        unlocked.set()
        access.lock()
