"""Name propagation and variant linking within one document (spec 9.2, 15; R2.7, R4.2, R4.3).

A patient named once in full is often written later as a surname, a first name or "Last, First".
Every such mention must be replaced, and with the same token as the full name, so the AI sees one
person. Synthetic data only.
"""

import hashlib
import re

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.names import NameIndex, name_key
from deid.pipeline import DeidConfig, Deidentifier
from deid.vault import InMemoryTokenVault
from deid.vault.tokens import TOKEN_RE


def make_doc(lines, job_id="job-names"):
    units = [ContentUnit(f"u{i:04d}", line, Locator("text", paragraph=i)) for i, line in enumerate(lines)]
    return CanonicalDocument(job_id, "txt", hashlib.sha256("\n".join(lines).encode()).hexdigest(), units)


@pytest.fixture()
def vault():
    return InMemoryTokenVault()


@pytest.fixture()
def engine(vault):
    return ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())


def redacted(result):
    return "\n".join(result.redacted_units.values())


def tokens(text, category=None):
    found = [m.group(0) for m in TOKEN_RE.finditer(text)]
    return [t for t in found if category is None or t.startswith(f"[{category}-")]


# -- name_key ---------------------------------------------------------------------------------
@pytest.mark.parametrize("value, key", [
    ("Mary Johnson", ("mary", "johnson")),
    ("MARY JOHNSON", ("mary", "johnson")),
    ("Johnson, Mary", ("mary", "johnson")),
    ("Ms. Mary A. Johnson", ("mary", "johnson")),
    ("Kimberly Collins, MD", ("kimberly", "collins")),
    ("Dr. Collins", ("collins",)),
    ("José Peña-Álvarez", ("josé", "peña-álvarez")),
    ("Zoë O'Brien Jr.", ("zoë", "o'brien")),
])
def test_name_key_ignores_titles_initials_credentials_and_order(value, key):
    assert name_key(value) == key


def test_shared_part_has_two_owners_and_links_to_neither():
    idx = NameIndex()
    idx.add("PATIENT", "Mary Johnson")
    idx.add("PERSON", "Paul Johnson")
    assert idx.owner("PERSON", "Johnson") is None
    assert idx.owner("PERSON", "Mary") == ("mary", "johnson")


def test_doctor_mention_never_links_to_a_patient():
    idx = NameIndex()
    idx.add("PATIENT", "Mary Johnson")
    assert idx.owner("DOCTOR", "Johnson") is None
    assert idx.owner("PERSON", "Johnson") == ("mary", "johnson")


# -- engine: one document ----------------------------------------------------------------------
def test_spec_9_2_name_variants_in_a_document_get_the_full_name_token(engine):
    doc = make_doc([
        "Patient: Mary Johnson  MRN: 4482913",
        "Johnson, Mary was seen for follow-up.",
        "Ms. Johnson reports less joint pain.",
        "Mary will return in six weeks.",
    ])
    result = engine.process_document(doc)
    out = redacted(result)
    assert "Mary" not in out and "Johnson" not in out
    assert "Ms. [PATIENT-" in out
    patient = set(tokens(out, "PATIENT"))
    assert len(patient) == 1, out
    assert not tokens(out, "PERSON")
    assert result.gate == "PASS"


def test_r4_3_a_name_seen_in_one_unit_is_found_in_every_other_unit(engine):
    doc = make_doc([
        "Patient: Wilhelmina Okafor",
        "Labs: CRP 12.4 mg/L.",
        "Wilhelmina reports improvement. Okafor family declines home care.",
    ])
    result = engine.process_document(doc)
    out = redacted(result)
    assert "Wilhelmina" not in out and "Okafor" not in out
    assert len(set(tokens(out, "PATIENT"))) == 1
    propagated = [f for f in result.findings if f.detectors == ["propagation"]]
    assert {doc.units[2].text[f.start:f.end] for f in propagated} == {"Wilhelmina", "Okafor"}
    assert all(f.status == "auto" and f.category == "PATIENT" for f in propagated)


def test_a_surname_shared_by_two_people_is_replaced_but_linked_to_neither(engine):
    doc = make_doc([
        "Patient: Mary Johnson",
        "Accompanied by husband Mr. Paul Johnson.",
        "Johnson called back about the refill.",
    ])
    out = redacted(engine.process_document(doc))
    assert "Johnson" not in out and "Paul" not in out
    mary = tokens(out.splitlines()[0])[0]
    paul = tokens(out.splitlines()[1])[0]
    shared = tokens(out.splitlines()[2])[0]
    assert len({mary, paul, shared}) == 3


