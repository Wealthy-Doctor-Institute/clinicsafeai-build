"""D-40: a seed gives the same invented notes on every computer and every day.

Found on Windows: Faker draws a moment between two dates with random.uniform, except on Windows,
where it uses random.randint, which takes a different number of random numbers. Every note after
the first date then differed, so the accuracy release gate measured other notes on Windows than
on Linux and macOS. The dates were also counted from today, so they changed every day.
"""

import faker.providers.date_time as fdt
import pytest

from deid.synth import SyntheticCorpus
from deid.synth_holdout import HoldoutCorpus

SETS = [(SyntheticCorpus, 7), (HoldoutCorpus, 101), (HoldoutCorpus, 202)]


def _notes(corpus, seed, n=12):
    return [(note.text, note.gold) for note in corpus(seed).generate(n)]


@pytest.mark.parametrize("corpus, seed", SETS)
def test_d40_the_notes_are_the_same_with_windows_date_draws(corpus, seed, monkeypatch):
    here = _notes(corpus, seed)
    monkeypatch.setattr(fdt.Provider, "_rand_seconds", lambda self, start, end: self.generator.random.randint(start, end))
    assert _notes(corpus, seed) == here


@pytest.mark.parametrize("corpus, seed", SETS)
def test_d40_the_notes_do_not_change_with_todays_date(corpus, seed, monkeypatch):
    here = _notes(corpus, seed)

    class Later(fdt.datetime):
        @classmethod
        def now(cls, tz=None):
            return fdt.datetime(2031, 6, 1, 12, 0, tzinfo=tz)

    monkeypatch.setattr(fdt, "datetime", Later)
    assert _notes(corpus, seed) == here
