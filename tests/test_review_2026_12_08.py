"""Regressions for the 2026-12-08 run of the clinic's test plan (defects QA-001 to QA-022 of that run;
spec R4.2, R4.5, section 9.2). Rules only, with a model's findings injected where a case depends on
one. Synthetic data only."""
import hashlib
from datetime import date

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.names import NameIndex
from deid.pipeline import _plausible, normalize_text, retype
from deid.precision import identifying_details
from deid.recognizers import table_hits
from deid.transform import Transformer
from deid.vault import InMemoryTokenVault
from deid.vault.tokens import TOKEN_RE, normalize_value

BANNER = "SYNTHETIC TEST DATA - all names, numbers and places are fictional."


def make_doc(paragraphs, job_id="job-qa"):
    units = [ContentUnit(f"u{i:04d}", text, Locator("text", paragraph=i)) for i, text in enumerate(paragraphs)]
    return CanonicalDocument(job_id, "txt", hashlib.sha256("\n".join(paragraphs).encode()).hexdigest(), units)


@pytest.fixture()
def vault():
    return InMemoryTokenVault()


@pytest.fixture()
def engine(vault):
    return ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())


def shared(result):
    return "\n".join(result.redacted_units.values())


def tokens(text, category=None):
    found = [m.group(0) for m in TOKEN_RE.finditer(text)]
    return [t for t in found if category is None or t.startswith(f"[{category}-")]


def inject(engine, monkeypatch, spans=(), review=()):
    """A model's findings, added to what the recognizers report so that every filter still runs:
    (text, category, score) spans and (text, category, kind) guesses scored under the threshold."""
    import deid.pipeline as pipeline
    from presidio_analyzer import RecognizerResult
    real = pipeline.raw_results
    wanted = list(spans) + [(value, category, 0.25) for value, category, _ in review]

    def fake(analyzer, text):
        results = list(real(analyzer, text))
        for value, category, score in wanted:
            start = 0
            while (at := text.find(value, start)) >= 0:
                results.append(RecognizerResult(entity_type=category, start=at, end=at + len(value), score=score,
                                                recognition_metadata={"recognizer_name": "Model", "engine": "gliner2"}))
                start = at + len(value)
                if len(value) > 12:
                    break
        return results

    monkeypatch.setattr(pipeline, "raw_results", fake)


# -- QA-001: dates in other languages --------------------------------------------------------------
@pytest.mark.parametrize("written", ["14. März 2025", "14 mars 2025", "14 de marzo de 2025", "1er août 2024",
                                     "3 maggio 2025", "7 de março de 2025"])
def test_qa001_a_date_written_in_another_language_is_reduced_to_its_year(engine, written):
    out = shared(engine.process_document(make_doc([f"Follow-up: {written}. Labs reviewed."])))
    year = written[-4:]
    assert out == f"Follow-up: {year}. Labs reviewed."


# -- QA-002: a year that shows an age over 89 -------------------------------------------------------
def test_qa002_a_birth_year_more_than_89_years_back_is_withheld(engine):
    old = date.today().year - 95
    out = shared(engine.process_document(make_doc([f"Patient: Margarethe Vogel\nDOB: {old}\nAge: 95"])))
    assert str(old) not in out and "DOB: [DATE]" in out and "90+" in out


def test_qa002_a_recent_birth_year_stays_and_a_full_date_keeps_only_a_permitted_year(engine):
    recent, old = date.today().year - 40, date.today().year - 95
    out = shared(engine.process_document(make_doc([f"DOB: {recent}. Father born 03/14/{old}."])))
    assert f"DOB: {recent}" in out and str(old) not in out and "[DATE]" in out


def test_qa002_the_transform_withholds_an_old_year_without_a_stated_age():
    transformer = Transformer("safe_harbor", "k")
    old = date.today().year - 95
    assert transformer.replace("DATE", f"03/14/{old}", "g", False).new_text == "[DATE]"
    assert transformer.replace("DATE", "03/14/2019", "g", False).new_text == "2019"


