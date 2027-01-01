"""A vault that is on this computer while the way into it is not (D-52, contract 0.11.0; R7.3, R7.5,
spec 9.4). Found on a tester's Mac on 2026-12-18: the lock screen answered every PIN with "not set
up on this computer yet", and the recovery screen was the only way on. Synthetic data only."""
import sys

import pytest

from contracts import VaultError, VaultState
from deid.vault import KeyStoreUnavailable, MacKeychainStore, MemoryKeyStore, SqlCipherVault
from deid.vault.store import SCHEMA_VERSION, VaultKeyError, VaultVersionError
from tests.support.vaults import NEW_PASSWORD, PASSWORD, DesktopVault, vault_of_1_7_1
from tests.test_mac_keychain import FAKE_SECURITY, Refuses, Sometimes

PIN, NEW_PIN = "738291", "246813"
WRONG_PASSPHRASE = "AAAA-" * 7 + "AAAA"


def code(fn, *args):
    with pytest.raises(VaultError) as err:
        fn(*args)
    return err.value.code


@pytest.fixture()
def command(tmp_path):
    folder = tmp_path / "keychain"
    folder.mkdir()
    script = folder / "security.py"
    script.write_text(FAKE_SECURITY)
    return [sys.executable, str(script)]


@pytest.fixture()
def earlier(tmp_path):
    """A vault that an earlier version set up: its key and PIN are in the older key-store entries."""
    older = MemoryKeyStore()
    _, passphrase, (token,) = vault_of_1_7_1(tmp_path / "vault.db", older, PIN, 30, ["Maria Gonzalez"])
    return tmp_path / "vault.db", older, passphrase, token


# -- the lock-out itself ------------------------------------------------------------------------------
def test_d52_the_right_pin_opens_the_vault_after_a_wrong_recovery_passphrase(earlier, command):
    """The Mac's window is refused, one wrong recovery passphrase is tried, the app is opened again
    and the window allowed: the PIN opens the vault. Before, it was answered with "not set up" for
    good, because the count of wrong passphrases stood where the key was looked for."""
    path, older, _, token = earlier
    first = DesktopVault(path, MacKeychainStore(command, legacy=Refuses()))
    assert first.state() is VaultState.LOCKED
    assert code(first.unlock, PIN) == "recovery_needed"
    assert code(first.recover, WRONG_PASSPHRASE, NEW_PIN) == "recovery_failed"

    again = DesktopVault(path, MacKeychainStore(command, legacy=older))
    assert again.recovery_needed() is False
    again.unlock(PIN)
    again.choose_password(PASSWORD)
    assert again.restore(token)[0] == "Maria Gonzalez"
    again.lock()


def test_d52_the_pin_can_be_tried_again_without_closing_the_app(earlier, command):
    """Each Unlock looks once more for the key an earlier version kept, so the Mac's window comes back
    and the password can be typed this time."""
    path, older, _, token = earlier
    entries = Sometimes(older.dump())
    vault = DesktopVault(path, MacKeychainStore(command, legacy=entries))
    assert vault.recovery_needed() is True
    asked = entries.asked
    assert vault.recovery_needed() is True and vault.wait_seconds() is None
    assert entries.asked == asked                              # the status never brings the window back
    assert code(vault.unlock, PIN) == "recovery_needed"
    assert entries.asked > asked                               # Unlock does

    entries.refuse = False
    vault.unlock(PIN)
    vault.choose_password(PASSWORD)
    assert vault.state() is VaultState.UNLOCKED and vault.recovery_needed() is False
    assert vault.restore(token)[0] == "Maria Gonzalez"
    vault.lock()


def test_d52_one_unlock_is_one_look_at_the_older_entries(earlier, command):
    """The Mac shows its window once for each Unlock, also when nothing read the key store before
    (set-up from the terminal), and not at all for a PIN check, a recovery or the status."""
    path, older, _, _ = earlier
    entries = Sometimes(older.dump())
    vault = DesktopVault(path, MacKeychainStore(command, legacy=entries))
    assert code(vault.unlock, PIN) == "recovery_needed"
    assert entries.asked == 1                                  # a refused look stops at the first item
    assert code(vault.unlock, PIN) == "recovery_needed"
    assert entries.asked == 2
    assert code(vault.check_pin, PIN) == "recovery_needed"
    assert code(vault.recover, WRONG_PASSPHRASE, NEW_PIN) == "recovery_failed"
    assert vault.recovery_needed() is True and vault.wait_seconds() is None
    assert entries.asked == 2


def test_d52_the_real_passphrase_still_opens_it_after_wrong_ones(earlier, command):
    path, _, passphrase, token = earlier
    vault = DesktopVault(path, MacKeychainStore(command, legacy=Refuses()))
    assert code(vault.recover, WRONG_PASSPHRASE, NEW_PIN) == "recovery_failed"
    vault.recover(passphrase, NEW_PIN)
    assert vault.restore(token)[0] == "Maria Gonzalez" and vault.recovery_needed() is False
    vault.lock()
    reopened = DesktopVault(path, MacKeychainStore(command, legacy=Refuses()))
    assert reopened.recovery_needed() is False
    reopened.unlock(NEW_PIN)
    reopened.lock()


