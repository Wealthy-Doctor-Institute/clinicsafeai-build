"""D-43: clinical text that is never an identifier, names that are ordinary words, and the rules added
for damaged text. Rules only, no models. Synthetic data only."""

import pytest

from deid.pipeline import DeidConfig, Deidentifier, Span
from deid.precision import clinical_ranges, second_look, trim_name
from deid.synth_tricky import cases, parse, score
from deid.taxonomy import CLINICAL_TERMS


@pytest.fixture(scope="module")
def deid():
    return Deidentifier(DeidConfig(engines=("rules",), mode="safe_harbor", residual_scan=True,
                                   allow_list=tuple(CLINICAL_TERMS)))


def covered(text: str) -> list[str]:
    return [text[s:e] for s, e in clinical_ranges(text)]


@pytest.mark.parametrize("text, kept", [
    ("Strength 5/5 in all extremities; 2/6 systolic murmur.", ["5/5", "2/6"]),
    ("Pain 8/10, vision 20/20 OU, take 1/2 tab at bedtime.", ["8/10", "20/20", "1/2"]),
    ("ICD-10 E11.9, I10, N18.3. CPT 99214.", ["E11.9", "I10", "N18.3", "99214"]),
    ("NDC 0071-0155-23, LOINC 4548-4. Lot R4417.", ["0071-0155-23", "4548-4", "R4417"]),
    ("HbA1c 7.2%, INR 2.3, eGFR 58, BMI 26.9, QTc 452 ms.", ["7.2", "2.3", "58", "26.9", "452"]),
    ("G2P1, A&Ox3, CN II-XII intact.", ["G2P1", "A&Ox3", "CN II-XII"]),
    ("Positive Murphy's sign; negative McBurney's point.", ["Murphy's sign", "McBurney's point"]),
    ("Babinski downgoing, Kernig negative, Apgar 8.", ["Babinski", "Kernig", "Apgar"]),
    ("Graves' disease, Bell's palsy, Hodgkin lymphoma, Parkinson's.", ["Graves' disease", "Bell's palsy",
                                                                       "Hodgkin lymphoma", "Parkinson's"]),
])
def test_d43_clinical_text_is_never_an_identifier(text, kept):
    joined = " | ".join(covered(text))
    assert all(k in joined for k in kept), joined


@pytest.mark.parametrize("text, person", [
    ("pt 92 y/o female", "92"),                                      # "pt" is the patient, not a lab
    ("Dr. Murphy confirmed it.", "Murphy"),                          # a title names a person
    ("Mr. Wilson agrees.", "Wilson"),
    ("Rosa's test results came back.", "Rosa"),                     # "test" needs a known eponym
    ("Thompson's wife called.", "Thompson"),
    ("Patrick reports less pain.", "Patrick"),                       # an eponym only with its noun
    ("Pain since 3/4/26.", "3/4/26"),                                # a date is not inside "pain 3/4"
    ("Katelynchester, PR 89102 Tel 466-398-9914", "89102"),         # PR and VA are also state codes
    ("East Phillipmouth, VA 15339", "15339"),
    ("Temp 98.6, K 4.1, glucose 10234 noted", "10234"),             # a five-digit number is never a value
])
def test_d43_people_ages_and_dates_are_not_mistaken_for_clinical_text(text, person):
    start = text.index(person)
    assert not any(s <= start and start + len(person) <= e for s, e in clinical_ranges(text))


def test_d43_a_name_stops_at_its_first_lower_case_word_but_keeps_particles():
    assert trim_name("Iris coloboma, right eye.", 0, 13) == (0, 4)
    assert trim_name("María de la Cruz", 0, 16) == (0, 16)
    assert trim_name("Jean-Luc van der Berg", 0, 21) == (0, 21)


def _look(text, word, entity="PATIENT"):
    start = text.index(word)
    span = Span(start, start + len(word), entity, 0.9, {"gliner2"}, {"gliner2": 0.9})
    spans, review = second_look(text, [span], [])
    return ("replaced" if spans else "review" if review else "left")


