"""Tests for the expanded step 10 stages: normalize, adjudicate, verify, release gate.
Rules engine only, so no model download is needed."""

import json

from deid import DeidConfig, Deidentifier
from deid.pipeline import _FIELD_LABEL, Deidentifier as D, Span, join_name_parts, normalize_text

KEY = "k" * 40


def test_normalize_removes_invisible_characters_that_split_names():
    text, removed, index_map = normalize_text("Patient: Ma\u200bria Gon\u00adzalez")
    assert text == "Patient: Maria Gonzalez" and removed == 2
    assert index_map[11] == 12                    # "r" sits one position later in the original
    res = Deidentifier(DeidConfig(engines=("rules",), secret=KEY)).process("Patient: Ma\u200bria Gonzalez, seen today.")
    assert "Maria" not in res.text and "Gonzalez" not in res.text
    assert res.audit["invisible_chars_removed"] == 1 and res.source.startswith("Patient: Maria")


def test_adjacent_name_parts_are_joined():
    text = "Seen by Maria L. Gonzalez today"
    spans = [Span(8, 13, "PERSON", 0.9, {"openmed"}, {"openmed": 0.9}),
             Span(17, 25, "PERSON", 0.95, {"openmed"}, {"openmed": 0.95})]
    joined = join_name_parts(spans, text)
    assert [(s.start, s.end) for s in joined] == [(8, 25)]
    apart = join_name_parts([Span(0, 4, "PERSON", 0.9), Span(10, 14, "PERSON", 0.9)], "Anna and Lena")
    assert len(apart) == 2


def test_field_label_is_split_from_value():
    m = _FIELD_LABEL.match("MRN: 4482913")
    assert m and "MRN: 4482913"[m.end():] == "4482913"


def test_near_miss_routes_to_review_and_is_not_silently_passed():
    # Rule score for a hospital-like name is 0.7; with threshold 0.8 it is a below-threshold candidate.
    d = Deidentifier(DeidConfig(engines=("rules",), secret=KEY, threshold=0.8, review_floor=0.5))
    res = d.process("Seen at Lakeside Medical Center today.")
    # Caught twice: as a near miss at detection, and again by the rules rescan of the output.
    assert res.gate["status"] == "REVIEW" and res.gate["reasons"] == {"near_miss": 1, "residual_rules": 1}
    assert "Lakeside" in res.text            # not transformed, so it must not pass silently
    assert res.review[0]["entity"] == "HOSPITAL" and res.review[0]["sources"] == ["rules"]


def test_clean_note_passes_gate():
    res = Deidentifier(DeidConfig(engines=("rules",), secret=KEY)).process(
        "Patient: Maria Gonzalez  MRN: 4482913  DOB: 03/14/1961  Phone: (419) 555-0182")
    assert res.gate == {"status": "PASS", "reasons": {}}


def test_gate_counts_reasons_by_verifier():
    gate = D.release_gate([{"verifier": "rules"}, {"verifier": "model"}, {"verifier": "model"}],
                          [{"kind": "near_miss"}])
    assert gate == {"status": "REVIEW", "reasons": {"residual_rules": 1, "residual_model": 2, "near_miss": 1}}


def test_provenance_and_gate_are_in_audit_without_phi():
    res = Deidentifier(DeidConfig(engines=("rules",), secret=KEY)).process("Patient: Maria Gonzalez  MRN: 4482913")
    blob = json.dumps(res.audit)
    assert res.audit["gate"] == "PASS" and "evidence" in res.audit["spans"][0]
    for raw in ("Maria", "Gonzalez", "4482913"):
        assert raw not in blob


def test_credential_is_not_swallowed_into_hospital_name():
    res = Deidentifier(DeidConfig(engines=("rules",), secret=KEY)).process(
        "Attending: Alan Whitfield, MD     Mercy Rheumatology Associates")
    assert ", MD " in res.text


def test_url_scheme_is_not_treated_as_field_label():
    res = Deidentifier(DeidConfig(engines=("rules",), secret=KEY)).process(
        "Portal: https://portal.example.com/records/6054 today")
    assert "portal.example.com" not in res.text and "6054" not in res.text


def test_lowercase_relative_name_goes_to_review_not_auto_transform():
    d = Deidentifier(DeidConfig(engines=("rules",), secret=KEY))
    res = d.process("Spoke with her daughter alicia who manages meds.")
    assert res.gate["status"] == "REVIEW" and res.review[0]["entity"] == "PERSON"
    assert "alicia" in res.text                       # flagged for a person, not silently changed
    clean = d.process("Spoke with her daughter who manages meds. His wife is here.")
    assert clean.gate["status"] == "PASS"


# D-40: found by the release gate on Windows, where Faker writes other invented notes. Each
# identifier was replaced, but in two pieces, so the reader got two codes for one town or one
# doctor, and the reviewer two items.

def _parts(text, spans):
    return [(text[s.start:s.end], s.entity) for s in spans]


def test_d40_a_town_found_in_two_pieces_is_one_city():
    text = "Lives in North Kara, WA and works at Black Credit Union."
    spans = [Span(9, 14, "CITY", 0.8, {"rules"}, {"rules": 0.8}), Span(15, 19, "CITY", 0.9, {"gliner2"}, {"gliner2": 0.9}),
             Span(21, 23, "STATE", 0.9, {"rules"}, {"rules": 0.9})]
    assert _parts(text, join_name_parts(spans, text)) == [("North Kara", "CITY"), ("WA", "STATE")]


def test_d40_two_dates_side_by_side_stay_two_dates():
    text = "Seen 03/14/2025 04/02/2025"
    spans = [Span(5, 15, "DATE", 0.9, {"rules"}, {"rules": 0.9}), Span(16, 26, "DATE", 0.9, {"rules"}, {"rules": 0.9})]
    assert len(join_name_parts(spans, text)) == 2          # each is reduced to its own year


def test_d40_a_name_written_surname_first_is_one_name():
    for text in ("Ordering physician: NGUYEN, CHRISTOPHER MD\n", "Ordering physician: Nguyen, Christopher MD\n"):
        spans = [Span(20, 26, "DOCTOR", 0.9, {"gliner2"}, {"gliner2": 0.9}),
                 Span(28, 42, "DOCTOR", 0.9, {"gliner2"}, {"gliner2": 0.9})]
        joined = join_name_parts(spans, text)
        assert len(joined) == 1 and joined[0].entity == "DOCTOR" and text[joined[0].start:joined[0].end].startswith(text[20:39])


def test_d40_a_list_of_surnames_stays_a_list():
    text = "Seen with Drs. Lee, Park, Shah today."
    spans = [Span(15, 18, "DOCTOR", 0.9, {"rules"}, {"rules": 0.9}), Span(20, 24, "DOCTOR", 0.9, {"rules"}, {"rules": 0.9}),
             Span(26, 30, "DOCTOR", 0.9, {"rules"}, {"rules": 0.9})]
    assert _parts(text, join_name_parts(spans, text)) == [("Lee", "DOCTOR"), ("Park", "DOCTOR"), ("Shah", "DOCTOR")]
