"""Faults found in the audit of 2026-12-21, through the engine service (D-56, contract 0.14.0).
Synthetic data only; rules detector."""

import json

import pytest

from app.engine import service as service_module
from app.engine.main import default_registry
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore
from tests.app.conftest import NOTE, PIN, upload
from tests.app.test_review_groups_api import decide, items, to_check

GRACE = "Patient: Aisha Rahman\nSaw nurse grace about the plan.\n"
ALICIA = "Patient: Aisha Rahman\nHer daughter alicia drove her in.\n"
LISTS = "/v1/wordlists"


def remembered(client) -> list[tuple[str, str]]:
    return [(e["text"], e["action"]) for e in client.get(LISTS).json()["remembered"]]


def finding(client, jid: str, text: str) -> dict:
    return next(i for i in items(client, jid) if i["text"] == text)


def act(client, jid: str, text: str, **body):
    return client.post(f"/v1/jobs/{jid}/findings/{finding(client, jid, text)['finding_id']}", json=body)


# -- a remembered decision taken back (R2.6, D-53) ----------------------------------------------------
@pytest.mark.parametrize("note, word, action", [(GRACE, "grace", "keep"), (ALICIA, "alicia", "remove")])
def test_r2_6_undo_also_forgets_what_the_decision_taught(client, note, word, action):
    jid = upload(client, note).json()["job_id"]
    assert decide(client, jid, word, action=action, scope="same", remember=True).status_code == 200
    assert [text for text, _ in remembered(client)] == [word]
    assert act(client, jid, word, action="reopen", scope="same").status_code == 200
    assert remembered(client) == []
    later = upload(client, note).json()["job_id"]
    assert to_check(client, later) == [word]                     # asked again, as if never decided


def test_r2_6_the_opposite_decision_replaces_what_was_taught(client):
    jid = upload(client, GRACE).json()["job_id"]
    decide(client, jid, "grace", action="keep", remember=True)
    assert act(client, jid, "grace", action="remove").status_code == 200
    assert remembered(client) == []


def test_r2_6_another_type_forgets_the_old_one(client):
    jid = upload(client, ALICIA).json()["job_id"]
    decide(client, jid, "alicia", action="remove", remember=True)
    assert act(client, jid, "alicia", action="retype", category="ORGANIZATION").status_code == 200
    assert remembered(client) == []


def test_r2_6_an_undo_here_leaves_what_an_earlier_file_taught(client):
    first = upload(client, GRACE).json()["job_id"]
    decide(client, first, "grace", action="keep", remember=True)
    second = upload(client, ALICIA).json()["job_id"]
    decide(client, second, "alicia", action="remove", remember=True)
    act(client, second, "alicia", action="reopen")
    assert remembered(client) == [("grace", "keep")]


def test_r2_6_the_view_says_what_can_be_remembered(client):
    jid = upload(client, ALICIA).json()["job_id"]
    assert finding(client, jid, "alicia")["can_remember"] is True
    span = items(client, jid)
    unit = client.get(f"/v1/jobs/{jid}/view").json()["units"][1]
    at = unit["original"].index("in.")
    added = client.post(f"/v1/jobs/{jid}/findings", json={"unit_id": unit["unit_id"], "start": at, "end": at + 1,
                                                          "category": "PERSON"})
    assert added.status_code == 200 and span
    assert finding(client, jid, "i")["can_remember"] is False    # one letter is never remembered


# -- the clinic's lists (D-47, D-53) -------------------------------------------------------------------
def test_d47_a_word_set_by_hand_wins_over_a_remembered_one(client):
    jid = upload(client, GRACE).json()["job_id"]
    decide(client, jid, "grace", action="remove", remember=True)
    lists = client.get(LISTS).json()
    answer = client.put(LISTS, json={"always": [], "never": ["Grace"], "remembered": lists["remembered"]})
    assert answer.status_code == 200, answer.text
    assert answer.json()["never"] == ["Grace"] and answer.json()["remembered"] == []


def test_d47_a_word_on_both_lists_is_refused_with_the_reason(client):
    answer = client.put(LISTS, json={"always": [{"text": "Heberden", "category": "PERSON"}], "never": ["heberden"]})
    assert answer.status_code == 422 and answer.json()["code"] == "invalid_word_lists"
    assert "both lists" in answer.json()["message"] and "eberden" not in answer.json()["message"]


def test_d53_settings_can_be_saved_after_a_year_of_remembered_names(client, vault):
    for n in range(5001):                                            # the box is ticked for every name hidden
        vault.remember(f"Remembered{n} Person{n}", "PERSON", "replace", f"file-{n}")
    lists = client.get(LISTS).json()
    answer = client.put(LISTS, json={**lists, "never": ["Heberden"]})
    assert answer.status_code == 200 and answer.json()["never"] == ["Heberden"]
    assert len(answer.json()["remembered"]) == 5001


# -- an approval taken back (R4.5, R5.1) ----------------------------------------------------------------
def approved(client, note: str = NOTE) -> str:
    jid = upload(client, note).json()["job_id"]
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    return jid


def test_r4_5_an_approval_can_be_taken_back_and_the_decisions_stay(client):
    jid = upload(client, ALICIA).json()["job_id"]
    decide(client, jid, "alicia", action="keep")
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    answer = client.delete(f"/v1/jobs/{jid}/approve")
    assert answer.status_code == 200 and answer.json()["state"] == "NEEDS_REVIEW"
    assert finding(client, jid, "alicia")["status"] == "kept_by_user"
    assert client.post(f"/v1/jobs/{jid}/export", json={"format": "txt"}).status_code == 409      # not approved now
    assert act(client, jid, "alicia", action="remove").status_code == 200
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200


