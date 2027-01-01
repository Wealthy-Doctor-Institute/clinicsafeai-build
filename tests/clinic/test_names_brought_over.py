"""Names saved on one computer, brought into the clinic's (R7.2, R7.4, D-65). Synthetic people only."""

from datetime import datetime, timedelta, timezone

import pytest

from app.engine.clinic.sessions import COOKIE
from deid.vault.keys import MemoryKeyStore
from tests.support.vaults import PASSWORD as VAULT_PASSWORD
from tests.support.vaults import DesktopVault

from .conftest import NOTE, SEEDED
from .test_joined_app import _app, _join, running  # noqa: F401 - the server on a real port

PIN = "246813"
NOW = datetime.now(timezone.utc)


def _saved(tmp_path, *people, name: str = "old"):
    """A vault of one computer: (vault, the codes of `people`)."""
    vault = DesktopVault(tmp_path / name / "vault.db", MemoryKeyStore())
    vault.setup(PIN, 365)
    return vault, [vault.token_for("PATIENT", person, f"doc-{i}") for i, person in enumerate(people)]


def test_d65_a_code_given_before_the_server_existed_is_restored_by_it(clinic, tmp_path):
    vault, (code,) = _saved(tmp_path, "Rosa Delgado")
    counts = clinic.server.vault.take_codes(vault.codes(), "u" + "1" * 12)
    assert counts == {"added": 1, "already": 0, "left": 0, "deleted": 0, "clashes": []}
    assert clinic.server.vault.restore(f"Seen: {code}")[0] == "Seen: Rosa Delgado"


def test_d65_bringing_them_twice_changes_nothing(clinic, tmp_path):
    vault, _ = _saved(tmp_path, "Rosa Delgado", "Ivan Petrov")
    who = "u" + "1" * 12
    clinic.server.vault.take_codes(vault.codes(), who)
    before = clinic.server.vault.counts()
    assert clinic.server.vault.take_codes(vault.codes(), who) == {"added": 0, "already": 2, "left": 0, "deleted": 0, "clashes": []}
    assert clinic.server.vault.counts() == before


def test_d65_a_person_the_clinic_knows_keeps_the_clinics_code_and_both_restore(clinic, tmp_path):
    vault, (old,) = _saved(tmp_path, "Maria Gonzalez")
    record = vault.token_for("MRN", "4482913", "doc-0")
    here = clinic.server.vault
    own, own_record = here.token_for("PATIENT", "Maria Gonzalez", "d1"), here.token_for("MRN", "4482913", "d1")
    here.take_codes(vault.codes(), "u" + "1" * 12)
    assert here.token_for("PATIENT", "Gonzalez, Maria", "d2") == own             # later files go on with the clinic's
    assert here.token_for("MRN", "4482913", "d2") == own_record
    assert here.restore(f"{old} {record}")[0] == "Maria Gonzalez 4482913"


def test_r74_a_deleted_patient_goes_with_the_codes_that_were_brought_over(clinic, tmp_path):
    vault, (old,) = _saved(tmp_path, "Maria Gonzalez")
    record, phone = (vault.token_for(c, v, "doc-0") for c, v in (("MRN", "4482913"), ("PHONE", "(419) 555-0182")))
    here = clinic.server.vault
    own = here.token_for("PATIENT", "Maria Gonzalez", "d1")
    here.take_codes(vault.codes(), "u" + "1" * 12)
    here.delete_patient(own)
    text, restored, left = here.restore(f"{old} {record} {phone}")
    assert restored == 0 and not any(s in text for s in SEEDED)


def test_sec4_a_code_that_stands_for_something_else_here_is_never_changed(clinic, tmp_path):
    here = clinic.server.vault
    own = here.token_for("PATIENT", "Maria Gonzalez", "d1")
    false = [{"code": own, "value": "Somebody Else", "used": NOW.isoformat(), "files": [["x", "Somebody Else", NOW.isoformat()]]}]
    assert here.take_codes(false, "u" + "1" * 12) == {"added": 0, "already": 0, "left": 0, "deleted": 0, "clashes": [own]}
    assert here.restore(own)[0] == "Maria Gonzalez"


