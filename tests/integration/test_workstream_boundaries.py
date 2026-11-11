"""Integration tests across workstream boundaries. Synthetic data only.

The engine side is the real deid PrivacyEngine (M1). The document side is still a reference
adapter in this file; replace it with documents.TxtAdapter in M2 and keep the assertions.
"""

import hashlib

from contracts import (
    CATEGORIES, CanonicalDocument, ContentUnit, DocumentResult, GateState, Locator, PrivacyEngine, TokenVault,
)
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault

SYNTHETIC = [
    "Patient: Maria Gonzalez  MRN: 4482913",
    "DOB: 03/14/1961  Phone: (419) 555-0182",
    "Assessment: seropositive RA; methotrexate 15 mg weekly.",
]
SEEDED = ["4482913", "03/14/1961", "(419) 555-0182"]


def reference_txt_adapter(text: str, job_id: str) -> CanonicalDocument:
    """Stand-in for documents.TxtAdapter until M2: one unit per line."""
    units = [ContentUnit(f"u{i:04d}", line, Locator("text", paragraph=i)) for i, line in enumerate(text.splitlines())]
    return CanonicalDocument(job_id, "txt", hashlib.sha256(text.encode()).hexdigest(), units)


def reference_engine(doc: CanonicalDocument, vault: TokenVault | None = None) -> DocumentResult:
    """The real engine with the rules detector only, so no model files are needed."""
    engine = ClinicPrivacyEngine(vault=vault or InMemoryTokenVault(), engines=("rules",), verify_engines=())
    assert isinstance(engine, PrivacyEngine)
    return engine.process_document(doc)


def test_adapter_output_satisfies_contract():
    doc = reference_txt_adapter("\n".join(SYNTHETIC), "job-int-1")
    assert doc.validate() == []


def test_engine_findings_stay_inside_their_units():
    doc = reference_txt_adapter("\n".join(SYNTHETIC), "job-int-2")
    result = reference_engine(doc)
    units = {u.unit_id: u for u in doc.units}
    assert result.findings, "expected the rules engine to find the seeded identifiers"
    for f in result.findings:
        assert f.category in CATEGORIES
        assert 0 <= f.start < f.end <= len(units[f.unit_id].text)


def test_redacted_units_carry_no_seeded_identifier():
    doc = reference_txt_adapter("\n".join(SYNTHETIC), "job-int-3")
    result = reference_engine(doc)
    assert set(result.redacted_units) == {u.unit_id for u in doc.units}
    joined = "\n".join(result.redacted_units.values())
    for value in SEEDED:
        assert value not in joined
    assert "methotrexate 15 mg weekly" in joined          # clinical content preserved
    assert result.gate in {g.value for g in GateState}


def test_m1_tokens_restore_through_the_vault():
    vault = InMemoryTokenVault()
    doc = reference_txt_adapter("\n".join(SYNTHETIC), "job-int-4")
    result = reference_engine(doc, vault)
    assert result.gate == GateState.PASS.value
    restored, count, unknown = vault.restore("\n".join(result.redacted_units.values()))
    assert "Maria Gonzalez" in restored and "4482913" in restored and "(419) 555-0182" in restored
    assert count >= 3 and unknown == []
