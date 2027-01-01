"""What two people met on two computers in the bug hunt of 2027-01-01. Synthetic people and notes only."""

from types import SimpleNamespace

from app.engine.clinic import accounts
from app.engine.clinic.accounts import authenticator_code

from .conftest import PASSWORD, Person
from .test_joined_app import _app, _join, running  # noqa: F401


def test_r1_1_a_server_brought_to_another_version_is_told_before_the_password_goes_out(running, tmp_path, monkeypatch):  # noqa: F811
    """An update of the server signs everyone out. An app that stayed open showed the sign-in form, took the person in and went
    on in the language of the other version."""
    clinic, port, code = running
    manager = clinic.set_up()
    desk, _, _ = _app(tmp_path)
    _join(desk, port, code)
    sarah = Person(desk, "sarah.lee", manager.secret, manager.step)
    assert sarah.sign_in().status_code == 200
    clinic.server.sessions.close_all()                                                       # as a new start does
    with monkeypatch.context() as updated:
        updated.setattr("app.engine.clinic.app.CONTRACT_VERSION", "0.99.0")
        assert sarah.call("POST", "/shared/search", json={"query": ""}).json()["code"] == "signed_out"
        refused = sarah.sign_in()
        assert refused.status_code == 409 and refused.json()["code"] == "clinic_other_version"
        begun = sarah.call("POST", "/session/start", json={"login": "sarah.lee", "start_code": "x", "password": "correct horse 42"})
        assert begun.json()["code"] == "clinic_other_version"
        assert clinic.server.sessions.count() == 0                                               # nothing was opened, no digits were used up
    assert sarah.sign_in().status_code == 200


def test_sec8_right_digits_refused_for_a_wrong_clock_say_so(clinic, monkeypatch):
    """A Windows computer set to another time zone with its clock put right by hand is hours away from every phone. The digits
    are right, and the screen asked for the same digits again."""
    manager = clinic.set_up()
    start = manager.call("POST", "/accounts", json={"login": "omar", "name": "Omar Diaz", "roles": ["check"]}).json()["start_code"]
    omar = clinic.person("omar")
    begun = omar.begin(start).json()
    phone = accounts.time.time()
    monkeypatch.setattr(accounts, "time", SimpleNamespace(time=lambda: phone + 3600))
    shown = authenticator_code(begun["secret"], int(phone // 30))
    for refused in (omar.call("POST", "/session/start/finish", json={"enrolment": begun["enrolment"], "code": shown}),
                    manager.call("POST", "/session", json={"login": "sarah.lee", "password": PASSWORD,
                                                           "code": authenticator_code(manager.secret, int(phone // 30) + 1)})):
        assert refused.status_code == 403 and "time zone" in refused.json()["message"]
