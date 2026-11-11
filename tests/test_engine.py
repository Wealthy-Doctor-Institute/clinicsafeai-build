"""ClinicPrivacyEngine over canonical documents (R4.3-R4.6, R2.6, R2.7, R3.3, R3.7, R5.4). Synthetic data only."""

import copy
import hashlib

import pytest

from contracts import CATEGORIES, CanonicalDocument, ContentUnit, Locator, PrivacyEngine
from deid import __version__
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from deid.vault.tokens import TOKEN_RE

LINES = [
    "Patient: Maria Gonzalez  MRN: 4482913",
    "DOB: 03/14/1961  Phone: (419) 555-0182",
    "Assessment: seropositive RA; methotrexate 15 mg weekly.",
    "Next visit. Patient: Maria Gonzalez  Date: 11/20/2026",
]
SEEDED = ["Maria Gonzalez", "4482913", "03/14/1961", "(419) 555-0182", "11/20"]


def make_doc(lines, job_id="job-1", **kw):
    units = [ContentUnit(f"u{i:04d}", line, Locator("text", paragraph=i)) for i, line in enumerate(lines)]
    return CanonicalDocument(job_id, "txt", hashlib.sha256("\n".join(lines).encode()).hexdigest(), units, **kw)


@pytest.fixture()
def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def joined(result):
    return "\n".join(result.redacted_units.values())


def test_engine_satisfies_the_contract_protocol(engine):
    assert isinstance(engine, PrivacyEngine)


def test_r4_3_document_is_processed_per_unit_with_offsets_inside_units(engine):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    units = {u.unit_id: u.text for u in doc.units}
    assert set(result.redacted_units) == set(units)
    for value in SEEDED:
        assert value not in joined(result)
    assert "methotrexate 15 mg weekly" in joined(result)
    assert result.gate == "PASS" and result.gate_reasons == {} and result.engine_version == __version__
    assert len({f.finding_id for f in result.findings}) == len(result.findings)
    for f in result.findings:
        assert f.category in CATEGORIES and 0 <= f.start < f.end <= len(units[f.unit_id])
        assert f.detectors == ["rules"] and 0 < f.score <= 1 and f.status == "auto"      # R4.4 provenance
    mrn = next(f for f in result.findings if f.category == "MRN")
    assert units[mrn.unit_id][mrn.start:mrn.end] == "4482913" and TOKEN_RE.fullmatch(mrn.replacement)
    names = [f.replacement for f in result.findings if f.category == "PATIENT"]
    assert len(names) == 2 and len(set(names)) == 1          # same patient in two units, one token


def test_offsets_refer_to_the_original_unit_text_when_invisible_characters_are_removed(engine):
    text = "Patient: Maria​ Gonzalez  MRN: 4482913"
    result = engine.process_document(make_doc([text]))
    mrn = next(f for f in result.findings if f.category == "MRN")
    assert text[mrn.start:mrn.end] == "4482913"
    assert "Gonzalez" not in joined(result)


def test_r3_7_unsupported_content_blocks(engine):
    result = engine.process_document(make_doc(LINES, unsupported=["An embedded file could not be read"]))
    assert result.gate == "BLOCK" and result.gate_reasons == {"unsupported_content": 1}


def test_r4_5_detector_failure_blocks_and_releases_no_text(engine, monkeypatch):
    def boom(text):
        raise RuntimeError("Recognizer failed")
    monkeypatch.setattr(engine._deid, "detect_with_review", boom)
    result = engine.process_document(make_doc(LINES))
    assert result.gate == "BLOCK" and result.gate_reasons == {"detector_error": len(LINES)}
    assert set(result.redacted_units.values()) == {""} and result.findings == []


def test_r4_6_timeout_blocks(monkeypatch):
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=(), timeout_s=0)
    result = engine.process_document(make_doc(LINES))
    assert result.gate == "BLOCK" and result.gate_reasons == {"timeout": 1}
    assert set(result.redacted_units.values()) == {""}


def test_sec6_age_over_89_in_one_unit_withholds_years_in_every_unit(engine):
    result = engine.process_document(make_doc(["Seen on 03/02/2026 for follow-up.", "He is a 93-year-old man."]))
    assert result.redacted_units["u0000"] == "Seen on [DATE] for follow-up."
    assert "90+" in result.redacted_units["u0001"]


REVIEW_LINE = "Spoke with her daughter alicia who manages meds."


def test_r2_6_review_item_is_hidden_until_the_reviewer_decides(engine):
    doc = make_doc([REVIEW_LINE, LINES[0]])
    result = engine.process_document(doc)
    item = next(f for f in result.findings if f.status == "review")
    assert item.review_reason == "lowercase_name" and REVIEW_LINE[item.start:item.end] == "alicia"
    assert result.gate == "REVIEW" and result.gate_reasons == {"lowercase_name": 1}
    assert "alicia" not in joined(result) and f"[{item.category}]" in result.redacted_units["u0000"]

    before = copy.deepcopy(result)
    kept = engine.apply_decision(result, item.finding_id, "keep")
    assert result == before                                   # the input result is not changed
    assert kept.gate == "PASS" and kept.redacted_units["u0000"] == REVIEW_LINE
    assert next(f for f in kept.findings if f.finding_id == item.finding_id).status == "kept_by_user"

    removed = engine.apply_decision(kept, item.finding_id, "remove")
    done = next(f for f in removed.findings if f.finding_id == item.finding_id)
    assert done.status == "removed_by_user" and TOKEN_RE.fullmatch(done.replacement)
    assert removed.gate == "PASS" and "alicia" not in joined(removed) and done.replacement in joined(removed)
    assert removed.redacted_units["u0001"] == result.redacted_units["u0001"]


