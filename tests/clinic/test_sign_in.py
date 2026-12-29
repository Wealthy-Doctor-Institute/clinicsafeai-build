"""Sign-in, first sign-in, waits, recovery and managing people (R1.3, SEC-7, SEC-8, D-62)."""

import re
import time

import pytest

from app.engine.clinic.accounts import authenticator_code
from app.engine.clinic.sessions import COOKIE, SessionLimits

from .conftest import PASSWORD


def test_sec8_authenticator_codes_are_those_of_rfc_6238():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"                       # the RFC's own secret and times
    for moment, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (20000000000, "353130")):
        assert authenticator_code(secret, moment // 30) == code


def test_r1_3_set_up_needs_the_code_and_ends_with_the_authenticator(clinic):
    who = clinic.person("sarah.lee")
    assert who.call("GET", "/session").json()["state"] == "not_set_up"
    body = {"setup_code": "0000-0000-0000-0000", "clinic": "Hill Street", "name": "Sarah Lee", "login": "sarah.lee",
            "password": PASSWORD, "retention_days": 365}
    assert who.call("POST", "/clinic/setup", json=body).json()["code"] == "setup_refused"
    begun = who.call("POST", "/clinic/setup", json={**body, "setup_code": clinic.setup_code.lower()})
    assert begun.status_code == 201 and begun.json()["picture"].startswith("data:image/png;base64,")
    assert not clinic.server.is_set_up                                  # left here, it can be started again
    begun = who.call("POST", "/clinic/setup", json={**body, "setup_code": clinic.setup_code})
    done = who.finish(begun.json())
    assert done.status_code == 200 and re.fullmatch(r"(?:[0-9A-HJKMNP-TV-Z]{4}-){7}[0-9A-HJKMNP-TV-Z]{4}",
                                                    done.json()["recovery_passphrase"])
    assert clinic.server.is_set_up and not clinic.server.files.setup_code.exists()
    assert who.call("POST", "/clinic/setup", json={**body, "setup_code": clinic.setup_code}).json()["code"] == "clinic_set_up"


@pytest.mark.parametrize("field, value, code", [
    ("password", "short", "invalid_password"), ("retention_days", -1, "invalid_retention"), ("retention_days", "365", "invalid_retention"),
    ("clinic", " ", "invalid_account"), ("login", "a b", "invalid_account"), ("name", "", "invalid_account")])
def test_r1_3_set_up_says_which_field_is_wrong_and_can_be_repeated(clinic, field, value, code):
    who = clinic.person("sarah.lee")
    body = {"setup_code": clinic.setup_code, "clinic": "Hill Street", "name": "Sarah Lee", "login": "sarah.lee",
            "password": PASSWORD, "retention_days": 365}
    assert who.call("POST", "/clinic/setup", json={**body, field: value}).json()["code"] == code
    assert who.call("POST", "/clinic/setup", json=body).status_code == 201


def test_sec8_the_cookie_cannot_be_read_by_a_page_or_sent_by_another_site(clinic):
    who = clinic.set_up()
    cookie = who.sign_in().headers["set-cookie"].lower()
    assert cookie.startswith(COOKIE.lower() + "=") and "httponly" in cookie and "secure" in cookie
    assert "samesite=strict" in cookie and "path=/" in cookie and "domain" not in cookie


def test_sec8_a_refused_sign_in_never_says_which_part_was_wrong(clinic):
    who = clinic.set_up()
    answers = [who.sign_in(password="not the password"), who.sign_in(code="000000"),
               clinic.person("nobody.here").call("POST", "/session", json={"login": "nobody.here", "password": PASSWORD, "code": "1"})]
    assert {(a.status_code, a.text) for a in answers} == {(403, answers[0].text)}


def test_sec8_a_code_works_once(clinic):
    who = clinic.set_up()
    code = who.code()
    assert who.sign_in(code=code).status_code == 200
    assert who.sign_in(code=code).json()["code"] == "sign_in_refused"
    assert who.sign_in(code=authenticator_code(who.secret, 5)).status_code == 403      # long ago


@pytest.mark.parametrize("login", ["sarah.lee", "nobody.here"])
def test_sec8_five_wrong_tries_start_a_wait_for_any_login(clinic, login):
    clinic.set_up()
    who = clinic.person(login)
    tries = [who.call("POST", "/session", json={"login": login.upper(), "password": "wrong", "code": "1"}) for _ in range(6)]
    assert [t.json()["code"] for t in tries] == ["sign_in_refused"] * 4 + ["sign_in_wait"] * 2
    assert 0 < tries[-1].json()["retry_after_seconds"] <= 301


def test_sec8_the_right_password_does_not_shorten_the_wait(clinic):
    who = clinic.set_up()
    for _ in range(5):
        who.sign_in(password="wrong password")
    assert who.sign_in().json()["code"] == "sign_in_wait"


def test_r1_3_a_first_sign_in_code_is_used_once_and_the_manager_learns_no_password(clinic):
    manager = clinic.set_up()
    made = manager.call("POST", "/accounts", json={"login": "omar", "name": "Omar Diaz", "roles": ["restore"]}).json()
    assert made["account"]["waiting"] is True
    omar = clinic.person("omar")
    assert omar.begin("AAAA-BBBB-CCCC-DDDD").json()["code"] == "start_refused"
    begun = omar.begin(made["start_code"])
    assert omar.call("POST", "/session/start/finish", json={"enrolment": begun.json()["enrolment"], "code": "000000"}
                     ).json()["code"] == "code_refused"
    assert omar.finish(begun.json()).status_code == 200
    assert omar.begin(made["start_code"]).json()["code"] == "start_refused"
    listed = manager.call("GET", "/accounts").text
    assert PASSWORD not in listed and omar.secret not in listed and "argon2" not in listed and "hash" not in listed


def test_r1_3_a_reset_ends_the_old_sign_in_at_once(clinic):
    manager = clinic.set_up()
    omar = clinic.add(manager, "omar")
    again = manager.call("POST", f"/accounts/{omar.account_id}/reset")
    assert again.status_code == 200 and omar.call("GET", "/preferences").json()["code"] == "signed_out"
    assert omar.sign_in().json()["code"] == "sign_in_refused"
    assert omar.finish(omar.begin(again.json()["start_code"], "another password 7").json()).status_code == 200
    assert omar.sign_in("another password 7").status_code == 200


def test_r1_3_stopping_removing_or_changing_a_person_holds_at_once(clinic):
    manager = clinic.set_up()
    omar, ann = clinic.add(manager, "omar"), clinic.add(manager, "ann", name="Ann Wu")
    assert manager.call("PUT", f"/accounts/{omar.account_id}", json={"active": False}).status_code == 200
    assert omar.search().json()["code"] == "signed_out" and omar.sign_in().status_code == 403
    assert manager.call("PUT", f"/accounts/{omar.account_id}", json={"active": True}).status_code == 200
    assert omar.sign_in().status_code == 200
    manager.call("PUT", f"/accounts/{omar.account_id}", json={"roles": ["check"]})
    assert omar.sign_in().json()["user"]["roles"] == ["check"]
    assert manager.call("DELETE", f"/accounts/{ann.account_id}").status_code == 204
    assert ann.call("GET", "/preferences").status_code == 401 and ann.sign_in().status_code == 403


def test_r1_3_somebody_always_manages_the_server(clinic):
    manager = clinic.set_up()
    me = f"/accounts/{manager.account_id}"
    assert manager.call("PUT", me, json={"roles": ["check"]}).json()["code"] == "last_manager"
    assert manager.call("DELETE", me).json()["code"] == "own_account"
    assert manager.call("POST", f"{me}/reset").json()["code"] == "own_account"
    second = manager.call("POST", "/accounts", json={"login": "ann", "name": "Ann Wu", "roles": ["manage"]}).json()
    assert manager.call("PUT", me, json={"active": False}).json()["code"] == "last_manager"   # ann has not signed in yet
    ann = clinic.person("ann")
    ann.finish(ann.begin(second["start_code"]).json())
    assert manager.call("PUT", me, json={"roles": ["check"]}).status_code == 200


def test_sec7_a_sign_in_ends_when_nobody_uses_it(clinic):
    who = clinic.set_up()
    clinic.server.sessions.limits = SessionLimits(idle_seconds=0.2)
    who.upload()
    time.sleep(0.3)
    assert who.call("GET", "/preferences").json()["code"] == "signed_out"
    clinic.server.sessions.limits = SessionLimits(longest_seconds=0)
    assert who.sign_in().status_code == 200 and who.call("GET", "/preferences").status_code == 401


def test_sec7_idle_sign_ins_are_ended_and_their_files_discarded_without_a_call(clinic):
    who = clinic.set_up()
    job = who.upload()
    service = next(iter(clinic.server.sessions._open.values())).service
    clinic.server.sessions.limits = SessionLimits(idle_seconds=0)
    assert clinic.server.sessions.close_idle() == [who.account_id]
    assert service.jobs.get(job["job_id"]) is None and job["job_id"] not in clinic.server.engine._jobs


def test_sec8_a_stolen_cookie_is_worth_nothing_after_sign_out(clinic):
    who = clinic.set_up()
    stolen = who.client.cookies.get(COOKIE)
    assert who.call("DELETE", "/session").status_code == 204
    thief = clinic.person("sarah.lee")
    thief.client.cookies.set(COOKIE, stolen, domain="clinic-pc")
    thief.check = who.check
    assert thief.search().json()["code"] == "signed_out"


def test_sec8_a_change_without_the_check_value_is_refused(clinic):
    who = clinic.set_up()
    for check in ("", "none", who.check[:-1] + "x"):
        assert who.call("DELETE", "/history", headers={"x-clinicsafeai-check": check}).status_code == 401
    assert who.client.delete("/v1/history").status_code == 401                         # as a form of another site would
    assert who.client.post("/v1/session", json={"login": "sarah.lee", "password": PASSWORD, "code": "1"}).status_code == 401
    assert who.call("DELETE", "/history").status_code == 200


def test_sec8_changing_the_password_signs_out_the_other_computers(clinic):
    who = clinic.set_up()
    elsewhere = clinic.person("sarah.lee")
    elsewhere.secret, elsewhere.step = who.secret, who.step
    assert elsewhere.sign_in().status_code == 200
    assert who.call("PUT", "/session/password", json={"current": "wrong", "new": "a new password 9"}).json()["code"] == "wrong_password"
    assert who.call("PUT", "/session/password", json={"current": PASSWORD, "new": "a new password 9"}).status_code == 204
    assert who.call("GET", "/preferences").status_code == 200 and elsewhere.call("GET", "/preferences").status_code == 401
    who.step = elsewhere.step
    assert who.sign_in("a new password 9").status_code == 200


def test_r7_5_the_recovery_passphrase_lets_a_locked_out_manager_back_in(clinic):
    manager = clinic.set_up()
    clinic.add(manager, "omar", roles=("check",))
    visitor = clinic.person("sarah.lee")
    ask = lambda login, words: visitor.call("POST", "/clinic/recover", json={"recovery_passphrase": words, "login": login})  # noqa: E731
    assert ask("sarah.lee", "AAAA-" * 7 + "AAAA").json()["code"] == "recovery_failed"
    assert ask("omar", clinic.recovery).json()["code"] == "recovery_failed"            # it makes nobody a manager
    code = ask("sarah.lee", clinic.recovery.lower().replace("-", " ")).json()["start_code"]
    assert manager.call("GET", "/accounts").status_code == 401
    assert visitor.finish(visitor.begin(code, "a third password 3").json()).status_code == 200
    assert visitor.call("GET", "/accounts").status_code == 200


def test_r7_5_a_new_recovery_passphrase_takes_the_place_of_the_old_one(clinic):
    manager = clinic.set_up()
    assert manager.call("POST", "/clinic/recovery", json={"password": "wrong"}).json()["code"] == "wrong_password"
    new = manager.call("POST", "/clinic/recovery", json={"password": PASSWORD}).json()["recovery_passphrase"]
    ask = lambda words: manager.call("POST", "/clinic/recover", json={"recovery_passphrase": words, "login": "sarah.lee"})  # noqa: E731
    assert ask(clinic.recovery).status_code == 403 and ask(new).status_code == 200