# -- QA-003, QA-006: county and precinct ------------------------------------------------------------
def test_qa003_qa006_a_county_and_a_precinct_are_replaced(engine):
    out = shared(engine.process_document(make_doc(["County: Lucas County. Precinct 14B. State: Ohio."])))
    assert "Lucas" not in out and "14B" not in out and "State: Ohio" in out
    assert len(tokens(out, "LOCATION")) == 2


def test_qa003_a_place_a_model_calls_a_state_is_kept_only_when_it_is_a_state():
    assert retype("STATE", "Lucas County") == "LOCATION"
    assert retype("STATE", "Ohio") == "STATE" and retype("STATE", "OH") == "STATE"
    assert retype("ORGANIZATION", "US") == "COUNTRY"
    assert retype("STATE", "NP") == "STATE" and retype("STATE", "ON") == "STATE"     # a credential, a province code
    assert retype("STATE", "France") == "COUNTRY" and retype("STATE", "New Zealand") == "COUNTRY"
    assert retype("CITY", "Lebanon") == "CITY"                                       # a town with a country's name


def test_qa003_a_country_a_model_calls_a_state_is_kept_as_written(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("France", "STATE", 0.6)])
    line = "State: Ohio. Country: France."
    result = engine.process_document(make_doc([line]))
    assert shared(result) == line and result.gate == "PASS"


# -- QA-004, QA-012, QA-016: numbers typed by their shape -------------------------------------------
def test_qa004_a_seven_digit_number_is_never_generalised_as_a_zip_code():
    assert retype("ZIP", "4482913") == "ID" and retype("ZIP", "43604") == "ZIP" and retype("ZIP", "43604-1234") == "ZIP"
    assert retype("ZIP", "SW1A 1AA") == "LOCATION"


def test_qa004_qa016_a_pasted_table_types_its_record_number_column(engine):
    for table in ('name,mrn,dob\n"Liu, Grace",4482913,1961-03-14',
                  "Name\tMRN\tDOB\tPhone\nGrace Liu\t4482913\t03/14/1961\t(419) 555-0182"):
        out = shared(engine.process_document(make_doc([table])))
        assert "4482913" not in out and "448**" not in out and len(tokens(out, "MRN")) == 1
        assert out.splitlines()[0] == table.splitlines()[0]            # the header line is left as it is


def test_qa004_table_hits_need_a_label_row_and_matching_rows():
    assert table_hits("mrn,dob\n4482913,1961") == [(8, 15, "MRN")]
    assert table_hits("WBC 10200, platelets 43604") == []
    assert table_hits("name,mrn\nGrace Liu") == []                      # the row has one cell too few


def test_qa012_lab_counts_are_not_zip_codes(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("10200", "ZIP", 0.4), ("43604", "ZIP", 0.99)])
    line = "ZIP: 43604\nLabs: WBC 10200/uL, platelets 43604 (lab feed)."
    result = engine.process_document(make_doc([line]))
    assert shared(result) == "ZIP: 436**\nLabs: WBC 10200/uL, platelets 43604 (lab feed)."


def test_qa016_a_phone_number_written_as_a_date_is_a_date():
    assert retype("PHONE", "02.11.1958") == "DATE" and retype("PHONE", "419.555.0182") == "PHONE"


def test_f19_a_record_number_with_a_leading_zero_has_a_code_of_its_own(engine, vault):
    """Was one code with the number without it (QA-016). Two records can differ by nothing else, and Restore names gave back either."""
    note = "MRN: 4482913. Old chart: 04482913. Old chart number: 04482913"
    out = shared(engine.process_document(make_doc([note])))
    assert len(set(tokens(out, "MRN"))) == 2 and len(tokens(out, "MRN")) == 3
    assert vault.restore(out)[0] == note
    assert normalize_value("MRN", "04482913") != normalize_value("MRN", "4 482 913") == "4482913"


# -- QA-005, QA-007, QA-010, QA-011: one person, one code -------------------------------------------
def test_qa005_a_nickname_takes_the_patients_code(engine):
    out = shared(engine.process_document(make_doc(['Patient: Maria Gonzalez\nShe prefers to be called "Majo".'])))
    assert "Majo" not in out and len(set(tokens(out, "PATIENT"))) == 1 and len(tokens(out)) == 2


