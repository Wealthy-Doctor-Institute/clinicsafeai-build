"""Names that are ordinary words (Will, May, Grace, Hope, Mark, Bill, Drew, Summer...), decided by context
(2026-12-09; contract 0.10.0, D-49). Found by a test set of 2,437 checks (40 such names in 25 person contexts
and 132 ordinary or clinical uses, in text, CSV, Excel, JSON, Word and PDF) run with the models: 44 names
leaked, 1,137 were only asked about, and ordinary words were asked about or replaced.

- A label, column header, JSON key, FHIR path or PDF form field that names a person makes its value a name
  in any casing: "NOK: hope turner", "FIRST NAME: WILL", "patient/firstName: will", a column "fname".
- In running text the grammar decides: a person does things ("Will reports", "SUMMER REPORTS"), is spoken to
  ("spoke with Will"), has relatives ("Will's mother"); the word is a word before a base verb or a noun
  ("Will follow up", "Drew blood", "MAX ASSIST").
Rules only, with a model's findings injected where a case depends on one. Synthetic data only."""
import hashlib

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from contracts.tables import column_categories, field_category, header_category, header_words, name_shaped
from deid.context import person_context, word_use
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from tests.test_review_2026_12_08 import inject

TRAPS_KEPT = [
    "Will follow up in 2 weeks.", "Patient will return Friday.", "PT WILL CALL WITH RESULTS.", "May need MRI if no improvement.",
    "Drew blood cultures x2.", "Mark tender joints on the diagram.", "Bill to Medicare Part B.", "Hope to wean off oxygen.",
    "Iris: round, reactive.", "Iris coloboma OS.", "Case manager to call.", "MAX ASSIST FOR TRANSFERS.", "WALKER AT BEDSIDE.",
    "Faith-based support group recommended.", "Chase pathology results tomorrow.", "Don gloves and gown before entry.",
    "Ward round at 0900.", "Rocky course after surgery.", "Gene panel sent for BRCA1/2.", "Crystal arthropathy suspected.",
    "Plan: Will Recheck Labs In 3 Months", "HOPE AND FAITH DISCUSSED WITH CHAPLAIN.", "Ambulates with a walker.",
    "Phlebotomy drew labs at 0800.", "Living will and advance directive on file.", "Seen x2 in clinic, x 3 doses.",
]
PEOPLE = [
    ("Will reports less pain today.", "Will"), ("Grace said the swelling is better.", "Grace"),
    ("SUMMER REPORTS LESS PAIN TODAY.", "SUMMER"), ("Spoke with Will about the plan today.", "Will"),
    ("Told Grace to bring the medication list.", "Grace"), ("Called Mark at home; no answer.", "Mark"),
    ("Seen with interpreter Faith.", "Faith"), ("Will's mother called to ask about results.", "Will"),
    ("Hope is a 61 yo woman with RA.", "Hope"), ("Discussed with Joy and her husband.", "Joy"),
    ("SPOKE WITH PATIENCE GOOD ABOUT MEDS.", "PATIENCE GOOD"), ("June Early returned today.", "June Early"),
    ("Chase Best returned today.", "Chase Best"),
]
FIELDS = [
    ("Name: will walker", "will walker"), ("Patient: will walker", "will walker"), ("First name: will", "will"),
    ("FIRST NAME: WILL", "WILL"), ("Emergency contact: hope", "hope"), ("Next of kin: Grace Turner (daughter)", "Grace Turner"),
    ("NEXT OF KIN: MAY TURNER", "MAY TURNER"), ("Nurse: will", "will"), ("Accompanied by: wife, grace", "grace"),
    ("patient/firstName: will", "will"), ("emergencyContact/name: may", "may"), ("name[0]/given[1]: hope", "hope"),
    ("contact[0]/name/given[0]: Will", "Will"), ("generalPractitioner[0]/display: Dr. Mark Price", "Mark Price"),
    ("next_of_kin: hope hall", "hope hall"), ("Signed by: frank bell, MD", "frank bell"),
    ("Patient name: will walker   Age: 54", "will walker"), ("pt_mrn: 4482913", "4482913"),
]
NOT_FIELDS = ["Patient: will return in 2 weeks.", "Pt: will call back", "Mother: breast cancer at 60", "Interpreter: Spanish",
              "Historian: reliable", "Family: supportive", "Assessment: seropositive RA", "Plan: Will follow up",
              "Medication: metformin 500 mg", "Drug name: lisinopril"]


