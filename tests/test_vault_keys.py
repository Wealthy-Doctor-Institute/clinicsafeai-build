"""Vault key, PIN and recovery key (R7.3, R7.5, SEC-4, spec 9.4). Synthetic data only.

The OS key store is never touched: tests use MemoryKeyStore.
"""

import json
from datetime import datetime, timedelta, timezone

import pytest

from deid.vault import (
    KeyStoreUnavailable, MemoryKeyStore, PinLocked, RecoveryFailed, SqlCipherVault, VaultKeys, VaultLocked,
    create_vault, recover_vault,
)
from deid.vault import keys as keys_module
from deid.vault.keys import KeyringKeyStore, hash_pin, new_recovery_passphrase, pin_matches, unwrap_key, wrap_key

from .support.vaults import NEW_PASSWORD, PASSWORD

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
PIN = "738291"


@pytest.fixture()
def store():
    return MemoryKeyStore()


@pytest.fixture()
def path(tmp_path):
    return tmp_path / "clinic.vault"


KEY = bytes(range(32))


def test_sec_4_the_vault_key_is_in_the_key_store_wrapped_only(store):
    keys = VaultKeys(store)
    assert keys.way_in() is None
    with pytest.raises(VaultLocked):
        keys.key_for(PASSWORD, now=NOW)                       # no password set: nothing opens
    keys.keep(KEY, PASSWORD)
    assert keys.way_in() == "password" and keys.key_for(PASSWORD, now=NOW) == KEY
    assert keys.key_for(NEW_PASSWORD, now=NOW) is None
    stored = json.dumps(store.dump())
    assert KEY.hex() not in stored and PASSWORD not in stored
    record = json.loads(store.get("sign-in"))
    wrapped = wrap_key(KEY, new_recovery_passphrase())
    assert all(record[name] >= wrapped[name] for name in ("time_cost", "memory_cost", "parallelism"))
    assert len(store.get("sign-in")) * 2 <= 2560              # what Windows Credential Manager holds of one entry, in UTF-16
    assert record["memory_cost"] >= 65536 and len(bytes.fromhex(record["device"])) == 32


def test_f08_the_same_password_gives_another_entry_on_each_computer(store):
    other = MemoryKeyStore()
    for each in (store, other):
        VaultKeys(each).keep(KEY, PASSWORD)
    one, two = json.loads(store.get("sign-in")), json.loads(other.get("sign-in"))
    assert all(one[name] != two[name] for name in ("salt", "device", "wrapped"))
    other.set("sign-in", json.dumps({**two, "device": one["device"]}))
    assert VaultKeys(other).key_for(PASSWORD, now=NOW) is None           # without what this computer alone holds


def test_r7_3_pin_is_hashed_with_argon2id():
    hashed = hash_pin(PIN)
    assert hashed.startswith("$argon2id$") and PIN not in hashed and hashed != hash_pin(PIN)
    assert pin_matches(hashed, PIN) and not any(pin_matches(hashed, other) for other in ("738292", "", None, 738291))
    assert not pin_matches("no hash", PIN)
    for weak in ("", "12345", None, 123456, "1" * 129):
        with pytest.raises(ValueError):
            hash_pin(weak)


def test_r7_3_five_wrong_passwords_lock_for_five_minutes_even_after_a_restart(store):
    keys = VaultKeys(store)
    keys.keep(KEY, PASSWORD)
    for attempt in range(4):
        assert keys.key_for("wrong", now=NOW + timedelta(seconds=attempt)) is None
    with pytest.raises(PinLocked):                            # the fifth wrong one says so at once (QA-029)
        keys.key_for("wrong", now=NOW + timedelta(seconds=4))
    assert keys.locked_until(now=NOW + timedelta(seconds=10)) == NOW + timedelta(seconds=4) + timedelta(minutes=5)
    assert keys.locked_until(now=NOW + timedelta(minutes=6)) is None
    for later in (timedelta(seconds=10), timedelta(minutes=4, seconds=59)):
        with pytest.raises(PinLocked) as caught:
            VaultKeys(store).key_for(PASSWORD, now=NOW + later)      # a new object: the lock is kept in the key store
        assert caught.value.until == NOW + timedelta(seconds=4) + timedelta(minutes=5)
    assert keys.key_for(PASSWORD, now=NOW + timedelta(minutes=5, seconds=5)) == KEY
    for attempt in range(4):                                  # the count starts again after a correct one
        assert keys.key_for("wrong", now=NOW + timedelta(minutes=6)) is None
    assert keys.key_for(PASSWORD, now=NOW + timedelta(minutes=6)) == KEY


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
        create_vault(path, store, PASSWORD, PIN, retention_days=None)   # D-8: the clinic must choose
    vault, key, passphrase = create_vault(path, store, PASSWORD, PIN, retention_days=30)
    token = vault.token_for("PATIENT", "Maria Gonzalez", "doc-1")
    vault.close()
    assert sorted(p.name for p in path.parent.iterdir()) == ["clinic.vault", "clinic.vault.recovery"]
    recovery_file = path.with_name("clinic.vault.recovery").read_text()
    assert passphrase not in recovery_file and "Maria" not in recovery_file
    with pytest.raises(FileExistsError):
        create_vault(path, store, PASSWORD, PIN, retention_days=30)

    assert VaultKeys(store).key_for(PASSWORD, now=NOW) == key
    with SqlCipherVault.open(path, key) as vault:
        assert vault.restore(token)[0] == "Maria Gonzalez" and pin_matches(vault.pin_hash(), PIN)


def test_m3_failed_setup_leaves_no_vault_file_and_no_key(store, path, monkeypatch):
    import deid.vault.store as store_module

    def fail(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(store_module, "wrap_key", fail)
    with pytest.raises(OSError):
        create_vault(path, store, PASSWORD, PIN, retention_days=30)
    assert list(path.parent.iterdir()) == [] and store.dump() == {}


def test_r7_5_recovery_restores_access_when_the_key_store_entry_is_lost(store, path):
    vault, key, passphrase = create_vault(path, store, PASSWORD, PIN, retention_days=30)
    token = vault.token_for("MRN", "4482913", "doc-1")
    vault.close()
    empty = MemoryKeyStore()                                  # a new computer profile: nothing of the key
    with pytest.raises(VaultLocked):
        VaultKeys(empty).key_for(PASSWORD, now=NOW)
    with pytest.raises(RecoveryFailed):
        recover_vault(path, empty, "0000-0000-0000-0000-0000-0000-0000-0000", NEW_PASSWORD, "112233")
    assert empty.dump() == {}
    vault, same = recover_vault(path, empty, passphrase, NEW_PASSWORD, "112233")
    with vault:
        assert vault.restore(token)[0] == "4482913" and same == key and pin_matches(vault.pin_hash(), "112233")
    assert VaultKeys(empty).key_for(PASSWORD, now=NOW) is None                # the old password no longer works
    assert VaultKeys(empty).key_for(NEW_PASSWORD, now=NOW) == key


def test_sec_4_only_the_operating_system_key_stores_are_accepted(monkeypatch):
    class PlaintextKeyring:
        """Stands for a file-based or null backend."""

    monkeypatch.setattr(keys_module.keyring, "get_keyring", lambda: PlaintextKeyring())
    with pytest.raises(KeyStoreUnavailable):
        KeyringKeyStore()


def test_sec_3_key_objects_do_not_print_secrets(store):
    keys = VaultKeys(store)
    keys.keep(KEY, PASSWORD)
    for shown in (repr(keys), str(keys), repr(store), str(store)):
        assert KEY.hex() not in shown and PASSWORD not in shown and "argon2" not in shown
