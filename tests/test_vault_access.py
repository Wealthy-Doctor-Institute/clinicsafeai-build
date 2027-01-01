"""Desktop vault access (contract 0.2.0 VaultAccess; R7.3, R7.4, R7.5; spec 9.4). Synthetic data only."""

from datetime import datetime, timedelta, timezone

import pytest

from contracts import TokenVault, VaultAccess, VaultError, VaultState
from deid.vault.keys import MemoryKeyStore
from tests.support.vaults import PASSWORD, DesktopVault

PIN, OTHER = "246813", "135792"


@pytest.fixture()
def store():
    return MemoryKeyStore()


@pytest.fixture()
def vault(tmp_path, store):
    v = DesktopVault(tmp_path / "vault.db", store)
    yield v
    v.lock()


def code(fn, *args):
    with pytest.raises(VaultError) as err:
        fn(*args)
    return err.value.code


def test_it_implements_both_contract_protocols(vault):
    assert isinstance(vault, VaultAccess) and isinstance(vault, TokenVault)


def test_r7_5_setup_leaves_the_vault_unlocked_and_returns_the_passphrase_once(vault, tmp_path):
    assert vault.state() is VaultState.NOT_SET_UP
    passphrase = vault.setup(PIN, 30)
    assert isinstance(passphrase, str) and len(passphrase) >= 24
    assert vault.state() is VaultState.UNLOCKED and vault.retention_days() == 30
    assert (tmp_path / "vault.db").exists() and (tmp_path / "vault.db.recovery").exists()
    assert code(vault.setup, PIN, 30) == "vault_exists"


@pytest.mark.parametrize("pin", ["12345", "", None, "x" * 65])
def test_setup_refuses_a_pin_outside_the_contract_format(vault, pin):
    assert code(vault.setup, pin, 30) == "invalid_pin"
    assert vault.state() is VaultState.NOT_SET_UP


@pytest.mark.parametrize("days", [0, -1, None, "30", True, 2.5])
def test_d8_setup_needs_a_retention_period(vault, days):
    assert code(vault.setup, PIN, days) == "invalid_retention"
    assert vault.state() is VaultState.NOT_SET_UP


def test_r7_3_lock_and_unlock(vault):
    vault.setup(PIN, 30)
    vault.lock()
    assert vault.state() is VaultState.LOCKED and vault.retention_days() is None
    assert code(vault.unlock, OTHER) == "wrong_pin"
    vault.unlock(PIN)
    assert vault.state() is VaultState.UNLOCKED
    vault.lock()
    vault.lock()                                          # safe in any state


def test_unlock_before_setup(vault):
    assert code(vault.unlock, PIN) == "vault_not_set_up"


def test_spec_9_4_five_wrong_passwords_lock_with_a_retry_time(vault):
    vault.setup(PIN, 30)
    vault.close()
    for _ in range(4):
        assert code(vault.sign_in, OTHER) == "wrong_password"
    assert vault.wait_seconds() is None
    with pytest.raises(VaultError) as fifth:              # the fifth wrong one starts the lock and says so (QA-029)
        vault.sign_in(OTHER)
    assert fifth.value.code == "password_locked" and 0 < fifth.value.retry_after_seconds <= 300
    assert 0 < vault.wait_seconds() <= 300                # the screen can show the wait before a password is typed
    with pytest.raises(VaultError) as err:
        vault.sign_in(PASSWORD)
    assert err.value.code == "password_locked" and 0 < err.value.retry_after_seconds <= 300


def test_tokens_need_an_unlocked_vault_and_survive_lock_and_unlock(vault):
    assert code(vault.token_for, "PATIENT", "Maria Gonzalez", "j1") == "vault_not_set_up"
    vault.setup(PIN, 30)
    token = vault.token_for("PATIENT", "Maria Gonzalez", "j1")
    vault.lock()
    assert code(vault.token_for, "PATIENT", "Maria Gonzalez", "j2") == "vault_locked"
    assert code(vault.restore, f"See {token}.") == "vault_locked"
    vault.unlock(PIN)
    mrn = vault.token_for("MRN", "4482913", "j1")
    assert vault.token_for("PATIENT", "maria gonzalez", "j2") == token
    assert vault.restore(f"See {token}.") == ("See maria gonzalez.", 1, [])           # as the latest note wrote it (QA-021)
    assert vault.restore(f"See {token}, {mrn}.") == ("See Maria Gonzalez, 4482913.", 1 + 1, [])


def test_check_pin_counts_towards_the_lock(vault):
    vault.setup(PIN, 30)
    vault.check_pin(PIN)
    for _ in range(4):
        assert code(vault.check_pin, OTHER) == "wrong_pin"
    assert code(vault.check_pin, OTHER) == "password_needed"                   # and the vault is closed (F-08)
    assert vault.state() is VaultState.LOCKED and code(vault.check_pin, PIN) == "password_needed"


