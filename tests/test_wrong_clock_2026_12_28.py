"""A computer whose clock is wrong for a while (an empty battery on the mainboard, a year typed wrong) must not cost the
doctor the names (R7.4, R7.5, D-65). Invented people only."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from deid.vault import purge_if_due, store
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore, PinLocked, VaultKeys

PIN = "135790"


@pytest.fixture()
def clock(monkeypatch):
    """The computer's clock: `clock.off` is how far it is from the right time."""
    class Clock(datetime):
        off = timedelta()

        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + cls.off

    monkeypatch.setattr(store, "datetime", Clock)
    monkeypatch.setattr("deid.vault.retention.datetime", Clock)
    monkeypatch.setattr("deid.vault.keys.datetime", Clock)
    monkeypatch.setattr("deid.vault.access.datetime", Clock)
    return Clock


@pytest.fixture()
def vault(tmp_path, clock):
    made = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    made.setup(PIN, 365)
    made.lock()
    made.unlock(PIN)
    return made


def _reopen(vault):
    vault.lock()
    vault.unlock(PIN)


def test_r7_4_codes_given_while_the_clock_had_fallen_back_are_kept(vault, clock):
    clock.off = timedelta(days=-2920)
    _reopen(vault)
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    vault.remember("Hope", None, "keep", "doc-1")
    clock.off = timedelta(days=1, hours=1)                                   # the next day, with the clock put right
    _reopen(vault)
    assert vault.restore(code) == ("Lucia Haddad", 1, [])
    assert [e["text"] for e in vault.word_lists()["remembered"]] == ["Hope"]


def test_r7_4_one_start_with_the_clock_years_ahead_deletes_nothing(vault, clock):
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    clock.off = timedelta(days=1100)
    _reopen(vault)
    _reopen(vault)
    clock.off = timedelta(days=1, hours=1)
    _reopen(vault)
    assert vault.restore(code) == ("Lucia Haddad", 1, [])


def test_r7_4_after_a_long_absence_the_period_counts_a_day_later(vault, clock):
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    clock.off = timedelta(days=400)
    _reopen(vault)
    clock.off = timedelta(days=401)
    _reopen(vault)
    assert vault.restore(code)[1] == 0


def test_r7_4_a_clock_that_jumped_twice_is_not_believed_from_the_first_time(vault, clock):
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    for days in (1100, 1.1, 1100):                                           # wrong, right for a day, wrong again
        clock.off = timedelta(days=days)
        _reopen(vault)
    clock.off = timedelta(days=2.2)
    _reopen(vault)
    assert vault.restore(code)[1] == 1


def test_r7_4_a_clinic_that_opens_the_app_every_day_sees_no_delay(vault, clock):
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    vault.set_retention_days(10)
    for day in range(1, 12):
        clock.off = timedelta(days=day, minutes=day)
        _reopen(vault)
    assert vault.purge_if_due() is None                                      # today's was made when it was opened
    assert vault.restore(code)[1] == 0


def test_r7_3_five_wrong_passwords_while_the_clock_was_ahead_do_not_lock_for_years(clock):
    store = MemoryKeyStore()
    keys = VaultKeys(store)
    keys.keep(b"k" * 32, PASSWORD)
    clock.off = timedelta(days=1100)
    with pytest.raises(PinLocked):
        for _ in range(5):
            keys.key_for("wrong")
    clock.off = timedelta()
    assert keys.locked_until() <= clock.now(timezone.utc) + timedelta(minutes=5)         # what is left of the wait (F-34)
    again = VaultKeys(store)                                                                  # and after a restart nothing
    assert again.locked_until() is None and again.key_for(PASSWORD)


def test_r7_3_a_clock_set_right_by_seconds_does_not_end_the_wait(clock):
    keys = VaultKeys(MemoryKeyStore())
    keys.keep(b"k" * 32, PASSWORD)
    with pytest.raises(PinLocked):
        for _ in range(5):
            keys.key_for("wrong")
    clock.off = timedelta(seconds=-20)
    with pytest.raises(PinLocked):
        keys.key_for(PASSWORD)


def test_r7_4_the_first_purge_of_a_vault_and_its_record_hold_no_more_than_dates(vault, clock):
    clock.off = timedelta(days=1100)
    _reopen(vault)
    with vault._db.batch() as db:
        kept = dict(db.execute("SELECT name, value FROM meta").fetchall())
    assert set(kept) == {"schema_version", "retention_days", "last_purge", "clock_since", "pin_hash"}
    assert datetime.fromisoformat(kept["clock_since"]).tzinfo is timezone.utc and json.dumps(kept)
    assert purge_if_due(vault._db) is None
