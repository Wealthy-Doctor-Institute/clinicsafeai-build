"""F-36: a file of saved names that does not open is called what it is. A wrong key is named only when nothing shows that the
key is right, and a right recovery passphrase is never counted as a wrong one. Invented people only."""

import json
import os
import random
import shutil
from datetime import datetime, timedelta, timezone

import pytest
from sqlcipher3 import dbapi2 as sqlcipher

from app.engine.problems import is_disk_full, unexpected
from contracts import VaultError
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore
from deid.vault.store import SqlCipherVault, VaultDamaged, VaultKeyError, VaultOutOfReach

PIN, NEW_PIN, PAGE = "135790", "246802", 4096
WRONG_PASSPHRASE = "0000-0000-0000-0000-0000-0000-0000-0000"


def code(action, *args) -> str:
    with pytest.raises(VaultError) as err:
        action(*args)
    return err.value.code


@pytest.fixture()
def saved(tmp_path):
    """A locked vault with a patient and 150 record numbers: (vault, its path, its passphrase, the patient's code)."""
    vault = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    passphrase = vault.setup(PIN, 365)
    with vault.batch():
        token = vault.token_for("PATIENT", "Lucia Haddad", "doc-0")
        for n in range(150):
            vault.token_for("MRN", str(4000000 + n), f"doc-{n}")
    vault.lock()
    return vault, tmp_path / "vault.db", passphrase, token


def _cut(data: bytes, rng) -> bytes:
    return data[:rng.randrange(0, len(data) - PAGE)]


def _first_page(data: bytes, rng) -> bytes:
    at = rng.randrange(16, PAGE)
    return data[:at] + bytes([data[at] ^ 0xFF]) + data[at + 1:]


