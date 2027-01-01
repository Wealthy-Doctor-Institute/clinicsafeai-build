"""F-39: names past their time go once a day, also in an app that is left unlocked for days; a clean-up that fails neither
keeps anybody out nor ends the watch that locks an idle app. Invented people only."""

import asyncio
from datetime import datetime, timedelta

import pytest

from app.engine import main
from contracts import VaultState
from deid.vault import store
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore
from tests.app.test_vault_api import _client, upload

PIN = "135790"


@pytest.fixture()
def clock(monkeypatch):
    class Clock(datetime):
        off = timedelta()

        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + cls.off

    monkeypatch.setattr(store, "datetime", Clock)
    monkeypatch.setattr("deid.vault.retention.datetime", Clock)
    return Clock


@pytest.fixture()
def opened(tmp_path, clock):
    """An app that was unlocked a moment ago and is not locked again: (its vault, its service)."""
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    vault.setup(PIN, 2)
    vault.lock()
    vault.unlock(PIN)
    service = _client(vault).app.state.service
    service.idle_lock_seconds = 10 ** 9
    return vault, service


@pytest.fixture()
def watch(monkeypatch):
    """Runs the watch of the app for some rounds; returns what it wrote to the audit log."""
    def run(service, rounds=3):
        events, seen = [], []
        lock = service.lock_if_idle
        monkeypatch.setattr(service, "lock_if_idle", lambda: (seen.append(1), lock())[1])
        monkeypatch.setattr(main, "IDLE_CHECK_SECONDS", 0)
        monkeypatch.setattr(main.audit, "event", lambda name, **fields: events.append(
            (name, fields["outcome"], fields.get("documents"), fields.get("error_type"))))

        async def rounds_of_it():
            task = asyncio.create_task(main._lock_when_idle(service, main.audit.Refusals()))
            while len(seen) < rounds + 1 and not task.done():
                await asyncio.sleep(0.005)
            assert not task.done()
            task.cancel()

        asyncio.run(asyncio.wait_for(rounds_of_it(), 20))
        return events
    return run


def test_f39_an_app_left_unlocked_cleans_up_each_day(opened, clock, watch):
    vault, service = opened
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    vault.remember("Hope", None, "keep", "doc-1")
    for hours, runs in ((1, 0), (23, 0), (25, 1), (26, 0), (50, 1), (51, 0)):
        clock.off = timedelta(hours=hours)
        assert watch(service) == [("vault_retention", "ok", 0, None)] * runs, hours
        assert vault.state() is VaultState.UNLOCKED
    assert vault.restore(code)[1] == 0 and vault.word_lists()["remembered"] == []


def test_f39_the_event_is_one_the_audit_log_takes(opened, clock, monkeypatch):
    vault, service = opened
    clock.off = timedelta(hours=25)
    asyncio.run(main._watched("vault_retention", "daily", service.clean_up_if_due))         # raises on an unknown field
    assert vault.purge_if_due() is None


def test_f39_names_in_use_stay(opened, clock, watch):
    vault, service = opened
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    for day in range(1, 8):
        clock.off = timedelta(days=day, minutes=day)
        assert vault.restore(code)[1] == 1
        assert len(watch(service)) == 1


def test_f39_a_wrong_clock_still_deletes_nothing(opened, clock, watch):
    """R7.4: a computer whose clock says three years later is not believed at once, however often the watch asks."""
    vault, service = opened
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    clock.off = timedelta(days=1100)
    assert watch(service, rounds=5) == []
    clock.off = timedelta(hours=1)
    assert watch(service) == [] and vault.restore(code)[1] == 1


def test_f39_a_clean_up_that_fails_keeps_nobody_out_and_ends_no_watch(opened, clock, watch, monkeypatch):
    vault, service = opened
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    vault.lock()
    clock.off = timedelta(hours=25)

    def refuse(self, now=None):
        raise RuntimeError("no")

    monkeypatch.setattr(store.SqlCipherVault, "purge", refuse)
    vault.unlock(PIN)
    assert vault.state() is VaultState.UNLOCKED and vault.restore(code)[1] == 1
    assert watch(service, rounds=8) == [("vault_retention", "error", None, "RuntimeError")]          # once, not each round
    service.idle_lock_seconds = 0
    assert ("vault_lock", "ok", 0, None) in watch(service)                                          # and it still locks
    assert vault.state() is VaultState.LOCKED


def test_f39_nothing_is_done_while_locked_and_the_lists_are_read_again(tmp_path, clock, watch):
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    api = _client(vault)
    service = api.app.state.service
    assert api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 2}).status_code == 201
    vault.purge_if_due()
    vault.remember("Hope", None, "keep", "doc-1")
    assert upload(api).status_code == 201
    read = []
    monkey, word_lists = type(vault), type(vault).word_lists
    monkey.word_lists = lambda self: read.append(1) or word_lists(self)
    try:
        assert upload(api).status_code == 201 and read == []                 # once a session
        clock.off = timedelta(hours=60)
        service.record_activity()
        assert service.clean_up_if_due() == {"documents": 0}
        assert upload(api).status_code == 201 and read == [1]                # a remembered word may have gone
    finally:
        monkey.word_lists = word_lists
    vault.lock()
    clock.off = timedelta(hours=120)
    assert service.clean_up_if_due() is None
