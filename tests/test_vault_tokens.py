"""Token format, randomness, consistency and restore (spec 9.1, 9.2; SEC-5; R7.2). Synthetic data only."""

import re

import pytest

from contracts import TokenVault
from deid.vault import InMemoryTokenVault
from deid.vault import memory as memory_module
from deid.vault.tokens import ALPHABET, TOKEN_RE, new_token, normalize_value


def test_sec5_token_format_is_category_and_six_crockford_chars():
    token = new_token("PATIENT")
    assert re.fullmatch(r"\[PATIENT-[0-9A-HJKMNP-TV-Z]{6}\]", token)
    assert TOKEN_RE.fullmatch(token)
    assert len(ALPHABET) == 32 and not set("ILOU") & set(ALPHABET)


def test_sec5_tokens_are_random_and_spread_over_the_alphabet():
    tokens = [new_token("MRN") for _ in range(10_000)]
    assert len(set(tokens)) > 9_990                    # about 0.05 collisions expected in 32**6
    used = {ch for t in tokens for ch in t[5:-1]}
    assert used == set(ALPHABET)


def test_sec5_token_is_not_derived_from_the_value():
    a, b = InMemoryTokenVault(), InMemoryTokenVault()
    values = [f"Maria Gonzalez {i}" for i in range(20)]
    assert [a.token_for("PATIENT", v, "d1") for v in values] != [b.token_for("PATIENT", v, "d1") for v in values]


def test_same_normalized_value_reuses_the_token_across_documents():
    v = InMemoryTokenVault()
    t = v.token_for("PATIENT", "Maria Gonzalez", "doc-1")
    assert v.token_for("PATIENT", "  maria   GONZALEZ, ", "doc-2") == t
    p = v.token_for("PHONE", "(419) 555-0182", "doc-1")
    assert v.token_for("PHONE", "419-555-0182", "doc-2") == p
    assert v.token_for("MRN", "MRN-4482913", "doc-1") == v.token_for("MRN", "mrn 4482913", "doc-1")


def test_different_values_and_categories_get_different_tokens():
    v = InMemoryTokenVault()
    assert v.token_for("PATIENT", "Maria Gonzalez", "d") != v.token_for("PATIENT", "Gonzalez", "d")
    assert v.token_for("PATIENT", "Jordan Lee", "d") != v.token_for("DOCTOR", "Jordan Lee", "d")
    # Identifiers that differ only in letters must not share a token (restore would return the wrong value).
    assert v.token_for("HEALTH_PLAN", "XJ12345678", "d") != v.token_for("HEALTH_PLAN", "BCB12345678", "d")


def test_normalization_rules():
    assert normalize_value("PATIENT", " “Maria   Gonzalez”. ") == "maria gonzalez"
    assert normalize_value("PHONE", "+1 (419) 555-0182") == "14195550182"
    assert normalize_value("SSN", "123-45-6789") == "123456789"
    assert normalize_value("HEALTH_PLAN", "BHP-77120934") == "bhp77120934"


def test_only_tokenized_categories_and_non_empty_values_are_accepted():
    v = InMemoryTokenVault()
    for category in ("DATE", "AGE", "ZIP", "STATE", "NOT_A_CATEGORY"):
        with pytest.raises(ValueError):
            v.token_for(category, "03/14/1961", "d")
    with pytest.raises(ValueError):
        v.token_for("PATIENT", " .,", "d")


def test_collision_is_checked_before_issue(monkeypatch):
    v = InMemoryTokenVault()
    first = v.token_for("MRN", "4482913", "d")
    queue = [first, first, "[MRN-ZZZZZZ]"]
    monkeypatch.setattr(memory_module, "new_token", lambda category: queue.pop(0))
    assert v.token_for("MRN", "9920417", "d") == "[MRN-ZZZZZZ]"


def test_r7_2_restore_round_trips_and_reports_unknown_tokens():
    v = InMemoryTokenVault()
    name = v.token_for("PATIENT", "Maria Gonzalez", "d")
    mrn = v.token_for("MRN", "4482913", "d")
    answer = f"Summary for {name} ({mrn}): continue therapy. {name} returns in 3 months. See [DOCTOR-ABC123] and [DATE]."
    text, restored, unknown = v.restore(answer)
    assert text == ("Summary for Maria Gonzalez (4482913): continue therapy. Maria Gonzalez returns in 3 months. "
                    "See [DOCTOR-ABC123] and [DATE].")
    assert restored == 3 and unknown == ["[DOCTOR-ABC123]"]


def test_vault_satisfies_the_contract_protocol():
    assert isinstance(InMemoryTokenVault(), TokenVault)
