"""Encrypted vault (R7.1, R7.2, R7.4, SEC-4, SEC-5, spec section 9). Synthetic data only.

Vault files are created in pytest's temporary folder with random keys and synthetic values.
"""

import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

from contracts import TokenVault
from deid.vault import SqlCipherVault, VaultKeyError
from deid.vault.tokens import ALPHABET, TOKEN_RE

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
SEEDED = ["Maria Gonzalez", "4482913", "(419) 555-0182", "maria.gonzalez@example.org"]


@pytest.fixture()
def key():
    return secrets.token_bytes(32)


@pytest.fixture()
def path(tmp_path):
    return tmp_path / "clinic.vault"


@pytest.fixture()
def vault(path, key):
    with SqlCipherVault.create(path, key, retention_days=30) as v:
        yield v


def fill(vault, doc_id="doc-1", now=NOW):
    return [vault.token_for(c, v, doc_id, now=now) for c, v in
            zip(("PATIENT", "MRN", "PHONE", "EMAIL"), SEEDED)]


def test_r7_1_vault_implements_the_token_vault_contract(vault):
    assert isinstance(vault, TokenVault)
    tokens = fill(vault)
    assert all(TOKEN_RE.fullmatch(t) for t in tokens) and len(set(tokens)) == 4
    assert vault.token_for("PATIENT", "  maria   GONZALEZ. ", "doc-2") == tokens[0]      # same person, same token
    assert vault.token_for("PHONE", "419-555-0182", "doc-2") == tokens[2]
    assert vault.token_for("PERSON", "Maria Gonzalez", "doc-2") != tokens[0]             # category is part of the key
    for category, value in (("DATE", "03/14/1961"), ("ZIP", "43604"), ("PATIENT", " . ")):
        with pytest.raises(ValueError):
            vault.token_for(category, value, "doc-1")


def test_sec_4_vault_file_holds_no_plaintext_and_needs_the_key(path, key):
    with SqlCipherVault.create(path, key, retention_days=30) as vault:
        tokens = fill(vault)
        vault.store_document("doc-1", "a" * 64, "txt", b"Patient: Maria Gonzalez  MRN: 4482913", now=NOW)
    for file in path.parent.iterdir():                       # the vault and anything written beside it
        raw = file.read_bytes()
        assert not raw.startswith(b"SQLite format 3")
        for needle in SEEDED + tokens + ["PATIENT", "tokens", "CREATE TABLE"]:
            assert needle.encode() not in raw, file.name
    for wrong in (secrets.token_bytes(32), bytes(32)):
        with pytest.raises(VaultKeyError):
            SqlCipherVault.open(path, wrong)
    for bad in (b"short", "not bytes", key + b"x"):
        with pytest.raises(ValueError):
            SqlCipherVault.open(path, bad)
    with pytest.raises(FileNotFoundError):
        SqlCipherVault.open(path.with_name("missing.vault"), key)
    with pytest.raises(FileExistsError):
        SqlCipherVault.create(path, key, retention_days=30)


def test_sec_4_key_error_message_does_not_carry_the_key(path, key):
    SqlCipherVault.create(path, key, retention_days=30).close()
    wrong = secrets.token_bytes(32)
    with pytest.raises(VaultKeyError) as caught:
        SqlCipherVault.open(path, wrong)
    assert wrong.hex() not in str(caught.value) and wrong.hex() not in repr(caught.value)


def test_r7_2_restore_round_trips_every_token_after_reopening(path, key):
    with SqlCipherVault.create(path, key, retention_days=30) as vault:
        tokens = fill(vault)
    text = "Summary for {} (chart {}): call {} or write to {}. See [DOCTOR-ABC123].".format(*tokens)
    with SqlCipherVault.open(path, key) as vault:
        restored, count, unknown = vault.restore(text)
        assert restored == ("Summary for Maria Gonzalez (chart 4482913): call (419) 555-0182 or write to "
                            "maria.gonzalez@example.org. See [DOCTOR-ABC123].")
        assert count == 4 and unknown == ["[DOCTOR-ABC123]"]
        assert vault.token_for("MRN", "4482913", "doc-9") == tokens[1]                    # consistent across launches


def test_r7_4_retention_period_is_required_and_kept(path, key):
    for bad in (None, 0, -1, 1.5, "30", True):
        with pytest.raises(ValueError):
            SqlCipherVault.create(path, key, retention_days=bad)
    assert not path.exists()
    with SqlCipherVault.create(path, key, retention_days=45) as vault:
        assert vault.retention_days == 45
        vault.set_retention_days(60)
    with SqlCipherVault.open(path, key) as vault:
        assert vault.retention_days == 60


def test_r7_1_originals_are_stored_and_read_back(vault):
    original = b"Patient: Maria Gonzalez  MRN: 4482913\n"
    vault.store_document("doc-1", "a" * 64, "txt", original, now=NOW)
    assert vault.get_document("doc-1") == original and vault.get_document("doc-2") is None
    with pytest.raises(ValueError):
        vault.store_document("doc-2", "a" * 64, "exe", original, now=NOW)
    with pytest.raises(ValueError):
        vault.store_document("doc-1", "a" * 64, "txt", original, now=NOW)                 # ids are never reused
    assert vault.counts() == {"documents": 1, "tokens": 0, "decisions": 0}