# -- saying what is the case --------------------------------------------------------------------------
def test_d52_a_vault_without_its_key_asks_for_recovery_not_for_a_first_pin(earlier, tmp_path):
    path, _, _, _ = earlier
    moved = DesktopVault(path, MemoryKeyStore())                # a new computer or profile: no key, no PIN
    assert moved.state() is VaultState.LOCKED and moved.recovery_needed() is True
    assert code(moved.unlock, PIN) == "recovery_needed"
    assert code(moved.check_pin, PIN) == "recovery_needed"
    assert code(moved.sign_in, PASSWORD) == "recovery_needed"

    nothing = DesktopVault(tmp_path / "elsewhere" / "vault.db", MemoryKeyStore())
    assert nothing.state() is VaultState.NOT_SET_UP and nothing.recovery_needed() is False
    assert code(nothing.unlock, PIN) == "vault_not_set_up"      # no vault at all: unchanged


def test_d52_recovery_is_not_needed_while_the_key_and_pin_are_here(tmp_path):
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    assert vault.recovery_needed() is False
    vault.setup(PIN, 30)
    assert vault.recovery_needed() is False                      # unlocked
    vault.lock()
    assert vault.recovery_needed() is False                      # locked, key and PIN present


def test_d52_a_key_that_does_not_open_this_vault_asks_for_recovery(tmp_path):
    """A set-up in another folder under the same account replaced the key (one key store per account):
    the PIN that belongs to that key is accepted, the vault file is not opened by it."""
    store = MemoryKeyStore()
    first = DesktopVault(tmp_path / "a" / "vault.db", store)
    passphrase = first.setup(PIN, 30)
    token = first.token_for("PATIENT", "Maria Gonzalez", "j1")
    first.lock()
    other = DesktopVault(tmp_path / "b" / "vault.db", store)
    other.setup(NEW_PIN, 30)                                     # clears the first key and writes its own
    other.lock()

    back = DesktopVault(tmp_path / "a" / "vault.db", store)
    assert code(back.unlock, NEW_PIN) == "recovery_needed"       # before: an internal error
    assert back.state() is VaultState.LOCKED
    back.recover(passphrase, PIN)
    assert back.restore(token)[0] == "Maria Gonzalez"
    back.lock()


def _written_by_another_version(path, key):
    with SqlCipherVault.open(path, key) as db:
        db._set_meta("schema_version", str(SCHEMA_VERSION + 1))


def test_d52_a_vault_from_another_version_says_so_and_costs_no_recovery_try(tmp_path):
    store = MemoryKeyStore()
    vault = DesktopVault(tmp_path / "vault.db", store)
    passphrase = vault.setup(PIN, 30)
    vault.lock()
    _written_by_another_version(tmp_path / "vault.db", vault._keys.key_for(PASSWORD))

    with pytest.raises(VaultVersionError):
        SqlCipherVault.open(tmp_path / "vault.db", vault._keys.key_for(PASSWORD))
    assert issubclass(VaultVersionError, VaultKeyError)
    assert code(vault.unlock, PIN) == "vault_other_version"      # before: an internal error
    for _ in range(6):                                           # before: counted as wrong passphrases
        assert code(vault.recover, passphrase, NEW_PIN) == "vault_other_version"
    assert vault.state() is VaultState.LOCKED and vault.recovery_needed() is False
    assert code(vault.unlock, PIN) == "vault_other_version"      # the PIN and the key are as they were


# -- a key store that does not answer -----------------------------------------------------------------
class Silent(MemoryKeyStore):
    """A key store that stops answering, as a locked login Keychain or a timed-out call does."""

    down = False

    def get(self, name):
        if self.down:
            raise KeyStoreUnavailable("the operating system key store is not available")
        return super().get(name)

    def set(self, name, value):
        if self.down:
            raise KeyStoreUnavailable("the operating system key store is not available")
        super().set(name, value)


def test_d52_a_key_store_that_does_not_answer_is_named_and_the_status_still_works(tmp_path):
    store = Silent()
    vault = DesktopVault(tmp_path / "vault.db", store)
    passphrase = vault.setup(PIN, 30)
    vault.close()
    store.down = True
    assert vault.state() is VaultState.LOCKED
    assert vault.wait_seconds() is None and vault.recovery_needed() is False    # never raises
    assert code(vault.unlock, PIN) == "key_store_unavailable"
    assert code(vault.sign_in, PASSWORD) == "key_store_unavailable"
    assert code(vault.check_pin, PIN) == "key_store_unavailable"
    assert code(vault.recover, passphrase, NEW_PIN) == "key_store_unavailable"
    store.down = False
    vault.unlock(PIN)                                            # nothing was changed meanwhile
    vault.lock()

    fresh = Silent()
    fresh.down = True
    new = DesktopVault(tmp_path / "new" / "vault.db", fresh)
    assert code(new.setup, PIN, 30) == "key_store_unavailable"
    assert new.state() is VaultState.NOT_SET_UP and not (tmp_path / "new" / "vault.db.recovery").exists()