def test_a_doctor_who_shares_the_patients_surname_keeps_a_separate_token(engine):
    doc = make_doc(["Patient: Mary Johnson", "Seen by Dr. Johnson today."])
    out = redacted(engine.process_document(doc))
    assert len(tokens(out, "PATIENT")) == 1 and len(tokens(out, "DOCTOR")) == 1


def test_a_name_part_that_is_also_a_common_word_becomes_a_review_item(engine):
    """When the words around it do not settle it (D-49), such a mention is asked about."""
    doc = make_doc(["Patient: May Chen", "Thanks to May.", "Chen tolerated the infusion."])
    result = engine.process_document(doc)
    out = redacted(result)
    review = [f for f in result.findings if f.status == "review" and f.detectors == ["propagation"]]
    assert [doc.units[1].text[f.start:f.end] for f in review] == ["May"]
    assert "to May" not in out                    # hidden behind a category tag until decided
    assert "Chen" not in out
    assert result.gate == "REVIEW"


def test_d49_a_name_part_used_as_a_word_is_neither_replaced_nor_asked(engine):
    """"May we call" is the verb: the grammar settles it (D-49)."""
    doc = make_doc(["Patient: May Chen", "May we call the pharmacy?", "Chen tolerated the infusion."])
    result = engine.process_document(doc)
    assert "May we call the pharmacy?" in redacted(result) and "Chen" not in redacted(result)
    assert not [f for f in result.findings if f.status == "review"]


def test_lower_case_words_are_not_propagated(engine):
    doc = make_doc(["Patient: Faith Morgan", "She has faith in the plan; Morgan agrees."])
    out = redacted(engine.process_document(doc))
    assert "faith in the plan" in out and "Morgan" not in out


def test_r2_7_a_reviewer_added_name_is_propagated_with_one_token(engine):
    doc = make_doc(["Wilhelmina Okafor came in today.", "Wilhelmina reports improvement."])
    result = engine.process_document(doc)
    assert "Wilhelmina" in redacted(result)      # the rules detector has no label to go on
    result = engine.add_finding(doc, result, "u0000", 0, len("Wilhelmina Okafor"), "PATIENT")
    out = redacted(result)
    assert "Wilhelmina" not in out and "Okafor" not in out
    assert len(set(tokens(out, "PATIENT"))) == 1


def test_restoring_a_linked_token_gives_the_full_name(engine, vault):
    doc = make_doc(["Patient: Mary Johnson", "Ms. Johnson reports less pain."])
    out = redacted(engine.process_document(doc))
    token = tokens(out, "PATIENT")[0]
    text, restored, unknown = vault.restore(f"Plan for {token}: continue methotrexate.")
    assert text == "Plan for Mary Johnson: continue methotrexate." and restored == 1 and unknown == []


def test_name_tokens_stay_the_same_across_documents(engine):
    first = redacted(engine.process_document(make_doc(["Patient: Mary Johnson"], "job-a")))
    second = redacted(engine.process_document(make_doc(["Johnson, Mary", "Patient: Mary Johnson"], "job-b")))
    assert set(tokens(first)) == set(tokens(second))


# -- pipeline (evaluation harness path) ----------------------------------------------------------
def test_pipeline_process_propagates_within_a_note(vault):
    d = Deidentifier(DeidConfig(engines=("rules",), mode="tokenize", vault=vault, secret="x"))
    res = d.process("Patient: Wilhelmina Okafor\nLabs normal. Wilhelmina reports improvement.")
    assert "Wilhelmina" not in res.text and "Okafor" not in res.text
    assert len(set(re.findall(r"\[PATIENT-[0-9A-Z]{6}\]", res.text))) == 1


# -- a model's low-confidence guess on a known name part ------------------------------------------
def test_a_review_item_on_a_known_name_part_is_promoted_to_a_replacement():
    from deid.pipeline import Span, link_names
    text = "Patient: Thaddeus Okafor\nThaddeus reports improvement. May we call?"
    full = Span(9, 24, "PATIENT", 0.9, {"rules"}, {"rules": 0.9})
    weak = {"kind": "near_miss", "entity": "PERSON", "start": 25, "end": 33, "score": 0.2, "sources": ["gliner2"]}
    spans, review = link_names(text, [full], [weak])
    assert [(text[s.start:s.end], s.entity, s.canonical) for s in spans] == [
        ("Thaddeus Okafor", "PATIENT", "Thaddeus Okafor"), ("Thaddeus", "PATIENT", "Thaddeus Okafor")]
    assert review == []


