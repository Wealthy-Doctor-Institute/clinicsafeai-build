"""Vault regressions from the 2026-12-08 run of the clinic's test plan (QA-021, QA-022, QA-028, QA-029;
spec R7.2, R7.3, R7.5, section 9.4). Synthetic data only."""
from datetime import datetime, timezone

import pytest

from contracts import VaultError
from deid.vault import InMemoryTokenVault, MemoryKeyStore, SqlCipherVault
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.store import SCHEMA_VERSION
from contracts.codes import canonical_token, restore_codes, tokens_in

PIN, OTHER = "482913", "000000"
KEY = bytes(range(32))
NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)


@pytest.fixture(params=["memory", "sqlcipher"])
def vault(request, tmp_path):
    if request.param == "memory":
        yield InMemoryTokenVault()
    else:
        with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
            yield db


# -- QA-021: a note gets its own spelling back -------------------------------------------------------
def test_qa021_each_note_gets_the_spelling_it_wrote(vault):
    first = vault.token_for("PATIENT", "GRACE LIU", "note-1")
    mrn = vault.token_for("MRN", "4482913", "note-1")
    assert vault.token_for("PATIENT", "Grace Liu", "note-2") == first          # one person, one code
    phone = vault.token_for("PHONE", "(419) 555-0182", "note-2")
    assert vault.restore(f"Plan for {first}, phone {phone}.")[0] == "Plan for Grace Liu, phone (419) 555-0182."
    assert vault.restore(f"Plan for {first}, record {mrn}.")[0] == "Plan for GRACE LIU, record 4482913."


def test_qa021_a_code_on_its_own_gets_the_latest_spelling_and_the_first_in_a_note_wins(vault):
    token = vault.token_for("PATIENT", "GRACE LIU", "note-1")
    vault.token_for("PATIENT", "Grace Liu", "note-2")
    vault.token_for("PATIENT", "grace liu", "note-2")                           # later in the same note
    assert vault.restore(token) == ("Grace Liu", 1, [])


def test_qa021_a_vault_made_before_this_version_opens_and_is_brought_up_to_date(tmp_path):
    path = tmp_path / "clinic.vault"
    with SqlCipherVault.create(path, KEY, retention_days=30) as db:
        token = db.token_for("PATIENT", "GRACE LIU", "note-1")
        with db.batch() as raw:                                                  # the 1.3.0 layout
            raw.execute("ALTER TABLE token_documents DROP COLUMN value")
            raw.execute("ALTER TABLE token_documents DROP COLUMN used_at")
            raw.execute("UPDATE meta SET value = '1' WHERE name = 'schema_version'")
    with SqlCipherVault.open(path, KEY) as db:
        assert db._meta("schema_version") == str(SCHEMA_VERSION)
        assert db.restore(token) == ("GRACE LIU", 1, [])                        # the value first stored
        assert db.token_for("PATIENT", "Grace Liu", "note-2") == token
        assert db.restore(token) == ("Grace Liu", 1, [])


# -- QA-022: codes that changed on the way back ------------------------------------------------------
def test_qa022_a_code_in_lower_case_or_with_spaces_is_still_that_code(vault):
    token = vault.token_for("PATIENT", "Maria Gonzalez", "note-1")
    for written in (token.lower(), token.replace("-", " - "), "[ " + token[1:-1] + " ]", token.title()):
        assert vault.restore(f"Plan for {written}: continue.") == ("Plan for Maria Gonzalez: continue.", 1, [])


def test_qa022_letters_the_codes_never_use_are_read_as_the_digits_they_look_like():
    assert canonical_token("[patient-o1l9kq]") == "[PATIENT-0119KQ]"
    assert canonical_token("[PATIENT-7K3Q9U]") is None                          # U looks like no digit
    assert canonical_token("PATIENT-7K3Q9F]") is None and canonical_token("[PATIENT-7K3Q9]") is None
    assert tokens_in("[mrn-7k3q9f] and [MRN-7K3Q9F] and [note-abc]") == ["[MRN-7K3Q9F]"]


