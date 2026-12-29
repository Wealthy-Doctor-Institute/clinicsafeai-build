"""Every door of the server, tried by everyone who should not get through (R1.3, SEC-3, SEC-8, D-62)."""

import itertools
import json
import logging

import pytest

from app.engine.clinic import app as clinic_app
from contracts import ROLES
from deid import audit

from .conftest import PASSWORD, SEEDED

ROUTES = [(method, r.path, r.endpoint.__name__) for r in clinic_app._routes() for method in sorted(r.methods - {"HEAD"})]
IDS = {"job_id": "0" * 32, "finding_id": "f1", "page": "1", "area_id": "a1", "task_id": "T-00000000", "file_id": "f" + "0" * 12,
       "account_id": "u" + "0" * 12}
REFUSALS = {"signed_out", "not_allowed", "unauthorized"}


def _send(who, method, path, **kw):
    path = path.format(**IDS)
    if path.startswith("/v1"):
        return who.call(method, path[3:], json={} if method != "GET" else None, **kw)
    return who.client.request(method, path)


def _code(answer) -> str | None:
    try:
        return answer.json().get("code")
    except (ValueError, AttributeError):
        return None


def test_sec8_every_route_says_who_may_call_it_and_no_line_is_left_over():
    assert {name for _, _, name in ROUTES} == set(clinic_app.NEEDS)
    assert all(need in ("open", "signed_in") or set(need) <= set(ROLES) for need in clinic_app.NEEDS.values())
    assert {name for _, _, name in ROUTES} <= set(clinic_app._EVENTS) and set(clinic_app._EVENTS.values()) <= audit.EVENTS


def test_sec8_nobody_gets_in_without_a_sign_in(clinic):
    clinic.set_up()
    stranger = clinic.person("sarah.lee")
    for method, path, name in ROUTES:
        if clinic_app.NEEDS[name] != "open":
            answer = _send(stranger, method, path)
            assert (answer.status_code, _code(answer)) == (401, "signed_out"), f"{method} {path}"


def test_sec8_every_role_opens_its_own_doors_and_no_other(clinic):
    manager = clinic.set_up()
    sets = [s for n in (1, 2) for s in itertools.combinations(ROLES, n)]
    for number, roles in enumerate(sets):
        who = clinic.add(manager, f"person{number}", roles=roles)
        for method, path, name in ROUTES:
            need = clinic_app.NEEDS[name]
            if need == "open" or name in ("sign_out", "clear_history"):
                continue
            allowed = need == "signed_in" or bool(set(need) & set(roles))
            code = _code(_send(who, method, path))
            assert (code not in REFUSALS) == allowed, f"{roles} {method} {path}: {code}"


def test_sec8_every_change_needs_the_check_value(clinic):
    who = clinic.set_up()
    who.check = "x"
    for method, path, name in ROUTES:
        if method != "GET" and clinic_app.NEEDS[name] != "open":
            assert _code(_send(who, method, path)) == "unauthorized", f"{method} {path}"


@pytest.mark.parametrize("host", ["evil.example", "clinic-pc.evil.example", "10.0.0.9"])
def test_sec9_a_name_that_is_not_the_servers_is_refused(clinic, host):
    who = clinic.set_up()
    assert who.client.get("/v1/session", headers={"Host": host}).json()["code"] == "bad_host"


def test_sec9_every_answer_forbids_keeping_and_framing(clinic):
    who = clinic.set_up()
    for answer in (who.call("GET", "/session"), who.search(), who.client.get("/v1/nothing")):
        assert answer.headers["cache-control"] == "no-store" and answer.headers["x-frame-options"] == "DENY"
        assert "default-src 'self'" in answer.headers["content-security-policy"]
    assert "access-control-allow-origin" not in who.call("OPTIONS", "/session", headers={"Origin": "https://evil.example"}).headers


def test_sec3_no_patient_detail_password_code_or_login_reaches_the_audit_log(clinic, caplog):
    records = []
    handler = logging.Handler()
    handler.emit = lambda record: records.append(record.getMessage())
    logging.getLogger("deid.audit").addHandler(handler)
    try:
        sarah = clinic.set_up()
        omar = clinic.add(sarah, "omar.diaz")
        _, coded = sarah.shares()
        file_id = omar.search("gonzalez").json()["items"][0]["file_id"]
        omar.call("POST", f"/shared/{file_id}/names")
        omar.call("POST", "/restore", json={"text": coded.decode()})
        omar.sign_in(password="hunter2 hunter2")
        clinic.person("Maria.Gonzalez").sign_in()                           # a name typed into the wrong field
        sarah.call("POST", "/clinic/patients/delete", json={"token": coded.decode().split("Patient: ")[1][:16], "password": PASSWORD})
    finally:
        logging.getLogger("deid.audit").removeHandler(handler)
    text = "\n".join(records)
    secrets = [*SEEDED, "gonzalez", PASSWORD, "hunter2", clinic.recovery, clinic.setup_code, sarah.secret, omar.secret, sarah.check,
               "omar.diaz", "sarah.lee", "Omar", "Hill Street", "[PATIENT-", "deidentified_"]
    assert [s for s in secrets if s in text] == []
    events = [json.loads(r) for r in records]
    shared = [e for e in events if e["event"] == "shared_restore"]
    assert shared[0]["user_id"] == omar.account_id and shared[0]["shared_id"] == file_id     # who opened which file
    refused = [e for e in events if e["event"] == "sign_in" and e["outcome"] == "denied"]
    assert refused[0]["account"] == omar.account_id and "account" not in refused[1]


