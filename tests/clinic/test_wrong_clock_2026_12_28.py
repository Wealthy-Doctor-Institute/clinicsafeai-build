"""The clinic's server while its computer's clock is wrong, and after it was put right (R7.4, R7.5, SEC-9, D-65)."""

from datetime import date, datetime, timedelta, timezone

import pytest

from app.engine.clinic import accounts, tls
from app.engine.clinic.server import BACKUPS_KEPT
from app.engine.problems import Problem
from deid.vault import store
from deid.vault.clinic import recover_clinic_vault
from deid.vault.keys import MemoryKeyStore

from .conftest import NOTE, PASSWORD

NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)


def _clock(monkeypatch, module, **off):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(**off)

    monkeypatch.setattr(module, "datetime", Clock)


def _names(server) -> list[str]:
    return sorted(p.name for p in server.files.backups.glob("*.db"))


def test_r7_4_files_shared_while_the_clock_had_fallen_back_are_kept(clinic, monkeypatch):
    sarah, server = clinic.set_up(), clinic.server
    server.keep_up()                                                               # the day's purge, with the right time
    _clock(monkeypatch, store, days=-2920)
    sarah.shares(NOTE)
    monkeypatch.undo()
    assert server.vault.purge(datetime.now(timezone.utc) + timedelta(days=1)) == {"documents": 0, "tokens": 0, "decisions": 0}
    assert server.vault.shared_files(True)[0][0].patients == ("Maria Gonzalez",)


def test_r7_5_copies_from_a_clock_that_was_ahead_do_not_push_out_todays(clinic):
    clinic.set_up()
    server, today = clinic.server, date.today()
    whole = server.files.backups / f"vault-{today}.db"
    for days in range(400, 400 + BACKUPS_KEPT):
        for end in ("", ".recovery"):
            (server.files.backups / f"vault-{today + timedelta(days=days)}.db{end}").write_bytes(whole.read_bytes())
    server.back_up(again=False)
    whole.unlink()                                                                 # the first copy with the clock put right
    assert server.back_up() == whole and whole.is_file()
    (server.files.backups / f"vault-{today - timedelta(days=1)}.db").write_bytes(b"x")          # and the one of the day after
    whole.unlink()
    server.back_up()
    assert _names(server) == [f"vault-{today - timedelta(days=1)}.db", whole.name]
    assert server.last_backup() == today.isoformat()


def test_r7_5_a_clock_that_fell_back_does_not_take_the_good_copies_at_once(clinic):
    """What the server cannot tell apart from a clock that was ahead before: the copies stay until a second day is copied."""
    clinic.set_up()
    server, today = clinic.server, date.today()
    whole = server.files.backups / f"vault-{today}.db"
    ahead = whole.with_name(f"vault-{today + timedelta(days=2920)}.db")
    whole.rename(ahead)
    assert server.back_up() == whole and _names(server) == [whole.name, ahead.name]


def test_r7_4_a_deleted_patient_goes_from_copies_dated_ahead_too(clinic):
    sarah, server = clinic.set_up(), clinic.server
    code = sarah.shares(NOTE)[1].decode().split("Patient: ")[1][:16]
    today = server.back_up(again=True)
    today.with_name(f"vault-{date.today() + timedelta(days=400)}.db").write_bytes(today.read_bytes())
    assert sarah.call("POST", "/clinic/patients/delete", json={"token": code, "password": PASSWORD}).status_code == 200
    assert _names(server) == [today.name]
    copy = recover_clinic_vault(today, MemoryKeyStore(), clinic.recovery)
    assert copy.restore(code)[1] == 0
    copy.close()


def test_sec9_a_certificate_made_while_the_clock_was_ahead_is_made_again():
    identity = tls.renewed(tls.new_identity(["clinic-pc"], NOW), ["clinic-pc"], NOW + timedelta(days=1100))
    assert not tls.current(identity, ["clinic-pc"], NOW)                           # every app would refuse it for three years
    assert tls.current(tls.renewed(identity, ["clinic-pc"], NOW), ["clinic-pc"], NOW)


def test_sec8_wrong_tries_while_the_clock_was_ahead_do_not_lock_for_years(clinic, monkeypatch):
    clinic.set_up()
    people = clinic.server.accounts
    _clock(monkeypatch, accounts, days=1100)
    assert [people.wrong("sarah.lee", "sign_in_refused").code for _ in range(5)][-1] == "sign_in_wait"
    with pytest.raises(Problem):
        people.allowed("sarah.lee")
    monkeypatch.undo()
    people.allowed("sarah.lee")