def test_engine_promotes_a_model_review_item_on_a_known_name_part(engine, monkeypatch):
    from deid.pipeline import Span
    real = engine._deid.detect_with_review

    def fake(text):
        spans, review = real(text)
        if text.startswith("Thaddeus reports"):
            review = review + [{"kind": "near_miss", "entity": "PERSON", "start": 0, "end": 8, "score": 0.2,
                                "sources": ["gliner2"]}]
        return spans, review

    monkeypatch.setattr(engine._deid, "detect_with_review", fake)
    assert Span                                       # imported for clarity of the scenario
    result = engine.process_document(make_doc(["Patient: Thaddeus Okafor", "Thaddeus reports improvement."]))
    out = redacted(result)
    assert "Thaddeus" not in out and len(set(tokens(out, "PATIENT"))) == 1
    assert result.gate == "PASS"
    promoted = [f for f in result.findings if f.unit_id == "u0001"]
    assert [(f.status, f.detectors) for f in promoted] == [("auto", ["gliner2", "propagation"])]


# -- relatives, second-check items and decisions (found with the models in the end-to-end test) ----
def _with_review_item(engine, monkeypatch, line_start, start, end, entity, kind="near_miss"):
    real = engine._deid.detect_with_review

    def fake(text):
        spans, review = real(text)
        if text.startswith(line_start):
            review = review + [{"kind": kind, "entity": entity, "start": start, "end": end, "score": 0.2,
                                "sources": ["gliner2"]}]
        return spans, review

    monkeypatch.setattr(engine._deid, "detect_with_review", fake)


def test_a_second_check_item_on_a_known_name_part_is_promoted(engine, monkeypatch):
    import deid.engine as eng
    monkeypatch.setitem(eng._REVIEW_REASON, "near_miss", "verifier")
    _with_review_item(engine, monkeypatch, "Johnson called", 0, 7, "PERSON")
    result = engine.process_document(make_doc(["Patient: Mary Johnson", "Johnson called back."]))
    out = redacted(result)
    assert "Johnson" not in out and len(set(tokens(out, "PATIENT"))) == 1 and result.gate == "PASS"


def test_removing_a_review_item_that_names_the_patient_gives_the_patients_token(engine):
    doc = make_doc(["Patient: May Chen", "Thanks to May."])
    result = engine.process_document(doc)
    item = next(f for f in result.findings if f.status == "review")
    result = engine.apply_decision(result, item.finding_id, "remove")
    out = redacted(result)
    assert len(set(tokens(out, "PATIENT"))) == 1 and "to May" not in out


def test_a_name_after_a_family_word_is_a_relative_even_if_a_model_says_patient(engine, monkeypatch):
    real = engine._deid.detect_with_review

    def fake(text):
        from deid.pipeline import Span
        spans, review = real(text)
        if text.startswith("Spoke with"):
            at = text.index("Alicia Johnson")
            spans = [s for s in spans if not (s.start < at + 14 and at < s.end)]
            spans.append(Span(at, at + 14, "PATIENT", 0.9, {"gliner2"}, {"gliner2": 0.9}))
            spans.sort(key=lambda s: s.start)
        return spans, review

    monkeypatch.setattr(engine._deid, "detect_with_review", fake)
    doc = make_doc(["Patient: Mary Johnson", "Spoke with her daughter Alicia Johnson.", "Johnson agreed."])
    result = engine.process_document(doc)
    out = redacted(result).splitlines()
    assert tokens(out[1])[0].startswith("[PERSON-")
    assert len({tokens(out[0])[0], tokens(out[1])[0], tokens(out[2])[0]}) == 3


def test_a_common_word_name_part_right_after_a_title_or_patient_label_is_replaced(engine):
    doc = make_doc(["Patient: Holly Brennan", "Patient Holly agreed to come in. Holly is a shrub."])
    result = engine.process_document(doc)
    out = redacted(result).splitlines()[1]
    assert out.startswith("Patient [PATIENT-")           # labelled: replaced automatically
    assert len(set(tokens(redacted(result), "PATIENT"))) == 1
    review = [f for f in result.findings if f.status == "review" and f.unit_id == "u0001"]
    assert len(review) == 1                               # the unlabelled "Holly" is still only reviewed


# --- Recall on the synthetic benchmark (D-23): the 11 misses per 40 notes were relatives' first
# names written in lower case after a family word (10, held for review) and a title or suffix left
# next to a replaced name (1: "Mrs." or "DVM"). Synthetic data only.

