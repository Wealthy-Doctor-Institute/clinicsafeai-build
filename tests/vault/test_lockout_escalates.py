"""F-34: the waits after wrong passwords grow until a right one, no change of the computer's clock ends one early, and a PIN
that anybody tries first is not accepted as a new one. Invented people only."""

import json
import random
from datetime import datetime, timedelta, timezone

import pytest

from contracts import VaultError
from deid.vault import keys as keys_module
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore, PinLocked, VaultKeys, hash_pin, too_easy

PIN, NEW_PIN, WRONG = "135790", "246802", "not the password"
KEY = bytes(range(32))
NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)
MINUTE = timedelta(minutes=1)


@pytest.fixture()
def clocks(monkeypatch):
    """The clock on the wall, which `clocks.wall` moves, and the steady one; `clocks.on` lets time pass on both."""
    class Clock(datetime):
        wall, steady = timedelta(), 1000.0

        @classmethod
        def now(cls, tz=None):
            return NOW + cls.wall

        @classmethod
        def on(cls, minutes):
            cls.wall += minutes * MINUTE
            cls.steady += minutes * 60

    monkeypatch.setattr(keys_module, "datetime", Clock)
    monkeypatch.setattr("deid.vault.access.datetime", Clock)
    monkeypatch.setattr(keys_module, "_steady", lambda: Clock.steady)
    return Clock


def _wait_after(keys, now) -> timedelta:
    with pytest.raises(PinLocked) as told:
        keys.key_for(WRONG, now=now)
    return told.value.until - now


def test_f34_each_wait_is_longer_until_a_right_password():
    store, now = MemoryKeyStore(), NOW
    VaultKeys(store).keep(KEY, PASSWORD)
    for _ in range(2):                                                       # the second round: a right one began it anew
        for _ in range(4):
            assert VaultKeys(store).key_for(WRONG, now=now) is None
        for minutes in (5, 15, 60, 60, 60):
            assert _wait_after(VaultKeys(store), now) == minutes * MINUTE    # a new object: as after a restart
            with pytest.raises(PinLocked):
                VaultKeys(store).key_for(PASSWORD, now=now + (minutes - 1) * MINUTE)
            now += minutes * MINUTE + timedelta(seconds=1)
        assert VaultKeys(store).key_for(PASSWORD, now=now) == KEY and store.get("password-attempts") is None


def test_f34_guesses_in_a_day_are_few():
    """What the finding was: five more tries every five minutes, 1,440 a day."""
    keys, now, tries = VaultKeys(MemoryKeyStore()), NOW, 0
    keys.keep(KEY, PASSWORD)
    while now < NOW + timedelta(days=1):
        try:
            assert keys.key_for(WRONG, now=now) is None
            tries += 1
        except PinLocked as wait:
            now, tries = wait.until, tries + 1
    assert tries <= 30


def test_f34_a_wait_an_earlier_version_kept_is_the_first():
    store = MemoryKeyStore()
    keys = VaultKeys(store)
    keys.install_vault_key(KEY)
    store.set("pin-hash", hash_pin(PIN))
    store.set("pin-attempts", json.dumps({"failed": 0, "locked_until": (NOW + 5 * MINUTE).isoformat()}))
    assert keys.locked_until(now=NOW) == NOW + 5 * MINUTE
    with pytest.raises(PinLocked) as told:
        keys.old_key("555123", now=NOW + 6 * MINUTE)
    assert told.value.until == NOW + 21 * MINUTE and keys.old_key(PIN, now=NOW + 22 * MINUTE) == KEY


def test_f34_a_recovery_passphrase_has_five_tries_each_time():
    """Nobody guesses 160 bits; the person who copies them from paper is not kept out for an hour."""
    keys, now = VaultKeys(MemoryKeyStore()), NOW
    for _ in range(3):
        for _ in range(4):
            keys.recovery_failed(now=now)
        with pytest.raises(PinLocked) as told:
            keys.recovery_failed(now=now)
        assert told.value.until == now + 5 * MINUTE
        now += 6 * MINUTE


@pytest.mark.parametrize("moved", [timedelta(minutes=5), timedelta(hours=3), timedelta(days=900), -timedelta(hours=1), -timedelta(days=900)])
def test_f34_a_clock_that_is_moved_does_not_end_a_wait(tmp_path, clocks, moved):
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    vault.setup(PIN, 30)
    vault.close()
    for _ in range(4):
        with pytest.raises(VaultError, match="wrong_password"):
            vault.sign_in(WRONG)
    with pytest.raises(VaultError, match="password_locked"):
        vault.sign_in(WRONG)
    clocks.on(1)
    clocks.wall += moved
    assert vault.wait_seconds() == 240
    with pytest.raises(VaultError, match="password_locked") as told:
        vault.sign_in(PASSWORD)
    assert told.value.retry_after_seconds == 240
    clocks.on(4)
    clocks.steady += 1
    assert vault.wait_seconds() is None
    vault.sign_in(PASSWORD)


def test_f34_a_wait_seen_after_a_restart_is_kept_to_as_well(clocks):
    store = MemoryKeyStore()
    keys = VaultKeys(store)
    keys.keep(KEY, PASSWORD)
    with pytest.raises(PinLocked):
        for _ in range(5):
            keys.key_for(WRONG)
    clocks.on(2)
    again = VaultKeys(store)
    assert again.locked_until() is not None                              # the status reads it when the app opens
    clocks.wall += timedelta(hours=1)
    with pytest.raises(PinLocked):
        again.key_for(PASSWORD)
    clocks.on(3)
    clocks.steady += 1
    assert again.key_for(PASSWORD)


def test_f34_the_steady_clock_goes_on():
    first = keys_module._steady()
    assert isinstance(first, float) and keys_module._steady() >= first


# -- a new PIN --------------------------------------------------------------------------------------------
EASY = ["000000", "9999999", "aaaaaa", "------", "123456", "012345", "1234567890", "654321", "987654", "210987", "abcdef", "zyxwvu",
        "789012", "٠٠٠٠٠٠"]
FINE = ["135790", "246802", "112233", "123457", "121212", "100000", "738291", "abcdeg", "Blue-house-7", "a12345", "890 12"]


@pytest.mark.parametrize("pin", EASY)
def test_f34_an_easy_pin_is_refused_wherever_one_is_chosen(tmp_path, pin):
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    with pytest.raises(VaultError, match="invalid_pin"):
        vault.setup(pin, 30)
    passphrase = vault.setup(PIN, 30)
    for refused in (lambda: vault.change_pin(PASSWORD, pin), lambda: vault.recover(passphrase, pin)):
        with pytest.raises(VaultError, match="invalid_pin"):
            refused()
    with pytest.raises(ValueError):
        hash_pin(pin)
    vault.check_pin(PIN)


def test_f34_other_pins_are_accepted():
    rng = random.Random(3)
    drawn = ["".join(rng.choice("0123456789") for _ in range(6)) for _ in range(3000)]
    assert not any(too_easy(pin) for pin in FINE)
    assert sum(map(too_easy, drawn)) <= 2                                    # 30 of a million are refused
