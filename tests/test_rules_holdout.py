"""Rules gaps found by the held-out benchmark (deid/synth_holdout.py, D-36; R2.4, R4.2).

The original synthetic set (four templates) is at 100% strict recall; on eight new document styles
the engine with the models missed 28 of 435 identifiers (seed 101) and 32 of 435 (seed 202). All of
them fell into the patterns below. Synthetic data only.
"""

import pytest

from deid.pipeline import DeidConfig, Deidentifier
from deid.recognizers import ClinicalRegexRecognizer
from deid.taxonomy import CLINICAL_TERMS


def entities(text):
    return [(r.entity_type, text[r.start:r.end]) for r in ClinicalRegexRecognizer().analyze(text, None)]


def replaced(text):
    """Character mask of what the product pipeline (rules only) replaces."""
    deid = Deidentifier(DeidConfig(engines=("rules",), mode="safe_harbor", allow_list=tuple(CLINICAL_TERMS)))
    res = deid.process(text, group_id="t", doc_id="t")
    mask = [False] * len(text)
    for r in res.replacements:
        if r.action != "keep":
            s, e = res.to_original(r.start, r.end)
            for i in range(s, e):
                mask[i] = True
    return mask


def fully_replaced(text, value):
    start = text.index(value)
    return all(replaced(text)[start:start + len(value)])


# 1. A weekday written before a date is part of the date: "Tuesday, 2024" narrows the day.
@pytest.mark.parametrize("text, value", [
    ("Admitted Tuesday, February 27, 2024, discharged home.", "Tuesday, February 27, 2024"),
    ("Collected: Monday, August 18, 2025 09:50", "Monday, August 18, 2025"),
    ("SOCIAL WORK NOTE Sunday, August 9, 2026\nMet with the patient.", "Sunday, August 9, 2026"),
    ("Sent: Fri, May 3, 2024 8:47 AM", "Fri, May 3, 2024"),
])
def test_a_weekday_before_a_date_is_part_of_the_date(text, value):
    assert ("DATE", value) in entities(text), entities(text)
    assert fully_replaced(text, value)


# 2. Ordinal dates in words.
@pytest.mark.parametrize("text, value", [
    ("Cardiology was consulted on the 23rd of June.", "the 23rd of June"),
    ("Seen on the 1st of February, 2025 for review.", "the 1st of February, 2025"),
    ("Return on the twenty-third of March.", "the twenty-third of March"),
    ("Surgery planned for June 23rd.", "June 23rd"),
])
def test_ordinal_dates_in_words_are_dates(text, value):
    assert ("DATE", value) in entities(text), entities(text)


def test_an_ordinal_without_a_month_is_not_a_date():
    assert not [v for e, v in entities("This is the 3rd of 4 infusions; the 2nd dose was tolerated.") if e == "DATE"]


# 3. A patient header written "SURNAME, FIRSTNAME" in capitals.
@pytest.mark.parametrize("text, value", [
    ("DISCHARGE SUMMARY\nLEWIS, TAYLOR  #HX9114867\nAdmitted 10-09-2025", "LEWIS, TAYLOR"),
    ("DISCHARGE SUMMARY\nMUNOZ, MOLLY  #01064578", "MUNOZ, MOLLY"),
    ("O'BRIEN, MARY-KATE J  MRN 4412", "O'BRIEN, MARY-KATE J"),
])
def test_a_capitalized_inverted_name_at_the_start_of_a_line_is_a_patient(text, value):
    assert ("PATIENT", value) in entities(text), entities(text)


@pytest.mark.parametrize("text", [
    "ASSESSMENT, PLAN\nContinue therapy.",
    "HISTORY, PHYSICAL\n",
    "CBC, CMP\nordered today",
    "NAUSEA, VOMITING\nresolved",
])
def test_capitalized_headings_with_a_comma_are_not_names(text):
    assert not [v for e, v in entities(text) if e in ("PATIENT", "PERSON", "DOCTOR")], entities(text)


# 4. An inverted name with credentials: "Gallagher, Richard MD".
@pytest.mark.parametrize("text, value", [
    ("Dictated by Gallagher, Richard MD on 15-Nov-2026", "Gallagher, Richard"),
    ("Dictated by Diaz, Susan MD on Thursday, February 27, 2025", "Diaz, Susan"),
    ("cc: Okafor, Chidi A. DO", "Okafor, Chidi A."),
])
def test_an_inverted_name_with_credentials_is_a_doctor(text, value):
    assert ("DOCTOR", value) in entities(text), entities(text)


# 5. A surname in brackets right after a specialty or service.
@pytest.mark.parametrize("text, value", [
    ("Cardiology (Weaver) was consulted.", "Weaver"),
    ("Nephrology (Dr. Chen) recommended fluids.", "Chen"),
    ("Seen by the surgery team (Okonkwo) overnight.", "Okonkwo"),
])
def test_a_surname_in_brackets_after_a_specialty_is_a_doctor(text, value):
    assert ("DOCTOR", value) in entities(text), entities(text)


@pytest.mark.parametrize("text", ["Cardiology (EKG) normal.", "Cardiology (inpatient) consult.",
                                  "Rheumatology (RA) follow-up.", "Neurology (Parkinson) clinic"])
def test_a_bracketed_abbreviation_or_word_after_a_specialty_is_not_a_name(text):
    assert not [v for e, v in entities(text) if e == "DOCTOR"], entities(text)


# 6. Prescription numbers.
@pytest.mark.parametrize("text, value", [
    ("PHARMACY CONSULT\nRx #3573066 for the patient", "3573066"),
    ("Prescription number: 88123401", "88123401"),
    ("RX# 4175590", "4175590"),
])
def test_prescription_numbers_are_identifiers(text, value):
    assert ("ID", value) in entities(text), entities(text)


def test_a_drug_dose_after_rx_is_not_an_identifier():
    assert not [v for e, v in entities("Rx: prednisone 5 mg daily") if e == "ID"]


# 7. A city right after a full street address, with no state after it.
@pytest.mark.parametrize("text, value", [
    ("Follow-up at 11 Holland Station Suite 683, South Morganport in 1 week.", "South Morganport"),
    ("Lives at 24 Elm Street, Greenville and walks daily.", "Greenville"),
    ("Clinic: 73815 Nathan Lake Apt. 492, South Henryland in 1 week.", "South Henryland"),
])
def test_a_city_after_a_street_address_is_a_city(text, value):
    assert ("CITY", value) in entities(text), entities(text)


def test_a_word_after_a_street_address_that_starts_a_sentence_is_not_a_city():
    text = "Lives at 24 Elm Street. Patient walks daily."
    assert not [v for e, v in entities(text) if e == "CITY"], entities(text)
