"""F-16: an age over 89 is hidden and every year in the file with it, whoever finds the age and however it is written;
a record number is one whatever its length."""

import re

import pytest
from presidio_analyzer import AnalysisExplanation, RecognizerResult

from deid import DeidConfig, Deidentifier, pipeline
from deid.ages import OLD_IN_ORDER, OLD_IN_WORDS, over_89, read_age
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from tests.support.engine_run import run_table, run_text

SEEN = "\n\nSeen 03/14/2024 for a cough.\n"
ONES = "one two three four five six seven eight nine".split()
LATER = "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
WORDS = {90: "ninety", 100: "one hundred"} | {90 + n: f"ninety-{w}" for n, w in enumerate(ONES, 1)} | {
    100 + n: f"one hundred and {w}" for n, w in enumerate(ONES + LATER, 1)}

AGE_SLOTS = ["Aged {} woman, lives alone.", "Patient ({}) seen", "Age of {}", "age: {}", "AGE: {}", "He turned {} in May.", "Her mother ({}) is well.",
             "a {}-year-old man", "A {} year old woman", "She is {}.", "Mrs. Ellery ({}) fell.", "{} years of age", "{} y.o. male", "Her uncle died at {}."]
OTHER_WORDS = ["A nonagenarian", "a nonagenerian", "Two centenarians in the family", "a supercentenarian", "in her nineties", "in his late 90s", "in their early nineties",
               "a woman in her mid-90's", "a man in late nineties", "lived into her late eighties or nineties", "in the tenth decade of life", "91F", "91 M", "92y with cough",
               "her 95th birthday", "his ninety-fifth birthday", "her hundredth birthday", "Age 9l", "a ninety-something year old", "Ninety-two female"]
NO_AGE = ["BP 91/60", "SpO2 91%", "91 mg daily", "weight 91 kg", "HR 91", "room 91", "Sodium (91)", "Glucose (91) today", "as shown before (91), (92)", "1. Smith J. Gout. (91)",
          "aged care facility", "T91", "an 89-year-old man", "eighty-nine-year-old man", "Aged forty-five", "Patient (45) seen", "moved here in the nineties", "the 1990s",
          "sats in the 90s", "HR in the high nineties", "ninety days of tablets", "one hundred units", "in her eighties", "turned 90 degrees", "turned ninety degrees",
          "her 85th birthday", "95th percentile", "age 91 days", "one hundred percent", "his sixtieth birthday"]


def hidden(words: str) -> bool:
    checked = run_text(words + SEEN)
    return words not in checked.shared.replace("90+", "") and "2024" not in checked.shared and "cough" in checked.shared


@pytest.mark.parametrize("slot", AGE_SLOTS)
def test_f16_an_age_over_89_hides_itself_and_the_years(slot):
    ages = [90, 91, 99, 104, 120]
    shown = [slot.format(age) for n in ages for age in (n, WORDS[n]) if not hidden(slot.format(age))]
    assert shown == []


@pytest.mark.parametrize("words", OTHER_WORDS)
def test_f16_so_does_any_wording_that_says_it(words):
    assert hidden(words)


@pytest.mark.parametrize("words", NO_AGE)
def test_f16_other_numbers_and_ages_leave_text_and_years(words):
    checked = run_text(words + SEEN)
    assert words in checked.shared and "2024" in checked.shared and not checked.asked


def test_f16_every_age_to_120_is_read_in_figures_words_and_order():
    for age, words in WORDS.items():
        assert read_age(str(age)) == read_age(words) == read_age(words.replace("-", " ").replace("one hundred", "a hundred").replace(" and ", " ")) == age
        assert re.fullmatch(OLD_IN_WORDS, words) and over_89(words)
    assert [read_age(w) for w in ("ninety-fifth", "hundred and second", "nineties", "late 90s", "10th decade", "tenth decade", "nonagenarians", "9l", "forty-five", "89", "octogenarian")] \
        == [95, 102, 90, 90, 90, 90, 90, 91, 45, 89, 80]
    assert re.fullmatch(OLD_IN_ORDER, "one hundred and twentieth")
    assert over_89("very old") and not over_89("eighty-nine") and not over_89("45")


