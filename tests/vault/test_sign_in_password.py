"""F-08: the password opens the saved names when the app starts, the PIN opens them again after a lock. Invented people only."""

import pytest

from contracts import VaultError, VaultState
from deid.vault import keys as ways
from deid.vault.access import DesktopVault
from deid.vault.keys import MemoryKeyStore
from tests.support.vaults import NEW_PASSWORD, PASSWORD

PIN, NEW_PIN, WRONG = "135790", "246802", "555123"
HOUR = 3600


def code(action, *args) -> str:
    with pytest.raises(VaultError) as told:
        action(*args)
    for secret in (*filter(None, map(str, args)),):
        assert secret not in str(told.value)
    return told.value.code


@pytest.fixture()
def steady(monkeypatch):
    class Clock:
        now = 5000.0

    monkeypatch.setattr(ways, "_steady", lambda: Clock.now)
    return Clock


@pytest.fixture()
def used(tmp_path, steady):
    """An app that was set up, with one person: (vault, passphrase, code)."""
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    passphrase = vault.setup(PASSWORD, PIN, 365)
    return vault, passphrase, vault.token_for("PATIENT", "Lucia Haddad", "doc-1")


def _restarted(vault) -> DesktopVault:
    vault.close()
    return DesktopVault(vault._path, vault._store)


def test_f08_a_start_asks_for_the_password_and_a_lock_for_the_pin(used):
    vault, _, token = used
    vault.lock()
    assert (vault.state(), vault.unlock_with()) == (VaultState.LOCKED, "pin")
    vault.unlock(PIN)
    assert vault.unlock_with() is None and vault.restore(token)[1] == 1

    again = _restarted(vault)
    assert (again.state(), again.unlock_with(), again.recovery_needed()) == (VaultState.LOCKED, "password", False)
    assert code(again.unlock, PIN) == "password_needed" and code(again.check_pin, PIN) == "password_needed"
    assert code(again.sign_in, PIN) == "wrong_password" and code(again.sign_in, None) == "wrong_password"
    again.sign_in(PASSWORD)
    assert again.restore(token)[1] == 1
    again.check_pin(PIN)                                                     # the PIN came out of the vault
    again.lock()
    again.sign_in(PASSWORD)                                                  # "Use the password instead"
    assert again.state() is VaultState.UNLOCKED


@pytest.mark.parametrize("open_when_wrong", [True, False])
def test_f08_five_wrong_pins_ask_for_the_password(used, open_when_wrong):
    """With the vault open (Restore names) as on the lock screen; a right PIN begins the count again."""
    vault, _, token = used
    if not open_when_wrong:
        vault.lock()
    ask = vault.check_pin if open_when_wrong else vault.unlock
    for _ in range(4):
        assert code(ask, WRONG) == "wrong_pin"
    ask(PIN)
    if not open_when_wrong:
        vault.lock()
    for _ in range(4):
        assert code(ask, WRONG) == "wrong_pin"
    key = vault._held.key
    assert code(ask, WRONG) == "password_needed"
    assert vault.state() is VaultState.LOCKED and vault._held is None and key == bytes(32)              # out of memory
    assert vault.unlock_with() == "password" and code(vault.unlock, PIN) == "password_needed"
    vault.sign_in(PASSWORD)
    assert vault.restore(token)[1] == 1


def test_f08_wrong_pins_are_counted_over_locks(used):
    vault = used[0]
    for n in range(4):
        vault.lock()
        assert code(vault.unlock, WRONG) == "wrong_pin", n
    assert code(vault.check_pin, WRONG) == "password_needed"


def test_f08_after_twelve_hours_the_key_is_out_of_memory(used, steady):
    vault = used[0]
    steady.now += 11 * HOUR
    vault.lock()
    vault.unlock(PIN)
    steady.now += 2 * HOUR
    assert vault.state() is VaultState.UNLOCKED                              # work that goes on is not interrupted
    vault.check_pin(PIN)
    key = vault._held.key
    vault.lock()
    assert vault._held is None and key == bytes(32) and code(vault.unlock, PIN) == "password_needed"
    vault.sign_in(PASSWORD)
    vault.lock()
    key = vault._held.key
    steady.now += 12 * HOUR
    assert vault.state() is VaultState.LOCKED and vault._held is None and key == bytes(32)              # asked for by the watch


def test_f08_waits_after_wrong_passwords_grow_and_outlast_a_restart(used, steady):
    vault = _restarted(used[0])
    for _ in range(4):
        assert code(vault.sign_in, PASSWORD + "x") == "wrong_password"
    assert vault.wait_seconds() is None
    for minutes in (5, 15, 60, 60):
        assert code(vault.sign_in, PASSWORD + "x") == "password_locked"
        assert vault.wait_seconds() == minutes * 60 and code(vault.sign_in, PASSWORD) == "password_locked"
        assert 0 < _restarted(vault).wait_seconds() <= minutes * 60
        steady.now += minutes * 60 + 1
    assert vault.wait_seconds() is None
    vault.sign_in(PASSWORD)
    assert vault._store.get("password-attempts") is None


def test_f08_the_password_can_be_changed(used):
    vault, passphrase, token = used
    before = vault._store.get("sign-in")
    assert code(vault.change_password, PASSWORD + "x", NEW_PASSWORD) == "wrong_password" and vault._store.get("sign-in") == before
    vault.change_password(PASSWORD, NEW_PASSWORD)
    vault.lock()
    assert code(vault.change_password, NEW_PASSWORD, PASSWORD) == "vault_locked"
    again = _restarted(vault)
    assert code(again.sign_in, PASSWORD) == "wrong_password"
    again.sign_in(NEW_PASSWORD)
    assert again.restore(token)[1] == 1
    again.check_pin(PIN)
    again.recover(passphrase, PASSWORD, PIN)                                 # the passphrase is the same one