def _cut_at_a_page(data: bytes, rng) -> bytes:
    return data[:PAGE * rng.randrange(1, len(data) // PAGE)]


def _empty(data: bytes, rng) -> bytes:
    return b""


@pytest.mark.parametrize("harm", [_cut, _first_page, _cut_at_a_page, _empty])
@pytest.mark.parametrize("seed", range(4))
def test_f36_a_damaged_file_is_called_damaged_and_costs_no_try(saved, harm, seed):
    vault, path, passphrase, token = saved
    whole = path.read_bytes()
    path.write_bytes(harm(whole, random.Random(seed)))
    for _ in range(6):                                                       # as many as would start a wait
        assert code(vault.unlock, PIN) == "vault_damaged"
        assert code(vault.recover, passphrase, NEW_PIN) == "vault_damaged"
    assert vault._store.get("recovery-attempts") is None and vault.wait_seconds() is None
    path.write_bytes(whole)                                                  # a copy put back
    vault.unlock(PIN)                                                        # the PIN is as it was
    assert vault.restore(token)[:2] == ("Lucia Haddad", 1)


def test_f36_a_file_written_over_is_damaged_once_the_passphrase_has_proved_the_key(saved):
    vault, path, passphrase, _ = saved
    path.write_bytes(random.Random(7).randbytes(path.stat().st_size))
    assert code(vault.recover, WRONG_PASSPHRASE, NEW_PIN) == "recovery_failed"           # a wrong one is a wrong one
    for _ in range(6):
        assert code(vault.recover, passphrase, NEW_PIN) == "vault_damaged"
    assert json.loads(vault._store.get("recovery-attempts"))["failed"] == 1


@pytest.mark.parametrize("record", [None, "", "{}", "[1]", "\x00" * 300])
def test_f36_a_recovery_record_that_holds_nothing_blames_no_passphrase(saved, record):
    vault, path, passphrase, token = saved
    beside = path.with_name("vault.db.recovery")
    beside.unlink() if record is None else beside.write_text(record)
    for _ in range(6):
        assert code(vault.recover, passphrase, NEW_PIN) == "vault_damaged"
    vault.unlock(PIN)                                                        # the PIN goes on working
    assert vault.restore(token)[1] == 1


def test_f36_another_vaults_key_is_still_a_matter_for_the_passphrase(saved, tmp_path):
    vault, path, passphrase, token = saved
    other = DesktopVault(tmp_path / "b" / "vault.db", MemoryKeyStore())
    other.setup(PIN, 30)
    other.lock()
    for key in (b"x" * 32, other._keys.key_for(PASSWORD)):
        vault.close()
        vault._keys.keep(key, PASSWORD)
        assert code(vault.unlock, PIN) == "recovery_needed"
        with pytest.raises(VaultKeyError) as told:
            SqlCipherVault.open(path, key)
        assert not isinstance(told.value, VaultDamaged) and key.hex() not in repr(told.value)
    vault.recover(passphrase, PIN)
    assert vault.restore(token)[1] == 1


def test_f36_a_damaged_part_met_later_is_told_too(saved):
    """The first pages can be whole and the names behind them not: the app says so, and not that a file could not be checked."""
    vault, path, _, _ = saved
    whole, told = path.read_bytes(), set()
    for page in range(1, len(whole) // PAGE):
        path.write_bytes(whole[:page * PAGE] + os.urandom(PAGE) + whole[(page + 1) * PAGE:])
        try:
            vault.unlock(PIN)
            vault.codes()
            vault.purge_if_due(datetime.now(timezone.utc) + timedelta(days=2))
        except VaultError as exc:
            told.add(exc.code)
        except Exception as exc:
            told.add(unexpected(exc).code)
        vault.lock()
    assert told == {"vault_damaged"}
    assert unexpected(ValueError("file is not a database")).code == "internal_error"


# -- bringing a file up to date ---------------------------------------------------------------------------
@pytest.fixture()
def older(saved):
    """The same vault as version 3 wrote it, and its content."""
    vault, path, passphrase, token = saved
    with SqlCipherVault.open(path, vault._keys.key_for(PASSWORD)) as db:
        for statement in ("DROP INDEX tokens_person", "ALTER TABLE tokens DROP COLUMN person_id", "DROP TABLE persons",
                          "DROP TABLE person_names", "UPDATE meta SET value = '3' WHERE name = 'schema_version'"):
            db._db.execute(statement)
    return vault, path, passphrase, token


def _content(path, key) -> dict:
    """Every row of every table, read without the app: nothing is brought up to date by it."""
    db = sqlcipher.connect(str(path))
    try:
        db.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {t: sorted(map(repr, db.execute(f"SELECT * FROM {t}").fetchall())) for t in tables}
    finally:
        db.close()


@pytest.mark.parametrize("error", [sqlcipher.OperationalError("database or disk is full"), sqlcipher.OperationalError("locked"),
                                   sqlcipher.IntegrityError("no"), ValueError("no")])
def test_f36_an_update_that_fails_leaves_the_file_as_it_was(older, monkeypatch, error):
    vault, path, passphrase, token = older
    key, before = vault._keys.key_for(PASSWORD), _content(path, vault._keys.key_for(PASSWORD))
    upgrade = SqlCipherVault._upgrade

    def fail_at_the_end(self, version):
        upgrade(self, version)
        raise error

    monkeypatch.setattr(SqlCipherVault, "_upgrade", fail_at_the_end)
    for action in ((vault.unlock, PIN), (vault.recover, passphrase, NEW_PIN)):
        with pytest.raises(Exception) as told:
            action[0](*action[1:])
        assert getattr(told.value, "code", "") not in ("recovery_needed", "recovery_failed", "wrong_pin")
        assert is_disk_full(told.value) == ("full" in str(error))
    assert before["meta"] and _content(path, key) == before
    monkeypatch.undo()
    vault.unlock(PIN)
    assert vault.restore(token)[1] == 1


def test_f36_a_copy_is_kept_until_the_updated_file_has_opened_once_more(older):
    vault, path, _, token = older
    key, before = vault._keys.key_for(PASSWORD), _content(path, vault._keys.key_for(PASSWORD))
    copy = path.with_name("vault.db.before-update")
    vault.unlock(PIN)
    assert _content(copy, key) == before                                     # as the earlier version wrote it
    assert b"SQLite format" not in copy.read_bytes() and b"Haddad" not in copy.read_bytes()
    if os.name == "posix":
        assert copy.stat().st_mode & 0o777 == 0o600
    with pytest.raises(VaultKeyError):
        SqlCipherVault.open(copy, b"y" * 32)
    vault.lock()
    shutil.copy(copy, path.with_name("kept"))
    vault.unlock(PIN)
    assert not copy.exists() and vault.restore(token)[1] == 1
    vault.lock()
    shutil.move(path.with_name("kept"), path)                                # and it can be put back
    vault.unlock(PIN)
    assert vault.restore(token)[1] == 1


def test_f36_no_room_for_the_copy_changes_nothing_and_is_told(older, monkeypatch):
    vault, path, _, _ = older
    before = path.read_bytes()

    def full(self, target):
        target.write_bytes(b"half")
        raise sqlcipher.OperationalError("database or disk is full")

    monkeypatch.setattr(SqlCipherVault, "copy_to", full)
    with pytest.raises(VaultOutOfReach) as told:
        vault.unlock(PIN)
    assert told.value.disk_full and path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == ["vault.db", "vault.db.recovery"]


def test_f36_names_that_are_deleted_are_not_kept_in_the_copy(older):
    """R7.4: a patient deleted right after an update, and names past their time in an app that stays open."""
    vault, path, _, token = older
    copy, now = path.with_name("vault.db.before-update"), datetime.now(timezone.utc)
    vault.unlock(PIN)
    assert vault.purge_if_due(now + timedelta(days=2)) is not None and copy.exists()          # the first one leaves it
    assert vault.purge_if_due(now + timedelta(days=4)) is not None and not copy.exists()

    with SqlCipherVault.open(path, vault._keys.key_for(PASSWORD)) as db:
        db._set_meta("schema_version", "3")
    vault.lock()
    vault.unlock(PIN)
    assert copy.exists()
    vault.delete_patient(token)
    assert not copy.exists()


def test_f36_a_commit_that_fails_leaves_the_vault_usable(saved):
    vault, _, _, token = saved
    vault.unlock(PIN)
    real = vault._db._db

    class Refuses:
        """The connection, whose next COMMIT finds the disk full."""

        def __getattr__(self, name):
            return getattr(real, name)

        def execute(self, statement, *args):
            if statement == "COMMIT":
                raise sqlcipher.OperationalError("database or disk is full")
            return real.execute(statement, *args)

    vault._db._db = Refuses()
    with pytest.raises(sqlcipher.OperationalError, match="full"):
        vault.token_for("PATIENT", "Omar Reyes", "doc-x")
    vault._db._db = real
    assert vault.restore(token)[1] == 1 and "Omar Reyes" not in str(vault.codes())