# -- setting up again ---------------------------------------------------------------------------------
def test_d52_a_recovery_record_left_without_its_vault_does_not_block_setup(tmp_path):
    """The vault file was deleted by hand and its recovery record left: the set-up screen showed, and
    set-up answered "already set up"."""
    store = MemoryKeyStore()
    first = DesktopVault(tmp_path / "vault.db", store)
    old_passphrase = first.setup(PIN, 30)
    first.lock()
    (tmp_path / "vault.db").unlink()

    again = DesktopVault(tmp_path / "vault.db", store)
    assert again.state() is VaultState.NOT_SET_UP
    assert code(again.setup, "123", 30) == "invalid_pin"         # a refused set-up removes nothing
    assert (tmp_path / "vault.db.recovery").exists()
    passphrase = again.setup(NEW_PIN, 30)
    assert again.state() is VaultState.UNLOCKED and passphrase != old_passphrase
    again.lock()
    assert code(again.recover, old_passphrase, PIN) == "recovery_failed"
    again.recover(passphrase, PIN)
    again.lock()


def test_d52_wrong_tries_on_a_deleted_vault_do_not_count_against_the_new_one(tmp_path):
    store = MemoryKeyStore()
    lost = DesktopVault(tmp_path / "vault.db", store)
    lost.setup(PIN, 30)
    lost.lock()
    moved = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())     # no key here, as on a tester's Mac
    for _ in range(3):
        assert code(moved.recover, WRONG_PASSPHRASE, NEW_PIN) == "recovery_failed"
    keyless = moved._store
    for name in ("vault.db", "vault.db.recovery"):                    # starting again by hand
        (tmp_path / name).unlink()

    again = DesktopVault(tmp_path / "vault.db", keyless)
    again.setup(NEW_PIN, 30)
    again.lock()
    for _ in range(4):                                                # four wrong tries, not one, before the wait
        assert code(again.recover, WRONG_PASSPHRASE, PIN) == "recovery_failed"
    assert code(again.recover, WRONG_PASSPHRASE, PIN) == "recovery_locked"


def test_d52_what_a_crash_left_beside_a_deleted_vault_is_cleared_before_a_new_one_is_made(tmp_path):
    """Starting again by hand deletes the vault file; a rollback journal of the old file left beside
    it would otherwise be played into the new one."""
    for suffix in ("-journal", "-wal", "-shm"):
        (tmp_path / f"vault.db{suffix}").write_bytes(b"\xd9\xd5\x05\xf9 left by another vault " * 64)
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    assert vault.state() is VaultState.NOT_SET_UP
    vault.setup(PIN, 30)
    token = vault.token_for("PATIENT", "Maria Gonzalez", "j1")
    vault.lock()
    assert not any((tmp_path / f"vault.db{suffix}").exists() for suffix in ("-wal", "-shm"))
    vault.unlock(PIN)
    assert vault.restore(token)[0] == "Maria Gonzalez"
    vault.lock()


def test_d52_setup_is_still_refused_while_a_vault_is_there(tmp_path):
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    vault.setup(PIN, 30)
    vault.lock()
    assert code(vault.setup, NEW_PIN, 30) == "vault_exists"
    assert code(DesktopVault(tmp_path / "vault.db", MemoryKeyStore()).setup, NEW_PIN, 30) == "vault_exists"


# -- two running copies -------------------------------------------------------------------------------
def test_d52_a_password_changed_in_one_running_copy_is_the_password_in_the_other(tmp_path, command):
    one = DesktopVault(tmp_path / "vault.db", MacKeychainStore(command, legacy=None))
    one.setup(PIN, 30)
    two = DesktopVault(tmp_path / "vault.db", MacKeychainStore(command, legacy=None))
    two.sign_in(PASSWORD)
    two.close()

    one.change_password(PASSWORD, NEW_PASSWORD)
    one.close()
    assert code(two.sign_in, PASSWORD) == "wrong_password"       # before: the old one, from the copy in memory
    two.sign_in(NEW_PASSWORD)
    two.close()
    one.sign_in(NEW_PASSWORD)                                    # and the wrong try in `two` undid nothing
    one.close()


def test_d52_no_error_or_repr_carries_a_secret(earlier, command):
    path, _, passphrase, _ = earlier
    vault = DesktopVault(path, MacKeychainStore(command, legacy=Refuses()))
    for call, args in ((vault.unlock, (PIN,)), (vault.recover, (WRONG_PASSPHRASE, NEW_PIN))):
        with pytest.raises(VaultError) as err:
            call(*args)
        for secret in (PIN, NEW_PIN, passphrase, WRONG_PASSPHRASE):
            assert secret not in str(err.value) and secret not in repr(vault)