def test_f08_a_pin_that_was_forgotten_is_replaced_with_the_password(used):
    vault = used[0]
    assert code(vault.change_pin, PIN, NEW_PIN) == "wrong_password"
    vault.change_pin(PASSWORD, NEW_PIN)
    assert code(vault.check_pin, PIN) == "wrong_pin"
    vault.lock()
    vault.unlock(NEW_PIN)
    vault.lock()
    assert code(vault.change_pin, PASSWORD, PIN) == "vault_locked"
    again = _restarted(vault)
    again.sign_in(PASSWORD)
    again.check_pin(NEW_PIN)


def test_f08_recovery_sets_both_anew(used):
    vault, passphrase, token = used
    moved = DesktopVault(_restarted(vault)._path, MemoryKeyStore())
    assert moved.unlock_with() is None and moved.recovery_needed()
    assert code(moved.sign_in, PASSWORD) == "recovery_needed" and code(moved.unlock, PIN) == "recovery_needed"
    assert code(moved.recover, passphrase, "short", NEW_PIN) == "invalid_password"
    assert code(moved.recover, passphrase, NEW_PASSWORD, "12") == "invalid_pin"
    moved.recover(passphrase, NEW_PASSWORD, NEW_PIN)
    assert moved.restore(token)[1] == 1
    moved.lock()
    moved.unlock(NEW_PIN)
    again = _restarted(moved)
    assert code(again.sign_in, PASSWORD) == "wrong_password"
    again.sign_in(NEW_PASSWORD)


def test_f08_a_key_store_that_does_not_keep_the_new_password_leaves_the_old_one(used, monkeypatch):
    vault = used[0]
    keep = MemoryKeyStore.set
    monkeypatch.setattr(MemoryKeyStore, "set", lambda self, name, value: keep(self, name, value[:-9] + '"' * 9))
    assert code(vault.change_password, PASSWORD, NEW_PASSWORD) == "key_store_unavailable"
    monkeypatch.undo()
    vault._store.set("sign-in", vault._store.get("sign-in"))
    assert vault._keys.way_in() in ("password", None)


EASY = ["", "short", "ninechars", "aaaaaaaaaa", "1234567890", "0987654321", "abcdefghijk", "x" * 129, None, 1234567890]
FINE = ["correct horse battery", "          x", "Zürich-Straße 9", "密码密码密码一二三四", "aaaaaaaaab", "P@ss w0rd!", "x" * 127 + "y"]


@pytest.mark.parametrize("password", EASY)
def test_f08_a_password_that_is_short_or_easy_is_refused_wherever_one_is_chosen(used, password):
    vault, passphrase, _ = used
    assert code(DesktopVault(vault._path.parent / "b" / "vault.db", MemoryKeyStore()).setup, password, PIN, 30) == "invalid_password"
    assert code(vault.change_password, PASSWORD, password) == "invalid_password"
    assert code(vault.recover, passphrase, password, PIN) == "invalid_password"
    assert code(vault.choose_password, password) in ("vault_locked", "invalid_password")


@pytest.mark.parametrize("password", FINE)
def test_f08_any_other_password_opens_it_and_no_other_does(used, password):
    vault = used[0]
    vault.change_password(PASSWORD, password)
    again = _restarted(vault)
    for near in (password + " ", password[:-1], password.swapcase() if password.swapcase() != password else password * 2):
        assert code(again.sign_in, near) == "wrong_password"
    again.sign_in(password)


def test_f08_an_accent_typed_in_two_ways_is_one_password(used):
    vault = used[0]
    vault.change_password(PASSWORD, "Zu\u0308rich lamp 9")                   # as a Mac puts it together
    _restarted(vault).sign_in("Z\u00fcrich lamp 9")


def test_f08_a_vault_put_back_from_an_older_copy_has_no_pin_until_one_is_chosen(used):
    vault, _, token = used
    with vault._db.batch() as db:
        db.execute("DELETE FROM meta WHERE name = 'pin_hash'")
    again = _restarted(vault)
    again.sign_in(PASSWORD)
    assert code(again.check_pin, PIN) == "no_pin"
    again.lock()
    assert again.unlock_with() == "password"                                 # nothing could give the key back
    again.sign_in(PASSWORD)
    again.change_pin(PASSWORD, PIN)
    again.lock()
    again.unlock(PIN)
    assert again.restore(token)[1] == 1


def test_f08_nothing_shows_a_secret(used):
    vault, passphrase, _ = used
    shown = " ".join(map(repr, (vault, vault._keys, vault._held, vault._store, vault._db)))
    for secret in (PASSWORD, PIN, passphrase, bytes(vault._held.key).hex(), "argon2"):
        assert secret not in shown


def test_f08_names_for_the_clinic_are_read_once_and_nothing_stays_open(used):
    vault = _restarted(used[0])
    with pytest.raises(VaultError, match="wrong_password"), vault.opened_once("wrong"):
        raise AssertionError("not reached")
    with vault.opened_once(PASSWORD) as names:
        assert [c["value"] for c in names.codes()] == ["Lucia Haddad"]
    assert vault.state() is VaultState.LOCKED and vault._held is None and vault.unlock_with() == "password"
