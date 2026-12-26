"""Release gate: accuracy of the shipped engine with the verified models (D-36, D-39; R4.2, R6.3).

Runs the product engine (`ClinicPrivacyEngine` defaults: rules + GLiNER2, OpenMed second check,
name linking) on the reference synthetic set and both held-out sets, 40 notes each (1,380
identifiers), scored as the Test lab and deid/evaluate.py score them. A release is built only when:

- no identifier is left visible: each one is replaced, or held for the reviewer's check;
- at least 99% of identifiers are replaced without the reviewer;
- at least 90% of replaced characters belong to an identifier (precision; a regression guard: over-
  replacing is not a leak, and the product pipeline measured 92.0% on the reference set on 2026-11-25);
- every model was verified against MANIFEST.json;
- on the tricky-case set (D-43), no identifier is left visible and no look-alike is replaced;
- on the two sets of chart text (D-59: operative and imaging reports, handoffs, dictation, messages, tables), at
  most one identifier in two hundred is left visible with nothing asked, 97% are replaced and precision is 95%.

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


def test_release_gate_lines_of_signs_do_not_block_a_file(engine):
    """R4.6: OpenMed's library refuses such lines; a file with one could not be opened at all before 1.6.0."""
    for line in ("BP: --/--", "=== A ===", "Signature: " + "_" * 120, "Chapter 1 " + "." * 110 + " 12", "Name:" + " " * 150 + "Mary Johnson"):
        doc = CanonicalDocument("signs", "txt", hashlib.sha256(line.encode()).hexdigest(), [ContentUnit("u0", line, Locator("text", paragraph=0))])
        result = engine.process_document(doc)
        engine.forget(doc.job_id)
        assert "detector_error" not in result.gate_reasons
        assert "Mary Johnson" not in result.redacted_units["u0"]


def test_release_gate_the_same_file_gets_the_same_answer(engine):
    """D-59: the codes are random and the second check reads them; before 1.6.0 they could change what it found."""
    from deid.synth_dev import DevCorpus

    for case in DevCorpus(6).generate(8):
        answers = []
        for run in range(2):
            doc = CanonicalDocument(f"again-{run}", "txt", "0" * 64, [ContentUnit("u0", case.note.text, Locator("text", paragraph=0))])
            result = engine.process_document(doc)
            engine.forget(doc.job_id)
            answers.append([(f.start, f.end, f.category, f.status) for f in result.findings])
        assert answers[0] == answers[1]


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


def test_release_gate_tricky_cases(engine):
    """D-43: the tricky-case set (deid/synth_tricky.py) through the shipped engine: names that are also
    words in every casing, eponyms, clinical numbers, damaged text. No identifier left visible and no
    look-alike replaced, except the cases kept apart as known limits."""
    from app.engine.testlab import _REPLACED
    from deid.synth_tricky import cases

    missed, over = [], []
    for case in cases():
        if case.family == "known_limits":
            continue
        note = case.note
        data = note.text.encode("utf-8")
        doc = CanonicalDocument(f"tricky-{note.note_id}", "txt", hashlib.sha256(data).hexdigest(),
                                [ContentUnit("u000000", note.text, Locator("text", paragraph=0))])
        result = engine.process_document(doc)
        engine.forget(doc.job_id)
        missed += [{**m, "family": case.family} for m in score_note(note, result)["missed_examples"]]
        replaced = [(f.start, f.end) for f in result.findings                # an age of 89 or under is kept as is
                    if f.status in _REPLACED and f.replacement != note.text[f.start:f.end]]
        over += [{"family": case.family, "text": note.text[s:e]} for s, e in case.traps
                 if any(a < e and s < b for a, b in replaced)]
    assert missed == [], f"identifiers left visible: {missed[:5]}"
    assert over == [], f"look-alikes replaced: {over[:5]}"


@pytest.mark.parametrize("module, corpus, notes", [("synth_dev", "DevCorpus", 25), ("synth_dev2", "SecondCorpus", 22)])
def test_release_gate_chart_text(engine, module, corpus, notes):
    """D-59: the kinds of chart text the reference set lacks, one note of each kind."""
    from importlib import import_module

    from app.engine.testlab import _REPLACED

    identifiers = replaced = masked = in_gold = traps = over = 0
    missed = []
    for case in getattr(import_module(f"deid.{module}"), corpus)(4).generate(notes):
        note = case.note
        doc = CanonicalDocument(f"chart-{note.note_id}", "txt", hashlib.sha256(note.text.encode("utf-8")).hexdigest(),
                                [ContentUnit("u000000", note.text, Locator("text", paragraph=0))])
        result = engine.process_document(doc)
        engine.forget(doc.job_id)
        scored = score_note(note, result)
        identifiers += sum(row["identifiers"] for row in scored["by_category"].values())
        replaced += sum(row["replaced"] for row in scored["by_category"].values())
        missed += scored["missed_examples"]
        masked += scored["masked"]
        in_gold += scored["masked_in_gold"]
        hidden = [(f.start, f.end) for f in result.findings if f.status in _REPLACED and f.replacement != note.text[f.start:f.end]]
        traps += len(case.traps)
        over += sum(any(a < e and s < b for a, b in hidden) for s, e in case.traps)
    assert len(missed) <= identifiers / 200, f"{len(missed)}/{identifiers} left visible: {missed[:5]}"
    assert replaced / identifiers >= 0.97, f"{replaced}/{identifiers} replaced"
    assert in_gold / max(masked, 1) >= 0.95, f"precision {in_gold / max(masked, 1):.3f}"
    assert over <= traps / 50, f"{over}/{traps} look-alikes replaced"