@pytest.fixture()
def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def doc(text, source="txt", job="job-w"):
    unit = ContentUnit("u0", text, Locator("text", paragraph=0))
    return CanonicalDocument(job, source, hashlib.sha256(text.encode()).hexdigest(), [unit])


def outcome(engine, text):
    result = engine.process_document(doc(text))
    auto = [(f.start, f.end) for f in result.findings if f.status == "auto"]
    asked = [(f.start, f.end) for f in result.findings if f.status == "review"]
    return result.redacted_units["u0"], auto, asked


# -- the vocabulary (contracts/tables.py, contract 0.10.0) --------------------------------------------
@pytest.mark.parametrize("label, category", [
    ("First name", "PATIENT"), ("firstName", "PATIENT"), ("pt_first_nm", "PATIENT"), ("Pt First Nm", "PATIENT"),
    ("fname", "PATIENT"), ("lname", "PATIENT"), ("NOK", "PERSON"), ("Spouse Name", "PERSON"),
    ("emergencyContactName", "PERSON"), ("pcpName", "DOCTOR"), ("referredBy", "DOCTOR"), ("Nurse", "DOCTOR"),
    ("Mother DOB", "DATE"), ("Emergency Contact Phone", "PHONE"), ("patientDOB", "DATE"), ("patient_mrn", "MRN"),
    ("contact[0]/name/given[0]", "PERSON"), ("name[0]/family", "PATIENT"), ("generalPractitioner[0]/display", "DOCTOR"),
    ("Electronically signed by", "DOCTOR"), ("Accompanied by", "PERSON"), ("Preferred name", "PATIENT"),
])
def test_d49_labels_in_any_writing_name_their_identifier(label, category):
    assert header_category(label) == category


@pytest.mark.parametrize("label", ["Drug name", "Test Name", "Facility name", "Cell count", "WBC cell count", "medication/name",
                                   "Assessment", "Plan", "note", "Family", "Mother", "Interpreter", "Historian"])
def test_d49_labels_of_things_or_that_may_be_things_are_not_sure_names(label):
    category, sure = field_category(label)
    assert category is None or not sure


def test_d49_header_words_spell_out_short_forms():
    assert header_words("emergencyContactName") == ["emergency", "contact", "name"]
    assert header_words("pt_first_nm") == ["patient", "first", "name"]
    assert header_words("PCPName") == ["pcp", "name"]


@pytest.mark.parametrize("value, shaped", [("will walker", True), ("MAY STONE", True), ("Turner, Grace", True),
                                           ("O'Neil-Watkins", True), ("none", False), ("breast cancer", False),
                                           ("Spanish", False), ("will return in 2 weeks", False), ("(419) 555-0182", False)])
def test_d49_name_shaped_values(value, shaped):
    assert name_shaped(value) is shaped


def test_d49_a_name_column_is_decided_by_the_table_it_is_in():
    assert column_categories(["Name", "Dose", "Route", "Frequency"], {0: ["metformin", "lisinopril"]})[0] is None
    people = column_categories(["Name", "DOB", "MRN", "Phone"], {0: ["will walker", "grace bell", "MAY STONE"]})
    assert people == {0: "PATIENT", 1: "DATE", 2: "MRN", 3: "PHONE"}
    assert column_categories(["Name"], {0: ["Will Walker", "Grace Bell"]})[0] == "PATIENT"
    assert column_categories(["Name"], {0: ["will walker", "grace bell"]})[0] is None
    assert column_categories(["Mother", "MRN"], {0: ["alive", "deceased"]})[0] is None
    assert column_categories(["Mother", "MRN"], {0: ["may case", "rose hill"]})[0] == "PERSON"


# -- the grammar (deid/context.py) -----------------------------------------------------------------
@pytest.mark.parametrize("text, word", [(t, w.split()[0]) for t, w in PEOPLE])
def test_d49_the_words_around_a_name_show_a_person(text, word):
    start = text.index(word)
    assert person_context(text, start, start + len(word)) and not word_use(text, start, start + len(word))


@pytest.mark.parametrize("text", TRAPS_KEPT)
def test_d49_the_words_around_a_word_show_a_word(text):
    from deid.context import GIVEN_WORD_NAMES
    import re
    for m in re.finditer(r"[A-Za-z]+", text):
        if m.group(0).lower() in GIVEN_WORD_NAMES | {"walker", "case", "ward", "iris"}:
            assert not person_context(text, m.start(), m.end()), m.group(0)


