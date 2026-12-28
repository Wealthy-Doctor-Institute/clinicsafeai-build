"""What the dashboard is given (contract 0.17.0, D-64): how many answers had their names put back on each
day, and whether the drive is encrypted. Counts and dates only (invariant 3). Synthetic data only."""

import json
from datetime import date, timedelta

import pytest

from app.engine import desktop, disk
from app.engine.workspace import HistoryStore
from contracts import validate_restored_day

from .conftest import PIN, SEEDED, upload

TODAY = date.today().isoformat()


@pytest.fixture()
def dclient(make_client, tmp_path):
    return make_client(history=HistoryStore(tmp_path / "history.json"))


def _answer(client) -> str:
    """An AI answer with a code of this computer in it."""
    job = upload(client).json()
    unit = next(u for u in client.get(f"/v1/jobs/{job['job_id']}/view").json()["units"] if "[PATIENT-" in u["redacted"])
    return "Please call " + unit["redacted"][unit["redacted"].index("[PATIENT-"):].split("]")[0] + "]."


def test_d64_an_answer_with_its_names_put_back_is_counted_by_day(dclient, tmp_path):
    assert dclient.get("/v1/history").json()["restored"] == []
    text = _answer(dclient)
    for _ in range(2):
        assert dclient.post("/v1/restore", json={"text": text, "pin": PIN}).json()["restored"] == 1
    assert dclient.get("/v1/history").json()["restored"] == [{"day": TODAY, "answers": 2, "codes": 2}]
    assert HistoryStore(tmp_path / "history.json").restored() == [{"day": TODAY, "answers": 2, "codes": 2}]


def test_d64_nothing_is_counted_for_a_wrong_pin_or_an_answer_without_codes(dclient):
    text = _answer(dclient)
    assert dclient.post("/v1/restore", json={"text": text, "pin": "000000"}).status_code == 403
    assert dclient.post("/v1/restore", json={"text": "No codes here.", "pin": PIN}).json()["restored"] == 0
    assert dclient.get("/v1/history").json()["restored"] == []


def test_invariant_3_the_count_holds_a_date_and_two_numbers_only(dclient, tmp_path):
    dclient.post("/v1/restore", json={"text": _answer(dclient), "pin": PIN})
    kept = (tmp_path / "history.json").read_text()
    assert json.loads(kept)["restored"] == [{"day": TODAY, "answers": 1, "codes": 1}]
    for value in [*SEEDED, "PATIENT-", "Please call"]:
        assert value.lower() not in kept.lower()


@pytest.mark.parametrize("entry", [
    {"day": "Mary Johnson", "answers": 1, "codes": 1}, {"day": TODAY, "answers": -1, "codes": 1},
    {"day": TODAY, "answers": True, "codes": 1}, {"day": TODAY, "answers": 1}, {"day": "2026-13-45", "answers": 1, "codes": 1},
    {"day": TODAY, "answers": 1, "codes": 1, "name": "Mary"}, "Mary",
])
def test_invariant_3_a_changed_count_is_dropped_on_load(tmp_path, entry):
    assert validate_restored_day(entry)
    (tmp_path / "history.json").write_text(json.dumps({"version": 1, "records": [], "restored": [entry]}))
    assert HistoryStore(tmp_path / "history.json").restored() == []


def test_d64_counts_go_with_the_history_when_they_are_old_or_it_is_cleared(tmp_path):
    old = (date.today() - timedelta(days=40)).isoformat()
    (tmp_path / "history.json").write_text(json.dumps({"version": 1, "records": [], "restored": [
        {"day": old, "answers": 3, "codes": 9}, {"day": TODAY, "answers": 1, "codes": 2}]}))
    store = HistoryStore(tmp_path / "history.json", retention_days=lambda: 30)
    assert store.restored() == [{"day": TODAY, "answers": 1, "codes": 2}]
    store.clear()
    assert HistoryStore(tmp_path / "history.json").restored() == []


def test_d56_two_copies_of_the_app_count_together(tmp_path):
    one, two = HistoryStore(tmp_path / "history.json"), HistoryStore(tmp_path / "history.json")
    one.count_restored(4)
    two.count_restored(1)
    assert one.restored() == two.restored() == [{"day": TODAY, "answers": 2, "codes": 5}]


def test_d64_a_history_written_by_an_earlier_version_opens(tmp_path):
    (tmp_path / "history.json").write_text(json.dumps({"version": 1, "records": []}))
    assert HistoryStore(tmp_path / "history.json").restored() == []


# -- the drive (R1.6): the app only runs on an encrypted one, and says so only when it was confirmed --
def test_r1_6_the_status_says_whether_the_drive_was_confirmed_as_encrypted(make_client):
    assert make_client().get("/v1/health").json()["drive_encrypted"] is False                # not checked: not claimed
    assert make_client(drive_encrypted=True).get("/v1/health").json()["drive_encrypted"] is True


def test_r1_6_the_development_switch_never_counts_as_encrypted(monkeypatch, tmp_path):
    monkeypatch.setattr(disk, "check", lambda path: disk.DiskCheck("on", "win32"))
    assert desktop.check_disk(tmp_path) is True
    monkeypatch.setattr(disk, "check", lambda path: disk.DiskCheck("off", "win32"))
    monkeypatch.setattr(disk, "overridden", lambda: True)
    assert desktop.check_disk(tmp_path) is False
