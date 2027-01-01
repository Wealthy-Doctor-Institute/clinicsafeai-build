"""Two people of one file are never one code (F-07), and a person known by one word is followed (F-14). Invented names only.

What the text says about a name decides before its spelling does: a family word, a patient label, a record number."""

import re

import pytest

from deid.names import Named, NameIndex
from deid.people import place_of
from deid.vault import TOKEN_RE, InMemoryTokenVault
from tests.support.engine_run import run_table, run_text
from tests.support.name_model import engine_that_finds


def codes(checked) -> list[str]:
    """The code of each name in the shared text, in reading order."""
    return [m.group() for m in TOKEN_RE.finditer(checked.shared) if re.match(r"\[(PATIENT|PERSON|DOCTOR)-", m.group())]


# -- a name in a relative's place ------------------------------------------------------------------------
@pytest.mark.parametrize("line, name", [
    ("Her husband {} drove her.", "Chris"), ("Her husband, {}, drove her.", "Chris"), ("Husband: {}", "Chris"),
    ("Her daughter {} called.", "Chris"), ("Her son {} is worried.", "Chris"), ("Spoke with the wife {} by phone.", "Chris"),
    ("The mother of the patient, {}, called.", "Chris"), ("Her husband {} signed.", "Chris Lee"),
    ("Her husband Mr. {} signed.", "Chris Lee"), ("Accompanied by {}.", "Chris Lee"), ("{}, her husband, signed.", "Chris Lee"),
    ("Emergency contact: {} (husband)", "Chris Lee"), ("Her daughter {} signed.", "Christine Lee"),
    ("Her sister {} signed.", "Christina Lee"), ("Her son {} signed.", "C. Lee"), ("Her daughters {} and Anna visit.", "Chris"),
])
def test_f07_a_relative_never_has_the_patients_code(line, name):
    note = f"Patient: Christine Lee\n{line.format(name)}"
    c = run_text(note)
    assert c.restored() == note and c.gate == "PASS", c.shared
    found = codes(c)
    assert len(found) == note.count("Anna") + 2 and len(set(found)) == len(found), c.shared


@pytest.mark.parametrize("before", ["", "Her husband Chris Lee drove her.\n"])
def test_f07_the_patient_keeps_a_nickname_nobody_else_is_called_by(before):
    c = run_text("Patient: Christine Lee\nPt: Christine Lee goes by Chris.\n" if not before else "Patient: Christine Lee\n" + before + "Patient Christine Lee.")
    assert len({code for code in codes(c) if code.startswith("[PATIENT")}) == 1


def test_f07_chris_is_christine_when_no_relative_is_called_chris():
    index = NameIndex.of([Named("PATIENT", "Christine Lee", own=True), Named("PERSON", "Paul Lee", (0, 50), kin=frozenset({"husband"}))])
    assert index.resolve(index.who("PERSON", "Chris", (0, 90))[0])[1] == "Christine Lee"


@pytest.mark.parametrize("where, who, asked", [(0, None, True), (90, "Chris", False)])
def test_f07_a_word_that_can_be_two_people_is_the_one_named_by_it_before_else_it_is_asked(where, who, asked):
    index = NameIndex.of([Named("PATIENT", "Christine Lee", (0, 0), own=True), Named("PERSON", "Chris", (0, 50), kin=frozenset({"husband"}))])
    key, unclear = index.who("PERSON", "Chris", (0, where or 20))
    assert (key and index.resolve(key)[1], unclear) == (who, asked)


def test_f07_a_son_with_the_patients_own_first_name():
    note = "Patient: Robert Hale\nRobert feels well. His son Robert drove him. Robert is worried."
    c = run_text(note)
    patient, before, son = codes(c)
    assert patient == before != son and c.asked == ("Robert",) and c.gate == "REVIEW"       # the last one can be either
    assert c.shared.endswith("[PERSON] is worried.")


@pytest.mark.parametrize("line", ["EMS was called, Paul Hart arrived.", "His son was called and Paul Hart agreed."])
def test_f07_a_call_is_no_nickname(line):
    place = place_of(line, line.index("Paul"), line.index("Paul") + 9)
    assert not place.alias


