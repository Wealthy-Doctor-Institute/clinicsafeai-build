"""A stand-in for a model that finds every name of a note and cannot tell whose it is."""

from __future__ import annotations

import re

from presidio_analyzer import RecognizerResult

from deid.engine import ClinicPrivacyEngine


def engine_that_finds(monkeypatch, vault, names, as_type: str = "PERSON", score: float = 0.9) -> ClinicPrivacyEngine:
    """
    The rules engine with a model beside it that reports each of `names` wherever it stands.

    Args:
        monkeypatch: Pytest's.
        vault: The store of names.
        names: The names as written; the longest is reported where two overlap.
        as_type (str): What the model calls them all.
        score (float): How sure it is.

    Returns:
        ClinicPrivacyEngine: The engine, without a second check.
    """
    import deid.pipeline as pipeline

    rules = getattr(pipeline.raw_results, "rules", pipeline.raw_results)
    found = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + r")(?!\w)")

    def raw(analyzer, text):
        return [*rules(analyzer, text), *(RecognizerResult(as_type, m.start(), m.end(), score, recognition_metadata={"engine": "gliner2"})
                                          for m in found.finditer(text))]

    raw.rules = rules
    monkeypatch.setattr(pipeline, "raw_results", raw)
    return ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
