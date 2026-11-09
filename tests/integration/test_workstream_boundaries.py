"""Integration tests across workstream boundaries. Synthetic data only.

Today the engine side is the v1.1.0 pipeline wrapped by a thin reference adapter in this file.
As workstreams land their implementations (documents/ adapters in M2, deid PrivacyEngine and
app/engine in M1), replace the reference pieces with the real ones and keep the assertions.
"""

import hashlib

from contracts import (
    CATEGORIES, CanonicalDocument, ContentUnit, DocumentResult, Finding, GateState, Locator,
)
from deid.pipeline import DeidConfig, Deidentifier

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


def reference_engine(doc: CanonicalDocument) -> DocumentResult:
    """Stand-in for deid PrivacyEngine.process_document until M1: v1.1.0 pipeline per unit."""
    deid = Deidentifier(DeidConfig(engines=("rules",), mode="safe_harbor", secret="test-only"))
    findings, redacted, worst = [], {}, GateState.PASS
    for unit in doc.units:
        res = deid.process(unit.text, group_id=doc.job_id, doc_id=unit.unit_id)
        redacted[unit.unit_id] = res.text
        for i, r in enumerate(res.replacements):
            s, e = res.to_original(r.start, r.end)
            findings.append(Finding(f"{unit.unit_id}-f{i}", unit.unit_id, s, e, r.entity, 1.0,
                                    ["rules"], "auto", r.new_text))
        status = GateState(res.gate["status"])
        if status is GateState.REVIEW and worst is GateState.PASS:
            worst = status
    return DocumentResult(doc.job_id, findings, redacted, worst.value)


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
