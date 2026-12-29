"""How the parts of the clinic's server are joined (D-62). Each of these joints was taken apart on purpose in the
review of 2026-12-23 and no test noticed."""

from __future__ import annotations

import ssl
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from app.engine.clinic import start
from app.engine.clinic.network import Address, Link
from app.engine.clinic.sessions import COOKIE
from app.engine.service import EngineService
from deid.vault.keys import MemoryKeyStore

from .conftest import NOTE, Clinic, Person
from .test_review_2026_12_23 import _start


def _service(clinic: Clinic, who: Person):
    return clinic.server.sessions.get(who.client.cookies[COOKIE]).service


def _rows(clinic: Clinic, table: str) -> int:
    with clinic.server.vault.batch() as db:
        return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def _patient(clinic: Clinic) -> str:
    with clinic.server.vault.batch() as db:
        return db.execute("SELECT token FROM tokens WHERE category = 'PATIENT'").fetchone()[0]


def _unit(who: Person, job: str) -> dict:
    return who.call("GET", f"/jobs/{job}/view").json()["units"][0]


# -- a deleted patient stays deleted --------------------------------------------------------------------------
@pytest.mark.parametrize("change", ["retype", "mark", "wording", "coarsen"])
def test_r74_a_change_that_waited_behind_a_deletion_writes_nothing(clinic, monkeypatch, change):
    sarah = clinic.set_up()
    if change == "coarsen":
        table = "Patient,Age,Test\n" + "".join(f"{name},{age},CBC\n" for name, age in [("Maria Gonzalez", 41), ("Tom Reed", 57)] * 3)
        job = sarah.call("POST", "/jobs", files={"file": ("list.csv", table.encode(), "text/csv")}).json()["job_id"]
        path, body = "risk", {"sheet": 1, "column": 2, "action": "drop"}
    else:
        job = sarah.upload()["job_id"]
        unit, word = _unit(sarah, job), NOTE.index("methotrexate")
        place = {"unit_id": unit["unit_id"], "start": word, "end": word + len("methotrexate")}
        path, body = {"retype": (f"findings/{unit['highlights_original'][0]['finding_id']}", {"action": "retype", "category": "DOCTOR"}),
                      "mark": ("findings", {**place, "category": "ORGANIZATION"}),
                      "wording": ("edits", {**place, "text": "a medicine"})}[change]
    service, patient = _service(clinic, sarah), _patient(clinic)
    found = service._job

    def then_deleted(*args, **more):                       # the file was still there when the change came in
        out = found(*args, **more)
        monkeypatch.setattr(service, "_job", found)
        clinic.server.delete_patient(patient)              # and a manager's deletion has the turn first
        return out

    monkeypatch.setattr(service, "_job", then_deleted)
    answer = sarah.call("POST", f"/jobs/{job}/{path}", json=body)
    assert answer.json().get("code") == "job_not_found" and _rows(clinic, "tokens") == 0


@pytest.mark.parametrize("moment", ["before the look", "after the look"])
def test_r74_a_patient_deleted_while_a_download_is_written_is_not_shared(clinic, monkeypatch, moment):
    sarah = clinic.set_up()
    job, _ = sarah.shares()
    service, export = _service(clinic, sarah), EngineService.export
    found, deletion = service._job, threading.Thread(target=clinic.server.delete_patient, args=(_patient(clinic),))

    def look(job_id):
        out = found(job_id)
        deletion.start()
        deletion.join(0.5)                                 # it has to wait until the file is shared, and takes that too
        return out

    def written(self, *args):
        out = export(self, *args)
        if moment == "before the look":
            deletion.start()
            deletion.join(20)
        else:
            monkeypatch.setattr(service, "_job", look)
        return out

    monkeypatch.setattr(EngineService, "export", written)
    answer = sarah.call("POST", f"/jobs/{job}/export", json={"format": "txt"})
    assert deletion.ident is not None                      # the file was looked at again
    deletion.join(20)
    assert (answer.status_code == 200) is (moment == "after the look")
    assert [_rows(clinic, t) for t in ("shared_files", "documents", "tokens")] == [0, 0, 0]


