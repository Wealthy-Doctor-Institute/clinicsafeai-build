"""F-37: a file written without blank lines is one unit; its check grows in line with its length."""

from __future__ import annotations

import time

from deid import precision
from deid.names import NameIndex
from deid.spans import Covered
from tests.support.engine_run import run_text

SYLLABLES = ("ba", "de", "fi", "go", "lu", "ma", "ne", "po", "ri", "su", "ta", "ve")


def _name(i: int) -> str:
    return (SYLLABLES[i % 12] + SYLLABLES[i // 12 % 12] + SYLLABLES[i // 144 % 12] + "n").title()


def _lines(count: int) -> str:
    """Ordinary lines, each with its own patient, date and number, so names grow with the file."""
    return "\n".join(f"Patient: Ann {_name(i)}  MRN: {7000000 + i}  seen 03/04/2024 with BP 120/80 and 5/5 strength."
                     for i in range(count))


def _seconds(work) -> float:
    start = time.perf_counter()
    work()
    return time.perf_counter() - start


def test_one_unit_grows_in_line_with_its_length():
    run_text("warm")
    small, large = (min(_seconds(lambda t=t: run_text(t)) for _ in range(1)) for t in (_lines(80), _lines(320)))
    assert large < 4 * 1.5 * small, f"{small:.2f} s -> {large:.2f} s for four times the text"


def test_mentions_are_found_without_reading_the_text_once_for_each_name():
    def work(count: int):
        index = NameIndex()
        for i in range(count):
            index.add("PATIENT", f"Ann {_name(i)}")
        text = _lines(count)
        index.mentions(text[:10])                 # the patterns are made once, outside the measurement
        return lambda: index.mentions(text)

    small, large = (min(_seconds(w) for _ in range(3)) for w in (work(300), work(1200)))
    assert large < 4 * 2 * small, f"{small:.3f} s -> {large:.3f} s for four times the text and the names"


def test_covered_answers_as_reading_every_range_does():
    ranges = [(a, a + 1 + a % 7) for a in range(0, 400, 3)] + [(5, 90), (390, 420), (100, 101)]
    covered = Covered(ranges)
    for start in range(430):
        for end in (start + 1, start + 4, start + 40):
            assert covered.overlaps(start, end) == any(a < end and start < b for a, b in ranges), (start, end)


def test_inside_is_the_same_for_joined_and_plain_ranges():
    plain = [(30, 40), (2, 8), (9, 12), (50, 51)]
    made = precision.Ranges(plain)
    text = "x and 9 " * 10
    for start in range(60):
        for end in range(start + 1, start + 12):
            assert precision.inside(made, start, end, text) == precision.inside(list(plain), start, end, text)


def test_a_slip_is_still_found_among_many_names_that_share_a_first_name():
    index = NameIndex()
    for i in range(300):
        index.add("PERSON", f"Maria {_name(i)}")
    index.add("PATIENT", "Maria Gonzalez")              # the one patient the file is about: only hers can be a slip (F-07)
    for slip in ("Maria Gonzales", "Maria Gonzlez", "Maria Gonzalezz", "Maria Gonzaelz", "Mraia Gonzalez"):
        assert index.owner("PATIENT", slip) == index.owner("PATIENT", "Maria Gonzalez") is not None, slip