def test_r4_5_an_approval_can_be_taken_back_after_a_download(client):
    jid = approved(client)
    assert client.post(f"/v1/jobs/{jid}/export", json={"format": "txt"}).status_code == 200
    assert client.delete(f"/v1/jobs/{jid}/approve").json()["state"] == "NEEDS_REVIEW"


def test_r4_5_there_is_nothing_to_take_back_before_an_approval(client):
    jid = upload(client, NOTE).json()["job_id"]
    answer = client.delete(f"/v1/jobs/{jid}/approve")
    assert answer.status_code == 409 and answer.json()["code"] == "not_approved"


def test_sec3_taking_an_approval_back_is_on_record_without_content(client, capsys):
    jid = approved(client)
    task = client.get(f"/v1/jobs/{jid}").json()["task_id"]
    capsys.readouterr()
    client.delete(f"/v1/jobs/{jid}/approve")
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert [r["event"] for r in records] == ["approval_withdrawn"]
    assert "Gonzalez" not in json.dumps(records) and jid not in json.dumps(records)
    entry = next(r for r in client.get("/v1/history").json()["items"] if r["task_id"] == task)
    assert entry["approved"] is False and entry["state"] == "NEEDS_REVIEW"


# -- names back in a file (R7.3, QA-021) -----------------------------------------------------------------
def test_r7_3_a_file_gets_its_own_spelling_back(make_client):
    client = make_client(registry=default_registry())

    def shared(rows: str) -> bytes:
        jid = client.post("/v1/jobs", files={"file": ("t.csv", rows.encode(), "text/csv")}).json()["job_id"]
        assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
        return client.post(f"/v1/jobs/{jid}/export", json={"format": "csv"}).content

    first = "Patient,Provider\r\nMaria Gonzalez,Dr. Sarah Lee\r\nNoah Kim,Dr. Sarah Lee\r\n"
    second = "Patient,Provider\r\nMARIA GONZALEZ,Sarah Lee\r\nAisha Rahman,Sarah Lee\r\n"
    downloads = [shared(first), shared(second)]
    back = [client.post("/v1/restore/file", files={"file": ("deidentified.csv", data)}, data={"pin": PIN})
            for data in downloads]
    assert [answer.content.decode() for answer in back] == [first, second]
    assert [answer.headers["x-restored-count"] for answer in back] == ["4", "4"]


# -- files the app does not read, and what to do (R3.7, spec 7.3) ------------------------------------------
@pytest.mark.parametrize("name, says", [("letter.doc", ".docx"), ("LIST.XLS", ".xlsx"), ("IMG_0042.heic", "JPEG"),
                                        ("note.rtf", ".docx"), ("export.tsv", "CSV")])
def test_r3_7_an_older_format_says_how_to_save_it(make_client, name, says):
    client = make_client(registry=default_registry())
    answer = client.post("/v1/jobs", files={"file": (name, b"\xd0\xcf\x11\xe0 synthetic", "application/octet-stream")})
    assert answer.status_code == 415 and answer.json()["code"] == "unsupported_type"
    assert says in answer.json()["message"] and name.split(".")[0] not in answer.json()["message"]


def test_r1_2_no_message_asks_to_refresh_a_page_the_window_cannot_refresh():
    from app.engine.problems import PROBLEMS

    for code, (_, message) in PROBLEMS.items():
        assert "refresh" not in message.lower() and "reload" not in message.lower(), code


# -- a word marked everywhere (R2.7) -----------------------------------------------------------------------
def test_r2_7_everywhere_means_every_place_and_one_undo_takes_it_back(make_client):
    client = make_client(registry=default_registry())
    rows = "Patient name,Notes\n" + "".join(f"Maria Gonzalez{n},seen by zorblat\n" for n in range(2500))
    jid = client.post("/v1/jobs", files={"file": ("t.csv", rows.encode(), "text/csv")}).json()["job_id"]

    def left() -> int:
        return sum("zorblat" in u["redacted"] for u in client.get(f"/v1/jobs/{jid}/view").json()["units"])

    unit = next(u for u in client.get(f"/v1/jobs/{jid}/view").json()["units"] if "zorblat" in u["original"])
    at = unit["original"].index("zorblat")
    assert client.post(f"/v1/jobs/{jid}/findings", json={"unit_id": unit["unit_id"], "start": at, "end": at + 7,
                                                         "category": "PERSON", "everywhere": True}).status_code == 200
    assert left() == 0
    assert act(client, jid, "zorblat", action="undo", scope="same").status_code == 200
    assert left() == 2500


# -- automatic lock after the computer slept (SEC-7) --------------------------------------------------------
def test_sec7_time_the_computer_slept_counts_as_idle(make_client, tmp_path, monkeypatch):
    access = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    client = make_client(vault_access=access)
    service = client.app.state.service
    assert client.post("/v1/vault/setup", json={"password": PASSWORD, "pin": "246813", "retention_days": 30}).status_code == 201
    assert service.lock_if_idle() is None
    wall = service_module.time.time()
    monkeypatch.setattr(service_module.time, "time", lambda: wall + 9 * 3600)   # a night: the monotonic clock stood still
    assert service.lock_if_idle() is not None
    assert client.get("/v1/vault").json()["state"] == "locked"
