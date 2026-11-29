"""Regression tests for defects found in the independent review of the step 10 pipeline.
Each test names the defect it guards against. Rules engine only; models are faked."""

from types import SimpleNamespace

from deid import DeidConfig, Deidentifier
from deid.evaluate import evaluate
from deid.pipeline import _FIELD_LABEL, Span, merge_spans, normalize_text
from deid.recognizers import OpenMedRecognizer
from deid.synth import Note

KEY = "k" * 40


def rules(**kw):
    return Deidentifier(DeidConfig(engines=("rules",), secret=KEY, **kw))


def test_openmed_offsets_reanchored_after_leading_whitespace(monkeypatch):
    # OpenMed 3.1.0 reports offsets relative to the left-stripped text (verified against the real model).
    monkeypatch.setattr(OpenMedRecognizer, "load", lambda self: None)
    rec = OpenMedRecognizer(model_id="fake")
    chunk = "\n\n  Seen with her friend Maria Gonzalez today."
    stripped = chunk.lstrip()

    def fake_extract(text, **kw):
        ents = []
        for word, label in (("Maria", "first_name"), ("Gonzalez", "last_name")):
            i = stripped.index(word)
            ents.append(SimpleNamespace(text=word, start=i, end=i + len(word), label=label, confidence=0.99))
        return SimpleNamespace(entities=ents)

    rec._extract = fake_extract
    got = [(chunk[s:e], label) for s, e, label, _ in rec._predict(chunk)]
    assert got == [("Maria", "first_name"), ("Gonzalez", "last_name")]


def test_unlocatable_openmed_entity_becomes_detector_error(monkeypatch):
    monkeypatch.setattr(OpenMedRecognizer, "load", lambda self: None)
    rec = OpenMedRecognizer(model_id="fake")
    rec._extract = lambda text, **kw: SimpleNamespace(entities=[
        SimpleNamespace(text="Zelda", start=3, end=8, label="first_name", confidence=0.9)])
    assert [label for *_, label, _ in rec._predict("No such name here")] == ["__error__"]


def test_d23_lowercase_relative_name_is_replaced_even_when_threshold_is_low():
    """Before D-23 a lower-case name after a family word was always a review item; it is now
    replaced (tests/test_name_linking.py has the cases that are still asked)."""
    res = rules(threshold=0.15).process("Spoke with her daughter alicia who manages meds.")
    assert res.gate["status"] == "PASS" and not res.review and "alicia" not in res.text


def test_kept_type_never_absorbs_an_identifier():
    merged = merge_spans([Span(0, 12, "STATE", 0.9, {"gliner2"}, {"gliner2": 0.9}),
                          Span(0, 6, "CITY", 0.8, {"rules"}, {"rules": 0.8})])
    assert merged[0].entity == "CITY"


def test_partially_covered_weak_candidate_is_reviewed():
    d = rules()
    text = "Maria Gonzalez seen today"
    d._candidates = lambda *a, **k: ([Span(0, 5, "PERSON", 0.9, {"x"}, {"x": 0.9}),
                                      Span(0, 14, "PERSON", 0.25, {"y"}, {"y": 0.25})], [], [])
    spans, review = d.detect_with_review(text)
    assert [(s.start, s.end) for s in spans] == [(0, 5)] and review and review[0]["kind"] == "near_miss"


def test_verifier_keeps_unprotected_part_of_a_finding():
    d = rules()
    out = "Seen by Dr. Maria Smith today"
    hits = d._scan_output(d._residual_analyzer, out, [(18, 23)], 0.5, "rules")
    assert hits, "a name half covered by a replacement must still be reported"


def test_field_label_trim_only_for_known_labels():
    assert _FIELD_LABEL.match("MRN: 4482913").end() == 5
    assert _FIELD_LABEL.match("Member ID: BHP-1").group(0) == "Member ID: "
    assert _FIELD_LABEL.match("Maria Gonzalez re: 555-0182") is None
    assert _FIELD_LABEL.match("1A:2B:3C:4D:5E:6F") is None


def test_evaluation_maps_offsets_back_through_normalization():
    text = "Patient: Ma​ria Go​nza​lez  MRN: 4482913"
    s = text.index("Ma")
    e = text.index("lez") + 3
    m = text.index("4482913")
    note = Note("n1", text, [(s, e, "PATIENT"), (m, m + 7, "MRN")])
    r = evaluate([note], ("rules",))
    assert r.entity_recall == 1.0 and r.leaky_notes == 0


