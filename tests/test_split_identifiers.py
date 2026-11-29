"""D-40: identifiers replaced in two pieces.

Found by the accuracy release gate on Windows, where Faker writes other invented notes than on
Linux and macOS. "Lives in North Kara, WA": the detectors found the town "Kara", the second check
then read "North [CITY-...]" and reported "North" on its own, so the reader got two codes for one
town and the reviewer an extra item. The second check's finding now widens the town it touches.
Synthetic text only.
"""

import hashlib
import re

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.pipeline import Span
from deid.vault import InMemoryTokenVault
from deid.vault.tokens import TOKEN_RE


def _doc(text, job_id="job-split"):
    return CanonicalDocument(job_id, "txt", hashlib.sha256(text.encode()).hexdigest(),
                             [ContentUnit("u0000", text, Locator("text", paragraph=0))])


@pytest.fixture()
def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def _with(engine, monkeypatch, spans, second_check):
    real = engine._deid.detect_with_review

    def detect(text):
        found, review = real(text)
        found = [s for s in found if not any(s.start < b and a < s.end for a, b, _ in spans)]
        found += [Span(a, b, entity, 0.9, {"gliner2"}, {"gliner2": 0.9}) for a, b, entity in spans]
        return sorted(found, key=lambda s: s.start), review

    def residual(output, protected):
        return [{"start": m.start(), "end": m.end(), "entity": entity, "score": 0.8, "engine": "openmed", "verifier": "model"}
                for pattern, entity in second_check for m in re.finditer(pattern, output)
                if not all(any(a <= i < b for a, b in protected) for i in range(m.start(), m.end()))]

    monkeypatch.setattr(engine._deid, "detect_with_review", detect)
    monkeypatch.setattr(engine._deid, "residual", residual)


def test_d40_the_second_check_widens_the_town_it_touches(engine, monkeypatch):
    text = "Lives in North Kara, WA and works at Black Credit Union."
    _with(engine, monkeypatch, [(15, 19, "CITY")], [(r"North \[CITY-[0-9A-Z]{6}\]", "CITY")])
    result = engine.process_document(_doc(text))
    out = "".join(result.redacted_units.values())
    cities = [f for f in result.findings if f.category == "CITY"]
    assert [(text[f.start:f.end], f.status) for f in cities] == [("North Kara", cities[0].status)]
    assert cities[0].status != "review" and "North" not in out and "Kara" not in out
    assert len([m for m in TOKEN_RE.finditer(out) if m.group(0).startswith("[CITY-")]) == 1


def test_d40_a_second_check_finding_of_another_kind_is_still_its_own_review_item(engine, monkeypatch):
    text = "Lives in North Kara, WA and works at Black Credit Union."
    _with(engine, monkeypatch, [(15, 19, "CITY")], [(r"\bNorth\b", "PERSON")])
    result = engine.process_document(_doc(text))
    assert [(text[f.start:f.end], f.category) for f in result.findings if f.status == "review"] == [("North", "PERSON")]
    assert [(text[f.start:f.end]) for f in result.findings if f.category == "CITY"] == ["Kara"]
