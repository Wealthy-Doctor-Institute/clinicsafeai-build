"""Report data (R6.1-R6.5; spec section 8; contracts/schemas/report.schema.json). Synthetic data only."""

import hashlib
import io
import json
from pathlib import Path

import jsonschema
import pytest
from pdfminer.high_level import extract_text

from app.engine import report_pdf
from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.report import build_report, load_benchmark
from deid.vault import InMemoryTokenVault

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "contracts" / "schemas" / "report.schema.json").read_text())
LINES = [
    "Patient: Mary Johnson  MRN: 4482913",
    "DOB: 03/14/1961  Phone: (419) 555-0182  ZIP 43604",
    "Spoke with her daughter alicia who manages meds.",
    "Lives in Toledo, OH; works at Ely Lumber Co.",
]
SEEDED = ["Mary", "Johnson", "4482913", "03/14/1961", "555-0182", "43604", "alicia", "Toledo", "Ely Lumber"]
BENCH = {
    "engine_version": "1.1.0", "engines": "rules+gliner2", "dataset": "synthetic, 40 notes, 510 identifiers",
    "strict_recall": 0.978, "precision": 0.94, "per_category": {"PATIENT": 1.0, "PERSON": 0.667},
}


def processed(hidden_comment=True):
    units = [ContentUnit(f"u{i:04d}", t, Locator("text", paragraph=i)) for i, t in enumerate(LINES)]
    if hidden_comment:
        units.append(ContentUnit("h0001", "Reviewed by Dr. Okafor", Locator("docx_part", part="comments"), hidden=True))
    doc = CanonicalDocument("job-r", "txt", hashlib.sha256(b"x").hexdigest(), units)
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    return engine, doc, engine.process_document(doc)


@pytest.fixture()
def bench_dir(tmp_path):
    (tmp_path / "1.1.0.json").write_text(json.dumps(BENCH), encoding="utf-8")
    return tmp_path


def report(doc, result, bench_dir, **kw):
    args = dict(processed_at="2026-11-14T10:00:00+00:00", approved_at=None, reviewer=None, attestation=False,
                threshold=0.30, benchmark=load_benchmark("1.1.0", bench_dir))
    args.update(kw)
    return build_report(doc, result, **args)


def test_r6_summary_matches_the_schema_and_carries_no_patient_detail(bench_dir):
    _, doc, result = processed()
    out = report(doc, result, bench_dir)
    jsonschema.validate(out, SCHEMA)
    assert out["variant"] == "summary" and "detailed_only" not in out
    text = json.dumps(out)
    for value in SEEDED + ["Okafor", "[PATIENT-", "job-r"]:
        assert value not in text


def test_r6_5_policy_label_before_and_after_approval(bench_dir):
    _, doc, result = processed()
    assert report(doc, result, bench_dir)["document"]["policy"] == "Safe Harbor candidate"
    approved = report(doc, result, bench_dir, approved_at="2026-11-14T10:05:00+00:00", reviewer="local",
                      attestation=True)
    assert approved["document"]["policy"] == "Approved Safe Harbor candidate"
    assert approved["release"] == {"gate": result.gate, "reviewer": "local",
                                   "approved_at": "2026-11-14T10:05:00+00:00", "attestation": True}
    for word in ("HIPAA compliant", "de-identified", "deidentified"):
        assert word.lower() not in json.dumps(approved).lower()


def test_r6_1_document_and_run(bench_dir):
    _, doc, result = processed()
    d = report(doc, result, bench_dir)["document"]
    assert d["source_type"] == "txt" and d["units"] == 4 and d["hidden_units"] == 1
    assert d["engine_version"] == result.engine_version


def test_r6_identified_groups_by_category_with_action_and_detectors(bench_dir):
    _, doc, result = processed()
    rows = {r["category"]: r for r in report(doc, result, bench_dir)["identified"]}
    assert rows["PATIENT"]["safe_harbor_ref"] == "A" and rows["PATIENT"]["action"] == "tokenized"
    assert rows["DATE"]["action"] == "generalized" and rows["ZIP"]["action"] == "generalized"
    assert rows["PERSON"]["action"] == "tagged"          # the lower-case relative is hidden until decided
    assert all(r["detectors"] and r["count"] >= 1 for r in rows.values())