def test_change_pin(vault):
    vault.setup(PIN, 30)
    assert code(vault.change_pin, OTHER, "999888") == "wrong_password"
    assert code(vault.change_pin, PASSWORD, "123") == "invalid_pin"
    vault.change_pin(PASSWORD, "999888")
    vault.lock()
    assert code(vault.unlock, PIN) == "wrong_pin"
    vault.unlock("999888")


def test_r7_5_recovery_with_the_passphrase_sets_a_new_pin(tmp_path, vault):
    passphrase = vault.setup(PIN, 30)
    token = vault.token_for("PATIENT", "Maria Gonzalez", "j1")
    vault.lock()
    new_computer_profile = MemoryKeyStore()               # no key, no PIN on this profile
    moved = DesktopVault(tmp_path / "vault.db", new_computer_profile)
    assert moved.state() is VaultState.LOCKED
    assert code(moved.unlock, PIN) == "recovery_needed"       # contract 0.11.0 (before: vault_not_set_up)
    assert code(moved.recover, "wrong words here", "555777") == "recovery_failed"
    assert code(moved.recover, passphrase, "1") == "invalid_pin"
    moved.recover(passphrase, "555777")
    assert moved.state() is VaultState.UNLOCKED
    assert moved.restore(f"{token}")[0] == "Maria Gonzalez"
    moved.lock()
    moved.unlock("555777")
    moved.lock()


def test_recover_without_a_vault(vault):
    assert code(vault.recover, "anything", "555777") == "recovery_failed"


def test_r7_4_retention_period_can_be_changed_only_when_unlocked(vault):
    vault.setup(PIN, 30)
    vault.set_retention_days(90)
    assert vault.retention_days() == 90
    assert code(vault.set_retention_days, 0) == "invalid_retention"
    vault.lock()
    assert code(vault.set_retention_days, 30) == "vault_locked"


def test_r7_4_per_patient_deletion_by_patient_token(vault):
    vault.setup(PIN, 30)
    token = vault.token_for("PATIENT", "Maria Gonzalez", "j1")
    other = vault.token_for("PATIENT", "Paul Okafor", "j2")
    assert code(vault.delete_patient, "Maria Gonzalez") == "invalid_token"
    assert code(vault.delete_patient, "[PHONE-7K3Q9F]") == "invalid_token"
    counts = vault.delete_patient(token)
    assert set(counts) == {"documents", "tokens", "decisions"} and counts["tokens"] >= 1
    assert vault.restore(f"{token} {other}") == (f"{token} Paul Okafor", 1, [token])
    vault.lock()
    assert code(vault.delete_patient, other) == "vault_locked"


def test_r7_4_purge_runs_when_due(vault):
    assert vault.purge_if_due() is None                  # not set up
    vault.setup(PIN, 30)
    counts = vault.purge_if_due(now=datetime.now(timezone.utc) + timedelta(days=2))
    assert counts is None or set(counts) == {"documents", "tokens", "decisions"}


def test_an_orphaned_key_from_a_deleted_vault_does_not_block_setup(tmp_path, store):
    first = DesktopVault(tmp_path / "vault.db", store)
    first.setup(PIN, 30)
    first.lock()
    (tmp_path / "vault.db").unlink()
    (tmp_path / "vault.db.recovery").unlink()
    again = DesktopVault(tmp_path / "vault.db", store)
    assert again.state() is VaultState.NOT_SET_UP
    again.setup(OTHER, 30)
    assert again.state() is VaultState.UNLOCKED
    again.lock()


def test_errors_and_repr_carry_no_secret(vault):
    passphrase = vault.setup(PIN, 30)
    with pytest.raises(VaultError) as err:
        vault.change_pin("000000", "999888")
    for secret in (PIN, passphrase, "000000", "999888"):
        assert secret not in str(err.value) and secret not in repr(vault)


def test_d47_the_clinic_s_word_lists_are_kept_encrypted_and_need_the_vault_unlocked(vault, tmp_path):
    vault.setup(PIN, 30)
    assert vault.word_lists() == {"always": [], "never": [], "remembered": []}     # 0.12.0: remembered (D-53)
    lists = {"always": [{"text": "Dr. Okonkwo-Baptiste", "category": "DOCTOR"}], "never": ["Heberden"]}
    vault.set_word_lists(lists)
    vault.lock()
    assert code(vault.word_lists) == "vault_locked"
    assert b"Okonkwo" not in (tmp_path / "vault.db").read_bytes()              # encrypted on disk
    vault.unlock(PIN)
    assert vault.word_lists() == {**lists, "remembered": []}