def test_r2_6_verifier_finding_becomes_a_review_item_with_original_offsets(engine, monkeypatch):
    line = "Patient: Maria Gonzalez can be reached on (419) 555-0182 after 5 pm."
    detect = engine._deid.detect_with_review
    # Detection misses the phone number; the scan of the redacted text must catch it.
    monkeypatch.setattr(engine._deid, "detect_with_review",
                        lambda text: ([s for s in detect(text)[0] if s.entity != "PHONE"], []))
    result = engine.process_document(make_doc([line]))
    item = next(f for f in result.findings if f.status == "review")
    assert item.review_reason == "verifier" and item.category == "PHONE"
    assert line[item.start:item.end] == "(419) 555-0182"
    assert result.gate == "REVIEW" and result.gate_reasons == {"verifier": 1}
    assert "555-0182" not in joined(result) and "[PHONE]" in joined(result)
    kept = engine.apply_decision(result, item.finding_id, "keep")
    assert "(419) 555-0182" in joined(kept) and "Maria" not in joined(kept)
    assert kept.gate == "PASS" and len(kept.findings) == len(result.findings)     # not reported again


def test_decisions_are_limited_to_review_items_and_known_actions(engine):
    result = engine.process_document(make_doc([REVIEW_LINE, LINES[0]]))
    auto = next(f for f in result.findings if f.status == "auto")
    item = next(f for f in result.findings if f.status == "review")
    with pytest.raises(ValueError):
        engine.apply_decision(result, auto.finding_id, "keep")
    with pytest.raises(ValueError):
        engine.apply_decision(result, item.finding_id, "delete")
    with pytest.raises(ValueError):
        engine.apply_decision(result, "no-such-finding", "keep")


def test_r2_7_reviewer_adds_missed_text(engine):
    line = "Lives next to the old Brightwater cannery."
    doc = make_doc([line, LINES[1]])
    result = engine.process_document(doc)
    assert "Brightwater" in joined(result)
    start = line.index("Brightwater")
    added = engine.add_finding(doc, result, "u0000", start, start + len("Brightwater"), "LOCATION")
    new = next(f for f in added.findings if f.status == "added_by_user")
    assert (new.start, new.end, new.category) == (start, start + len("Brightwater"), "LOCATION")
    assert TOKEN_RE.fullmatch(new.replacement) and new.finding_id not in {f.finding_id for f in result.findings}
    assert "Brightwater" not in joined(added) and added.gate == "PASS"
    for bad in ((5, 5), (-1, 4), (0, len(line) + 1)):
        with pytest.raises(ValueError):
            engine.add_finding(doc, result, "u0000", *bad, "LOCATION")
    with pytest.raises(ValueError):
        engine.add_finding(doc, result, "u0000", 0, 4, "NOT_A_CATEGORY")
    with pytest.raises(ValueError):
        engine.add_finding(doc, result, "no-such-unit", 0, 4, "LOCATION")


def test_r3_3_schema_rule_classifies_the_whole_cell(engine):
    units = [ContentUnit("u0000", "Gonzalez", Locator("csv_cell", row=1, col=0), column_category="PATIENT"),
             ContentUnit("u0001", " 1961-03-14 ", Locator("csv_cell", row=1, col=1), column_category="DATE"),
             ContentUnit("u0002", "", Locator("csv_cell", row=1, col=2), column_category="PHONE")]
    result = engine.process_document(CanonicalDocument("job-csv", "csv", "0" * 64, units))
    cell = result.findings[0]
    assert (cell.start, cell.end, cell.category, cell.detectors) == (0, 8, "PATIENT", ["schema"])
    assert TOKEN_RE.fullmatch(result.redacted_units["u0000"])
    assert result.redacted_units["u0001"] == " 1961 " and result.redacted_units["u0002"] == ""
    assert result.gate == "PASS"


def test_r5_4_export_rescan_finds_leftover_identifiers(engine):
    result = engine.process_document(make_doc(LINES))
    clean = ("# Note\n\n" + joined(result)).encode("utf-8")
    assert engine.rescan_export(clean) == []
    leaked = clean + b"\nCall (419) 555-0182 with results.\n"
    findings = engine.rescan_export(leaked)
    assert [f.category for f in findings] == ["PHONE"] and findings[0].status == "review"
    text = leaked.decode("utf-8")
    assert text[findings[0].start:findings[0].end] == "(419) 555-0182"
    with pytest.raises(ValueError):
        engine.rescan_export(b"\xff\xfe not utf-8")


def test_forget_drops_the_job(engine):
    doc = make_doc([REVIEW_LINE])
    result = engine.process_document(doc)
    engine.forget(doc.job_id)
    with pytest.raises(ValueError):
        engine.apply_decision(result, result.findings[0].finding_id, "keep")