@pytest.mark.parametrize("text, word, expected", [
    ("Today, I, wIll take a break.", "wIll", "left"),                # odd case: a word
    ("patient will return in two weeks", "will", "left"),            # lower case: a word
    ("Iris coloboma, right eye.", "Iris", "left"),                   # a noun follows: a word (D-49)
    ("Sandy stool reported.", "Sandy", "left"),
    ("Thanks to Iris.", "Iris", "review"),                           # capitalised, nothing settles it: asked
    ("Iris reports less pain.", "Iris", "replaced"),                 # a person's verb follows (D-49)
    ("Spoke with Hope, the patient's sister, by phone.", "Hope", "replaced"),   # appositive relative
    ("Her son Will called.", "Will", "replaced"),                    # relative word before
    ("Note from wILL (son): dad will stay with me.", "wILL", "replaced"),
    ("Name: Hope", "Hope", "replaced"),                              # name label
    ("Hope Alvarez came in. Hope reports less pain.", "Hope reports", "replaced"),
])
def test_d43_a_name_that_is_also_a_word_is_replaced_only_with_evidence(text, word, expected):
    if word == "Hope reports":                                       # second mention, full name known
        start = text.index(word)
        spans = [Span(0, 12, "PATIENT", 0.9, {"gliner2"}, {}), Span(start, start + 4, "PATIENT", 0.9, {"gliner2"}, {})]
        kept, review = second_look(text, spans, [])
        assert len(kept) == 2 and not review
        return
    assert _look(text, word, "PERSON" if "son" in text or "sister" in text else "PATIENT") == expected


def test_d43_lower_case_places_and_the_verb_may_need_context():
    assert _look("Lives in Normal, IL. Neuro exam normal.", "normal", "CITY") == "left"
    assert _look("pt lives in springfield il", "springfield", "CITY") == "replaced"
    assert _look("she may go home", "may", "DATE") == "left"
    assert _look("Works as a deer hunter.", "deer hunter", "ORGANIZATION") == "left"
    assert _look("An august panel reviewed it.", "august", "DATE") == "left"
    assert _look("last seen in may", "may", "DATE") == "replaced"            # a month after a date word
    assert _look("Black tarry stools since Monday.", "Black tarry", "ORGANIZATION") == "left"
    assert _look("Works at Acme Logistics as a driver.", "Acme Logistics", "ORGANIZATION") == "replaced"


def test_d43_a_detection_that_clinical_text_covers_except_small_joining_words_is_dropped():
    from deid.precision import inside
    text = "Glasgow Coma Scale 15. Apgar 8 and 9. QTc 452 ms. Apgar 8 seen 3/14/2026."
    ranges = clinical_ranges(text)
    assert inside(ranges, text.index("Apgar 8 and 9"), text.index("Apgar 8 and 9") + 13, text)
    assert inside(ranges, text.index("QTc 452 ms"), text.index("QTc 452 ms") + 10, text)
    start = text.index("Apgar 8 seen")
    assert not inside(ranges, start, len(text) - 1, text)                    # a date is not a joining word


@pytest.mark.parametrize("text, value", [
    ("DOB01021950", "01021950"),
    ("mrn7731904dob01/02/1950", "01/02/1950"),
    ("Imaging 03.14.2026.", "03.14.2026"),
    ("A ninety-two-year-old man.", "ninety-two"),
    ("McDonald, Ronald (last, first) seen at 10:00.", "McDonald, Ronald"),
    ("Pt J0hn Sm1th seen today.", "J0hn Sm1th"),
    ("Pt Rob-\nert Lee was seen.", "Rob-\nert Lee"),
])
def test_d43_rules_for_damaged_and_unusual_text(deid, text, value):
    res = deid.process(text)
    assert value not in res.text, res.text


@pytest.mark.parametrize("text, name", [
    ("patient anna lee seen on march 3 for cough", "anna lee"),
    ("Seen: mcdonald, ronald", "mcdonald, ronald"),
])
def test_d43_lower_case_names_go_to_review(deid, text, name):
    res = deid.process(text)
    start = text.index(name)
    assert any(r["start"] <= start and start + len(name) <= r["end"] for r in res.review)


def test_d43_a_clinical_number_left_as_written_is_not_an_output_finding(deid):
    res = deid.process("Strength 5/5, 2/6 systolic murmur, pain 8/10, ICD-10 E11.9. Seen 3/14/2026.")
    assert "5/5" in res.text and "2/6" in res.text and "E11.9" in res.text and "3/14/2026" not in res.text
    assert res.residual == []


def test_d43_the_tricky_set_parses_and_rules_leave_every_trap_as_written():
    parsed = parse("t", "casing", "Today, I, [[wIll]] see {PATIENT:Will Turner} on {DATE:3/14/26} in ((IL)).")
    assert parsed.note.text == "Today, I, wIll see Will Turner on 3/14/26 in IL."
    assert [parsed.note.text[s:e] for s, e, _ in parsed.note.gold] == ["Will Turner", "3/14/26"]
    assert len(cases()) > 500
    result = score(("rules",), selected=[c for c in cases() if c.family in ("clinical_numbers", "eponyms", "word_traps")])
    assert result["over_replaced"] == [], result["over_replaced"][:5]