def test_r6_4_all_eighteen_checks_and_the_rules_applied(bench_dir):
    _, doc, result = processed()
    out = report(doc, result, bench_dir)
    checks = {c["ref"]: c for c in out["hipaa_checks"]}
    assert list(checks) == list("ABCDEFGHIJKLMNOPQR")
    assert checks["A"]["state"] == "found_removed" and checks["A"]["count"] >= 2
    assert checks["D"]["state"] == "found_removed"
    assert checks["F"]["state"] == "none_detected" and checks["F"]["count"] == 0
    assert checks["Q"]["state"] == "not_checkable_in_text" and checks["P"]["state"] == "not_checkable_in_text"
    assert out["rules_applied"] == ["dates_to_year", "zip3_restricted_000"]


def test_r6_3_accuracy_evidence(bench_dir):
    engine, doc, result = processed()
    review = next(f for f in result.findings if f.status == "review")
    result = engine.apply_decision(result, review.finding_id, "remove")
    unit = doc.units[3]
    at = unit.text.index("works")
    result = engine.add_finding(doc, result, unit.unit_id, at, at + 5, "ID")
    acc = report(doc, result, bench_dir)["accuracy"]
    assert acc["benchmark"]["strict_recall"] == 0.978 and acc["benchmark"]["source_file"] == "benchmark/1.1.0.json"
    assert acc["benchmark"]["per_category"]["PERSON"] == 0.667
    assert acc["confidence"]["threshold"] == 0.30 and acc["confidence"]["low_confidence_count"] >= 0
    assert acc["verification"] == {"status": result.gate, "reasons": dict(result.gate_reasons)}
    assert acc["reviewer"]["added"] == 1 and acc["reviewer"]["removed"] == 1 and acc["reviewer"]["kept"] == 0
    assert 0 < acc["reviewer"]["agreement"] < 1


def test_agreement_is_null_when_nothing_was_found(bench_dir):
    units = [ContentUnit("u0000", "Assessment: stable. Plan: continue.", Locator("text", paragraph=0))]
    doc = CanonicalDocument("job-e", "txt", hashlib.sha256(b"e").hexdigest(), units)
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    out = report(doc, engine.process_document(doc), bench_dir)
    jsonschema.validate(out, SCHEMA)
    assert out["accuracy"]["reviewer"]["agreement"] is None and out["identified"] == []


def test_benchmark_numbers_come_from_the_file_never_from_code(tmp_path):
    missing = load_benchmark("9.9.9", tmp_path)
    assert missing["source_file"] == "" and missing["dataset"].startswith("No benchmark")
    _, doc, result = processed()
    out = build_report(doc, result, processed_at="2026-11-14T10:00:00+00:00", approved_at=None, reviewer=None,
                       attestation=False, threshold=0.3, benchmark=missing)
    jsonschema.validate(out, SCHEMA)


def test_the_shipped_benchmark_file_for_this_engine_version_is_valid():
    from deid import __version__
    bench = load_benchmark(__version__)
    assert bench["source_file"] == f"benchmark/{__version__}.json"
    assert 0.9 <= bench["strict_recall"] <= 1 and 0 < bench["precision"] <= 1 and bench["per_category"]


UNFAMILIAR = {"dataset": "95 notes, 1892 identifiers", "hidden": 0.9075, "held": 0.0603, "visible": 0.0322, "precision": 0.8599}


def test_r6_3_the_report_tells_how_the_version_does_on_unfamiliar_notes(tmp_path):
    """The reference notes gave 100% while notes by another author gave 90.75% (D-60): both are told."""
    (tmp_path / "1.0.0.json").write_text(json.dumps({"dataset": "synthetic", "strict_recall": 1.0, "precision": 0.95,
                                                     "per_category": {}, "unfamiliar": UNFAMILIAR}), encoding="utf-8")
    bench = load_benchmark("1.0.0", tmp_path)
    assert bench["unfamiliar"] == UNFAMILIAR
    _, doc, result = processed()
    out = build_report(doc, result, processed_at="2026-11-14T10:00:00+00:00", approved_at=None, reviewer=None,
                       attestation=False, threshold=0.3, benchmark=bench)
    jsonschema.validate(out, SCHEMA)
    text = " ".join(extract_text(io.BytesIO(report_pdf.render(out))).split())
    assert "90.8% hidden" in text and "6.0% held for your check" in text and "3.2% missed" in text


def test_r6_2_detailed_variant_has_original_values_and_replacements(bench_dir):
    _, doc, result = processed()
    replacements = {f.finding_id: f"[{f.category}-ABC123]" for f in result.findings}
    out = report(doc, result, bench_dir, variant="detailed", replacements=replacements)
    jsonschema.validate(out, SCHEMA)
    rows = out["detailed_only"]["findings"]
    assert {"Mary Johnson", "4482913"} <= {r["original"] for r in rows}
    assert all(set(r) == {"finding_id", "category", "original", "replacement", "locator"} for r in rows)
