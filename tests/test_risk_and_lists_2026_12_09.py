"""Table risk and the clinic's word lists (contract 0.9.0, D-47). Synthetic data only; rules detector."""

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from deid import risk
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault

HEADER = ["MRN", "Age", "Sex", "ZIP", "Diagnosis"]
ROWS = [
    ["4482913", "47", "F", "43604", "Rheumatoid arthritis"],
    ["5519027", "43", "F", "43604", "Rheumatoid arthritis"],
    ["6603318", "41", "F", "43604", "Rheumatoid arthritis"],
    ["7730215", "45", "F", "43604", "Rheumatoid arthritis"],
    ["8812046", "48", "F", "43604", "Rheumatoid arthritis"],
    ["9921357", "72", "M", "43612", "Gout"],
]


def table(rows=ROWS, header=HEADER, job="job-r"):
    units = []
    for r, cells in enumerate([header] + rows):
        for c, text in enumerate(cells):
            units.append(ContentUnit(f"c{r}_{c}", text, Locator("csv_cell", row=r, col=c)))
    return CanonicalDocument(job, "csv", "0" * 64, units)


def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def test_d47_rows_that_stand_alone_are_counted_on_the_version_to_share():
    e, d = engine(), table()
    result = e.process_document(d)
    found = e.table_risk(d, result)
    assert found["applies"] and found["k"] == 5 and found["rows"] == 6
    assert {c["kind"] for c in found["columns"]} == {"age", "sex", "zip", "diagnosis"}
    assert found["at_risk"] == 6                    # every age differs: no row shares its details with four others
    best = found["suggestions"][0]
    assert (best["name"], best["action"]) == ("Age", "age_band") and best["at_risk_after"] == 1
    plain = CanonicalDocument("job-t", "txt", "0" * 64, [ContentUnit("u0", "Age 47", Locator("text", paragraph=0))])
    assert not e.table_risk(plain, e.process_document(plain))["applies"]


def test_d47_a_column_is_coarsened_as_the_reviewer_s_wording():
    e, d = engine(), table()
    result = e.process_document(d)
    result = e.coarsen_column(d, result, 0, 1, "age_band")
    assert [result.redacted_units[f"c{r}_1"] for r in range(1, 7)] == ["40-49"] * 5 + ["70-79"]
    assert e.table_risk(d, result)["at_risk"] == 1
    again = e.coarsen_column(d, result, 0, 1, "drop")           # a second coarsening takes the first one's place
    assert [again.redacted_units[f"c{r}_1"] for r in range(1, 7)] == [""] * 6
    with pytest.raises(ValueError):
        e.coarsen_column(d, result, 0, 0, "age_band")           # the MRN column is not one to coarsen


@pytest.mark.parametrize("value, action, coarse", [
    ("47", "age_band", "40-49"), ("90+", "age_band", "90+"), ("1961", "decade", "1960s"), ("436**", "drop", ""),
    ("unknown", "age_band", "unknown"),
])
def test_d47_coarsening(value, action, coarse):
    assert risk.coarsen(value, action) == coarse


def test_d47_always_and_never_lists_apply_to_the_next_file():
    e = engine()
    e.set_word_lists([("Dr. Okonkwo-Baptiste", "DOCTOR"), ("Larkspur Wing", "LOCATION")], ["Heberden"])
    d = CanonicalDocument("job-w", "txt", "0" * 64, [
        ContentUnit("u0", "Seen by dr. okonkwo-baptiste in the Larkspur Wing.", Locator("text", paragraph=0)),
        ContentUnit("u1", "Patient: Maria Gonzalez. Exam notable for Heberden nodes.", Locator("text", paragraph=1)),
    ])
    result = e.process_document(d)
    shared = result.redacted_units["u0"]
    assert "okonkwo" not in shared.lower() and "[DOCTOR-" in shared and "[LOCATION-" in shared
    listed = [f for f in result.findings if "clinic_list" in f.detectors]
    assert {f.category for f in listed} == {"DOCTOR", "LOCATION"} and all(f.status == "auto" for f in listed)
    kept = [f for f in result.findings if d.units[1].text[f.start:f.end] == "Heberden"]
    assert all(f.status == "kept_by_user" and f.review_reason == "clinic_list" for f in kept)
    assert "Heberden" in result.redacted_units["u1"] and "Maria" not in result.redacted_units["u1"]
    e.set_word_lists([], [])
    assert "okonkwo" in e.process_document(CanonicalDocument("job-x", "txt", "0" * 64, [d.units[0]])).redacted_units["u0"].lower()


@pytest.mark.parametrize("never", ["4482913", "maria@example.org", "www.example.org", "03/14/1961", "x"])
def test_d47_a_never_list_cannot_hold_numbers_dates_or_addresses(never):
    with pytest.raises(ValueError):
        engine().set_word_lists([], [never])


def test_d47_an_always_list_needs_a_type():
    with pytest.raises(ValueError):
        engine().set_word_lists([("Larkspur Wing", "WORDING")], [])


def test_d47_an_always_list_phrase_takes_the_place_of_a_part_of_it_found_by_a_detector():
    e = engine()
    e.set_word_lists([("Larkspur Wing", "LOCATION")], [])
    d = CanonicalDocument("job-y", "txt", "0" * 64, [ContentUnit("u0", "Seen in the Larkspur Wing today.", Locator("text", paragraph=0))])
    job_findings = []

    class Part:                                   # a detector that reports a part of the phrase, as a model did
        entity, start, end, score, sources = "CITY", 12, 20, 0.6, {"gliner2"}

    original = e._deid.detect_with_review
    e._deid.detect_with_review = lambda text: ([Part()], []) if "Larkspur" in text else original(text)
    try:
        result = e.process_document(d)
    finally:
        e._deid.detect_with_review = original
    job_findings = [(d.units[0].text[f.start:f.end], f.category) for f in result.findings]
    assert job_findings == [("Larkspur Wing", "LOCATION")]
    assert result.redacted_units["u0"].startswith("Seen in the [LOCATION-")
