"""What the rules of F-02 to F-16 do together: a name is whole or asked about, and two people never share a code.
Found by a tester who tried to break the joined rules (2026-12-31). Invented names only."""
import re

import pytest

from deid.names import NameIndex
from tests.support.engine_run import run_table, run_text

WORD_SURNAMES = ["Heart", "Parkinson", "May", "Will", "Young", "Baker"]


def codes(text):
    return re.findall(r"\[[A-Z_]+(?:-\w{6})?\]", text)


@pytest.mark.parametrize("surname", WORD_SURNAMES)
@pytest.mark.parametrize("patient", ["Maria {}", "Ann Kowalczyk"])
@pytest.mark.parametrize("line", ["Her husband, Robert {}, was present.", "Her daughter Mary {} drove her home.", "Dr. Bill {} was in.",
                                  "Her son Robert {} called."])
def test_a_surname_that_is_a_word_goes_with_the_name_of_a_relative_or_a_doctor(surname, patient, line):
    text = f"Patient: {patient.format(surname)}\n{line.format(surname)}"
    done = run_text(text)
    assert not done.silent(surname) and done.restored() == text


@pytest.mark.parametrize("line", ["Mother Mary, heart disease at 60.", "Father Robert had heart failure.", "Mother: heart disease, lupus.",
                                  "Sister with Parkinson disease."])
def test_a_condition_after_a_relative_stays(line):
    shared = run_text("Patient: Ann Kowalczyk\n" + line).shared
    assert all(word in shared for word in re.findall(r"(?i)heart disease|heart failure|Parkinson disease", line))


@pytest.mark.parametrize("line", ["Patient: Karen A Kowalski", "Patient: KAREN MAY MRN: 4482913", "Patient Name: SOFÍA MAY", "Patient: KAREN A MAY",
                                  "Signed: W. May MD", "Patient: JOHN WILL DOB: 01/02/1960", "Patient name: Karen A. May"])
def test_a_labelled_name_is_hidden_with_its_initial_and_a_surname_that_is_a_word(line):
    done = run_text(line + "\nSeen for a cough.")
    name = re.sub(r"^[^:]+: | MRN.*| DOB.*| MD$", "", line)
    assert [w for w in re.findall(r"[^\W\d_]{2,}", name) if done.silent(w)] == []
    assert done.restored().startswith(line.split(" DOB")[0])


@pytest.mark.parametrize("line", ["Patient: will return Friday", "PATIENT: EDUCATION PROVIDED", "Patient: Seen and examined", "PATIENT: WILL RETURN FRIDAY",
                                  "Patient: A little better today"])
def test_words_after_a_patient_label_stay(line):
    assert run_text(line).shared == line


@pytest.mark.parametrize(("line", "stays"), [("PT CHEN MAY NEED REPEAT LABS", "MAY NEED REPEAT LABS"), ("PATIENT CHEN WILL RETURN", "WILL RETURN"),
                                             ("DR CHEN MAY CALL BACK", "MAY CALL BACK"), ("PT MAY CHEN MAY NEED REPEAT LABS", "MAY NEED REPEAT LABS"),
                                             ("Patient: May Chen\nPT MAY CHEN MAY NEED REPEAT LABS", "MAY NEED REPEAT LABS")])
def test_a_verb_after_a_name_in_a_line_of_capitals_stays(line, stays):
    assert run_text(line).shared.endswith(stays)


@pytest.mark.parametrize("line", ["Spoke with Paul Parkinson by phone.", "Signed: W. Parkinson MD", "Seen with Paul Parkinson today.",
                                  "Signed: G. Parkinson MD", "Discussed with P. Parkinson."])
def test_somebody_else_with_the_surname_of_the_patient_is_somebody_else(line):
    text = f"Patient: Grace Parkinson\n{line}\nParkinson denies fever."
    done = run_text(text)
    first, other, last = (codes(part) for part in done.shared.split("\n"))
    assert done.restored().split("\n")[1] == line and not done.silent("Paul") and other != first and last == first


def test_the_patient_keeps_the_code_when_the_doctor_has_the_same_surname():
    text = "Patient: Christine Lee\nLee denies fever.\nDr. Lee agrees.\nLee went home."
    done = run_text(text)
    patient, denies, doctor, home = (codes(part) for part in done.shared.split("\n"))
    assert patient == denies == home and doctor != patient and doctor[0].startswith("[DOCTOR")


@pytest.mark.parametrize("sign", "`´’ʼ'")
def test_a_name_with_any_apostrophe_is_whole(sign):
    done = run_text(f"Patient: Maria O{sign}Brien\nO'Brien went home.")
    assert not done.silent("Brien") and len(set(codes(done.shared))) == 1


def test_a_first_and_a_last_column_are_names():
    done = run_table([["First", "Last", "Result"], ["Karen", "Brown", "ok"], ["Omar", "Young", "ok"], ["Ines", "Duarte", "high"]])
    assert [w for w in ("Karen", "Brown", "Omar", "Young", "Ines", "Duarte") if done.silent(w)] == [] and done.shared.count("ok") == 2


def test_first_and_last_of_something_else_stay():
    rows = [["Drug", "First", "Last"], ["Lisinopril", "10 mg", "20 mg"], ["Metformin", "500 mg", "1000 mg"]]
    assert run_table(rows).shared.split("\n")[3:] == [cell for row in rows[1:] for cell in row]


@pytest.mark.parametrize("header", ["Visit", "Encounter", "Case", "Order"])
def test_a_full_date_under_the_name_of_a_record_is_a_date(header):
    done = run_table([["Name", header], ["Ines Duarte", "2024-03-14"], ["Omar Young", "2023-11-02"], ["Karen Brown", "03/14/2024"]])
    assert done.shared.split("\n")[3::2] == ["2024", "2023", "2024"] and done.asked == ()


def test_the_names_of_a_long_list_are_looked_for_by_the_words_of_a_text(monkeypatch):
    from deid import names
    index, tried = NameIndex(), []
    for i in range(2000):
        index.add("PATIENT", f"Ann{chr(97 + i % 26)}{chr(97 + i // 26 % 26)}{chr(97 + i // 676)} Lo{chr(97 + i % 23)}{chr(97 + i // 23 % 26)}{chr(97 + i // 598)}")
    index.mentions("warm up")                                    # what is made once
    found = names._found
    monkeypatch.setattr(names, "_found", lambda part, *rest: tried.append(part) or found(part, *rest))
    assert index.mentions("No change today, seen for a cough.") == [] and len(tried) < 20