@pytest.mark.parametrize("line, name, kin", [
    ("her husband Chris", "Chris", "husband"), ("Chris, her husband, called", "Chris", "husband"), ("Chris (son) called", "Chris", "son"),
    ("mother of the patient, Ana", "Ana", "mother"), ("her sons Paul and Chris", "Chris", "sons"), ("wife of Chris", "Chris", "of"),
    ("her husband\nChris drove", "Chris", "husband"), ("her mom Ana", "Ana", "mother"), ("lives with Chris", "Chris", "lives with"),
    ("Christine, her husband and son came", "Christine", ""), ("Christine, her husband Chris and son", "Christine", ""),
    ("Christine (mother of two)", "Christine", ""), ("Patient: Christine (mother)", "Christine", ""),
    ("wife of patient Chris", "Chris", ""), ("the child Chris", "Chris", ""), ("her husband left. Chris", "Chris", "")])
def test_f07_where_a_relative_is_named(line, name, kin):
    start = line.index(name)
    assert place_of(line, start, start + len(name)).kin == (frozenset({kin}) if kin else frozenset())


# -- followed -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("first, later", [
    ("Her husband Chris drove her.", "Chris says she sleeps badly."), ("Her daughter Nadia called.", "Plan agreed with Nadia."),
    ("Son: Oskar", "Oskar will bring the list."), ("Seen by Dr. Hallquist.", "Hallquist advised rest."),
])
@pytest.mark.parametrize("patient", ["Christine Lee", "Dana Wood"])
def test_f14_a_person_known_by_one_word_is_followed(patient, first, later):
    note = f"Patient: {patient}\n{first}\n{later}"
    c = run_text(note)
    word = re.search(r"Chris\b|Nadia|Oskar|Hallquist", first).group()
    assert not c.silent(word) and c.restored() == note and c.gate == "PASS", c.shared
    assert codes(c)[1] == codes(c)[2] != codes(c)[0]


def test_f14_a_word_after_will_is_still_a_word():
    note = "Patient: Dana Wood\nHer son Will drove her. Will follow up in two weeks. Will says she sleeps badly."
    c = run_text(note)
    assert "Will follow up" in c.shared and c.shared.count("[PERSON-") == 2 and c.restored() == note


@pytest.mark.parametrize("note, kept, codes_", [
    ("Referred to Dr. Parkinson for the Parkinson's clinic. Parkinson suggests levodopa.", "for the Parkinson's clinic", 2),
    ("Mr. Wilson has Wilson's disease. Wilson agrees.", "has Wilson's disease", 2),
    ("Her son Jackson came. Jackson Pratt drain in place. Jackson says hi.", "Jackson Pratt drain", 2)])
def test_f14_a_disease_or_a_drain_is_nobody(note, kept, codes_):
    c = run_text(note)
    assert kept in c.shared and len(codes(c)) == codes_ and len(set(codes(c))) == 1 and c.restored() == note


def test_f14_the_patients_nickname_is_followed():
    c = run_text("Patient: Maria Gonzalez\nShe prefers to be called Majo. Majo feels well.")
    assert "Majo" not in c.shared and len(set(codes(c))) == 1 and len(codes(c)) == 3


# -- two names alike ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("one, other", [("Mary Andersen", "Mary Anderson"), ("John Brown", "John Browne"), ("Hans Müller", "Hans Mueller"),
                                        ("John A. Smith", "John Smith"), ("Brain Hale", "Brian Hale"), ("Mary Ann Whitfield", "Mary Ann")])
@pytest.mark.parametrize("form", ["Patient: {} MRN 4482913\nPatient: {} MRN 5561200", "Patient: {} MRN 4482913\n{} MRN 5561200 was moved.",
                                  "Patient: {}\nMRN: 4482913\nPatient: {}\nMRN: 5561200", "4482913 {} bed 4\n5561200 {} bed 7"])
@pytest.mark.parametrize("as_type", ["PATIENT", "PERSON"])
def test_f07_two_record_numbers_are_two_people(monkeypatch, one, other, form, as_type):
    for note in (form.format(one, other), form.format(other, one)):
        vault = InMemoryTokenVault()
        c = run_text(note, vault=vault, engine=engine_that_finds(monkeypatch, vault, (one, other), as_type))
        assert len(set(codes(c))) == 2 and [m for m in (one, other) if m in c.restored()] == [one, other], c.shared


