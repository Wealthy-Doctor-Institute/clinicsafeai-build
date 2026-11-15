"""Known rules-detector gaps from the 11 November handover and the first model benchmark (R4.1).
Synthetic data only."""

import pytest

from deid.pipeline import DeidConfig, Deidentifier, _snap_to_words
from deid.recognizers import ClinicalRegexRecognizer


def entities(text):
    return [(r.entity_type, text[r.start:r.end]) for r in ClinicalRegexRecognizer().analyze(text, None)]


@pytest.mark.parametrize("text, name", [
    ("Patient: José Peña-Álvarez  DOB: 02/09/1958", "José Peña-Álvarez"),
    ("Patient name: Zoë Brontë", "Zoë Brontë"),
    ("Seen with Mrs. Ångström today.", "Ångström"),
    ("Provider: Łukasz Nowak", "Łukasz Nowak"),
])
def test_labelled_names_with_accented_letters_are_detected(text, name):
    assert any(value == name for _, value in entities(text)), entities(text)


@pytest.mark.parametrize("text", ["Member ID", "Subscriber ID: 99812", "Name,DOB,Member ID,Phone"])
def test_an_id_column_label_is_not_a_city_in_idaho(text):
    assert not [v for e, v in entities(text) if e == "CITY"], entities(text)


@pytest.mark.parametrize("text, city", [
    ("Lives in Boise, ID 83702.", "Boise"),
    ("Moved to Boise ID 83702 last year.", "Boise"),
    ("Address: 12 Elm Street, Toledo, OH 43604", "Toledo"),
    ("9180 Fleming Pines, Muellerville, FM 73940", "Muellerville"),
    ("Hagåtña, GU 96910", "Hagåtña"),
])
def test_real_city_state_pairs_are_still_cities(text, city):
    assert ("CITY", city) in entities(text)


@pytest.mark.parametrize("text, span, expected", [
    ("Address: 63387 Simon Burgs, Thomasborough", (9, 25), "63387 Simon Burgs"),
    ("seen by Kimberl Collins", (8, 15), "Kimberl"),
    ("Pt Wilhelmina reports", (5, 13), "Wilhelmina"),
])
def test_a_model_span_that_stops_inside_a_word_is_widened_to_the_whole_word(text, span, expected):
    s, e = _snap_to_words(text, *span)
    assert text[s:e] == expected


def test_widening_never_crosses_spaces_or_punctuation():
    text = "Simon Burgs, TX"
    assert _snap_to_words(text, 0, 5) == (0, 5)


def test_street_with_a_suffix_variant_is_fully_replaced():
    d = Deidentifier(DeidConfig(engines=("rules",), mode="tag", secret="x"))
    res = d.process("Address: 24023 Fuller Pines, West Sean, TX 23818")
    assert "Pines" not in res.text and "Fuller" not in res.text


@pytest.mark.parametrize("text, name", [
    ("Lives with daughter Ana Ruiz in town.", "Ana Ruiz"),
    ("Spouse Zoë O'Brien drove her to the visit.", "Zoë O'Brien"),
    ("Accompanied by her son, Jacob.", "Jacob"),
    ("Caregiver: Mateo Silva", "Mateo Silva"),
])
def test_a_capitalized_name_after_a_family_word_is_a_person(text, name):
    assert ("PERSON", name) in entities(text), entities(text)


@pytest.mark.parametrize("text", [
    "Family history: Mother Breast cancer, Father Deceased at 70.",
    "Sister Lupus; brother Diabetes.",
    "Mother Alzheimer's dementia.",
    "Her daughter Lives nearby.",
])
def test_conditions_and_verbs_after_a_family_word_are_not_names(text):
    assert not [v for e, v in entities(text) if e == "PERSON"], entities(text)


@pytest.mark.parametrize("text, employer", [
    ("Works at Ely Lumber Co. as a sawyer.", "Ely Lumber Co"),
    ("Employed by Northgate Logistics since 2019.", "Northgate Logistics"),
    ("Retired from Harlan County Schools.", "Harlan County Schools"),
])
def test_safe_harbor_employer_names_are_detected(text, employer):
    assert ("ORGANIZATION", employer) in entities(text), entities(text)


@pytest.mark.parametrize("text", ["Works at home on weekends.", "Works for himself.", "Employed full time."])
def test_work_phrases_without_an_employer_name_are_ignored(text):
    assert not [v for e, v in entities(text) if e == "ORGANIZATION"], entities(text)
