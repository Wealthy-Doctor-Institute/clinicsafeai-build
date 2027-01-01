"""The server's vault, its key, copies, retention and certificate (R7, SEC-4, SEC-9, D-62)."""

import json
import os
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from app.engine.clinic import tls
from app.engine.clinic.server import BACKUPS_KEPT
from deid.vault.clinic import (
    Account, VaultMissing, new_recovery, open_clinic_vault, recover_clinic_vault, recovery_opens,
)
from deid.vault.keys import MemoryKeyStore, RecoveryFailed, VaultLocked
from deid.vault.store import SqlCipherVault

from .conftest import NOTE, PASSWORD

NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)


@pytest.fixture()
def made(tmp_path):
    store = MemoryKeyStore()
    path = tmp_path / "vault.db"
    vault = open_clinic_vault(path, store)
    yield vault, path, store
    vault.close()


def test_sec4_the_server_opens_its_vault_again_and_nobody_else_does(made):
    vault, path, store = made
    vault.save_account(Account("u" + "1" * 12, "ann", "Ann Wu", ("check",)))
    vault.close()
    again = open_clinic_vault(path, store)
    assert again.account_by_login("ann").name == "Ann Wu"
    again.close()
    with pytest.raises(VaultLocked):
        open_clinic_vault(path, MemoryKeyStore())


def test_sec4_a_vault_that_is_gone_is_never_replaced_by_an_empty_one(made):
    vault, path, store = made
    vault.close()
    path.rename(path.with_name("elsewhere.db"))
    with pytest.raises(VaultMissing):
        open_clinic_vault(path, store)
    path.with_name("elsewhere.db").rename(path)
    open_clinic_vault(path, store).close()                                      # and its key was not thrown away


def test_d62_the_desktop_vault_of_the_same_user_has_a_key_of_its_own(made, tmp_path):
    from tests.support.vaults import PASSWORD, DesktopVault

    _, _, store = made
    desktop = DesktopVault(tmp_path / "desktop" / "vault.db", store)
    desktop.setup("246813", 365)
    desktop.lock()
    desktop.unlock("246813")
    assert desktop._keys.key_for(PASSWORD).hex() != store.get("clinic-vault-key") and store.get("vault-key") is None


def test_d62_a_desktop_vault_file_gets_no_new_schema(made, tmp_path):
    vault = SqlCipherVault.create(tmp_path / "d.db", b"k" * 32, 365)
    with vault.batch() as db:
        assert not {r[0] for r in db.execute("SELECT name FROM sqlite_master")} & {"accounts", "shared_files", "attempts"}
    vault.close()


def test_r7_5_a_copy_opens_on_another_computer_with_the_passphrase(made, tmp_path):
    vault, path, store = made
    vault.token_for("PATIENT", "Maria Gonzalez", "d1")
    passphrase = new_recovery(path, store)
    copy = tmp_path / "moved" / "vault.db"
    copy.parent.mkdir()
    vault.copy_to(copy)
    assert b"SQLite format" not in copy.read_bytes()[:100] and b"Gonzalez" not in copy.read_bytes()
    copy.with_name("vault.db.recovery").write_bytes(path.with_name("vault.db.recovery").read_bytes())
    elsewhere = MemoryKeyStore()
    with pytest.raises(RecoveryFailed):
        recover_clinic_vault(copy, elsewhere, "0000-" * 7 + "0000")
    assert elsewhere.dump() == {}
    recover_clinic_vault(copy, elsewhere, passphrase.lower()).close()
    moved = open_clinic_vault(copy, elsewhere)
    token = moved.token_for("PATIENT", "Maria Gonzalez", "d2")
    assert moved.restore(token)[0] == "Maria Gonzalez" and recovery_opens(copy, elsewhere, passphrase)
    moved.close()


def test_r7_4_shared_files_go_with_the_retention_period(made):
    vault, _, _ = made
    vault.set_retention_days(30)
    vault.share("d1", "deidentified_2026-11-01_0001.txt", "txt", "txt", b"old", 1, "u1", now=NOW - timedelta(days=31))
    vault.share("d2", "deidentified_2026-12-20_0001.txt", "txt", "txt", b"new", 1, "u1", now=NOW - timedelta(days=3))
    assert vault.purge(now=NOW)["documents"] == 1
    assert [f.name for f in vault.shared_files(True)[0]] == ["deidentified_2026-12-20_0001.txt"]
    assert vault.shared_names_on("2026-12-20") == 1 and vault.shared_names_on("2026-12-21") == 0