@pytest.fixture
def reported(monkeypatch):
    """Lets a model report words of the text on top of what the rules find."""
    real, found = pipeline.raw_results, {}

    def raw(analyzer, text):
        return list(real(analyzer, text)) + [
            RecognizerResult(kind, text.index(words), text.index(words) + len(words), score, AnalysisExplanation("gliner2", score), {"engine": "gliner2"})
            for words, (kind, score) in found.items() if words in text]
    monkeypatch.setattr(pipeline, "raw_results", raw)
    return found


@pytest.mark.parametrize("words", ["97", "Ninety-seven", "ninety-seven winters", "late nineties"])
@pytest.mark.parametrize("score", [0.16, 0.29, 0.31, 0.9])
def test_f16_an_age_a_model_finds_is_hidden_or_asked_about_and_hides_the_years(reported, words, score):
    reported[words] = ("AGE", score)
    checked = run_text(f"Widowed and {words} but still gardening." + SEEN)
    assert not checked.silent(words.split()[0].split("-")[0]) and "2024" not in checked.shared
    assert bool(checked.asked) == (score < 0.3) and (checked.gate == "REVIEW") == (score < 0.3)
    done = Deidentifier(DeidConfig(engines=("rules",))).process(f"Widowed and {words} but still gardening." + SEEN)
    assert "2024" not in done.text and (done.audit["gate"] == "REVIEW") == (score < 0.3)


@pytest.mark.parametrize("text, words", [("She moved in the nineties.", "the nineties"), ("Sats in the 90s.", "90s"), ("Widowed, 88, gardening.", "88"), ("Gave 91 mg.", "91"),
                                         ("Since the 1990s.", "1990s"), ("Took it for ninety days.", "ninety"), ("Widowed, eighty-eight.", "eighty-eight")])
def test_f16_a_weak_guess_that_is_no_age_over_89_asks_nothing(reported, text, words):
    reported[words] = ("AGE", 0.2)
    checked = run_text(text + SEEN)
    assert text in checked.shared and "2024" in checked.shared and not checked.asked


def test_f16_what_a_model_is_sure_of_is_hidden_even_if_it_may_be_a_decade(reported):
    reported["the 90s"] = ("AGE", 0.8)
    assert "90s" not in run_text("Widowed, in the 90s." + SEEN).shared


def test_f16_an_age_in_brackets_after_a_name_a_model_found(reported):
    reported["Oona Sorrel"] = ("PERSON", 0.9)
    assert hidden("Oona Sorrel (91) came alone.")
    assert "(45)" in run_text("Oona Sorrel (45) came alone." + SEEN).shared


def test_f16_an_age_column_in_words():
    checked = run_table([["Patient", "Age", "Visit"], ["Oona Sorrel", "ninety-four", "03/14/2024"], ["Ivo Brandt", "45", "04/02/2024"]])
    assert "ninety" not in checked.shared and "2024" not in checked.shared and "45" in checked.shared


CODES = ["7", "77", "482", "A1", "B12", "4-2", "C07", "9X"]


@pytest.mark.parametrize("label", ["MRN: ", "MRN ", "MRN #", "MRN# ", "MRN No. ", "M.R.N. ", "Chart #", "Chart # ", "chart no. ", "Chart number: ", "Chart: ", "Medical record number ",
                                   "Medical Record #", "Medical record: ", "MR# "])
def test_f16_a_record_number_of_any_length_is_one_after_its_label(label):
    shown = [code for code in CODES if f"{label}{code}" in run_text(f"{label}{code}\nTook {code} home.").shared]
    assert shown == []
    checked = run_text(f"{label}77, seen today")
    assert "77" not in re.sub(r"\[[^\]]*\]", "", checked.shared) and checked.restored().strip() == f"{label}77, seen today"


@pytest.mark.parametrize("text", ["chart reviewed", "Chart 2 of 3", "Chart #2 of 3", "see chart 1", "Chart 1 shows the trend", "MRN: none", "MRN: pending", "MRN: N/A", "MRN\n5 ft 3",
                                  "Chart: 2 views taken", "charted 3 times", "Medical record 3 pages", "vitamin B12", "MR 2+"])
def test_f16_words_and_figures_after_such_a_word_stay(text):
    checked = run_text(text)
    assert text in checked.shared and not checked.asked


def test_f16_a_short_record_number_changes_nothing_else_and_can_be_saved():
    vault = InMemoryTokenVault()
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    checked = run_text("MRN: 7\nTake 7 tablets for 7 days.\n", vault=vault, engine=engine)
    assert "Take 7 tablets for 7 days." in checked.shared
    assert engine.rescan_export(checked.shared.encode(), checked.result) == []