# -- the engine ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, value", FIELDS)
def test_d49_a_value_under_a_person_s_label_is_replaced_in_any_casing(engine, text, value):
    shared, auto, _ = outcome(engine, text)
    start = text.index(value)
    assert any(s <= start and start + len(value) <= e for s, e in auto), (text, shared)
    assert value not in shared


@pytest.mark.parametrize("text", NOT_FIELDS)
def test_d49_a_sentence_or_a_thing_after_a_label_is_left(engine, text):
    shared, auto, asked = outcome(engine, text)
    assert shared == text and not asked


@pytest.mark.parametrize("text, name", PEOPLE)
def test_d49_a_person_named_by_a_word_is_replaced_whole(engine, text, name):
    shared, auto, _ = outcome(engine, text)
    assert name not in shared and name.split()[-1] not in shared, shared


@pytest.mark.parametrize("text", TRAPS_KEPT)
def test_d49_ordinary_words_are_left_and_not_asked_about(engine, text):
    shared, auto, asked = outcome(engine, text)
    assert shared == text and not asked, (shared, asked)


@pytest.mark.parametrize("text", TRAPS_KEPT)
def test_d49_a_model_guessing_a_name_on_an_ordinary_word_is_overruled(engine, monkeypatch, text):
    import re
    from deid.context import GIVEN_WORD_NAMES
    words = [w for w in re.findall(r"[A-Za-z]+", text) if w.lower() in GIVEN_WORD_NAMES | {"walker", "case", "ward"}]
    inject(engine, monkeypatch, spans=[(w, "PERSON", 0.9) for w in words] + [(w, "ORGANIZATION", 0.8) for w in words])
    shared, auto, asked = outcome(engine, text)
    assert shared == text and not asked, (shared, asked)


def test_d49_a_word_after_the_same_person_s_full_name_is_still_a_word(engine):
    text = "Will Turner returned today. Will follow up next week. Later Will reported less pain."
    shared, _, _ = outcome(engine, text)
    assert "Will follow up" in shared and "Later Will" not in shared and "Turner" not in shared


def test_d49_a_month_the_model_typed_before_a_surname_is_the_person(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("June", "DATE", 0.9), ("April", "DATE", 0.9)])
    shared, _, _ = outcome(engine, "June Early returned today. Return in April for labs.")
    assert "Early" not in shared and "[PERSON" in shared and "[DATE" in shared


def test_d49_lower_case_prose_with_a_person_s_context_is_asked_about(engine):
    shared, auto, asked = outcome(engine, "spoke with will about meds")
    assert asked and not auto


# -- files: columns, keys and form fields -----------------------------------------------------------
def read(name, data):
    from app.engine.main import default_registry
    return default_registry().adapter_for(name).read(data, "job-f")


def shared_values(engine, d):
    result = engine.process_document(d)
    return {u.text: result.redacted_units[u.unit_id] for u in d.units if not u.hidden}


def test_d49_csv_columns_named_in_any_writing_replace_every_casing(engine):
    data = ("fname,lname,emergencyContactName,Pt First Nm,notes\nwill,case,hope turner,WILL,Will follow up\n"
            "summer,West,drew west,Summer,May need MRI\n").encode()
    out = shared_values(engine, read("a.csv", data))
    for value in ("will", "case", "hope turner", "WILL", "summer", "West", "drew west", "Summer"):
        assert out[value] != value, value
    assert out["Will follow up"] == "Will follow up" and out["May need MRI"] == "May need MRI"


def test_d49_a_name_column_of_medicines_is_left_and_one_of_people_is_replaced(engine):
    meds = shared_values(engine, read("m.csv", b"Name,Dose,Route,Frequency\nmetformin,500 mg,PO,BID\nlisinopril,10 mg,PO,daily\n"))
    assert meds["metformin"] == "metformin" and meds["lisinopril"] == "lisinopril"
    people = shared_values(engine, read("p.csv", b"Name,DOB,MRN\nwill walker,03/02/1961,4482913\ngrace bell,04/05/1970,5519027\n"))
    assert people["will walker"] != "will walker" and people["grace bell"] != "grace bell"


