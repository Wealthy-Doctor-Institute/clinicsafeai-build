"""Vault key, PIN and recovery key (R7.3, R7.5, SEC-4, spec 9.4). Synthetic data only.

The OS key store is never touched: tests use MemoryKeyStore.
"""

import json
from datetime import datetime, timedelta, timezone

import pytest

from deid.vault import (
    KeyStoreUnavailable, MemoryKeyStore, PinLocked, RecoveryFailed, SqlCipherVault, VaultKeys, VaultLocked,
    create_vault, open_vault, recover_vault,
)
from deid.vault import keys as keys_module
from deid.vault.keys import KeyringKeyStore, new_recovery_passphrase, unwrap_key, wrap_key

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
PIN = "738291"


@pytest.fixture()
def store():
    return MemoryKeyStore()


@pytest.fixture()
def path(tmp_path):
    return tmp_path / "clinic.vault"


def test_sec_4_vault_key_is_256_random_bits_and_lives_in_the_key_store(store):
    keys = VaultKeys(store)
    assert keys.vault_key() is None
    key = keys.create_vault_key()
    assert len(key) == 32 and keys.vault_key() == key
    assert VaultKeys(MemoryKeyStore()).create_vault_key() != key
    with pytest.raises(RuntimeError):
        keys.create_vault_key()                               # never silently replaces a key that opens a vault


def test_r7_3_pin_is_checked_with_argon2id_and_never_stored(store):
    keys = VaultKeys(store)
    with pytest.raises(VaultLocked):
        keys.check_pin(PIN, now=NOW)                          # no PIN set: nothing opens
    keys.set_pin(PIN)
    assert keys.check_pin(PIN, now=NOW) is True and keys.check_pin("738292", now=NOW) is False
    stored = json.dumps(store.dump())
    assert PIN not in stored and "$argon2id$" in stored
    for weak in ("", "12345", None, 123456, "1" * 129):
        with pytest.raises(ValueError):
            keys.set_pin(weak)


def test_r7_3_five_wrong_pins_lock_for_five_minutes_even_after_a_restart(store):
    keys = VaultKeys(store)
    keys.set_pin(PIN)
    for attempt in range(4):
        assert keys.check_pin("000000", now=NOW + timedelta(seconds=attempt)) is False
    with pytest.raises(PinLocked):                            # the fifth wrong PIN says so at once (QA-029)
        keys.check_pin("000000", now=NOW + timedelta(seconds=4))
    assert keys.pin_locked_until(now=NOW + timedelta(seconds=10)) == NOW + timedelta(seconds=4) + timedelta(minutes=5)
    assert keys.pin_locked_until(now=NOW + timedelta(minutes=6)) is None
    for later in (timedelta(seconds=10), timedelta(minutes=4, seconds=59)):
        with pytest.raises(PinLocked) as caught:
            VaultKeys(store).check_pin(PIN, now=NOW + later)  # a new object: the lock is kept in the key store
        assert caught.value.until == NOW + timedelta(seconds=4) + timedelta(minutes=5)
    assert keys.check_pin(PIN, now=NOW + timedelta(minutes=5, seconds=5)) is True
    for attempt in range(4):                                  # the count starts again after a correct PIN
        assert keys.check_pin("000000", now=NOW + timedelta(minutes=6)) is False
    assert keys.check_pin(PIN, now=NOW + timedelta(minutes=6)) is True


def test_r7_5_recovery_passphrase_wraps_and_unwraps_the_vault_key():
    key = bytes(range(32))
    passphrase = new_recovery_passphrase()
    assert len(passphrase.replace("-", "")) == 32 and passphrase != new_recovery_passphrase()
    record = wrap_key(key, passphrase)
    saved = json.dumps(record)
    assert key.hex() not in saved and passphrase not in saved and passphrase.replace("-", "") not in saved
    assert unwrap_key(record, passphrase) == key
    assert unwrap_key(json.loads(saved), passphrase.lower().replace("-", " ")) == key   # typed by hand
    for wrong in (new_recovery_passphrase(), "", passphrase[:-1] + ("0" if passphrase[-1] != "0" else "1")):
        with pytest.raises(RecoveryFailed):
            unwrap_key(record, wrong)
    tampered = dict(record, wrapped=record["wrapped"][:-4] + "AAA=")
    with pytest.raises(RecoveryFailed):
        unwrap_key(tampered, passphrase)