@pytest.mark.parametrize("bad", [
    {"code": "PATIENT-7K3Q9F", "value": "A B", "used": NOW.isoformat(), "files": []},          # no brackets
    {"code": "[YEAR-7K3Q9F]", "value": "1961", "used": NOW.isoformat(), "files": []},          # not a kind that has codes
    {"code": "[PATIENT-7K3Q9F]", "value": "", "used": NOW.isoformat(), "files": []},
    {"code": "[PATIENT-7K3Q9F]", "value": "A" * 5000, "used": NOW.isoformat(), "files": []},
    {"code": "[PATIENT-7K3Q9F]", "value": "Rosa Delgado", "used": "yesterday", "files": []},
    {"code": "[PATIENT-7K3Q9F]", "value": "Rosa Delgado", "used": (NOW - timedelta(days=400)).isoformat(), "files": []},   # past its period
    {"code": "[PATIENT-7K3Q9F]", "value": "Rosa Delgado", "used": NOW.isoformat(), "files": "x"},
    {"code": ["x"], "value": "Rosa Delgado", "used": NOW.isoformat(), "files": []},
    "text", None, 3,
])
def test_sec4_what_is_no_code_of_a_vault_is_left_out(clinic, bad):
    clinic.server.vault.set_retention_days(365)                        # a clinic with a period of its own (D-69)
    before = clinic.server.vault.counts()
    assert clinic.server.vault.take_codes([bad], "u" + "1" * 12) == {"added": 0, "already": 0, "left": 1, "deleted": 0, "clashes": []}
    assert clinic.server.vault.counts() == before


def test_sec4_files_of_another_computer_cannot_pass_for_the_clinics(clinic):
    """A code said to stand in a file of the clinic does not reach that file: deleting its patient leaves the rest."""
    here = clinic.server.vault
    code = "[PATIENT-7K3Q9F]"
    here.token_for("PATIENT", "Maria Gonzalez", "d1")
    here.take_codes([{"code": code, "value": "Rosa Delgado", "used": NOW.isoformat(), "files": [["d1", "Rosa Delgado", NOW.isoformat()]]}],
                    "u" + "1" * 12)
    assert here.documents_of(code) == {"u" + "1" * 12 + "/d1"}


def test_d65_a_joined_app_brings_its_names_over(running, tmp_path):                              # noqa: F811
    clinic, port, check = running
    desk, vault, _ = _app(tmp_path)
    vault.setup(PIN, 365)
    code = vault.token_for("PATIENT", "Rosa Delgado", "doc-0")
    vault.lock()
    manager = clinic.set_up()
    _join(desk, port, check)
    from .conftest import Person

    sarah = Person(desk, "sarah.lee", manager.secret, manager.step)
    assert sarah.call("POST", "/connection/names", json={"password": VAULT_PASSWORD}).status_code == 401          # signed out
    sarah.sign_in()
    assert sarah.call("GET", "/connection").json()["names_here"] is True
    refused = sarah.call("POST", "/connection/names", json={"password": "another password"})
    assert (refused.status_code, refused.json()["code"]) == (403, "wrong_password")
    assert sarah.call("POST", "/connection/names", json={"password": VAULT_PASSWORD}).json() == {"added": 1, "already": 0, "left": 0, "deleted": 0, "clashes": []}
    assert vault.state().value == "locked"                                                         # as it was
    answer = sarah.call("POST", "/restore", json={"text": f"Plan for {code}"})
    assert answer.json()["text"] == "Plan for Rosa Delgado"