def test_d49_json_keys_and_fhir_names_replace_their_values(engine):
    import json
    data = json.dumps({"patient": {"firstName": "will", "lastName": "walker"}, "emergencyContact": {"name": "may"},
                       "note": "Will follow up in 2 weeks.",
                       "name": [{"family": "Turner", "given": ["Grace", "hope"]}],
                       "contact": [{"name": {"given": ["Will"]}}]}).encode()
    out = shared_values(engine, read("r.json", data))
    for unit, value in out.items():
        if unit.startswith("note"):
            assert value == unit
        else:
            assert unit.split(": ", 1)[1] not in value.split(": ", 1)[1], (unit, value)


def test_d49_a_pdf_form_field_named_for_a_name_is_replaced(engine):
    from tests.fixtures.synthetic import generate as g
    pdf = g.PdfBuilder()
    field = ("<< /Type /Annot /Subtype /Widget /FT /Tx /T (PatientFirstName) /TU (Patient first name) /V (will) "
             "/Rect [72 500 300 520] >>")
    plan = "<< /Type /Annot /Subtype /Widget /FT /Tx /T (plan) /V (will return in a week) /Rect [72 470 300 490] >>"
    pdf.page(g.text_stream(["Assessment: seropositive RA"]), [field, plan])
    ids = [pdf.objects.index(f.encode("latin-1")) + 1 for f in (field, plan)]
    pdf.catalog_extra = "/AcroForm << /Fields [" + " ".join(f"{i} 0 R" for i in ids) + "] >>"
    out = shared_values(engine, read("f.pdf", pdf.build()))
    assert out["will"] != "will" and out["will return in a week"] == "will return in a week"


@pytest.mark.parametrize("text", ["Holly is a pleasant 54-year-old woman.", "Grace is a 61 yo with RA.",
                                  "Will is doing well today.", "Hope was seen in clinic."])
def test_d49_a_copula_never_makes_a_name_an_ordinary_word(engine, text):
    shared, auto, asked = outcome(engine, text)
    assert text.split()[0] not in shared or asked, shared


@pytest.mark.parametrize("text, word", [("Nurse: may", "may"), ("Emergency contact: june", "june"),
                                        ("First name: april", "april"), ("emergencyContact/name: may", "may")])
def test_d49_a_month_under_a_person_s_label_is_the_person_even_when_a_model_reads_a_date(engine, monkeypatch, text, word):
    inject(engine, monkeypatch, spans=[(word, "DATE", 0.85)], review=[(word, "PERSON", "lowercase_name")])
    shared, auto, asked = outcome(engine, text)
    assert word not in shared and not asked and "[DATE" not in shared


@pytest.mark.parametrize("text, value", [("Name: patience good", "patience good"), ("Contact: bill price (son)", "bill price"),
                                         ("Historian: grace", "grace")])
def test_d49_surnames_that_judge_and_relations_in_brackets(engine, text, value):
    shared, auto, _ = outcome(engine, text)
    assert value not in shared


@pytest.mark.parametrize("text", ["Historian: good", "Informant: poor", "Historian: reliable"])
def test_d49_a_judgement_after_a_weak_label_is_left(engine, text):
    shared, _, asked = outcome(engine, text)
    assert shared == text and not asked


def test_d49_a_family_column_beside_first_names_is_a_name_column():
    assert column_categories(["fname", "lname", "Given", "Family"], {2: ["Will", "Summer"], 3: ["Case", "West"]}) == \
        {0: "PATIENT", 1: "PATIENT", 2: "PATIENT", 3: "PATIENT"}


@pytest.mark.parametrize("text, guess, category", [("Faith-based support group recommended.", "Faith-based", "ORGANIZATION"),
                                                   ("Faith-based support group recommended.", "Faith", "ORGANIZATION"),
                                                   ("Reed-Sternberg cells on biopsy.", "Reed-Sternberg", "PERSON"),
                                                   ("Iris coloboma OS.", "Iris coloboma OS", "PERSON")])
def test_d49_model_guesses_on_compound_words_and_eponyms_are_overruled(engine, monkeypatch, text, guess, category):
    inject(engine, monkeypatch, spans=[(guess, category, 0.9)])
    shared, _, asked = outcome(engine, text)
    assert shared == text and not asked, (shared, asked)


@pytest.mark.parametrize("text, value", [("Will Turner need a ride? Asked by his wife Hope.", "Turner"),
                                         ("Will Turner came in; later Turner and Will both appear.", "and Will both")])
