"""F-40: whether a review may change is decided when the change has the turn, so one that waited while the file
was approved is refused, and a file back in review carries no approval."""

import pytest

from app.engine.main import default_registry
from tests.fixtures.synthetic import generate

from .conftest import REVIEW_NOTE, upload


def approve(client, jid):
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200


def report(client, jid):
    return client.get(f"/v1/jobs/{jid}/report").json()


def ready(client, jid):
    """Decides every item still to check, so that the file can be approved."""
    for unit in client.get(f"/v1/jobs/{jid}/view").json()["units"]:
        for mark in unit["highlights_original"]:
            if mark["status"] == "review":
                client.post(f"/v1/jobs/{jid}/findings/{mark['finding_id']}", json={"action": "remove"})


def _changes(client, jid):
    view = client.get(f"/v1/jobs/{jid}/view").json()
    unit = view["units"][0]
    fid = unit["highlights_original"][0]["finding_id"]
    start = unit["original"].index("MRN")
    return {
        "resolve": lambda: client.post(f"/v1/jobs/{jid}/findings/{fid}", json={"action": "keep"}),
        "retype": lambda: client.post(f"/v1/jobs/{jid}/findings/{fid}", json={"action": "retype", "category": "DATE"}),
        "mark": lambda: client.post(f"/v1/jobs/{jid}/findings", json={"unit_id": unit["unit_id"], "start": start,
                                                                     "end": start + 3, "category": "PATIENT"}),
        "reword": lambda: client.post(f"/v1/jobs/{jid}/edits", json={"unit_id": unit["unit_id"], "start": start,
                                                                    "end": start + 3, "text": "Number"}),
    }


@pytest.mark.parametrize("change", ["resolve", "retype", "mark", "reword"])
def test_f40_a_change_that_waited_through_the_approval_is_refused(make_client, monkeypatch, change):
    client = make_client()
    jid = upload(client, REVIEW_NOTE).json()["job_id"]
    ready(client, jid)
    call = _changes(client, jid)[change]
    service = client.app.state.service
    look, done = service._job, []

    def look_then_approve(job_id, *args, **kwargs):           # the approval comes between the look and the turn
        job = look(job_id, *args, **kwargs)
        if not done:
            done.append(True)
            monkeypatch.setattr(service, "_job", look)
            approve(client, job_id)
        return job

    shared = client.get(f"/v1/jobs/{jid}/view").json()
    monkeypatch.setattr(service, "_job", look_then_approve)
    answer = call()
    assert answer.status_code == 409 and answer.json()["code"] == "wrong_state"
    assert client.get(f"/v1/jobs/{jid}/view").json() == shared
    assert report(client, jid)["release"]["attestation"] is True


@pytest.mark.parametrize("change", ["add_area", "remove_area"])
def test_f40_a_covered_area_cannot_change_after_the_approval(make_client, monkeypatch, change):
    client = make_client(registry=default_registry())
    jid = client.post("/v1/jobs", files={"file": ("note.pdf", generate.pdf_note().data, "application/pdf")}).json()["job_id"]
    assert client.post(f"/v1/jobs/{jid}/areas", json={"page": 1, "box": [1, 1, 20, 20]}).status_code == 200
    ready(client, jid)
    service = client.app.state.service
    look = service._job

    def look_then_approve(job_id, *args, **kwargs):
        job = look(job_id, *args, **kwargs)
        monkeypatch.setattr(service, "_job", look)
        approve(client, job_id)
        return job

    areas = list(service.jobs.get(jid).areas)
    monkeypatch.setattr(service, "_job", look_then_approve)
    answer = (client.post(f"/v1/jobs/{jid}/areas", json={"page": 1, "box": [30, 30, 60, 60]}) if change == "add_area"
              else client.delete(f"/v1/jobs/{jid}/areas/a1"))
    assert answer.status_code == 409 and answer.json()["code"] == "wrong_state"
    assert service.jobs.get(jid).areas == areas


def test_f40_a_file_back_in_review_carries_no_approval(client):
    jid = upload(client).json()["job_id"]
    ready(client, jid)
    approve(client, jid)
    assert client.delete(f"/v1/jobs/{jid}/approve").status_code == 200
    again = report(client, jid)
    assert again["release"]["attestation"] is False and client.app.state.service.jobs.get(jid).approved_at is None
