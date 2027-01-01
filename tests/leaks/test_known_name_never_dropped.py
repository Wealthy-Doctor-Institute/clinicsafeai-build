"""A word that is part of a name this file holds is replaced or asked about, unless the text proves another meaning
(F-02), and no list of the clinic turns that question off (F-13). Invented names only."""

from __future__ import annotations

import pytest

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from tests.support.engine_run import run_text
from tests.test_review_2026_12_08 import inject

SURNAMES = ("Brown", "Green", "White", "Young", "King", "Hill", "Baker", "Walker", "Turner", "Cook", "Price", "Stone",
            "Long", "Good", "Hall", "Case", "Day", "Bell", "Rice", "Wood", "Small", "Foster", "Early", "Black")
ABOUT_A_PERSON = (
    "{} resting comfortably in bed.", "{} c/o pain 6/10.", "{} s/p appendectomy, doing well.", "{} vomited twice overnight.",
    "{} seen and examined at bedside.", "{} asleep, easily arousable.", "{} remains stable on room air.", "{} with nausea since noon.",
    "{} to follow up in two weeks.", "{} in good spirits today.", "{} from home with cough.", "{} afebrile overnight.",
    "{} surgery rescheduled.", "{} stool sample sent.", "{} discharge home planned.", "{} metformin refilled.",
    "{} appears confused this morning.", "{}: resting, no complaints.", "Overnight {} vomited twice.", "Rounds: {} comfortable, no pain.",
    "Plan reviewed with the {} family.", "Waiting for the {} daughter.", "Per A {}, no changes.", "J. {} stool x2 overnight.",
)
AS_A_WORD = (
    ("Brown", "Brown sputum since Monday."), ("Brown", "Brown-tinged secretions noted."), ("Brown", "Patient has a brown rash on the arm."),
    ("Brown", "Brown to black stools for three days."), ("Green", "Green discharge from the left ear."), ("Green", "GREEN SPUTUM FOR TWO DAYS."),
    ("White", "White blood cells 11.2."), ("White", "White count 11.2."), ("White", "Race: White"), ("Young", "Young adult with asthma."),
    ("Hill", "Hill climbing makes the knee pain worse."), ("Price", "Price list given to the family."), ("King", "King size bed at home."),
    ("Walker", "Walker used for ambulation."), ("Walker", "Ambulates with a Walker."), ("Walker", "The Walker was adjusted."),
    ("Baker", "Baker cyst behind the left knee."), ("Turner", "Turner syndrome ruled out."), ("Stone", "Stone clearance confirmed on CT."),
    ("Long", "Long history of back pain."), ("Good", "Good range of motion."), ("Small", "Small bowel obstruction ruled out."),
    ("Case", "Case manager to call."), ("Case", "A Case of influenza in the household."), ("Foster", "Foster care placement since 2019."),
    ("Wood", "Wood lamp exam negative."), ("Black", "Black tarry stools denied."), ("Early", "Early satiety noted."),
    ("Bell", "Bell palsy resolved."), ("Day", "Day 3 of antibiotics."),
)
GIVEN_AS_A_WORD = (("Will", "Will follow up in two weeks."), ("Will", "WILL RECHECK LABS."), ("Will", "Plan: Will Recheck Labs In 3 Months"),
                   ("May", "May need MRI if no improvement."), ("May", "May we call the pharmacy?"), ("Mark", "Mark tender joints on the diagram."), ("Drew", "Drew blood cultures x2."),
                   ("Hope", "Hope that the swelling settles."), ("Chase", "Chase pathology results tomorrow."))


def _listed(never=(), asked=()) -> ClinicPrivacyEngine:
    vault = InMemoryTokenVault()
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    engine.set_word_lists([], list(never), list(asked))
    return engine


def _after(surname: str, sentence: str, engine=None, label: str = "Patient: James"):
    """The sentence in a file that names the patient first, and whether the surname in it is shared with nobody asked."""
    done = run_text(f"{label} {surname}\n{sentence}", engine=engine)
    return done, done.silent(surname) or done.silent(surname.upper())


@pytest.mark.parametrize("sentence", ABOUT_A_PERSON)
def test_f02_a_known_surname_is_replaced_or_asked_about(sentence):
    written = [(surname, form(sentence.format(surname))) for surname in SURNAMES for form in (str, str.upper)]
    assert [line for surname, line in written if _after(surname, line)[1]] == []