def test_d49_a_name_in_the_middle_of_a_sentence_before_a_verb_or_an_adverb_is_not_a_word(engine, monkeypatch, text, value):
    """Found by the release gate's tricky set with the models: "need" after a name is a question, "both" an adverb."""
    inject(engine, monkeypatch, spans=[("Turner", "PATIENT", 0.9), ("Will Turner", "PATIENT", 0.9)])
    shared, _, _ = outcome(engine, text)
    assert value not in shared, shared


def test_d49_an_organisation_guess_that_runs_on_from_a_compound_word_is_overruled(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("Faith-based support group", "ORGANIZATION", 0.9)])
    shared, _, asked = outcome(engine, "Faith-based support group recommended.")
    assert shared == "Faith-based support group recommended." and not asked


@pytest.mark.parametrize("text, value", [("Phlebotomy drew labs at 0800.", "0800"), ("Meds given at 2130 hrs.", "2130")])
def test_d49_a_time_is_no_phone_number(engine, monkeypatch, text, value):
    """Found with the models on 2026-12-09: "at 0800" was replaced as a phone number."""
    inject(engine, monkeypatch, spans=[(value, "PHONE", 0.9)])
    shared, _, asked = outcome(engine, text)
    assert value in shared and not asked


@pytest.mark.parametrize("text, value", [("Referred by Ottoline Varga", "Ottoline Varga"), ("Seen by Grace Bell today.", "Grace Bell"),
                                         ("Accompanied by Mark Price, her son.", "Mark Price")])
def test_d49_a_full_name_after_referred_by_or_accompanied_by_is_found_by_the_rules(engine, text, value):
    """Found on 2026-12-09: a pasted label "Referred by Ottoline Varga" was found only by the models."""
    shared, _, _ = outcome(engine, text)
    assert value not in shared


# -- found by the plan rerun of 2026-12-10 (DID-OTH-07, DID-PAK-21) ---------------------------------------
@pytest.mark.parametrize("text, names, kept", [
    # "Mei Chen" after ". Interpreter:" mid-line is found by the models (GLiNER2), not by the field rule.
    ("Pharmacist: Lucía Fernández, PharmD. Interpreter: Mei Chen.", ["Lucía Fernández"], ["PharmD. Interpreter:"]),
    ("Pharmacist: Lucía Fernández, PharmD", ["Lucía Fernández"], ["PharmD"]),
    ("Social worker: Dana Okafor, LCSW.\nInterpreter: Mei Chen.", ["Dana Okafor", "Mei Chen"], ["LCSW.\nInterpreter:"]),
    ("Therapist: Owen Pike, DPT", ["Owen Pike"], ["DPT"]),
    ("Midwife: Rosa Lindqvist, CNM.", ["Rosa Lindqvist"], ["CNM"]),
    ("Pharmacist: Fernández, Lucía", ["Fernández, Lucía"], []),
])
def test_d49_a_credential_after_a_name_under_a_label_stays(engine, text, names, kept):
    """R3.3: a field value stops at a credential after a comma; "Turner, Grace" stays one surname-first name."""
    shared, auto, _ = outcome(engine, text)
    for name in names:
        start = text.index(name)
        assert any(s <= start and start + len(name) <= e for s, e in auto), (name, shared)
        assert name not in shared
    for word in kept:
        assert word in shared, (word, shared)


# -- fewer items to check (2026-12-12): a model's weak guess made of generic nouns is not asked about ----
@pytest.mark.parametrize("value", ["employers", "clinicians", "children", "relatives", "relative", "roommate",
                                   "full name", "first name", "last name", "owner name", "patient's name",
                                   "brother-in-law", "daughters", "same code", "Same", "the", "get", "city",
                                   "towns", "county", "precinct", "postcode", "unit number", "character"])
def test_r3_3_a_weak_guess_of_generic_nouns_is_not_asked(value):
    from deid.precision import generic_words
    assert generic_words(value)


@pytest.mark.parametrize("value", ["daniel okafor", "hope", "bill", "will", "Grace", "Okafor", "rose",
                                   "maria gonzalez", "Lena Hoffmann", "Same Okafor"])
def test_r3_3_names_and_words_that_are_names_are_still_asked(value):
    from deid.precision import generic_words
    assert not generic_words(value)
