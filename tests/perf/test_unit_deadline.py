"""F-37 (R4.6): the time limit stops one very large unit, not only the gap between units."""

from __future__ import annotations

import time

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from tests.support.engine_run import run_text

LINE = "Patient: Ann Lee  MRN: 7730215  seen 03/04/2024, call 555-201-3344, BP 120/80.\n"


def _engine(timeout_s: float | None) -> ClinicPrivacyEngine:
    vault = InMemoryTokenVault()
    return ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=(), timeout_s=timeout_s)


def test_one_large_unit_is_stopped_and_the_file_is_blocked():
    run_text("warm")
    text = LINE * 4000                                    # one unit, several seconds of work
    engine = _engine(0.3 / (len(text) / 3000))            # the limit grows with the text: 0.3 s in all
    start = time.perf_counter()
    result = run_text(text, engine=engine)
    assert time.perf_counter() - start < 3.0
    assert result.gate == "BLOCK"
    assert "timeout" in str(result.result)


def test_the_same_file_within_the_limit_is_checked():
    result = run_text(LINE * 5, engine=_engine(None))
    assert result.gate != "BLOCK"
    assert "Ann Lee" not in result.shared