def test_qa007_initials_next_to_initialled_take_the_patients_code(engine):
    out = shared(engine.process_document(make_doc(["Patient: Daniel Okafor\nConsent initialled D.O. and DCO."])))
    assert "D.O." not in out and "DCO" not in out and len(set(tokens(out))) == 1 and len(tokens(out)) == 3


def test_qa007_a_clinical_abbreviation_is_not_taken_for_initials(engine):
    out = shared(engine.process_document(make_doc(["Patient: Paul Owens\nMetformin 500 mg P.O. twice daily, B.P. stable."])))
    assert "P.O." in out and len(tokens(out)) == 1


def test_qa010_father_and_son_with_one_name_get_two_codes(engine, vault):
    result = engine.process_document(make_doc(["Patient: Robert Hale Jr.\nHis father Robert Hale Sr. has the same condition."]))
    out = shared(result)
    assert len(set(tokens(out))) == 2
    restored, _, _ = vault.restore(out)
    assert restored == "Patient: Robert Hale Jr.\nHis father Robert Hale Sr. has the same condition."


def test_qa010_a_bare_name_between_father_and_son_links_to_neither():
    index = NameIndex()
    index.add("PATIENT", "Robert Hale Jr.")
    index.add("PERSON", "Robert Hale Sr.")
    assert index.owner("PERSON", "Robert Hale") is None and index.owner("PERSON", "Hale") is None
    assert index.owner("PATIENT", "Robert Hale Jr.") != index.owner("PERSON", "Robert Hale Sr.")


@pytest.mark.parametrize("variant", ["M.G.", "Mari", "Maira Gonzales", "Gonzalez, Maria A.", "m. gonzalez",
                                     "MARIA GONZALEZ", "María González"])
def test_qa011_other_ways_of_writing_a_name_are_the_same_person(variant):
    index = NameIndex()
    index.add("PATIENT", "Maria Gonzalez")
    assert index.owner("PERSON", variant) is not None


@pytest.mark.parametrize("other", ["Mario Gonzalez", "Marta Gonzalez", "Maria Lopez", "K. Gonzalez"])
def test_qa011_another_person_with_a_similar_name_is_not_linked(other):
    index = NameIndex()
    index.add("PATIENT", "Maria Gonzalez")
    assert index.owner("PERSON", other) is None


def test_qa011_a_name_typed_without_umlauts_or_accents_keeps_the_code(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("JUERGEN MUELLER-LUEDENSCHEIDT", "PERSON", 0.9), ("J. Mueller", "PERSON", 0.8),
                                       ("JEAN-FRANCOIS LEFEVRE", "PATIENT", 0.6)])
    out = shared(engine.process_document(make_doc(["Patient: Jürgen Müller-Lüdenscheidt\nSigns forms as J. Mueller or JUERGEN MUELLER-LUEDENSCHEIDT."])))
    assert len(set(tokens(out))) == 1 and len(tokens(out)) == 3
    out = shared(engine.process_document(make_doc(["Patient: Jean-François Lefèvre\nHe sometimes writes JEAN-FRANCOIS LEFEVRE."], "job-2")))
    assert len(set(tokens(out))) == 1 and len(tokens(out)) == 2


def test_qa011_given_names_alone_and_a_misspelling_keep_the_code(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("Mary Ann", "PATIENT", 0.8)], review=[("Maira Gonzales", "PERSON", "near_miss")])
    out = shared(engine.process_document(make_doc(["Patient: Mary Ann Whitfield", "Mary Ann reports no rash."])))
    assert len(set(tokens(out))) == 1 and len(tokens(out)) == 2
    result = engine.process_document(make_doc(["PATIENT: MARIA GONZALEZ    MRN 4482913", "Spelling error in fax cover: Maira Gonzales"], "job-2"))
    assert len(set(tokens(shared(result), "PATIENT"))) == 1 and len(tokens(shared(result), "PATIENT")) == 2
    assert result.gate == "PASS"


