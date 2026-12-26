"""Editing in the document's own layout and checks with progress (contract 0.8.0, D-46): give an
item another type, take a decision back, type over the shared wording, follow and stop a check.
Synthetic data only; rules detector."""

import pytest

from contracts import CanonicalDocument, Cancelled, ContentUnit, Locator, PrivacyEngine, WordingRefused
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault

LINES = ["Patient: Maria Gonzalez  MRN: 4482913",
         "Spoke with her daughter alicia who manages meds.",
         "Assessment: seropositive RA; methotrexate 15 mg weekly."]


def doc(lines=LINES, job="job-e"):
    units = [ContentUnit(f"u{i}", line, Locator("text", paragraph=i)) for i, line in enumerate(lines)]
    return CanonicalDocument(job, "txt", "0" * 64, units)


def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def item(result, text, d):
    units = {u.unit_id: u.text for u in d.units}
    return next(f for f in result.findings if units[f.unit_id][f.start:f.end] == text)


def test_d46_the_engine_has_the_new_abilities():
    assert isinstance(engine(), PrivacyEngine)


def test_d46_an_item_given_another_type_gets_that_type_s_code_and_counts_as_decided():
    e, d = engine(), doc()
    result = e.process_document(d)
    name = item(result, "Maria Gonzalez", d)
    result = e.retype_finding(result, name.finding_id, "PERSON")
    again = next(f for f in result.findings if f.finding_id == name.finding_id)
    assert again.category == "PERSON" and again.replacement.startswith("[PERSON-")
    assert result.redacted_units["u0"].startswith("Patient: [PERSON-")
    assert again.status in ("removed_by_user", "added_by_user")
    with pytest.raises(ValueError):
        e.retype_finding(result, name.finding_id, "WORDING")
    with pytest.raises(ValueError):
        e.retype_finding(result, name.finding_id, "NOT_A_TYPE")


def test_d46_a_review_item_given_a_type_is_replaced():
    e, d = engine(), doc()
    result = e.process_document(d)
    review = next(f for f in result.findings if f.status == "review")
    result = e.retype_finding(result, review.finding_id, "PERSON")
    again = next(f for f in result.findings if f.finding_id == review.finding_id)
    assert again.status == "removed_by_user" and again.replacement.startswith("[PERSON-")


def test_d46_a_decision_is_taken_back_and_done_again():
    e, d = engine(), doc()
    first = e.process_document(d)
    review = next(f for f in first.findings if f.status == "review")
    kept = e.apply_decision(first, review.finding_id, "keep")
    assert next(f for f in kept.findings if f.finding_id == review.finding_id).status == "kept_by_user"
    back = e.apply_decision(kept, review.finding_id, "reopen")
    again = next(f for f in back.findings if f.finding_id == review.finding_id)
    assert again.status == "review" and back.gate == first.gate
    assert back.redacted_units == first.redacted_units
    removed = e.apply_decision(back, review.finding_id, "remove")
    assert next(f for f in removed.findings if f.finding_id == review.finding_id).status == "removed_by_user"
    name = item(first, "Maria Gonzalez", d)
    retyped = e.retype_finding(first, name.finding_id, "PERSON")
    restored = e.apply_decision(retyped, name.finding_id, "reopen")
    back_name = next(f for f in restored.findings if f.finding_id == name.finding_id)
    assert back_name.category == name.category and back_name.status == name.status


def test_d46_the_reviewer_types_over_the_shared_wording():
    e, d = engine(), doc()
    result = e.process_document(d)
    start = LINES[1].index("Spoke")
    end = LINES[1].index(" who")
    result = e.reword(d, result, "u1", start, end, "Spoke with a family member")
    assert result.redacted_units["u1"].startswith("Spoke with a family member who manages meds.")
    edit = next(f for f in result.findings if f.category == "WORDING")
    assert edit.status == "added_by_user" and edit.replacement == "Spoke with a family member"
    inside = [f for f in result.findings if f.unit_id == "u1" and f.category != "WORDING"
              and edit.start <= f.start and f.end <= edit.end]
    assert all(f.status != "review" for f in inside)                       # decided by the reviewer's words
    assert result.gate != "BLOCK"
    gone = e.apply_decision(result, edit.finding_id, "undo")
    assert "Spoke with" in gone.redacted_units["u1"] and not any(f.category == "WORDING" for f in gone.findings)
    deleted = e.reword(d, result, "u2", LINES[2].index(" methotrexate"), LINES[2].index("."), "")
    assert deleted.redacted_units["u2"] == "Assessment: seropositive RA;."


def test_d46_typed_wording_with_an_identifier_is_refused():
    e, d = engine(), doc()
    result = e.process_document(d)
    with pytest.raises(WordingRefused) as refused:
        e.reword(d, result, "u2", 0, len("Assessment"), "Call Maria Gonzalez at (419) 555-0182")
    assert refused.value.category in ("PHONE", "PATIENT", "PERSON")


def test_d46_typed_wording_may_not_cut_through_an_item():
    e, d = engine(), doc()
    result = e.process_document(d)
    with pytest.raises(ValueError):
        e.reword(d, result, "u0", 0, LINES[0].index("Gonzalez"), "Name:")   # ends inside the name


def test_d46_a_check_reports_its_progress_and_can_be_stopped():
    e, d = engine(), doc(LINES * 4, job="job-p")
    seen = []
    result = e.process_document(d, progress=lambda done, total: seen.append((done, total)) or True)
    assert result.findings and seen and seen[-1][0] == seen[-1][1]
    assert all(a[0] <= b[0] for a, b in zip(seen, seen[1:]))
    stopped = engine()
    with pytest.raises(Cancelled):
        stopped.process_document(doc(LINES * 4, job="job-q"), progress=lambda done, total: done < 3)
    assert "job-q" not in stopped._jobs                                   # nothing of the stopped check is kept