def test_r7_4_a_clinic_keeps_its_files_until_somebody_removes_them(clinic):
    """The clinic's store has no period unless a manager sets one (D-69): ten years later everything is there."""
    sarah = clinic.set_up(retention_days=0)
    sarah.shares(NOTE)
    shared = [f["file_id"] for f in sarah.search().json()["items"]]
    assert len(shared) == 1
    vault, later = clinic.server.vault, datetime.now(timezone.utc) + timedelta(days=4000)
    assert sarah.call("GET", "/clinic").json()["retention_days"] == 0
    codes = len(vault.codes())
    assert codes and not any(vault.purge(now=later).values())
    assert len(vault.codes()) == codes and vault.last_purge() == later.replace(microsecond=0)
    assert [f["file_id"] for f in sarah.search().json()["items"]] == shared
    old = [{**c, "used": "2009-01-05T10:00:00+00:00"} for c in vault.codes()]
    assert vault.take_codes(old, sarah.account_id)["left"] == 0                       # names a computer saved long ago come too
    # A manager may still set a period, and take it back.
    assert sarah.call("PUT", "/clinic/retention", json={"retention_days": 30}).status_code == 200
    assert sarah.call("PUT", "/clinic/retention", json={"retention_days": 0}).json()["retention_days"] == 0
    for wrong in (-1, 3651, True, "0", None, 1.5):
        assert sarah.call("PUT", "/clinic/retention", json={"retention_days": wrong}).json()["code"] == "invalid_retention", wrong


def test_r7_4_a_deleted_patient_stays_deleted_where_nothing_expires(clinic):
    sarah = clinic.set_up(retention_days=0)
    sarah.shares(NOTE)
    vault = clinic.server.vault
    saved = vault.codes()
    patient = next(c["code"] for c in saved if "PATIENT" in c["code"])
    vault.delete_patient(patient)
    vault.purge(now=datetime.now(timezone.utc) + timedelta(days=4000))
    vault.take_codes(saved, sarah.account_id)
    assert patient not in {c["code"] for c in vault.codes()}


def test_r7_4_set_up_asks_for_no_period(clinic):
    who = clinic.person("sarah.lee")
    begun = who.call("POST", "/clinic/setup", json={"setup_code": clinic.setup_code, "clinic": "Hill Street Clinic", "name": "Sarah Lee",
                                                    "login": "sarah.lee", "password": PASSWORD})
    assert begun.status_code == 201, begun.text
    assert clinic.server.vault.retention_days == 0


def test_r7_4_the_vault_of_one_computer_still_needs_a_period(tmp_path):
    with pytest.raises(ValueError):
        SqlCipherVault.create(tmp_path / "vault.db", b"k" * 32, 0)


def test_d69_a_large_store_keeps_two_copies(clinic, monkeypatch):
    clinic.set_up()
    clinic.server.back_up()
    today = clinic.server._backup_files()[-1]
    for back in range(1, 7):
        (today.parent / f"vault-{(date.today() - timedelta(days=back)).isoformat()}.db").write_bytes(today.read_bytes())
    monkeypatch.setattr("app.engine.clinic.server.BIG_VAULT", 1)
    today.unlink()
    clinic.server.back_up()
    assert [p.name for p in clinic.server._backup_files()] == [f"vault-{(date.today() - timedelta(days=b)).isoformat()}.db" for b in (1, 0)]


def test_sec8_names_tried_at_sign_in_cannot_fill_the_vault(made, monkeypatch):
    vault, _, _ = made
    monkeypatch.setattr("deid.vault.clinic._MAX_ATTEMPT_ROWS", 5)
    for n in range(20):
        vault.set_attempts(f"guess{n}", 1, None)
    with vault.batch() as db:
        assert db.execute("SELECT count(*) FROM attempts").fetchone()[0] == 5
    assert vault.attempts("guess19") == (1, None) and vault.attempts("guess0") == (0, None)