def test_qa011_the_same_name_written_many_times_in_a_row_is_replaced_each_time(engine, monkeypatch):
    run = " ".join(["Grace Liu"] * 30)
    inject(engine, monkeypatch, spans=[(run, "PERSON", 0.94)])
    out = shared(engine.process_document(make_doc(["Patient: Grace Liu", run])))
    assert len(tokens(out)) == 31 and len(set(tokens(out))) == 1


def test_qa019_a_surname_with_particles_or_a_trailing_initial_is_one_item(engine):
    out = shared(engine.process_document(make_doc(["Patient: Pieter van der Berg", "Van der Berg is stable."])))
    assert out.splitlines()[1].endswith("] is stable.") and "der" not in out and len(set(tokens(out))) == 1
    out = shared(engine.process_document(make_doc(["Seen by Dr. Priya Raman.", "Co-signed: Raman P, MD."], "job-2")))
    assert out.splitlines()[1].startswith("Co-signed: [DOCTOR-") and out.endswith("], MD.")


def test_qa019_a_licence_number_keeps_its_letter_prefix_inside_the_code(engine):
    out = shared(engine.process_document(make_doc(["Patient is a nurse, license RN.0912345."])))
    assert out == f"Patient is a nurse, license {tokens(out, 'LICENSE')[0]}."


# -- QA-008, QA-018: found and replaced without a question ------------------------------------------
def test_qa008_a_phone_number_read_out_in_words_is_replaced(engine):
    out = shared(engine.process_document(make_doc(["Spelled out: four one nine, five five five, zero one eight two"])))
    assert out == f"Spelled out: {tokens(out, 'PHONE')[0]}"


@pytest.mark.parametrize("line, category, kept", [
    ("Wi-Fi MAC 00:1A:2B:3C:4D:5E", "DEVICE", "Wi-Fi MAC "),
    ("Instagram: @noahfischer_61", "USERNAME", "Instagram: @"),
    ("GPS from wearable: 41.6528, -83.5379", "LOCATION", "GPS from wearable: "),
    ("Fingerprint template ID: FP-00a9-77c2", "BIOMETRIC", "Fingerprint template ID: "),
    ("French NIR: 1 61 03 75 112 345 67", "SSN", "French NIR: "),
])
def test_qa018_clear_identifiers_are_replaced_automatically(engine, line, category, kept):
    result = engine.process_document(make_doc([line]))
    assert shared(result) == kept + tokens(shared(result), category)[0] and result.gate == "PASS"


def test_qa018_an_at_sign_in_a_note_is_not_a_handle(engine):
    line = "Pain @ 5/10 at rest; follow up @home."
    assert "USERNAME" not in shared(engine.process_document(make_doc([line])))


def test_qa018_names_in_scripts_without_capitals_are_judged_by_score_not_asked(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("王秀英", "PERSON", 0.95), ("محمد الحسن", "PATIENT", 0.98)])
    result = engine.process_document(make_doc(["Patient: Anna Smirnova", "Mother: 王秀英", "Brother-in-law: محمد الحسن"]))
    assert result.gate == "PASS" and len(tokens(shared(result))) == 3
    assert _plausible("PERSON", "王秀英") and not _plausible("PERSON", "maria gonzalez")


def test_qa018_full_width_digits_and_look_alike_letters_read_as_plain(engine):
    assert normalize_text("MRN: ４４８２９１３")[0] == "MRN: 4482913"
    assert normalize_text("Patient: Mаria")[0] == "Patient: Maria"            # Cyrillic а inside a Latin word
    assert normalize_text("Анна Смирнова")[0] == "Анна Смирнова"                   # a Cyrillic name is left alone
    out = shared(engine.process_document(make_doc(["Patient: Mаria Gonzalez    MRN: ４４８２９１３"])))
    assert len(tokens(out, "PATIENT")) == 1 and len(tokens(out, "MRN")) == 1 and "４" not in out


