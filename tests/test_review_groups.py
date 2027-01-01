"""One decision for every place of a value (R2.6, D-53, contract 0.12.0). Synthetic data only; rules detector."""

import hashlib

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.groups import group_key
from deid.vault import InMemoryTokenVault

VISITS = [f"Visit {n}: spoke with her daughter alicia about meds." for n in range(10)]
LINES = ["Patient: Maria Gonzalez  MRN: 4482913", *VISITS, "Met with nurse grace about the plan."]


def make_doc(lines: list[str], job_id: str = "job-g", hidden: tuple[int, ...] = ()) -> CanonicalDocument:
    units = [ContentUnit(f"u{i:04d}", line, Locator("text", paragraph=i), hidden=i in hidden)
             for i, line in enumerate(lines)]
    return CanonicalDocument(job_id, "txt", hashlib.sha256("\n".join(lines).encode()).hexdigest(), units)


@pytest.fixture()
def engine() -> ClinicPrivacyEngine:
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def written(doc: CanonicalDocument, f) -> str:
    return next(u.text for u in doc.units if u.unit_id == f.unit_id)[f.start:f.end]


def alicias(doc: CanonicalDocument, result) -> list:
    return [f for f in result.findings if written(doc, f).lower() == "alicia"]


def test_r2_6_d53_ten_places_of_one_lower_case_name_are_one_group(engine):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    found = alicias(doc, result)
    assert len(found) == 10 and {f.status for f in found} == {"review"}
    assert len({f.group for f in found}) == 1 and found[0].group is not None
    assert {f.group_size for f in found} == {10}
    grace = next(f for f in result.findings if written(doc, f) == "grace")
    assert grace.group != found[0].group and grace.group_size == 1


def test_r2_6_d53_one_decision_with_scope_same_leaves_nothing_to_check(engine):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    first = alicias(doc, result)[0]
    after = engine.apply_decision(result, first.finding_id, "remove", scope="same")
    assert {f.status for f in alicias(doc, after)} == {"removed_by_user"}
    assert sum(f.status == "review" for f in after.findings) == 1          # only "grace" is left
    assert all("alicia" not in text for text in after.redacted_units.values())


def test_r2_6_d53_scope_one_still_decides_one_item(engine):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    first = alicias(doc, result)[0]
    after = engine.apply_decision(result, first.finding_id, "keep")
    statuses = [f.status for f in alicias(doc, after)]
    assert statuses.count("kept_by_user") == 1 and statuses.count("review") == 9


def test_d53_case_and_spacing_variants_share_a_key_and_types_keep_groups_apart():
    assert group_key("PERSON", "Grace  Liu") == group_key("PERSON", "grace liu") == group_key("PERSON", "Liu, Grace")
    assert group_key("MRN", "448-2913") == group_key("MRN", "4482913") != group_key("MRN", "0448-2913")       # F-19
    assert group_key("PHONE", "(419) 555-0182") == group_key("PHONE", "419.555.0182")
    assert group_key("PERSON", "alicia") != group_key("PATIENT", "alicia")


def test_d53_the_same_text_under_two_types_is_two_groups(engine):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    first, second = alicias(doc, result)[:2]
    result = engine.retype_finding(result, first.finding_id, "ORGANIZATION")
    groups = {f.finding_id: f.group for f in alicias(doc, result)}
    assert groups[first.finding_id] != groups[second.finding_id]
    assert next(f for f in alicias(doc, result) if f.finding_id == second.finding_id).group_size == 9


def test_d53_items_in_hidden_content_are_in_no_group(engine):
    doc = make_doc(LINES, hidden=(3,))
    result = engine.process_document(doc)
    hidden = [f for f in alicias(doc, result) if f.unit_id == "u0003"]
    shown = [f for f in alicias(doc, result) if f.unit_id != "u0003"]
    assert hidden and all(f.group is None and f.group_size == 1 for f in hidden)
    assert {f.group_size for f in shown} == {9}
    after = engine.apply_decision(result, shown[0].finding_id, "keep", scope="same")
    assert next(f for f in after.findings if f.finding_id == hidden[0].finding_id).status == "review"


def test_d53_reopen_with_scope_same_takes_back_the_whole_group_decision(engine):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    first, second = alicias(doc, result)[:2]
    result = engine.apply_decision(result, second.finding_id, "remove")         # decided on its own first
    result = engine.apply_decision(result, first.finding_id, "keep", scope="same")
    assert {f.status for f in alicias(doc, result)} == {"kept_by_user", "removed_by_user"}
    back = engine.apply_decision(result, first.finding_id, "reopen", scope="same")
    status = {f.finding_id: f.status for f in alicias(doc, back)}
    assert status[second.finding_id] == "removed_by_user"                      # not part of the group decision
    assert sorted(status.values()).count("review") == 9


def test_d53_a_group_decision_leaves_items_replaced_without_a_question(engine):
    doc = make_doc([*LINES, "Called her daughter Alicia back."])
    result = engine.process_document(doc)
    asked = [f for f in alicias(doc, result) if f.status == "review"]
    auto = [f for f in alicias(doc, result) if f.status == "auto"]
    assert asked and auto and auto[0].group == asked[0].group
    after = engine.apply_decision(result, asked[0].finding_id, "keep", scope="same")
    assert next(f for f in after.findings if f.finding_id == auto[0].finding_id).status == "auto"
    assert "Alicia back" not in after.redacted_units[auto[0].unit_id]


def test_d25_d53_a_kept_group_passes_the_download_rescan_at_every_place(engine):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    result = engine.apply_decision(result, alicias(doc, result)[0].finding_id, "keep", scope="same")
    grace = next(f for f in result.findings if f.status == "review")
    result = engine.apply_decision(result, grace.finding_id, "remove")
    shared = "\n".join(result.redacted_units[u.unit_id] for u in doc.units).encode()
    assert shared.count(b"alicia") == 10
    assert engine.rescan_export(shared, result) == []


def test_d53_a_group_decision_works_the_file_out_again_once(engine, monkeypatch):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    calls = []
    real = engine._refresh
    monkeypatch.setattr(engine, "_refresh", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    engine.apply_decision(result, alicias(doc, result)[0].finding_id, "remove", scope="same")
    assert len(calls) == 1


def test_d53_an_unknown_scope_is_refused(engine):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    with pytest.raises(ValueError):
        engine.apply_decision(result, alicias(doc, result)[0].finding_id, "remove", scope="all")
