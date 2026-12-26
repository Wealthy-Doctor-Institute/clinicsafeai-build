"""No two items of a line share a character (found by the sealed exam, D-59, D-60). Where a question reached
over an item already replaced, both wrote a code: "[PATIENT-E9310N][PATIENT-E9310N] ref by", and Restore names
would have written the name twice. Synthetic data only."""

import hashlib
import re

import pytest
from presidio_analyzer import RecognizerResult

from contracts import CanonicalDocument, ContentUnit, Locator
from deid import pipeline
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault

FOUND = {
    "Beau Quillfeather 24M ref by Dr. Tooley": [("Beau Quillfeather", "PATIENT", 0.9), ("Beau Quillfeather 24M", "PATIENT", 0.2)],
    "seen by dr van buren today": [("van", "DOCTOR", 0.9), ("van buren", "DOCTOR", 0.4)],
    "Kock pouch, then home": [("Kock", "DOCTOR", 0.2), ("Kock pouch", "HOSPITAL", 0.2)],
    "Rm 418-1 Archibald Pennyfeather 73 M000318846 stable": [("Rm 418-1 Archibald Pennyfeather 73", "STREET", 0.2),
                                                             ("73 M000318846", "LICENSE", 0.9)],
    "ate pie at gina's house": [("gina", "PERSON", 0.9), ("gina's", "PERSON", 0.2)],
}


@pytest.mark.parametrize("line", FOUND)
def test_r4_4_each_character_belongs_to_one_item_and_each_item_writes_one_code(line, monkeypatch):
    def found(analyzer, text):
        return [RecognizerResult(entity_type=kind, start=text.index(value), end=text.index(value) + len(value), score=score,
                                 recognition_metadata={"recognizer_name": "gliner2", "held": score < 0.5})
                for value, kind, score in FOUND.get(text, ())]

    monkeypatch.setattr(pipeline, "raw_results", found)
    monkeypatch.setattr(pipeline, "refine", lambda text, results, clinical: results)     # the questions as given (deid/refine.py)
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    unit = ContentUnit("u0000", line, Locator("text", paragraph=0))
    result = engine.process_document(CanonicalDocument("job", "txt", hashlib.sha256(line.encode()).hexdigest(), [unit]))
    items = sorted((f for f in result.findings), key=lambda f: f.start)
    assert items and all(a.end <= b.start for a, b in zip(items, items[1:]))
    shared = result.redacted_units["u0000"]
    assert not re.search(r"\]\[", shared), shared
    hidden = {i for f in items for i in range(f.start, f.end)}
    for value, _, _ in FOUND[line]:                      # nothing a detector found is let go
        at = line.index(value)
        left = "".join(line[i] for i in range(at, at + len(value)) if i not in hidden)
        assert re.sub(r"[\W_]", "", left) in ("", "s"), left