def test_qa018_a_lower_case_form_of_a_known_full_name_is_replaced_not_asked(engine, monkeypatch):
    inject(engine, monkeypatch, review=[("g. liu", "PATIENT", "lowercase_name"), ("grace liu", "PATIENT", "lowercase_name")])
    result = engine.process_document(make_doc(["PATIENT: GRACE LIU", "Signed: g. liu", "Portal: grace liu"]))
    assert result.gate == "PASS" and len(set(tokens(shared(result)))) == 1 and len(tokens(shared(result))) == 3


def test_a_patient_name_in_capitals_on_a_header_line_is_found_and_a_heading_is_not(engine):
    out = shared(engine.process_document(make_doc(["PATIENT: MARIA GONZALEZ    MRN 4482913", "PATIENT: EDUCATION PROVIDED"])))
    assert out.splitlines()[0].startswith("PATIENT: [PATIENT-") and out.splitlines()[1] == "PATIENT: EDUCATION PROVIDED"


def test_qa018_two_review_pieces_that_form_a_known_name_are_joined():
    """The second check can split "m. gonzalez" into "m." and "gonzalez" and call both user names:
    two questions with the wrong type. Together they are a form of the patient's name, found in full."""
    from deid.engine import ClinicPrivacyEngine

    vault = InMemoryTokenVault()
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    doc = make_doc(["PATIENT: MARIA GONZALEZ    MRN 4482913\nSigned: m. gonzalez\nNote by j. smith"])
    result = engine.process_document(doc)
    job = engine._jobs[doc.job_id]
    findings = list(result.findings)
    text = job.units["u0000"].text
    made = []
    for piece in ("m.", "gonzalez", "j.", "smith"):
        at = text.find(piece, text.find("Signed:"))
        taken = [f for f in findings if job.spans[f.finding_id][0] <= at < job.spans[f.finding_id][1]]
        for f in taken:
            findings.remove(f)
        made.append(engine._finding(job, "u0000", at, at + len(piece), "USERNAME", 0.99, ["openmed"], "review", "verifier"))
    findings.extend(made)
    assert engine._link_names(job, findings) is True
    joined = [f for f in findings if text[slice(*job.spans[f.finding_id])] == "m. gonzalez"]
    assert len(joined) == 1 and joined[0].status == "auto" and joined[0].category == "PATIENT"
    assert "propagation" in joined[0].detectors and job.canonical[joined[0].finding_id] == "MARIA GONZALEZ"
    left = sorted(text[slice(*job.spans[f.finding_id])] for f in findings if f.status == "review")
    assert left == ["j.", "smith"]                       # no such person in this file: still two questions


def test_qa018_a_lower_case_name_with_no_full_name_in_the_file_is_still_asked(engine, monkeypatch):
    inject(engine, monkeypatch, review=[("maria gonzalez", "PERSON", "lowercase_name")])
    result = engine.process_document(make_doc(["Portal message from maria gonzalez today."]))
    assert result.gate == "REVIEW"


def test_qa018_a_surname_before_a_comma_and_a_given_name_is_one_name(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("Daniel C.", "PERSON", 0.88), ("Okafor", "PERSON", 0.23)])
    result = engine.process_document(make_doc(["Roster: Okafor, Daniel C.", "Visit type: follow-up."]))
    assert shared(result).splitlines()[0] == f"Roster: {tokens(shared(result))[0]}" and result.gate == "PASS"


# -- QA-017: clinical and everyday words are not identifiers -----------------------------------------
@pytest.mark.parametrize("category, value", [
    ("PERSON", "woman"), ("PERSON", "He"), ("PERSON", "neighbour"), ("DEVICE", "Pacemaker"), ("MRN", "MRN#"),
    ("ACCOUNT", "Account number"), ("USERNAME", "mrn,dob"), ("PERSON", "MRN"), ("USERNAME", "palovarotene"),
    ("PERSON", "adalimumab"),
])
def test_qa017_words_that_are_never_identifiers(category, value):
    assert not _plausible(category, value, allow_lower=True)


