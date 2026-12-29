"""Found by looking for faults before the release of 1.7.0 (R1.3, R5.4, SEC-8, SEC-9, D-62)."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest
import uvicorn

from app.engine.clinic import app as clinic_app
from app.engine.clinic import tls
from app.engine.clinic.connection import Joined
from app.engine.clinic.network import Address, Link, NotBelieved, Unreachable

from .conftest import NOTE, SEEDED
from .test_doors import IDS, ROUTES, _code
from .test_joined_app import _app, _join, running  # noqa: F401 -- a fixture

NAMES = (*SEEDED, "gonzalez")


def _call(who, method, path, ids, **kw):
    path = path.format(**{**IDS, **ids})
    if not path.startswith("/v1"):
        return who.client.request(method, path)
    return who.call(method, path[3:], **({} if method == "GET" else {"json": {}}), **kw)


def _own(clinic, person, manager):
    """A file `person` has open and one they shared, with the real ids of everything in an address."""
    job, _ = person.shares()
    waiting = person.upload(NOTE + "Seen with her sister Rosa.\n")["job_id"]
    view = person.call("GET", f"/jobs/{waiting}/view").json()
    finding = next(h["finding_id"] for u in view["units"] for h in u["highlights_original"])
    task = person.call("GET", "/history").json()["items"][0]["task_id"]
    shared = person.search().json()["items"][0]["file_id"]
    return {"job_id": waiting, "finding_id": finding, "task_id": task, "file_id": shared, "account_id": manager.account_id}


# -- every route, with the real ids of somebody else's work ---------------------------------------------------
@pytest.mark.parametrize("how", ["stopped", "removed", "reset", "signed out by the manager's change"])
def test_sec8_a_person_who_was_stopped_gets_through_no_route(clinic, how):
    manager = clinic.set_up()
    omar = clinic.add(manager, "omar", roles=("check", "restore", "manage"))
    ids = _own(clinic, omar, manager)
    path = f"/accounts/{omar.account_id}"
    done = {"stopped": lambda: manager.call("PUT", path, json={"active": False}), "removed": lambda: manager.call("DELETE", path),
            "reset": lambda: manager.call("POST", f"{path}/reset"),
            "signed out by the manager's change": lambda: manager.call("PUT", path, json={"roles": ["check"]})}[how]()
    assert done.status_code < 300
    for method, route, name in ROUTES:
        if clinic_app.NEEDS[name] != "open":
            answer = _call(omar, method, route, ids)
            assert (answer.status_code, _code(answer)) == (401, "signed_out"), f"{method} {route}"
            assert not any(value in answer.text for value in NAMES)


def test_sec8_a_right_that_was_never_given_opens_nothing_with_real_ids_either(clinic):
    """Each route that needs a right this person lacks, asked with ids that exist: refused before anything is looked up."""
    manager = clinic.set_up()
    ids = _own(clinic, manager, manager)
    for number, roles in enumerate((("check",), ("restore",), ("manage",))):
        who = clinic.add(manager, f"person{number}", roles=roles)
        for method, route, name in ROUTES:
            need = clinic_app.NEEDS[name]
            if need in ("open", "signed_in"):
                continue
            answer = _call(who, method, route, ids)
            if not set(need) & set(roles):
                assert (answer.status_code, _code(answer)) == (403, "not_allowed"), f"{roles} {method} {route}"
            if "restore" not in roles:
                assert not any(value in answer.text for value in NAMES), f"{roles} {method} {route}"


def test_sec6_no_route_answers_for_a_file_a_colleague_has_open(clinic):
    manager = clinic.set_up()
    omar = clinic.add(manager, "omar", roles=("check", "restore", "manage"))
    ids = _own(clinic, manager, manager)
    bodies = {"resolve_finding": {"action": "keep"}, "add_finding": {"unit_id": "u1", "start": 0, "end": 3, "category": "PATIENT"},
              "add_edit": {"unit_id": "u1", "start": 0, "end": 3, "text": "x"}, "coarsen": {"sheet": 0, "column": 0, "action": "drop"},
              "add_area": {"page": 1, "box": [0, 0, 1, 1]}, "approve": {"attestation": True}, "export": {"format": "txt"}}
    tried = 0
    for method, route, name in ROUTES:
        if "{job_id}" not in route and "{task_id}" not in route:
            continue
        path = route.format(**{**IDS, **ids})[3:]
        answer = omar.call(method, path, **({"json": bodies.get(name, {})} if method != "GET" else {}))
        assert answer.status_code == 404 and _code(answer) in ("job_not_found", "task_not_found"), f"{method} {route}: {answer.text}"
        tried += 1
    assert tried >= 15
    assert manager.call("GET", f"/jobs/{ids['job_id']}/view").status_code == 200            # and it is untouched


# -- an approval that no longer stands ---------------------------------------------------------------------------
def test_r54_a_file_sent_back_to_review_by_a_second_download_is_shared_no_longer(clinic, monkeypatch):
    """The first type was saved and shared; the second finds a name the review missed. Colleagues must not go on finding the
    first one, which holds the same text."""
    sarah = clinic.set_up()
    job, _ = sarah.shares()
    assert len(sarah.search().json()["items"]) == 1
    service = clinic.server.sessions.get(sarah.client.cookies.get(clinic_app.COOKIE)).service
    monkeypatch.setattr(service, "_sort_hits", lambda job, hits: (1, 1, 0))
    refused = sarah.call("POST", f"/jobs/{job}/export", json={"format": "md"})
    assert refused.json()["code"] == "export_blocked"
    assert sarah.call("GET", f"/jobs/{job}").json()["state"] == "NEEDS_REVIEW"
    assert sarah.search().json()["items"] == []


# -- what a joined computer is told of a server it cannot believe ------------------------------------------------------
def test_sec9_another_server_in_the_clinics_place_is_told_apart_from_one_that_is_off(running, tmp_path):  # noqa: F811
    clinic, port, code = running
    clinic.set_up()
    desk, _, connection = _app(tmp_path)
    _join(desk, port, code)
    gone = desk.get("/v1/session")
    assert gone.json()["mode"] == "clinic"
    stranger = tls.new_identity(["localhost"])                      # what this computer knows is another server's
    connection._joined = Joined("localhost", port, stranger.authority, "Hill Street Clinic")
    connection._link = Link(Address("localhost", port), stranger.authority)
    answer = desk.get("/v1/session")
    assert (answer.status_code, answer.json()["code"]) == (503, "clinic_unreachable")
    assert "does not answer" not in answer.json()["message"] and "invitation" in answer.json()["message"]
    assert answer.json()["reasons"] == {"other_server": 1}


def test_sec9_a_wrong_date_is_told_as_one(clinic):
    """A certificate past its days, as a computer sees it whose date is years ahead."""
    old = tls.new_identity(["localhost"], datetime.now(timezone.utc) - timedelta(days=tls.CERTIFICATE_DAYS + 5))
    with tls.files(old) as certificate:
        config = uvicorn.Config(clinic.app, host="127.0.0.1", port=0, log_level="error", lifespan="off", **certificate)
        config.load()
    web = uvicorn.Server(config)
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    while not web.started:
        assert thread.is_alive()
    try:
        port = web.servers[0].sockets[0].getsockname()[1]
        with pytest.raises(NotBelieved) as told:
            Link([Address("localhost", 9), Address("localhost", port)], old.authority).call("GET", "/v1/session")
        assert told.value.why == "date"
        with pytest.raises(Unreachable) as nobody:
            Link(Address("localhost", 9), old.authority).call("GET", "/v1/session")
        assert not isinstance(nobody.value, NotBelieved)
    finally:
        web.should_exit = True
        thread.join(timeout=10)
