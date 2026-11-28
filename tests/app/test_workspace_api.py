"""Task history, preferences and the Test lab (contract 0.4.0; D-35, D-37; invariant 3).
Synthetic data only."""

import json
import time

import pytest

from app.engine.workspace import HistoryStore, PreferencesStore
from contracts import validate_history_record
from deid.engine import ClinicPrivacyEngine

from .conftest import FILE_NAME, NOTE, REVIEW_NOTE, SEEDED, upload


def lab_engine():
    return ClinicPrivacyEngine(vault=None, engines=("rules",), verify_engines=())


@pytest.fixture()
def home(tmp_path):
    return tmp_path


@pytest.fixture()
def wclient(make_client, home):
    prefs = PreferencesStore(home / "preferences.json")
    history = HistoryStore(home / "history.json", retention_days=lambda: prefs.get()["history_retention_days"])
    return make_client(history=history, preferences=prefs, lab_engine=lab_engine)


def _no_content(blob: str):
    for value in SEEDED + [FILE_NAME, "gonzalez", "alicia", "PATIENT-"]:
        assert value.lower() not in blob.lower(), value


# -- history -------------------------------------------------------------------------------------
def test_history_follows_a_task_from_upload_to_download(wclient):
    created = upload(wclient).json()
    jid = created["job_id"]
    items = wclient.get("/v1/history").json()["items"]
    assert len(items) == 1 and items[0]["state"] == "NEEDS_REVIEW" and items[0]["source"] == "txt"
    assert items[0]["entities"] >= 4 and items[0]["by_category"]["PATIENT"] >= 1
    wclient.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    assert wclient.post(f"/v1/jobs/{jid}/export", json={"format": "md"}).status_code == 200
    record = wclient.get("/v1/history").json()["items"][0]
    assert record["state"] == "EXPORTED" and record["approved"] and record["downloads"] == 1
    assert record["last_format"] == "md" and record["task_id"] != jid and record["task_id"] == created["task_id"]
    assert validate_history_record(record) == []


def test_history_counts_review_decisions(wclient):
    jid = upload(wclient, REVIEW_NOTE).json()["job_id"]
    record = wclient.get("/v1/history").json()["items"][0]
    assert record["review_open"] == 1 and record["gate"] == "REVIEW"
    item = next(h for u in wclient.get(f"/v1/jobs/{jid}/view").json()["units"]
                for h in u["highlights_original"] if h["status"] == "review")
    wclient.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "remove"})
    record = wclient.get("/v1/history").json()["items"][0]
    assert record["review_open"] == 0 and record["removed"] == 1 and record["gate"] == "PASS"


def test_a_discarded_file_stays_in_history_as_discarded(wclient):
    jid = upload(wclient).json()["job_id"]
    wclient.delete(f"/v1/jobs/{jid}")
    assert wclient.get("/v1/history").json()["items"][0]["state"] == "DISCARDED"


def test_pasted_text_is_recorded_as_pasted(wclient):
    response = wclient.post("/v1/jobs", files={"file": ("pasted.txt", NOTE.encode(), "text/plain")},
                            data={"origin": "paste"})
    assert response.status_code == 201
    assert wclient.get("/v1/history").json()["items"][0]["source"] == "paste"
    bad = wclient.post("/v1/jobs", files={"file": ("x.txt", NOTE.encode(), "text/plain")}, data={"origin": "email"})
    assert bad.status_code == 422


def test_history_filters_by_state_and_task_code(wclient):
    first = upload(wclient).json()["job_id"]
    upload(wclient)
    wclient.post(f"/v1/jobs/{first}/approve", json={"attestation": True})
    assert len(wclient.get("/v1/history", params={"state": "APPROVED"}).json()["items"]) == 1
    task = wclient.get("/v1/history").json()["items"][0]["task_id"]
    assert [r["task_id"] for r in wclient.get("/v1/history", params={"q": task[2:6]}).json()["items"]] == [task]
    assert len(wclient.get("/v1/history", params={"q": "txt"}).json()["items"]) == 2
    assert wclient.get("/v1/history", params={"q": "x" * 41}).status_code == 422


def test_invariant_3_history_on_disk_and_in_the_api_holds_no_content(wclient, home):
    jid = upload(wclient, REVIEW_NOTE).json()["job_id"]
    wclient.post(f"/v1/jobs/{jid}/findings", json={"unit_id": "u0002", "start": 0, "end": 10, "category": "PERSON"})
    _no_content(wclient.get("/v1/history").text)
    _no_content((home / "history.json").read_text())
    task = wclient.get("/v1/history").json()["items"][0]["task_id"]
    report = wclient.get(f"/v1/history/{task}/audit")
    assert report.status_code == 200
    assert report.headers["content-disposition"].startswith('attachment; filename="audit_')
    _no_content(report.text + json.dumps(dict(report.headers)))
    assert json.loads(report.text)["task"]["task_id"] == task


def test_history_survives_a_restart_and_can_be_cleared(make_client, home):
    prefs = PreferencesStore(home / "preferences.json")
    first = make_client(history=HistoryStore(home / "history.json"), preferences=prefs)
    upload(first)
    second = make_client(history=HistoryStore(home / "history.json"), preferences=prefs)
    assert len(second.get("/v1/history").json()["items"]) == 1
    assert second.delete("/v1/history").json() == {"deleted": 1}
    assert HistoryStore(home / "history.json").list() == []


