"""OpenMed's library refuses a text with a run of over 100 equal signs, more than half punctuation or control
characters as "suspicious", and a refusal blocks the whole file (R4.6). Forms and charts have such lines: a signature line, dot leaders,
"BP: --/--". The model gets a copy of the same length that the library accepts. Synthetic data only."""

import random

import pytest

from deid.recognizers import OPENMED_MAP, OpenMedRecognizer, accepted_by_openmed, without_codes

validation = pytest.importorskip("openmed.utils.validation")

LINES = ["BP: --/--", "=== A ===", "*** MRN ***", "a. ....... %", "2+/4+ ||| 2+/4+", "K+ : >/< (*)", "Signature: " + "_" * 120, "Chapter 1 " + "." * 110 + " 12",
         "Name:" + " " * 150 + "Mary Johnson", "-" * 400, "A" * 250, "(((((x)))))", "\x01" * 12 + "Mary", "[ ] Y [ ] N ( ) ?", "+/- (+) (-)", ". " * 200]


@pytest.mark.parametrize("line", LINES)
def test_r4_6_the_copy_is_accepted_and_every_position_stays(line):
    copy = accepted_by_openmed(line)
    assert not validation._contains_suspicious_content(copy.strip()) and len(copy) == len(line)
    assert all(a == b for a, b in zip(line, copy) if a.isalnum()) or "A" * 100 in line


@pytest.mark.parametrize("line", ["Patient: Mary Johnson, DOB 03/14/1961.", "mary.j@example.org", "(419) 555-0182", "Dr. O'Neil-Smith (cc'd)", "", "x"])
def test_r4_6_an_ordinary_line_is_sent_as_it_is(line):
    assert accepted_by_openmed(line) == line


def test_r4_6_no_line_at_all_is_refused():
    draw = random.Random(7)
    for _ in range(4000):
        line = "".join(draw.choice(["Mary ", "4482913", "-", "--", "...", "/", " ", "_" * draw.randint(1, 130), "=" * draw.randint(1, 130), "(", ")", "é", "\x02", "%", "a"])
                       for _ in range(draw.randint(1, 12)))
        copy = accepted_by_openmed(line)
        assert len(copy) == len(line) and not (copy.strip() and validation._contains_suspicious_content(copy.strip())), repr(line)


# -- the codes in the shared text (D-59): random letters must not decide what the second check finds ------------------------
def test_r4_5_the_model_reads_a_code_as_its_type_and_every_position_is_mapped_back():
    text = "[PATIENT-FKMHPD] saw Lewis. MRN: [MRN-Y0AJF6]; [CITY] Grace [ID-7K3Q9F]"
    short, back = without_codes(text)
    assert short == "[PATIENT] saw Lewis. MRN: [MRN]; [CITY] Grace [ID]"
    for word in ("Lewis", "Grace", "saw", "; ["):
        at = short.index(word)
        assert text[back(at):back(at + len(word) - 1) + 1] == word
    assert [back(i) for i in range(len(short))] == sorted({back(i) for i in range(len(short))}) and back(len(short) - 1) == len(text) - 1
    assert without_codes("no code here, B-12 [see A-123]")[0] == "no code here, B-12 [see A-123]"


def test_r4_5_two_runs_with_other_codes_read_the_same_text():
    lines = [f"{code} drain pulled; Lewis called {code}." for code in ("[PERSON-FKMHPD]", "[PERSON-000000]")]
    seen = []

    class Entity:
        label, confidence = next(k for k, v in OPENMED_MAP.items() if v is not None), 0.9

        def __init__(self, text):
            self.text, self.start = "Lewis", text.index("Lewis")

    model = OpenMedRecognizer.__new__(OpenMedRecognizer)
    model.model_id, model.threshold, model.offset_mismatches = "m", 0.3, 0
    model._extract = lambda text, **_: seen.append(text) or type("Result", (), {"entities": [Entity(text)]})
    for line in lines:
        (start, end, _, _), = model._predict(line)
        assert line[start:end] == "Lewis"
    assert seen[0] == seen[1]
