"""Which three-digit ZIP areas become 000 (F-18, R4.6): made again from the figures of the 2020 Census."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from deid.taxonomy import RESTRICTED_ZIP3
from tests.support.engine_run import run_text

FIGURES = Path(__file__).parents[1] / "fixtures" / "census" / "zip3_population_2020.csv"


def test_f18_the_restricted_areas_are_those_of_the_2020_census():
    people = {row["zip3"]: int(row["population_2020"]) for row in csv.DictReader(FIGURES.open())}
    assert len(people) == 894 and sum(people.values()) == 334_726_586           # the census's own totals
    more = {area for area, count in people.items() if count > 20_000}
    assert frozenset(f"{n:03d}" for n in range(1, 1000)) - more == RESTRICTED_ZIP3


@pytest.mark.parametrize("code,shown", [("05901", "000**"), ("36925", "000**"), ("20204", "000**"), ("77201", "000**"), ("09012", "000**"),
                                        ("89001", "890**"), ("06320", "063**"), ("94110", "941**")])
def test_f18_a_zip_code_keeps_three_digits_only_where_more_than_20000_people_live(code, shown):
    assert shown in run_text(f"Address: 12 Elm Street, Springfield, VT {code}\n").shared
