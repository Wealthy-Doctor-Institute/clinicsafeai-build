"""Unit tests. Rules-only engine so the suite runs without model downloads."""

import json
from datetime import datetime

import pytest

from deid import DeidConfig, Deidentifier
from deid.pipeline import Span, merge_spans
from deid.recognizers import chunk_text
from deid.transform import Transformer, shift_date

NOTE = (
    "Patient: Maria L. Gonzalez    MRN: 4482913    DOB: 03/14/1961\n"
    "Phone: (419) 555-0182   Fax: 419-555-0199   Email: maria@example.com\n"
    "SSN: 123-45-6789. Member ID: BHP-77120934. Address: 1420 Oak Street, Toledo, OH 43604.\n"
    "Ms. Gonzalez is a 65-year-old seen on October 2, 2026.\n"
)


@pytest.fixture(scope="module")
def sh():
    return Deidentifier(DeidConfig(engines=("rules",), mode="safe_harbor", secret="k1"))


@pytest.fixture()
def sur(monkeypatch):
    monkeypatch.setenv("DEID_RESEARCH_BUILD", "1")       # surrogate mode is research-only (D-3)
    return Deidentifier(DeidConfig(engines=("rules",), mode="surrogate", secret="k1"))


def types(res):
    return {r.entity for r in res.replacements if r.action != "keep"}


def test_structured_identifiers_detected(sh):
    res = sh.process(NOTE)
    for ent in {"PATIENT", "MRN", "DATE", "PHONE", "FAX", "EMAIL", "SSN", "HEALTH_PLAN", "STREET", "CITY", "ZIP"}:
        assert ent in types(res), ent
    for raw in ["Gonzalez", "4482913", "03/14", "555-0182", "555-0199", "maria@example.com", "123-45-6789",
                "77120934", "1420 Oak", "Toledo", "43604", "October 2"]:
        assert raw not in res.text, raw


def test_safe_harbor_generalizations(sh):
    res = sh.process(NOTE)
    assert "1961" in res.text and "2026" in res.text      # year retained
    assert "436**" in res.text                            # ZIP3 retained
    assert "OH" in res.text                               # state permitted
    assert "65-year-old" in res.text                      # age <= 89 permitted


def test_restricted_zip3_and_age_over_89(sh):
    res = sh.process("Address: 12 Elm Street, Laramie, WY 82101.")
    assert "000**" in res.text                            # 821 is a restricted ZIP3 -> 000
    res = sh.process("Address: 12 Elm Street, Toledo, OH 43604.")
    assert "436**" in res.text
    res = sh.process("She is a 93-year-old seen on 01/05/2026.")
    assert "90+-year-old" in res.text
    assert "2026" not in res.text                         # year withheld when age > 89 present


def test_surrogates_are_consistent_and_keyed(sur):
    a = sur.process("Patient: Maria Gonzalez. Ms. Gonzalez called.", group_id="g")
    b = sur.process("Patient: Maria Gonzalez returned.", group_id="g")
    sur_a = a.text.split("Patient: ")[1].split(".")[0]
    assert sur_a in b.text
    last = sur_a.split()[-1]
    assert f"Ms. {last}" in a.text                         # token-consistent surname
    other = Deidentifier(DeidConfig(engines=("rules",), mode="surrogate", secret="k2"))
    assert sur_a not in other.process("Patient: Maria Gonzalez returned.", group_id="g").text


def test_date_shift_preserves_intervals(sur):
    res = sur.process("Seen 03/01/2026 and again 03/15/2026.", group_id="p9")
    d = [r.new_text for r in res.replacements if r.entity == "DATE"]
    d0, d1 = (datetime.strptime(x, "%m/%d/%Y") for x in d)
    assert (d1 - d0).days == 14
    assert "03/01/2026" not in res.text


@pytest.mark.parametrize("value,days,expected", [
    ("03/14/1961", -10, "03/04/1961"),
    ("3/4/2024", 1, "3/5/2024"),
    ("October 2, 2026", -2, "September 30, 2026"),
    ("2026-10-02", 30, "2026-11-01"),
    ("Oct 2", 1, "Oct 3"),
    ("10/05/2026", -78, "07/19/2026"),
    ("yesterday", 5, None),
])
def test_shift_date_formats(value, days, expected):
    assert shift_date(value, days) == expected


def test_merge_union_and_type_preference():
    spans = [Span(0, 10, "PERSON", 0.6, {"spacy"}), Span(0, 10, "PATIENT", 0.9, {"gliner2"}),
             Span(8, 14, "PERSON", 0.5, {"nvidia"}), Span(20, 25, "FAX", 0.9, {"rules"}),
             Span(20, 25, "PHONE", 1.0, {"gliner2"})]
    m = merge_spans(spans)
    assert [(s.start, s.end, s.entity) for s in m] == [(0, 14, "PATIENT"), (20, 25, "FAX")]


def test_audit_contains_no_raw_phi(sh):
    res = sh.process(NOTE)
    blob = json.dumps(res.audit)
    for raw in ["Gonzalez", "4482913", "123-45-6789", "maria@example.com"]:
        assert raw not in blob


def test_residual_scan_flags_unprotected_patterns(sh):
    hits = sh.residual("Leftover SSN 987-65-4320 in text", protected=[])
    assert any(h["entity"] == "SSN" for h in hits)
    assert sh.residual("Leftover [SSN] in text", protected=[]) == []


def test_chunking_covers_text():
    text = ("Sentence number %d is here. " * 200) % tuple(range(200))
    chunks = list(chunk_text(text, 500))
    assert "".join(c for _, c in chunks) == text
    assert all(text[o:o + len(c)] == c for o, c in chunks)
    assert max(len(c) for _, c in chunks) <= 500


def test_eponyms_not_redacted(sh):
    res = sh.process("History of Sjogren syndrome and Raynaud phenomenon.")
    assert res.text == "History of Sjogren syndrome and Raynaud phenomenon."


def test_transformer_rejects_bad_mode():
    with pytest.raises(ValueError):
        Transformer("encrypt", "k")