def test_all_format_characters_are_removed():
    for ch in ("⁣", "⁡", "͏", "️", "‎"):
        assert normalize_text(f"Ma{ch}ria")[0] == "Maria"


def test_common_clinical_phrases_are_not_facilities():
    res = rules().process("Return To Clinic in 3 months. Follow Up Rheumatology. Bone Health reviewed.")
    assert "[HOSPITAL]" not in res.text


def test_family_history_relatives_do_not_flood_review():
    res = rules().process("Family history: mother rheumatoid arthritis, father hypertension, sister denies symptoms.")
    assert res.gate["status"] == "PASS"
    res2 = rules().process("FHx: brother diagnosed with lupus.")
    assert res2.gate["status"] == "PASS"


def test_openmed_local_model_requires_integrity_manifest(tmp_path):
    import pytest
    from deid.recognizers import OpenMedRecognizer
    r = OpenMedRecognizer.__new__(OpenMedRecognizer)
    r.model_id = str(tmp_path)
    r._extract = None
    with pytest.raises(RuntimeError, match="integrity manifest"):
        OpenMedRecognizer.load(r)


def test_evaluate_reports_leaks_that_the_product_holds_for_review():
    """A lower-case relative's name is a review item: the product shows it as a category tag until
    the reviewer decides, so it is a strict-recall leak but not visible output (R2.6)."""
    from deid.synth import Note
    text = "Spoke with her daughter alicia who manages meds."
    s = text.index("alicia")
    r = evaluate([Note("n1", text, [(s, s + 6, "PERSON")], [])], ("rules",))
    assert r.leaks_by_type == {"PERSON": 1}
    assert r.leaks_held_for_review == 1
    assert r.row()["leaks_visible"] == 0


def test_d23_benchmark_does_not_require_titles_and_credentials_beside_a_name():
    """Scoring convention (i2b2): "Mrs." and "MD"/"DVM" at the edge of a gold name are not
    identifiers, so a replaced name with its title kept is a hit. A generational suffix is part of
    the name and still counts. Synthetic data only."""
    from deid.evaluate import scored_span

    text = "Seen: Mrs. Alicia Burton and Ethan Combs DVM, MD and Robert Hale Jr. and Dr. Lee."
    def span(value):
        s = text.index(value)
        return s, s + len(value)
    assert text[slice(*scored_span(text, *span("Mrs. Alicia Burton"), "PATIENT"))] == "Alicia Burton"
    assert text[slice(*scored_span(text, *span("Ethan Combs DVM, MD"), "PATIENT"))] == "Ethan Combs"
    assert text[slice(*scored_span(text, *span("Robert Hale Jr."), "PERSON"))] == "Robert Hale Jr."
    assert text[slice(*scored_span(text, *span("Dr. Lee"), "DOCTOR"))] == "Lee"
    assert text[slice(*scored_span(text, *span("Mrs. Alicia"), "DATE"))] == "Mrs. Alicia"     # names only


def test_synthetic_dates_need_no_platform_specific_format():
    """Windows strftime has no "%-d"; the generator formats those parts itself (desktop workflow)."""
    import datetime
    from pathlib import Path

    from deid.synth import _strftime
    assert _strftime(datetime.date(2025, 3, 7), "%B %-d, %Y") == "March 7, 2025"
    assert _strftime(datetime.date(2025, 3, 7), "%-m/%-d/%y") == "3/7/25"
    source = (Path(__file__).resolve().parents[1] / "deid" / "synth.py").read_text(encoding="utf-8")
    assert ".strftime(fmt)" not in source and ".strftime(self.rng" not in source


def test_d40_gliner2_end_one_past_the_text_is_trimmed_not_an_error(monkeypatch):
    # GLiNER2 reports end = len(text) + 1 for an entity that ends the text ("Mon, 7 Dec"
    # alone on a PDF line; verified against the real model). Anything further out stays an error.
    from deid.recognizers import Gliner2Recognizer
    monkeypatch.setattr(Gliner2Recognizer, "load", lambda self: None)
    rec = Gliner2Recognizer(model_id="fake")
    text = "Mon, 7 Dec"
    rec._predict = lambda chunk: iter([(0, len(chunk) + 1, "date", 0.6)])
    got = rec.analyze(text, entities=None)
    assert [(r.entity_type, text[r.start:r.end]) for r in got] == [("DATE", "Mon, 7 Dec")]
    rec._predict = lambda chunk: iter([(0, len(chunk) + 2, "date", 0.6)])
    assert [r.entity_type for r in rec.analyze(text, entities=None)] == ["DETECTOR_ERROR"]