def test_qa017_a_weak_guess_on_an_ordinary_word_is_not_asked_and_a_pets_name_is_not_a_person(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("Max", "PERSON", 0.6), ("insurance", "ORGANIZATION", 0.88),
                                       ("Mark", "PATIENT", 0.21), ("will", "PATIENT", 0.17)])
    text = ("The bill was sent to insurance; patient will return in 8 weeks.\n"
            "Mark tender joints = 4. Patient's dog Max came along.")
    result = engine.process_document(make_doc(["Patient: Rose Hope", text]))
    assert result.redacted_units["u0001"] == text and result.gate == "PASS"


def test_qa017_scores_and_medicines_are_left_as_written(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("Humira", "PERSON", 0.92)], review=[("DAS28-CRP 3.1", "LICENSE", "near_miss")])
    line = "Scores: DAS28-CRP 3.1; HAQ 0.75. Plan: continue Humira."
    result = engine.process_document(make_doc([line]))
    assert shared(result) == line


# -- QA-009: details that identify without a name ---------------------------------------------------
def test_qa009_identifying_details_are_asked_about_never_replaced_on_their_own(engine):
    text = ("62-year-old man, the only patient in the region with fibrodysplasia ossificans progressiva.\n"
            "He is the mayor of the town and a former Olympic bobsled silver medalist (1988).\n"
            "His identical triplet brothers are also followed in this clinic.\n"
            "He was in the news after the 2023 grain silo rescue.")
    result = engine.process_document(make_doc([text]))
    asked = [text[f.start:f.end] for f in result.findings if f.status == "review"]
    assert asked == ["the only patient in the region", "mayor", "former Olympic bobsled silver medalist (1988)",
                     "identical triplet brothers", "was in the news after the 2023 grain silo rescue"]
    assert result.gate == "REVIEW" and "fibrodysplasia ossificans progressiva" in shared(result)
    assert all(f.category == "ID" and f.review_reason == "low_confidence" for f in result.findings if f.status == "review")


def test_qa009_ordinary_clinical_wording_is_not_asked_about():
    for line in ("Patient is the only one at home who cooks.", "Judge the response in 4 weeks.",
                 "Twin pregnancy, uncomplicated.", "Mayor: n/a", "Coach the patient on inhaler use.",
                 "Pain @ 5/10 at rest."):
        assert identifying_details(line, []) == [], line


def test_qa009_a_detail_the_reviewer_hides_is_replaced_and_restored(engine, vault):
    result = engine.process_document(make_doc(["He is the mayor of Brightwater."]))
    item = next(f for f in result.findings if f.status == "review")
    result = engine.apply_decision(result, item.finding_id, "remove")
    out = shared(result)
    assert "mayor" not in out and result.gate == "PASS"
    assert vault.restore(out)[0].startswith("He is the mayor of")


# -- QA-020: who is the patient ----------------------------------------------------------------------
def test_qa020_people_other_than_the_labelled_patient_are_other_people(engine, monkeypatch):
    inject(engine, monkeypatch, spans=[("Iñaki Ibáñez García", "PATIENT", 0.98), ("Łukasz Wójcik", "PATIENT", 0.99)])
    result = engine.process_document(make_doc(["Paciente: María José García López", "Hijo: Iñaki Ibáñez García.",
                                               "Household members: Łukasz Wójcik (lodger)."]))
    out = shared(result).splitlines()
    assert tokens(out[0])[0].startswith("[PATIENT-") and tokens(out[1])[0].startswith("[PERSON-")
    assert tokens(out[2])[0].startswith("[PERSON-")


def test_qa020_the_person_a_visit_note_is_about_is_the_patient(engine):
    out = shared(engine.process_document(make_doc(["Met with Daniel Okafor today to review his labs."])))
    assert tokens(out)[0].startswith("[PATIENT-")
    out = shared(engine.process_document(make_doc(["Mr. Daniel Okafor arrived at 9 am. Mr. Okafor reports less pain."], "job-2")))
    assert len(set(tokens(out, "PATIENT"))) == 1 and len(tokens(out)) == 2