def _with_model(monkeypatch, found):
    """Add what a model (GLiNER2) reported on top of the rules: [(text, entity, score)]."""
    from presidio_analyzer import RecognizerResult

    import deid.pipeline as pipeline
    real = pipeline.raw_results

    def raw(analyzer, text):
        out = list(real(analyzer, text))
        for value, entity, score in found:
            for m in re.finditer(rf"(?<!\w){re.escape(value)}(?!\w)", text):
                out.append(RecognizerResult(entity, m.start(), m.end(), score,
                                            recognition_metadata={"engine": "gliner2"}))
        return out

    monkeypatch.setattr(pipeline, "raw_results", raw)


def test_d23_a_lower_case_first_name_after_a_family_word_is_replaced(engine, monkeypatch):
    _with_model(monkeypatch, [("alicia", "PERSON", 0.62), ("jamal", "PERSON", 0.55)])
    doc = make_doc(["Patient: Mary Johnson", "Spoke with her daughter alicia who manages meds.",
                    "Her son, jamal, drives her."])
    result = engine.process_document(doc)
    out = redacted(result)
    assert "alicia" not in out and "jamal" not in out
    assert [t[1:7] for t in tokens(out) if not t.startswith("[PATIENT")] == ["PERSON", "PERSON"]
    assert not [f for f in result.findings if f.status == "review"]          # replaced, not asked


def test_d23_lower_case_names_elsewhere_are_still_asked(engine, monkeypatch):
    _with_model(monkeypatch, [("alicia", "PERSON", 0.62), ("will", "PERSON", 0.5)])
    doc = make_doc(["Patient: Mary Johnson", "Seen with alicia today.", "Her daughter will drive her home."])
    result = engine.process_document(doc)
    asked = sorted(doc.units[int(f.unit_id[1:])].text[f.start:f.end] for f in result.findings
                   if f.status == "review")
    assert asked == ["alicia", "will"]                    # no family word; a common word after one


@pytest.mark.parametrize("line, value, kept", [
    ("Discharged with Robert Hale Jr. at 3 pm.", "Robert Hale Jr.", " at 3 pm."),
    ("Seen with John Smith III, his father.", "John Smith III", ", his father."),
    ("Thank you for seeing Ethan Combs DVM (DOB 09/28/1987).", "Ethan Combs", " DVM (DOB 1987)."),
    ("Thank you for seeing Mrs. Alicia Burton today.", "Alicia Burton", " today."),
])
def test_d23_a_generational_suffix_goes_with_the_name_titles_and_credentials_stay(engine, monkeypatch, line,
                                                                                 value, kept):
    name = value.removesuffix(" Jr.").removesuffix(" III")
    _with_model(monkeypatch, [(name, "PATIENT", 0.9)])
    out = redacted(engine.process_document(make_doc([line])))
    assert name not in out and out.endswith("]" + kept), out
    assert ("Mrs. [PATIENT-" in out) == ("Mrs." in line)


def test_d23_a_doctors_title_stays_readable(engine, monkeypatch):
    _with_model(monkeypatch, [("Olsen", "DOCTOR", 0.9), ("John Smith", "PATIENT", 0.9)])
    out = redacted(engine.process_document(make_doc(["Dear Dr. Olsen,", "John Smith I saw today."])))
    assert out.startswith("Dear Dr. [DOCTOR-") and " I saw today." in out


def test_a_second_check_surname_found_after_linking_gets_the_patients_token(engine, monkeypatch):
    """Found in the browser test with the models: GLiNER2 marked only "Mary" in "Johnson, Mary", and
    OpenMed then reported "Johnson" in the shared version. That surname belongs to the patient named
    in full above, so it is replaced with the patient's code instead of being asked."""
    from deid.pipeline import Span

    real = engine._deid.detect_with_review

    def detect(text):
        spans, review = real(text)
        if text.startswith("Johnson, Mary"):
            spans = [s for s in spans if s.end <= 0 or s.start >= 13] + [Span(9, 13, "PATIENT", 0.39, {"gliner2"}, {"gliner2": 0.39})]
            spans.sort(key=lambda s: s.start)
        return spans, review

    def residual(output, protected):                  # the second check reports the bare surname
        return [{"start": m.start(), "end": m.end(), "entity": "PERSON", "score": 0.7, "engine": "openmed"}
                for m in re.finditer(r"\bJohnson\b", output) if not any(a <= m.start() < b for a, b in protected)]

    monkeypatch.setattr(engine._deid, "detect_with_review", detect)
    monkeypatch.setattr(engine._deid, "residual", residual)
    result = engine.process_document(make_doc(["Patient: Mary Johnson  MRN: 4482913", "Johnson, Mary was seen today."]))
    out = redacted(result).splitlines()
    assert "Johnson" not in out[1] and not [f for f in result.findings if f.status == "review"]
    assert set(tokens(out[1], "PATIENT")) == set(tokens(out[0], "PATIENT"))
