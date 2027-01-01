"""F-38: set-up is all or nothing. Wherever it is cut off, the next set-up works, and a vault that somebody can have used is
never taken for the rest of one. Invented people only."""

import os
import shutil

import pytest

from contracts import VaultError, VaultState
from deid.vault import store as store_module
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore, VaultKeys, hash_pin, new_recovery_passphrase, wrap_key
from deid.vault.store import SqlCipherVault, write_recovery

PIN, NEW_PIN = "135790", "246802"


@pytest.fixture()
def moments(tmp_path, monkeypatch):
    """What is on the computer at every moment of a set-up at which the app could be killed: [(folder, key-store entries)]."""
    place, taken = tmp_path / "now", []

    def look():
        copy = tmp_path / f"moment-{len(taken)}"
        shutil.copytree(place, copy) if place.exists() else copy.mkdir()
        taken.append((copy, store.dump()))

    def around(real):
        def step(*args, **kw):
            look()
            out = real(*args, **kw)
            look()
            return out
        return step

    class Watched(MemoryKeyStore):
        set = around(MemoryKeyStore.set)
        delete = around(MemoryKeyStore.delete)

    store = Watched()
    for where, name in ((os, "replace"), (os, "fsync"), (store_module, "write_recovery")):
        monkeypatch.setattr(where, name, around(getattr(where, name)))
    monkeypatch.setattr(SqlCipherVault, "_set_meta", around(SqlCipherVault._set_meta))
    DesktopVault(place / "vault.db", store).setup(PIN, 30)
    monkeypatch.undo()
    return taken


def _key_store(entries: dict) -> MemoryKeyStore:
    store = MemoryKeyStore()
    for name, value in entries.items():
        store.set(name, value)
    return store


def test_f38_a_set_up_cut_off_at_any_moment_can_be_done_again(moments):
    done = 0
    for folder, entries in moments:
        vault = DesktopVault(folder / "vault.db", _key_store(entries))
        if vault.state() is VaultState.LOCKED:                               # it was finished: the PIN opens it
            vault.unlock(PIN)
            done += 1
            continue
        passphrase = vault.setup(NEW_PIN, 60)
        token = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
        vault.lock()
        vault.recover(passphrase, PIN)
        assert vault.restore(token)[1] == 1 and vault.retention_days() == 60
        assert sorted(p.name for p in folder.iterdir()) == ["vault.db", "vault.db.recovery"]
    assert len(moments) > 12 and 0 < done < len(moments) / 2


@pytest.fixture()
def begun(tmp_path):
    """What versions up to 1.7.1 left when they were killed before the PIN was kept: the file and its key."""
    store, key = MemoryKeyStore(), b"k" * 32
    VaultKeys(store).install_vault_key(key)
    SqlCipherVault.create(tmp_path / "vault.db", key, 30).close()
    return tmp_path / "vault.db", store, key


@pytest.mark.parametrize("record", [False, True])
def test_f38_what_an_earlier_version_left_does_not_block_the_computer_for_good(begun, record):
    path, store, key = begun
    if record:
        write_recovery(path, wrap_key(key, new_recovery_passphrase()))
    vault = DesktopVault(path, store)
    assert vault.state() is VaultState.NOT_SET_UP and not vault.recovery_needed()
    passphrase = vault.setup(PIN, 365)
    vault.lock()
    vault.unlock(PIN)
    vault.lock()
    vault.recover(passphrase, NEW_PIN)


def test_f38_a_half_written_file_of_an_earlier_version_is_cleared_too(begun):
    path, store, key = begun
    with SqlCipherVault.open(path, key) as db:
        for table in ("tokens", "remembered", "meta"):
            db._db.execute(f"DROP TABLE {table}")
    assert DesktopVault(path, store).setup(PIN, 30)


def _a_name(db, store):
    db.token_for("PATIENT", "Lucia Haddad", "doc-1")


def _a_word(db, store):
    db.set_word_lists({"always": [], "never": ["Hope"]})


def _opened_once(db, store):
    db.purge()


def _another_key(db, store):
    VaultKeys(store).install_vault_key(b"x" * 32)


def _no_key(db, store):
    store.delete("vault-key")


def _a_pin(db, store):
    store.set("pin-hash", hash_pin(PIN))


def _a_password(db, store):
    VaultKeys(store).keep(b"k" * 32, PASSWORD)


@pytest.mark.parametrize("sign_of_use", [_a_name, _a_word, _opened_once, _another_key, _no_key, _a_pin, _a_password])
def test_f38_a_vault_that_anybody_can_have_used_is_never_cleared(begun, sign_of_use):
    path, store, key = begun
    write_recovery(path, wrap_key(key, passphrase := new_recovery_passphrase()))
    with SqlCipherVault.open(path, key) as db:
        sign_of_use(db, store)
    before = path.read_bytes()
    vault = DesktopVault(path, store)
    assert vault.state() is VaultState.LOCKED
    with pytest.raises(VaultError, match="vault_exists"):
        vault.setup(NEW_PIN, 30)
    assert path.read_bytes() == before
    vault.recover(passphrase, NEW_PIN)


def test_f38_a_damaged_vault_without_its_pin_is_not_cleared(begun):
    path, store, key = begun
    with SqlCipherVault.open(path, key) as db:
        _a_name(db, store)
    path.write_bytes(path.read_bytes()[:3 * 4096])
    vault = DesktopVault(path, store)
    assert vault.state() is VaultState.LOCKED
    with pytest.raises(VaultError, match="vault_exists"):
        vault.setup(PIN, 30)


def test_f38_a_set_up_that_cannot_give_the_file_its_name_leaves_nothing(tmp_path, monkeypatch):
    """Windows gives no new name to a file that a virus scanner has open."""
    vault, replace = DesktopVault(tmp_path / "vault.db", MemoryKeyStore()), os.replace

    def held(source, target, **kw):
        if str(target).endswith("vault.db"):
            raise PermissionError("in use")
        replace(source, target, **kw)

    monkeypatch.setattr(os, "replace", held)
    with pytest.raises(VaultError, match="key_store_unavailable"):
        vault.setup(PIN, 30)
    assert vault.state() is VaultState.NOT_SET_UP and not list(tmp_path.iterdir()) and not vault._store.dump()
    monkeypatch.undo()
    assert vault.setup(PIN, 30)