def test_f07_two_dates_of_birth_are_two_people():
    c = run_text("Patient: John A. Smith DOB: 03/04/1961\nPatient: John Smith DOB: 11/12/1975")
    assert len(set(codes(c))) == 2


@pytest.mark.parametrize("as_type", ["PATIENT", "PERSON", "DOCTOR"])
@pytest.mark.parametrize("patient, doctor", [("Maria Gonzalez", "Maira Gonzales"), ("Anna Hansen", "Anna Hanson"), ("Hans Müller", "Hans Mueller")])
def test_f07_a_doctor_is_no_misspelling_of_the_patient(monkeypatch, patient, doctor, as_type):
    note, vault = f"Patient: {patient}\nSeen by Dr. {doctor}.", InMemoryTokenVault()
    assert run_text(note, vault=vault, engine=engine_that_finds(monkeypatch, vault, (patient, doctor), as_type)).restored() == note


def test_f07_another_row_of_a_list_asks_nothing():
    """A husband Paul in one row says nothing about "Paul called" in another."""
    c = run_table([["Patient name", "MRN", "Spouse name", "Comment"], ["Paul Keller", "4482913", "Nadia", "Nadia called."],
                   ["Dana Wood", "5561200", "Paul", "Paul called."]])
    assert c.gate == "PASS" and "Paul" not in c.shared and c.restored().endswith("Paul\nPaul called.")


def test_f07_a_column_of_relatives_names_nobody_of_another_column():
    rows = [["Patient name", "MRN", "Spouse name"], ["Christine Lee", "4482913", "Chris"], ["Robert Hale", "5561200", "Christine"]]
    c = run_table(rows)
    assert c.restored().split("\n")[3:] == [v for row in rows[1:] for v in row]


# -- who stays one person --------------------------------------------------------------------------------------
@pytest.mark.parametrize("note, people", [
    ("Patient: Maria L. Gonzalez MRN: 4482913\n\nMs. Maira Gonzales returns with less pain.", 1),
    ("Patient: Sarah Smith\nPCP: Dr. Sarah Lee\nSigned by: Lee, Sarah MD", 2),
    ("Patient: Mary Ann Whitfield\n\nMs. Whitfield returns today.", 1),
    ("Patient: John A. Smith MRN 4482913\nPatient: John Smith MRN 4482913", 1),
    ("Patient: Angela Hart\nHer husband Paul Hart drove her. Husband Paul agreed. Paul will call.", 2),
])
def test_f07_one_person_keeps_one_code(note, people):
    found = codes(run_text(note))
    assert len(set(found)) == people < len(found), found


@pytest.mark.parametrize("names, joined", [
    ([Named("PATIENT", "Maria L. Gonzalez", own=True), Named("PERSON", "Maira Gonzales", (0, 60))], True),
    ([Named("PATIENT", "Maria L. Gonzalez", numbers=frozenset({"mrn 4482913"})), Named("PATIENT", "Maira Gonzales", (0, 60))], True),
    ([Named("PATIENT", "Maria L. Gonzalez", own=True), Named("PATIENT", "Maira Gonzales", (0, 60), own=True)], False),
    ([Named("PATIENT", "Maria L. Gonzalez", own=True), Named("PERSON", "Maira Gonzales", (0, 60), numbers=frozenset({"mrn 5561200"}))], False),
    ([Named("PATIENT", "Maria L. Gonzalez", own=True), Named("PATIENT", "Dana Wood", (0, 50), own=True), Named("PERSON", "Maira Gonzales", (0, 60))], False),
    ([Named("PATIENT", "Maria L. Gonzalez", own=True), Named("PERSON", "Maira Gonzales", (0, 60), kin=frozenset({"sister"}))], False),
    ([Named("PATIENT", "Maria L. Gonzalez"), Named("PATIENT", "Maira Gonzales", (0, 60))], False),
])
def test_f07_a_misspelling_is_read_as_the_one_patient_of_the_file_only(names, joined):
    index = NameIndex.of(names)
    mention = "RELATIVE" if names[-1].kin else names[-1].category
    key = index.who(mention, "Maira Gonzales", (0, 60), names[-1].kin)[0]
    assert index.resolve(key)[1] == ("Maria L. Gonzalez" if joined else "Maira Gonzales")
