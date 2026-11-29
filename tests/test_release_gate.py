"""Release gate: accuracy of the shipped engine with the verified models (D-36, D-39; R4.2, R6.3).

Runs the product engine (`ClinicPrivacyEngine` defaults: rules + GLiNER2, OpenMed second check,
name linking) on the reference synthetic set and both held-out sets, 40 notes each (1,380
identifiers), scored as the Test lab and deid/evaluate.py score them. A release is built only when:

- no identifier is left visible: each one is replaced, or held for the reviewer's check;
- at least 99% of identifiers are replaced without the reviewer;
- at least 90% of replaced characters belong to an identifier (precision; a regression guard: over-
  replacing is not a leak, and the product pipeline measured 92.0% on the reference set on 2026-11-25);
- every model was verified against MANIFEST.json.

Needs the models, in a pytest run of its own:
    DEID_DEV_UNVERIFIED_MODELS=0 DEID_MODELS_DIR=models python -m pytest -q -m models tests/test_release_gate.py
The installers workflow runs it on Windows and macOS before building. Synthetic data only.
"""

import hashlib
import os

import pytest

from app.engine.testlab import score_note
from contracts import CanonicalDocument, ContentUnit, Locator
from deid import models
from deid.synth import SyntheticCorpus
from deid.synth_holdout import HoldoutCorpus

pytestmark = pytest.mark.models

SETS = [("reference", SyntheticCorpus, 7), ("held-out", HoldoutCorpus, 101), ("held-out", HoldoutCorpus, 202)]
MIN_REPLACED = 0.99
MIN_PRECISION = 0.90


@pytest.fixture(scope="module")
def engine():
    # tests/conftest.py lets the other tests load spaCy unverified; the gate must not (SEC-2).
    if os.environ.get("DEID_DEV_UNVERIFIED_MODELS") == "1":
        pytest.fail("run the release gate with DEID_DEV_UNVERIFIED_MODELS=0 and DEID_MODELS_DIR set")
    from deid.engine import ClinicPrivacyEngine
    return ClinicPrivacyEngine(vault=None)


@pytest.mark.parametrize("name, corpus, seed", SETS, ids=[f"{n}-seed{s}" for n, _, s in SETS])
def test_release_gate_no_identifier_is_left_visible(engine, name, corpus, seed):
    identifiers = replaced = held = masked = in_gold = 0
    missed = []
    for note in corpus(seed).generate(40):
        data = note.text.encode("utf-8")
        doc = CanonicalDocument(f"gate-{seed}-{note.note_id}", "txt", hashlib.sha256(data).hexdigest(),
                                [ContentUnit("u000000", note.text, Locator("text", paragraph=0))])
        result = engine.process_document(doc)
        engine.forget(doc.job_id)
        scored = score_note(note, result)
        for row in scored["by_category"].values():
            identifiers += row["identifiers"]
            replaced += row["replaced"]
            held += row["held"]
        missed += scored["missed_examples"]
        masked += scored["masked"]
        in_gold += scored["masked_in_gold"]
    names = [r["name"] for r in models.records()]
    assert any("gliner2" in n for n in names) and any(n.startswith("OpenMed/") for n in names) \
        and any(n.startswith("spacy/") for n in names), names
    assert models.all_verified(), "every model must be verified against MANIFEST.json"
    assert missed == [], f"{name} seed {seed}: identifiers left visible: {missed[:5]}"
    assert replaced / identifiers >= MIN_REPLACED, f"{name} seed {seed}: {replaced}/{identifiers} replaced"
    assert in_gold / max(masked, 1) >= MIN_PRECISION, f"{name} seed {seed}: precision {in_gold / max(masked, 1):.3f}"
