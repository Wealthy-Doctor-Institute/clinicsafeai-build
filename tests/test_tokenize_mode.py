"""`tokenize` transformation mode and the BLOCK gate state (R4.2, R4.5, SEC-5, SEC-6). Synthetic data only."""

import pytest

from deid import DeidConfig, Deidentifier
from deid.pipeline import DeidResult
from deid.transform import MODES, Transformer
from deid.vault import InMemoryTokenVault
from deid.vault.tokens import TOKEN_RE

NOTE = (
    "Patient: Maria Gonzalez  MRN: 4482913  DOB: 03/14/1961\n"
    "Phone: (419) 555-0182   Email: maria@example.com\n"
    "Address: 1420 Oak Street, Toledo, OH 43604.\n"
    "Ms. Gonzalez is a 65-year-old seen on October 2, 2026. Call (419) 555-0182 with results.\n"
)
SEEDED = ["Maria Gonzalez", "4482913", "03/14/1961", "(419) 555-0182", "maria@example.com", "1420 Oak Street",
          "43604", "October 2"]


def tokenizer(vault=None):
    vault = vault or InMemoryTokenVault()
    return Deidentifier(DeidConfig(engines=("rules",), mode="tokenize", secret="unused", vault=vault)), vault


def test_r4_2_tokenize_replaces_identifiers_with_vault_tokens_and_generalizes_the_rest():
    deid, vault = tokenizer()
    res = deid.process(NOTE, doc_id="doc-1")
    for value in SEEDED:
        assert value not in res.text
    by_entity = {r.entity: r for r in res.replacements}
    assert TOKEN_RE.fullmatch(by_entity["MRN"].new_text) and by_entity["MRN"].action == "token"
    assert by_entity["ZIP"].new_text == "436**"                       # SEC-6: ZIP to three digits
    assert {r.new_text for r in res.replacements if r.entity == "DATE"} == {"1961", "2026"}
    assert "65-year-old" in res.text and "OH" in res.text             # permitted values stay
    assert res.gate == {"status": "PASS", "reasons": {}}
    phones = [r.new_text for r in res.replacements if r.entity == "PHONE"]
    assert len(phones) == 2 and len(set(phones)) == 1                 # same value, same token
    restored, count, unknown = vault.restore(res.text)
    assert "Maria Gonzalez" in restored and "(419) 555-0182" in restored and not unknown
    assert count == sum(r.action == "token" for r in res.replacements)


def test_sec6_age_over_89_withholds_the_year_in_tokenize_mode():
    deid, _ = tokenizer()
    res = deid.process("Patient: Walter Reyes, a 93-year-old man, seen on 03/02/2026.")
    text = TOKEN_RE.sub("[TOKEN]", res.text)          # random token characters are not document content
    assert "90+" in text and "[DATE]" in text and "2026" not in text and "93" not in text


def test_tokenize_requires_a_vault():
    with pytest.raises(ValueError):
        Transformer("tokenize", "unused")


def test_r4_2_surrogate_mode_is_excluded_from_product_builds(monkeypatch):
    assert "tokenize" in MODES and "surrogate" not in MODES
    monkeypatch.delenv("DEID_RESEARCH_BUILD", raising=False)
    with pytest.raises(ValueError):
        Transformer("surrogate", "k1")
    monkeypatch.setenv("DEID_RESEARCH_BUILD", "1")
    assert Transformer("surrogate", "k1").mode == "surrogate"


def test_r4_5_gate_blocks_on_detector_error_and_blocking_reasons():
    gate = Deidentifier.release_gate([], [{"kind": "detector_error"}])
    assert gate == {"status": "BLOCK", "reasons": {"detector_error": 1}}
    gate = Deidentifier.release_gate([], [{"kind": "near_miss"}], blocks={"unsupported_content": 2})
    assert gate == {"status": "BLOCK", "reasons": {"near_miss": 1, "unsupported_content": 2}}
    assert Deidentifier.release_gate([], [])["status"] == "PASS"


def test_r4_5_result_gate_is_never_pass_by_default():
    assert DeidResult("", [], [], [], {}).gate["status"] == "BLOCK"
