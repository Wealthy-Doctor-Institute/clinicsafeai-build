"""A vault that cannot be opened at this moment is no lost key (R7.5, D-52). Found with a full disk on the first start after
an update from 1.3.1: the PIN was answered with "this computer does not have the key" and the right recovery passphrase with
"did not work", which is where the guide says to delete the saved names and start again. Invented people only."""

import json

import pytest
from sqlcipher3 import dbapi2 as sqlcipher

from app.engine.problems import is_disk_full
from contracts import VaultError
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore
from deid.vault.store import SqlCipherVault

PIN = "135790"


@pytest.fixture()
def saved(tmp_path):
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    passphrase = vault.setup(PIN, 365)
    code = vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    vault.lock()
    return vault, passphrase, code


@pytest.fixture()
def held(saved):
    """Another program holds the file: a backup, a scan for viruses."""
    vault = saved[0]
    other = sqlcipher.connect(str(vault._path), isolation_level=None)
    other.execute(f"PRAGMA key = \"x'{vault._keys.key_for(PASSWORD).hex()}'\"")
    other.execute("BEGIN EXCLUSIVE")
    yield other
    other.close()


@pytest.fixture()
def full(saved, monkeypatch):
    """An older vault on a full disk: it cannot be brought up to date."""
    vault = saved[0]
    vault.unlock(PIN)
    vault._db._set_meta("schema_version", "2")
    vault.lock()

    def refuse(self, version):
        raise sqlcipher.OperationalError("database or disk is full")

    monkeypatch.setattr(SqlCipherVault, "_upgrade", refuse)
    yield
    monkeypatch.undo()


def test_d52_a_file_another_program_holds_asks_for_another_try(saved, held):
    vault, passphrase, code = saved
    with pytest.raises(VaultError) as unlock:
        vault.unlock(PIN)
    with pytest.raises(VaultError) as recover:
        vault.recover(passphrase, "246802")
    assert (unlock.value.code, recover.value.code) == ("key_store_unavailable", "key_store_unavailable")
    held.close()
    vault.unlock(PIN)                                                          # the PIN is still the old one
    assert vault.restore(code)[1] == 1


def test_d65_a_full_disk_is_told_and_not_taken_for_a_lost_key(saved, full, monkeypatch):
    vault, passphrase, code = saved
    for _ in range(6):                                                         # no wrong tries either: no wait begins
        with pytest.raises(Exception) as told:
            vault.recover(passphrase, "246802")
        assert is_disk_full(told.value) and not isinstance(told.value, VaultError)
    with pytest.raises(Exception) as told:
        vault.unlock(PIN)
    assert is_disk_full(told.value) and not isinstance(told.value, VaultError)
    monkeypatch.undo()
    vault.unlock(PIN)
    assert vault.restore(code)[1] == 1


def test_d52_another_vaults_key_is_still_a_matter_for_the_passphrase(saved):
    vault, passphrase, code = saved
    vault.close()
    vault._keys.keep(b"x" * 32, PASSWORD)
    with pytest.raises(VaultError, match="recovery_needed"):
        vault.unlock(PIN)
    vault.recover(passphrase, PIN)
    assert vault.restore(code)[1] == 1


def test_r1_3_the_server_says_why_it_cannot_open_its_names(tmp_path, monkeypatch):
    from app.engine.clinic import start
    from app.engine.clinic.server import ServerFiles
    from app.engine.desktop import StartError
    from deid.vault.clinic import open_clinic_vault

    files, store = ServerFiles(tmp_path, tmp_path / "vault.db"), MemoryKeyStore()
    open_clinic_vault(files.vault, store).close()
    key = bytes.fromhex(store.get("clinic-vault-key"))
    other = sqlcipher.connect(str(files.vault), isolation_level=None)
    other.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
    other.execute("BEGIN EXCLUSIVE")
    with pytest.raises(StartError) as told:
        start._vault(files, store)
    other.close()
    assert "holds no key" not in told.value.message and "another program" in told.value.message and told.value.code == 10
    start._vault(files, store).close()
    assert json.loads(json.dumps(told.value.message))