def test_r7_4_expired_originals_and_unused_tokens_are_deleted(vault):
    old = fill(vault, "doc-old", now=NOW - timedelta(days=40))
    vault.store_document("doc-old", "a" * 64, "txt", b"Patient: Maria Gonzalez", now=NOW - timedelta(days=40))
    vault.record_decision("doc-old", "f0001", "removed_by_user", "local", now=NOW - timedelta(days=40))
    vault.store_document("doc-new", "b" * 64, "txt", b"Patient: Owen Bradley", now=NOW - timedelta(days=5))
    recent = vault.token_for("PATIENT", "Owen Bradley", "doc-new", now=NOW - timedelta(days=5))
    reused = vault.token_for("MRN", "4482913", "doc-new", now=NOW - timedelta(days=5))    # old token, used again
    assert reused == old[1]
    removed = vault.purge(now=NOW)
    assert removed == {"documents": 1, "tokens": 3, "decisions": 1}
    assert vault.get_document("doc-old") is None and vault.get_document("doc-new") is not None
    text, count, unknown = vault.restore(" ".join(old + [recent]))
    assert count == 2 and unknown == [old[0], old[2], old[3]]
    assert "Maria Gonzalez" not in text and "4482913" in text and "Owen Bradley" in text
    assert vault.purge(now=NOW) == {"documents": 0, "tokens": 0, "decisions": 0}


def test_r7_4_restoring_a_name_counts_as_use(vault):
    token = vault.token_for("PATIENT", "Maria Gonzalez", "doc-1", now=NOW - timedelta(days=40))
    vault.restore(token, now=NOW - timedelta(days=2))
    assert vault.purge(now=NOW)["tokens"] == 0
    assert vault.purge(now=NOW + timedelta(days=29))["tokens"] == 1


def test_r7_4_deleting_one_patient_removes_their_documents_and_tokens(vault):
    maria = fill(vault, "doc-1")
    vault.store_document("doc-1", "a" * 64, "txt", b"Patient: Maria Gonzalez", now=NOW)
    vault.record_decision("doc-1", "f0001", "kept_by_user", "local", now=NOW)
    owen = vault.token_for("PATIENT", "Owen Bradley", "doc-2", now=NOW)
    shared = vault.token_for("PHONE", "(419) 555-0182", "doc-2", now=NOW)                # same phone in another chart
    vault.store_document("doc-2", "b" * 64, "txt", b"Patient: Owen Bradley", now=NOW)
    assert shared == maria[2]
    removed = vault.delete_patient(maria[0])
    assert removed == {"documents": 1, "tokens": 3, "decisions": 1}
    text, count, unknown = vault.restore(" ".join(maria + [owen]))
    assert count == 2 and "(419) 555-0182" in text and "Owen Bradley" in text and "Maria" not in text
    assert vault.get_document("doc-1") is None and vault.get_document("doc-2") is not None
    with pytest.raises(ValueError):
        vault.delete_patient(owen.replace("PATIENT", "MRN"))
    assert vault.delete_patient("[PATIENT-000000]") == {"documents": 0, "tokens": 0, "decisions": 0}


def test_sec_4_deleted_values_are_not_left_in_the_file(path, key):
    with SqlCipherVault.create(path, key, retention_days=30) as vault:
        token = vault.token_for("PATIENT", "Maria Gonzalez", "doc-1", now=NOW)
        vault.delete_patient(token)
        assert vault.setting("secure_delete") == 1 and vault.setting("temp_store") == 2    # overwrite; memory only
        assert vault.restore(token)[2] == [token]


def test_decisions_accept_contract_statuses_only(vault):
    vault.record_decision("doc-1", "f0001", "removed_by_user", "local", now=NOW)
    with pytest.raises(ValueError):
        vault.record_decision("doc-1", "f0002", "deleted", "local", now=NOW)
    assert vault.counts()["decisions"] == 1


def test_sec_5_tokens_are_random_over_10000_issues(vault):
    with vault.batch():
        tokens = [vault.token_for("MRN", f"{n:07d}", "doc-1", now=NOW) for n in range(10_000)]
    assert len(set(tokens)) == 10_000                         # the vault never issues one token twice
    bodies = [TOKEN_RE.fullmatch(t).group(2) for t in tokens]
    for position in range(6):                                 # every position uses the whole alphabet evenly
        seen = Counter(body[position] for body in bodies)
        expected = len(bodies) / len(ALPHABET)
        chi_square = sum((seen.get(ch, 0) - expected) ** 2 / expected for ch in ALPHABET)
        assert chi_square < 80, (position, chi_square)        # 31 degrees of freedom; 80 is about p = 3e-6
    assert len({body[:3] for body in bodies}) > 8_000         # prefixes do not repeat by category or sequence


def test_vault_refuses_use_after_close(path, key):
    vault = SqlCipherVault.create(path, key, retention_days=30)
    vault.close()
    vault.close()
    with pytest.raises(RuntimeError):
        vault.token_for("MRN", "4482913", "doc-1")