def test_history_older_than_the_retention_is_removed(home):
    store = HistoryStore(home / "history.json", retention_days=lambda: 1)
    record = {"task_id": "T-0000AAAA", "created_at": "2020-01-01T00:00:00+00:00",
              "updated_at": "2020-01-01T00:00:00+00:00", "source": "txt", "state": "EXPORTED", "gate": "PASS",
              "entities": 1, "by_category": {}, "review_open": 0, "kept": 0, "removed": 0, "added": 0,
              "residual": 0, "downloads": 1, "last_format": "txt", "approved": True, "engine_version": "1.1.0"}
    (home / "history.json").write_text(json.dumps({"version": 1, "records": [record]}))
    assert HistoryStore(home / "history.json", retention_days=lambda: 1).list() == []
    assert store is not None


def test_a_tampered_history_record_with_content_is_dropped_on_load(home):
    bad = {"task_id": "T-0000AAAA", "file_name": "smith_john.docx"}
    (home / "history.json").write_text(json.dumps({"version": 1, "records": [bad]}))
    assert HistoryStore(home / "history.json").list() == []


def test_an_unknown_task_has_no_audit_report(wclient):
    assert wclient.get("/v1/history/T-ZZZZZZZZ/audit").json()["code"] == "task_not_found"


def test_sec3_workspace_calls_write_one_audit_event_without_content(wclient, capsys):
    upload(wclient)
    capsys.readouterr()
    wclient.get("/v1/history")
    wclient.get("/v1/preferences")
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert [line["event"] for line in lines] == ["history", "preferences"]
    _no_content(json.dumps(lines))


# -- preferences ---------------------------------------------------------------------------------
def test_preferences_default_save_and_persist(wclient, home):
    prefs = wclient.get("/v1/preferences").json()
    assert prefs["language"] == "en" and prefs["default_formats"]["docx"] == "same"      # the file's own type
    saved = wclient.put("/v1/preferences", json={"language": "zh-CN", "default_formats": {"docx": "md"}}).json()
    assert saved["language"] == "zh-CN" and saved["default_formats"] == {**prefs["default_formats"], "docx": "md"}
    assert PreferencesStore(home / "preferences.json").get() == saved


@pytest.mark.parametrize("body", [{"language": "fr"}, {"history_retention_days": 0}, {"default_formats": {"csv": "pdf"}},
                                  {"unknown": 1}, [1, 2]])
def test_invalid_preferences_are_refused_without_echo(wclient, body):
    response = wclient.put("/v1/preferences", json=body)
    assert response.status_code == 422 and "fr" not in response.text.replace("refresh", "")
    assert wclient.get("/v1/preferences").json()["language"] == "en"


# -- Test lab ------------------------------------------------------------------------------------
def _finish(client, run):
    for _ in range(600):
        if run["state"] != "running":
            return run
        time.sleep(0.05)
        run = client.get(f"/v1/testlab/runs/{run['run_id']}").json()
    raise AssertionError("the run did not finish")


@pytest.mark.parametrize("corpus", ["original", "holdout"])
def test_testlab_scores_synthetic_notes_without_touching_the_vault(wclient, vault, corpus):
    before = len(vault._values)
    started = wclient.post("/v1/testlab/runs", json={"corpus": corpus, "notes": 8, "seed": 7})
    assert started.status_code == 202
    run = _finish(wclient, started.json())
    assert run["state"] == "done" and run["done"] == 8
    result = run["result"]
    assert result["identifiers"] > 50 and 0.5 < result["strict_recall"] <= 1
    assert result["replaced"] + result["held_for_review"] + result["missed"] == result["identifiers"]
    assert set(result["by_category"]) >= {"PATIENT", "DATE"}
    assert len(vault._values) == before                                   # no synthetic name entered the vault
    assert wclient.get("/v1/history").json()["items"] == []               # nor the history


def test_testlab_runs_one_at_a_time_and_checks_its_input(wclient):
    assert wclient.post("/v1/testlab/runs", json={"corpus": "holdout", "notes": 3}).status_code == 422
    assert wclient.post("/v1/testlab/runs", json={"corpus": "real", "notes": 8}).status_code == 422
    first = wclient.post("/v1/testlab/runs", json={"corpus": "holdout", "notes": 40}).json()
    second = wclient.post("/v1/testlab/runs", json={"corpus": "holdout", "notes": 8})
    if first["state"] == "running" and wclient.get(f"/v1/testlab/runs/{first['run_id']}").json()["state"] == "running":
        assert second.json()["code"] == "testlab_busy"
    _finish(wclient, first)
    assert wclient.get("/v1/testlab/runs/unknown").json()["code"] == "testlab_not_found"


def test_testlab_sample_is_synthetic_text(wclient):
    text = wclient.post("/v1/testlab/sample", json={"corpus": "holdout"}).json()["text"]
    assert len(text) > 100
    assert wclient.post("/v1/testlab/sample", json={"corpus": "nope"}).status_code == 422


def test_testlab_is_not_available_without_a_lab_engine(make_client):
    client = make_client()
    assert client.post("/v1/testlab/runs", json={"corpus": "holdout", "notes": 8}).json()["code"] == "testlab_not_available"
