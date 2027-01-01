"""F-37: no pattern, and no step of the field reader, takes more than its length's share on a run of one sign."""

from __future__ import annotations

import gc
import time

import pytest

from deid import chart_patterns, recognizers

UNITS = ("\t", " ", "\t ", "1", "a", "A", "-", ".", ",", "\n")
N = 1500

PATTERNS = {f"{module.__name__}.{name}": value for module in (recognizers, chart_patterns)
            for name, value in vars(module).items() if hasattr(value, "finditer") and hasattr(value, "pattern")}
# Only ever tried at one place of a short value, so searching a long run with them says nothing.
ANCHORED = {"deid.recognizers._SUBJECT_CODE", "deid.recognizers._SMALL_SURNAME", "deid.recognizers._ZIP_AFTER",
            "deid.recognizers._FIELD", "deid.recognizers._GAP", "deid.recognizers._NOT_A_CITY"}
ANCHORED |= {name for name in PATTERNS if name.endswith("CREDENTIALS_ONLY")}


def _best(work, text: str) -> float:
    times = []
    gc.disable()                              # a collection in the middle of one size is not that size's work
    try:
        for _ in range(3):
            start = time.perf_counter()
            work(text)
            times.append(time.perf_counter() - start)
    finally:
        gc.enable()
    return min(times)


def _grows_in_line(work, unit: str, n: int) -> None:
    small, large = (unit * (size // len(unit)) for size in (n, 2 * n))
    after = _best(work, large)
    if after > 0.05:                          # below this the clock measures itself
        assert after < 3 * _best(work, small), f"{unit!r}: {after:.3f} s at {2 * n} characters"


@pytest.mark.parametrize("name", sorted(set(PATTERNS) - ANCHORED))
def test_sec10_pattern_grows_in_line_with_the_text(name):
    for unit in UNITS:
        _grows_in_line(lambda text, rx=PATTERNS[name]: list(rx.finditer(text)), unit, N)


@pytest.mark.parametrize("unit", ("\t", " ", "\t ", " \t", "  x", "\t.", "a:\t\t"))
@pytest.mark.parametrize("reader", (recognizers.field_hits, recognizers.table_hits))
def test_sec10_reading_fields_grows_in_line_with_white_space(reader, unit):
    _grows_in_line(lambda run: reader(f"Seen{run}today"), unit, 4000)


@pytest.mark.parametrize("gap", ("", " ", "  ", "\t", "\t\t", " \t ", "   "))
def test_fields_after_any_white_space_are_still_read(gap):
    text = f"Seen{gap}\n{gap}Name:{gap}hope turner\n{gap}Patient - Ann Lee |{gap}NOK:{gap}Will Gray;{gap}MRN:{gap}7730215"
    found = [text[a:b] for a, b, _, _ in recognizers.field_hits(text)]
    assert found == ["hope turner", "Ann Lee", "Will Gray", "7730215"]