@pytest.mark.parametrize("score", [0.2, 0.45, 0.95])
@pytest.mark.parametrize("category", ["PERSON", "ORGANIZATION", "CITY"])
def test_f02_a_known_surname_a_model_reports_is_not_dropped_either(monkeypatch, score, category):
    """The rules for words that are names overrule a model's finding; the name of the file brings it back."""
    for surname in SURNAMES[:12]:
        lines = [sentence.format(surname) for sentence in ABOUT_A_PERSON[:18]]
        engine = _listed()
        with monkeypatch.context() as patched:
            inject(engine, patched, spans=[(surname, category, score)])
            assert [line for line in lines[::3] if _after(surname, line, engine)[1]] == []


@pytest.mark.parametrize("sentence", ["{} resting comfortably in bed.", "{} c/o pain 6/10.", "{} is now alert and oriented.", "{} vomited twice."])
def test_f02_what_only_a_person_does_is_replaced_without_a_question(sentence):
    for surname in SURNAMES:
        done, _ = _after(surname, sentence.format(surname))
        assert surname not in done.shared and not done.asked, (surname, done.shared, done.asked)


@pytest.mark.parametrize("surname, sentence", AS_A_WORD)
def test_f02_a_word_the_text_proves_to_be_one_is_left_without_a_question(surname, sentence):
    done, _ = _after(surname, sentence)
    assert sentence in done.shared and not done.asked, (done.shared, done.asked)


@pytest.mark.parametrize("given, sentence", GIVEN_AS_A_WORD)
def test_f02_a_given_name_used_as_a_verb_is_left_without_a_question(given, sentence):
    done = run_text(f"Patient: {given} Kowalczyk\n{sentence}")
    assert sentence in done.shared and not done.asked, (done.shared, done.asked)


@pytest.mark.parametrize("sentence", ["JAMES BROWN SPUTUM CULTURE SENT.", "James Brown sputum sample sent.", "JAMES BROWN STOOL X2."])
def test_f02_a_word_beside_the_given_name_is_the_name(sentence):
    done, silent = _after("Brown", sentence)
    assert not silent and "BROWN" not in done.shared.upper(), done.shared


def test_f02_without_the_name_in_the_file_nothing_changes():
    for sentence in ABOUT_A_PERSON[:18]:
        for surname in SURNAMES:
            text = f"Patient: Maria Kowalczyk\n{sentence.format(surname)}"
            done = run_text(text)
            assert surname in done.shared and not done.asked, (text, done.shared, done.asked)


@pytest.mark.parametrize("lists", [{"never": ["brown"]}, {"asked": ["brown"]}, {"never": ["brown"], "asked": []}])
@pytest.mark.parametrize("sentence", ["Will see Brown again.", "Brown reports nausea.", "Brown surgery moved to Tuesday.", "Brown resting in bed."])
@pytest.mark.parametrize("label", ["Patient: James", "Her husband Alan"])
def test_f13_no_list_silences_a_word_of_this_file_s_names(lists, sentence, label):
    done, silent = _after("Brown", sentence, _listed(**lists), label)
    assert not silent, done.shared
    assert "never" not in lists or done.gate == "REVIEW"


def test_f13_any_surname_on_the_never_list_is_asked_about_in_the_file_of_its_patient():
    done, silent = _after("Kowalczyk", "Kowalczyk reports nausea.", _listed(never=["kowalczyk"]))
    assert not silent and done.asked == ("Kowalczyk",) and done.gate == "REVIEW"
    alone = run_text("Patient: Brown\nSeen today.", engine=_listed(never=["brown"]))
    assert not alone.silent("Brown")


def test_f13_what_the_reviewer_decides_about_it_stays():
    engine = _listed(never=["brown"])
    done, _ = _after("Brown", "Brown reports nausea.", engine)
    item = next(f for f in done.result.findings if f.status == "review")
    shown = engine.apply_decision(done.result, item.finding_id, "keep")
    assert next(f for f in shown.findings if f.finding_id == item.finding_id).status == "kept_by_user"
    again = engine.apply_decision(shown, item.finding_id, "reopen")
    assert next(f for f in again.findings if f.finding_id == item.finding_id).status == "review"


@pytest.mark.parametrize("text, lists", [
    ("Attending: Dr. Alan Brown\nSeen with Brown today.", {"never": ["brown"]}),             # the clinic's own doctor
    ("Patient: Maria Kowalczyk\nWill see Brown again.", {"never": ["brown"], "asked": []}),
    ("Patient: James Brown\nBrown sputum since Monday.", {"never": ["brown"]}),
])
def test_f13_the_lists_still_turn_every_other_question_off(text, lists):
    done = run_text(text, engine=_listed(**lists))
    assert not done.asked and "Brown" in done.shared