@pytest.mark.parametrize("field, value", [("account", "Maria Gonzalez"), ("account", "u123"), ("shared_id", "note.docx"), ("shared_id", 7)])
def test_sec3_the_new_audit_fields_take_a_random_id_only(field, value):
    with pytest.raises(ValueError):
        audit.event("activity", **{field: value})


def test_sec4_nothing_readable_is_left_on_the_servers_disk(clinic):
    sarah = clinic.set_up()
    clinic.add(sarah, "omar.diaz")
    sarah.shares()
    clinic.server.back_up()
    readable = b"".join(p.read_bytes() for p in clinic.server.files.home.rglob("*") if p.is_file())
    identity = clinic.server.identity
    for value in (*SEEDED, "omar.diaz", "Omar Diaz", "Hill Street", sarah.secret, clinic.recovery, clinic.setup_code, "SQLite format",
                  "PRIVATE KEY", identity.key.splitlines()[1], "[PATIENT-", "methotrexate"):
        assert value.encode() not in readable, value


def test_r1_3_a_manager_sees_who_did_what(clinic):
    audit.keep_in_file(clinic.server.files.audit)
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    sarah.shares()
    file_id = omar.search().json()["items"][0]["file_id"]
    omar.call("POST", f"/shared/{file_id}/names")
    items = sarah.call("GET", "/clinic/activity").json()["items"]
    assert (items[0]["event"], items[0]["name"], items[0]["shared_id"]) == ("shared_restore", "Omar Diaz", file_id)
    assert {"download", "approve", "account_added", "clinic_setup"} <= {i["event"] for i in items}
    assert not {"job_status", "view", "activity", "session"} & {i["event"] for i in items}
    only = sarah.call("GET", f"/clinic/activity?account={omar.account_id}").json()["items"]
    assert {i["event"] for i in only} == {"shared_restore", "first_sign_in", "account_added"} | (
        {"shared_files"} & {i["event"] for i in only})


def test_sec10_a_failure_inside_is_told_plainly_and_logged_by_its_kind(clinic, monkeypatch):
    who = clinic.set_up()
    monkeypatch.setattr(clinic.server.vault, "shared_files", lambda *a: 1 / 0)
    answer = who.search()
    assert (answer.status_code, answer.json()["code"]) == (500, "internal_error") and "division" not in answer.text




def test_r1_3_the_contract_and_the_server_have_the_same_routes_and_roles():
    from pathlib import Path

    import yaml

    spec = yaml.safe_load((Path(__file__).resolve().parents[2] / "contracts/api/openapi.yaml").read_text(encoding="utf-8"))
    served = {(m.lower(), p.removeprefix("/v1")): clinic_app.NEEDS[n] for m, p, n in ROUTES if p.startswith("/v1")}
    written = {(m, path): op for path, ops in spec["paths"].items() for m, op in ops.items() if m != "parameters"
               and op.get("x-mode", "computer" if path.startswith(("/vault", "/testlab")) else "both") != "computer"}
    assert set(served) == set(written)
    for route, operation in written.items():
        if "x-role" in operation:
            assert set(served[route]) == set(operation["x-role"]), route
        elif operation.get("x-mode") == "clinic":
            assert served[route] in ("open", "signed_in"), route


@pytest.mark.parametrize("method,path,body", [
    ("PUT", "/accounts/{}", {"active": False}), ("DELETE", "/accounts/{}", None), ("POST", "/accounts/{}/reset", None),
    ("GET", "/shared/{}", None), ("DELETE", "/shared/{}", None), ("POST", "/shared/{}/names", None), ("POST", "/shared/{}/original", None)])
@pytest.mark.parametrize("made_up", ["x", "T-00000000", "Maria Gonzalez", "f" + "0" * 12, "u" + "0" * 12, "%2e%2e"])
def test_sec3_an_id_somebody_made_up_is_refused_plainly_and_not_logged(clinic, caplog, method, path, body, made_up):
    """D-65: found by calls made at random; the log refused the id and the caller got an error of the server."""
    who = clinic.set_up()
    caplog.clear()
    answer = who.call(method, path.format(made_up), **({"json": body} if body else {}))
    assert answer.status_code in (403, 404) and answer.json()["code"] != "internal_error"
    assert "Gonzalez" not in caplog.text and '"x"' not in caplog.text
