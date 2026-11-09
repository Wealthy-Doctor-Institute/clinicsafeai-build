"""Contract tests (shared by all workstreams). Synthetic data only."""

import json
from pathlib import Path

import jsonschema
import pytest
import yaml

import contracts
from contracts import (
    CATEGORIES, SAFE_HARBOR_IDENTIFIERS, TOKENIZED_CATEGORIES, CanonicalDocument, ContentUnit,
    DocumentAdapter, ExportWriter, Finding, GateState, JobState, Locator, PrivacyEngine,
    TokenVault, can_transition,
)

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "contracts/schemas/report.schema.json").read_text())
EXAMPLE = json.loads((ROOT / "contracts/examples/report.summary.example.json").read_text())
SHA = "0" * 64


def _doc():
    return CanonicalDocument(
        job_id="job-1", source_type="docx", sha256=SHA,
        units=[ContentUnit("u0001", "Patient: Maria Gonzalez", Locator("docx_part", part="body", paragraph=0)),
               ContentUnit("u0002", "Dr. Sample", Locator("metadata", field="author"), hidden=True),
               ContentUnit("u0003", "4482913", Locator("csv_cell", row=1, col=0), column_category="MRN")])


def test_contract_version_is_semver():
    parts = contracts.CONTRACT_VERSION.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts)


def test_canonical_document_round_trip_and_valid():
    doc = _doc()
    assert doc.validate() == []
    again = CanonicalDocument.from_dict(json.loads(json.dumps(doc.to_dict())))
    assert again == doc


@pytest.mark.parametrize("unit, problem", [
    (ContentUnit("x", "t", Locator("csv_cell", row=1)), "csv_cell locator needs row and col"),
    (ContentUnit("x", "t", Locator("page_block")), "page_block locator needs page"),
    (ContentUnit("x", "t", Locator("metadata", field="author"), hidden=False), "metadata units must be hidden"),
])
def test_canonical_document_validation_catches_bad_locators(unit, problem):
    doc = CanonicalDocument("j", "pdf", SHA, [unit])
    assert any(problem in p for p in doc.validate())


def test_duplicate_unit_ids_rejected():
    u = ContentUnit("u1", "a", Locator("text"))
    assert "duplicate unit_id" in CanonicalDocument("j", "txt", SHA, [u, u]).validate()


def test_safe_harbor_list_has_18_identifiers():
    assert list(SAFE_HARBOR_IDENTIFIERS) == [chr(c) for c in range(ord("A"), ord("S"))]


def test_categories_map_to_valid_refs_and_tokenized_subset():
    assert all(ref is None or ref in SAFE_HARBOR_IDENTIFIERS for ref in CATEGORIES.values())
    assert TOKENIZED_CATEGORIES <= set(CATEGORIES)
    assert not {"DATE", "AGE", "ZIP"} & TOKENIZED_CATEGORIES      # generalized, never tokenized (SEC-6)


def test_engine_taxonomy_matches_contract_categories():
    """Dev 1's taxonomy must use exactly the contract's categories and Safe Harbor letters."""
    from deid.taxonomy import SAFE_HARBOR_CATEGORY
    assert set(SAFE_HARBOR_CATEGORY) == set(CATEGORIES)
    assert SAFE_HARBOR_CATEGORY == CATEGORIES


def test_finding_validates_category_and_offsets():
    f = Finding("f1", "u0001", 9, 23, "PATIENT", 0.9, ["rules"], "auto", "[PATIENT-7K3Q9F]")
    assert f.safe_harbor_ref == "A"
    with pytest.raises(ValueError):
        Finding("f2", "u0001", 5, 5, "PATIENT", 0.9, ["rules"], "auto", "x")
    with pytest.raises(ValueError):
        Finding("f3", "u0001", 0, 3, "NOT_A_CATEGORY", 0.9, ["rules"], "auto", "x")


def test_job_transitions_fail_closed():
    assert can_transition(JobState.DRAFT, JobState.DETECTED)
    assert can_transition(JobState.APPROVED, JobState.NEEDS_REVIEW)        # failed export re-scan (R5.4)
    assert not can_transition(JobState.DRAFT, JobState.APPROVED)
    assert not can_transition(JobState.NEEDS_REVIEW, JobState.EXPORTED)    # must approve first (R5.1)
    assert all(not can_transition(JobState.BLOCKED, s) for s in JobState)  # blocked is terminal (SEC-10)
    assert {g.value for g in GateState} == {"PASS", "REVIEW", "BLOCK"}


def test_report_schema_is_valid_and_example_validates():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    jsonschema.validate(EXAMPLE, SCHEMA)
    assert len(EXAMPLE["hipaa_checks"]) == 18


def test_summary_report_must_not_carry_detailed_findings():
    bad = dict(EXAMPLE, detailed_only={"findings": []})
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, SCHEMA)


def test_report_policy_never_claims_compliance():
    enum = SCHEMA["properties"]["document"]["properties"]["policy"]["enum"]
    assert all("compliant" not in p.lower() and "de-identified" not in p.lower() for p in enum)


def test_openapi_parses_and_covers_spec_endpoints():
    spec = yaml.safe_load((ROOT / "contracts/api/openapi.yaml").read_text())
    assert spec["openapi"].startswith("3.1")
    expected = {"/health", "/jobs", "/jobs/{job_id}", "/jobs/{job_id}/view", "/jobs/{job_id}/findings/{finding_id}",
                "/jobs/{job_id}/findings", "/jobs/{job_id}/approve", "/jobs/{job_id}/export",
                "/jobs/{job_id}/report", "/restore"}
    assert expected <= set(spec["paths"])
    assert spec["paths"]["/jobs/{job_id}/view"]["get"]["x-contains-phi"] is True
    assert spec["paths"]["/restore"]["post"]["x-contains-phi"] is True


def test_protocols_are_runtime_checkable():
    class FakeAdapter:
        source_type = "txt"
        def read(self, data, job_id): ...
    assert isinstance(FakeAdapter(), DocumentAdapter)
    assert not isinstance(object(), PrivacyEngine)
    assert not isinstance(object(), ExportWriter)
    assert not isinstance(object(), TokenVault)