def test_d65_many_names_go_over_in_several_calls(running, tmp_path, monkeypatch):                 # noqa: F811
    from app.engine.clinic import connection as joined

    monkeypatch.setattr(joined, "CODES_A_CALL", 7)
    clinic, port, check = running
    desk, vault, _ = _app(tmp_path)
    vault.setup(PIN, 365)
    codes = [vault.token_for("MRN", f"77{n:05d}", f"doc-{n % 5}") for n in range(40)]
    manager = clinic.set_up()
    _join(desk, port, check)
    from .conftest import Person

    sarah = Person(desk, "sarah.lee", manager.secret, manager.step)
    sarah.sign_in()
    assert sarah.call("POST", "/connection/names", json={"password": VAULT_PASSWORD}).json() == {"added": 40, "already": 0, "left": 0, "deleted": 0, "clashes": []}
    assert clinic.server.vault.restore(" ".join(codes))[1] == 40


def test_sec8_only_people_who_check_files_and_see_names_bring_them(clinic, tmp_path):
    vault, _ = _saved(tmp_path, "Rosa Delgado")
    manager = clinic.set_up()
    omar = clinic.add(manager, "omar", ["check"])
    assert omar.call("POST", "/clinic/names", json={"codes": vault.codes()}).status_code == 403
    assert manager.call("POST", "/clinic/names", json={"codes": vault.codes()}).json()["added"] == 1


def test_sec3_bringing_names_over_is_in_the_log_as_a_count(clinic, tmp_path, caplog):
    vault, (code,) = _saved(tmp_path, "Rosa Delgado")
    manager = clinic.set_up()
    with caplog.at_level("INFO", logger="deid.audit"):
        manager.call("POST", "/clinic/names", json={"codes": vault.codes()})
    line = next(r.getMessage() for r in caplog.records if "names_brought" in r.getMessage())
    assert '"entities_found":1' in line and "Rosa" not in line and code not in line and NOTE.split()[1] not in line


def test_sec4_a_made_up_list_cannot_put_another_name_into_the_clinics_files(clinic):
    """Found by the review of D-65: the right code with its right value, and a file that is said to write it "Ivan Petrov"."""
    manager = clinic.set_up()
    _, coded = manager.shares()
    omar = clinic.add(manager, "omar", ["restore"])
    vault = clinic.server.vault
    for entry in vault.codes():
        later = (NOW + timedelta(days=1)).isoformat()
        entry["files"] = [["zz", "Ivan Petrov", later], ["zy", entry["value"].upper(), later]]
        assert omar.call("POST", "/clinic/names", json={"codes": [entry]}).status_code == 200
    back = manager.call("POST", "/restore", json={"text": coded.decode()}).json()["text"]
    assert "Petrov" not in back and "gonzalez" in back.lower()


def test_d65_the_same_person_in_another_order_keeps_the_files_own_spelling(clinic, tmp_path):
    vault, (code,) = _saved(tmp_path, "Maria Gonzalez")
    assert vault.token_for("PATIENT", "Gonzalez, Maria", "doc-1") == code
    clinic.server.vault.take_codes(vault.codes(), "u" + "1" * 12)
    assert clinic.server.vault.restore(code)[0] == "Gonzalez, Maria"               # as the later of the two files has it


def test_d65_an_answer_of_a_server_that_was_left_changes_nothing(running, tmp_path):                 # noqa: F811
    clinic, port, check = running
    desk, _, connection = _app(tmp_path)
    _join(desk, port, check)
    old, connection._joined = connection._link, type(connection._joined)("other", 1, "another authority")
    old.call = lambda *a, **k: type("A", (), {"status": 200, "headers": (("set-cookie", f"{COOKIE}=stolen; Path=/"),), "body": b'{"contract_version": "x"}'})
    connection._link = old
    connection.pass_on("GET", "/v1/clinic", {}, b"")
    assert connection._cookie is None
    connection._remember_addresses({"addresses": ["x-pc"], "port": 1}, old)
    assert connection._joined.others == ()