# -- the running web server -------------------------------------------------------------------------------------
def test_sec9_a_renewed_certificate_is_the_one_the_running_server_shows(tmp_path, monkeypatch):
    monkeypatch.setattr("app.engine.main.IDLE_CHECK_SECONDS", 0.02)
    monkeypatch.setattr("app.engine.clinic.app.UPKEEP_SECONDS", 0)
    running = _start(tmp_path, monkeypatch, MemoryKeyStore()).start()
    server, new = running.server, "192.168.7.20"
    shown = lambda: ssl.get_server_certificate(("127.0.0.1", server.port), timeout=5).split()       # noqa: E731
    try:
        first = shown()
        assert first == server.identity.certificate.split()
        server.find_hosts = lambda: [new, "localhost", "127.0.0.1"]                                  # the upkeep does the rest
        until = time.monotonic() + 10
        while new not in (server.files.home / "connect.json").read_text() and time.monotonic() < until:   # its last step
            time.sleep(0.02)
        assert first != shown() == server.identity.certificate.split()
        assert Link(Address("localhost", server.port), server.identity.authority).call("GET", "/v1/session").status == 200
    finally:
        running.stop()


def test_sec9_a_server_started_by_itself_asks_again_for_its_addresses(tmp_path, monkeypatch):
    here = ["clinic-pc", "localhost", "127.0.0.1"]
    monkeypatch.setattr(start, "own_hosts", lambda: list(here))
    running = _start(tmp_path, monkeypatch, MemoryKeyStore(), hosts=None)
    assert running.server.hosts == here
    here.insert(1, "192.168.7.20")                         # the network came up after the server
    running.server.keep_up()
    assert "192.168.7.20" in running.server.identity.hosts and "192.168.7.20" in running.server.status()["addresses"]
    running.close()


# -- the clinic's word lists ---------------------------------------------------------------------------------------
def test_r26_what_a_review_teaches_is_not_lost_to_a_save_at_that_moment(clinic, monkeypatch):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    job = omar.upload("Patient: Aisha Rahman\nHer daughter alicia drove her in.\n")["job_id"]
    asked = next(i["finding_id"] for i in _unit(omar, job)["highlights_original"] if i["status"] == "review")
    vault, service, between = clinic.server.vault, _service(clinic, omar), threading.Event()
    teach, write, lists = service._remember, vault.set_word_lists, sarah.call("GET", "/wordlists").json()
    save = threading.Thread(target=sarah.call, args=("PUT", "/wordlists"), kwargs={"json": {**lists, "never": ["Triage"]}})

    def slowly(new):                                       # the lists were read, and are not written yet
        between.set()
        time.sleep(0.3)
        write(new)

    def meanwhile(*args):
        save.start()
        assert between.wait(10)
        teach(*args)

    monkeypatch.setattr(vault, "set_word_lists", slowly)
    monkeypatch.setattr(service, "_remember", meanwhile)
    assert omar.call("POST", f"/jobs/{job}/findings/{asked}", json={"action": "remove", "remember": True}).status_code == 200
    save.join(20)
    now = omar.call("GET", "/wordlists").json()
    assert [e["text"] for e in now["remembered"]] == ["alicia"] and now["never"] == ["Triage"]


def test_r74_a_word_past_its_period_leaves_the_engine_with_the_vault(clinic):
    sarah, vault = clinic.set_up(), clinic.server.vault    # records are kept for 365 days
    long_ago = datetime.now(timezone.utc) - timedelta(days=400)
    vault.remember("Quillmere", "ORGANIZATION", "replace", "d" * 12, now=long_ago)
    vault.token_for("ORGANIZATION", "Quillmere", "d" * 12, now=long_ago)
    sarah.upload("Headache since May.\n")                  # the first file brings the lists
    assert "quillmere" in clinic.server.engine._always.keys
    assert clinic.server.keep_up()["tokens"] == 1
    assert "Quillmere" in _unit(sarah, sarah.upload("Called Quillmere today.\n")["job_id"])["redacted"]


# -- a role that is taken away ----------------------------------------------------------------------------------------
def test_sec8_names_are_out_of_sight_once_the_role_is_gone(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    lists = sarah.call("GET", "/wordlists").json()
    sarah.call("PUT", "/wordlists", json={**lists, "always": [{"text": "Maria Gonzalez", "category": "PATIENT"}]})
    assert all("Gonzalez" in who.call("GET", "/wordlists").text for who in (sarah, omar))
    assert sarah.call("PUT", f"/accounts/{omar.account_id}", json={"roles": ["check"]}).status_code == 200
    assert omar.sign_in().status_code == 200
    assert sarah.call("PUT", f"/accounts/{sarah.account_id}", json={"roles": ["check", "manage"]}).status_code == 200
    for who in (sarah, omar):                              # her own sign-in went on, his is a new one
        seen = who.call("GET", "/wordlists")
        assert seen.status_code == 200 and seen.json()["hidden"] == 1 and "Gonzalez" not in seen.text