def test_d62_an_accounts_secrets_never_show_in_a_traceback():
    account = Account("u" + "1" * 12, "ann", "Ann Wu", ("check",), password_hash="argon", totp_secret="SECRET")
    assert repr(account) == f"Account(u{'1' * 12})"


def test_d62_one_copy_a_day_and_the_newest_seven_kept(clinic):
    clinic.set_up()
    server = clinic.server
    folder = server.files.backups
    today = date.today()
    for days in range(1, 11):
        (folder / f"vault-{today - timedelta(days=days)}.db").write_bytes(b"x")
        (folder / f"vault-{today - timedelta(days=days)}.db.recovery").write_bytes(b"x")
    assert server.back_up() is None                                                # made at set-up
    os.utime(folder / f"vault-{today}.db", (time.time() - 5 * 3600,) * 2)
    assert server.back_up() is not None and server.back_up() is None               # the afternoon's work is in it too
    kept = sorted(p.name for p in folder.glob("*.db"))
    assert len(kept) == BACKUPS_KEPT and kept[0] == f"vault-{today - timedelta(days=6)}.db" and len(list(folder.glob("*.recovery"))) == BACKUPS_KEPT
    assert server.status()["last_backup"] == kept[-1][6:16] and not list(folder.glob("*.tmp"))


def test_d62_a_copy_made_while_people_work_is_whole(clinic, tmp_path):
    sarah = clinic.set_up()
    sarah.shares(NOTE)
    copy = clinic.server.back_up(again=True)
    store = MemoryKeyStore()
    opened = recover_clinic_vault(copy, store, clinic.recovery)
    assert opened.shared_files(True)[0][0].patients == ("Maria Gonzalez",) and len(opened.accounts()) == 1
    opened.close()


def test_r7_4_a_deleted_patient_is_gone_from_the_servers_own_copies_too(clinic, tmp_path):
    from .conftest import PASSWORD

    sarah = clinic.set_up()
    code = sarah.shares(NOTE)[1].decode().split("Patient: ")[1][:16]
    server = clinic.server
    today = server.back_up(again=True)
    older = today.with_name(f"vault-{date.today() - timedelta(days=2)}.db")
    older.write_bytes(today.read_bytes())
    aside = server.files.home / "vault-before-1.db"
    aside.write_bytes(today.read_bytes())
    answer = sarah.call("POST", "/clinic/patients/delete", json={"token": code, "password": PASSWORD})
    assert answer.status_code == 200
    assert [p.name for p in server.files.backups.glob("*.db")] == [today.name]              # the older ones held the name
    assert not aside.exists()
    copy = recover_clinic_vault(today, MemoryKeyStore(), clinic.recovery)
    assert copy.shared_files(True) == ([], 0) and copy.restore(code)[1] == 0 and len(copy.accounts()) == 1
    copy.close()


# -- the certificate ---------------------------------------------------------------------------------------
def test_sec9_a_renewed_certificate_keeps_the_check_code(clinic):
    server = clinic.server
    code = tls.check_code(server.identity.authority)
    server.hosts = [*server.hosts, "192.168.1.20"]                                 # the server got another address
    renewed = server._identity()
    assert renewed.certificate != server.identity.certificate and tls.check_code(renewed.authority) == code
    assert json.loads(server.vault.setting_text("identity"))["hosts"][-1] == "192.168.1.20"
    assert len(code) == 19 and not set(code) & set("OILU")


@pytest.mark.parametrize("days, holds", [(0, True), (300, True), (368, False), (500, False)])
def test_sec9_a_certificate_is_renewed_before_it_ends(days, holds):
    identity = tls.new_identity(["clinic-pc"], NOW)
    assert tls.current(identity, ["clinic-pc"], NOW + timedelta(days=days)) is holds


def test_sec9_the_keys_file_is_encrypted_and_gone_afterwards():
    from pathlib import Path

    identity = tls.new_identity(["clinic-pc"])
    with tls.files(identity) as options:
        key = Path(options["ssl_keyfile"])
        assert "ENCRYPTED PRIVATE KEY" in key.read_text() and identity.key.splitlines()[1] not in key.read_text()
    assert not key.exists() and "KEY" not in repr(identity)