def test_m3_setup_open_and_restore_flow(store, path):
    with pytest.raises(ValueError):
        create_vault(path, store, PIN, retention_days=None)   # D-8: the clinic must choose
    vault, passphrase = create_vault(path, store, PIN, retention_days=30)
    token = vault.token_for("PATIENT", "Maria Gonzalez", "doc-1")
    vault.close()
    assert sorted(p.name for p in path.parent.iterdir()) == ["clinic.vault", "clinic.vault.recovery"]
    recovery_file = path.with_name("clinic.vault.recovery").read_text()
    assert passphrase not in recovery_file and "Maria" not in recovery_file
    with pytest.raises(FileExistsError):
        create_vault(path, store, PIN, retention_days=30)

    assert open_vault(path, store, "000000", now=NOW) is None                # wrong PIN: nothing opens
    with open_vault(path, store, PIN, now=NOW) as vault:
        assert vault.restore(token)[0] == "Maria Gonzalez"


def test_m3_failed_setup_leaves_no_vault_file_and_no_key(store, path, monkeypatch):
    import deid.vault.store as store_module

    def fail(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(store_module, "wrap_key", fail)
    with pytest.raises(OSError):
        create_vault(path, store, PIN, retention_days=30)
    assert list(path.parent.iterdir()) == [] and store.dump() == {}


def test_r7_3_locked_out_pin_does_not_open_the_vault(store, path):
    create_vault(path, store, PIN, retention_days=30)[0].close()
    for _ in range(4):
        assert open_vault(path, store, "000000", now=NOW) is None
    with pytest.raises(PinLocked):
        open_vault(path, store, "000000", now=NOW)
    with pytest.raises(PinLocked):
        open_vault(path, store, PIN, now=NOW + timedelta(minutes=1))


def test_r7_5_recovery_restores_access_when_the_key_store_entry_is_lost(store, path):
    vault, passphrase = create_vault(path, store, PIN, retention_days=30)
    token = vault.token_for("MRN", "4482913", "doc-1")
    vault.close()
    empty = MemoryKeyStore()                                  # a new computer profile: no key, no PIN
    with pytest.raises(VaultLocked):
        open_vault(path, empty, PIN, now=NOW)
    with pytest.raises(RecoveryFailed):
        recover_vault(path, empty, "0000-0000-0000-0000-0000-0000-0000-0000", "112233")
    assert empty.dump() == {}
    with recover_vault(path, empty, passphrase, "112233") as vault:
        assert vault.restore(token)[0] == "4482913"
    assert open_vault(path, empty, PIN, now=NOW) is None      # the old PIN no longer works
    with open_vault(path, empty, "112233", now=NOW) as vault:
        assert isinstance(vault, SqlCipherVault)


def test_sec_4_only_the_operating_system_key_stores_are_accepted(monkeypatch):
    class PlaintextKeyring:
        """Stands for a file-based or null backend."""

    monkeypatch.setattr(keys_module.keyring, "get_keyring", lambda: PlaintextKeyring())
    with pytest.raises(KeyStoreUnavailable):
        KeyringKeyStore()


def test_sec_3_key_objects_do_not_print_secrets(store):
    keys = VaultKeys(store)
    key = keys.create_vault_key()
    keys.set_pin(PIN)
    for shown in (repr(keys), str(keys), repr(store), str(store)):
        assert key.hex() not in shown and PIN not in shown and "argon2" not in shown