def test_qa022_a_damaged_or_unknown_code_is_left_and_reported(vault):
    token = vault.token_for("PATIENT", "Maria Gonzalez", "note-1")
    no_bracket, short = token[1:], token[:-2] + "]"
    text, restored, left = vault.restore(f"Plan for {no_bracket}, {short} and [MRN-000000]. Seen {token}.")
    assert text == f"Plan for {no_bracket}, {short} and [MRN-000000]. Seen Maria Gonzalez."
    assert restored == 1 and left == [no_bracket, short, "[MRN-000000]"] or left == ["[MRN-000000]", no_bracket, short]
    assert "Maria Gonzalez" not in text.split("Seen")[0]                        # a damaged code is never guessed


def test_qa022_ordinary_text_is_not_taken_for_a_damaged_code():
    for line in ("PATIENT-CENTERED CARE", "Order ID-123456 was sent.", "[see-below1]", "[COVID-19test]",
                 "Patient - stable. MRN - pending.", "email-address", "Device-related infection"):
        assert restore_codes(line, lambda token: None) == (line, 0, []), line


# -- QA-029: the lock after five wrong PINs ----------------------------------------------------------
@pytest.fixture()
def desktop(tmp_path):
    vault = DesktopVault(tmp_path / "clinic.vault", MemoryKeyStore())
    yield vault
    vault.close()


def code(action, *args):
    with pytest.raises(VaultError) as err:
        action(*args)
    return err.value.code


def test_qa029_the_wait_is_known_without_a_try_and_survives_a_restart(tmp_path):
    store = MemoryKeyStore()
    vault = DesktopVault(tmp_path / "clinic.vault", store)
    vault.setup(PIN, 30)
    vault.close()
    for _ in range(4):
        assert code(vault.sign_in, OTHER) == "wrong_password"
    assert code(vault.sign_in, OTHER) == "password_locked"
    again = DesktopVault(tmp_path / "clinic.vault", store)                      # the app was closed and opened
    assert 0 < again.wait_seconds() <= 300
    assert code(again.sign_in, PASSWORD) == "password_locked"
    vault.close()
    again.close()


def test_qa029_no_wait_is_reported_before_setup_or_without_a_lock(desktop):
    assert desktop.wait_seconds() is None
    desktop.setup(PIN, 30)
    assert code(desktop.check_pin, OTHER) == "wrong_pin"
    assert desktop.wait_seconds() is None


# -- QA-028: wrong recovery passphrases --------------------------------------------------------------
def test_qa028_five_wrong_recovery_passphrases_start_a_wait(desktop):
    passphrase = desktop.setup(PIN, 30)
    desktop.lock()
    wrong = "0000-0000-0000-0000-0000-0000-0000-0000"
    for _ in range(4):
        assert code(desktop.recover, wrong, "135790") == "recovery_failed"
    with pytest.raises(VaultError) as fifth:
        desktop.recover(wrong, "135790")
    assert fifth.value.code == "recovery_locked" and 0 < fifth.value.retry_after_seconds <= 300
    assert code(desktop.recover, passphrase, "135790") == "recovery_locked"    # the right one waits too
    assert desktop.state().value == "locked"
    desktop.unlock(PIN)                                                         # the PIN is not affected


def test_qa028_a_right_passphrase_clears_the_count(desktop):
    passphrase = desktop.setup(PIN, 30)
    wrong = "0000-0000-0000-0000-0000-0000-0000-0000"
    for _ in range(3):
        assert code(desktop.recover, wrong, "135790") == "recovery_failed"
    desktop.recover(passphrase, "135790")
    for _ in range(4):
        assert code(desktop.recover, wrong, "246802") == "recovery_failed"
    desktop.recover(passphrase, "246802")
    assert desktop.state().value == "unlocked"
