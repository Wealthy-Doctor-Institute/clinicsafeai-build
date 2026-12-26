"""Test lab: the accuracy check a clinic can run itself (contract 0.4.0; D-37; R4.2, R6.3).

Runs the same detection, name linking and second check as a real file on synthetic notes with gold
annotations (deid/synth.py, the set the engine was tuned on, and deid/synth_holdout.py, eight other
document styles), and scores them as deid/evaluate.py does: an identifier counts as replaced only
when every character of it is replaced; titles and credentials are not scored (D-23).

The lab uses its own engine with an in-memory token vault that is dropped after the run, so no
synthetic name ever enters the physician's vault. It shares the loaded models (cached per process)
and takes the service lock for each note, so it never runs at the same time as a real file. Only
synthetic text is involved; the result holds synthetic values only.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
import uuid
from collections import Counter
from typing import Callable

from contracts import TESTLAB_CORPORA, TESTLAB_NOTES, CanonicalDocument, ContentUnit, Locator

_REPLACED = ("auto", "removed_by_user", "added_by_user")


def corpus(name: str, seed: int):
    if name not in TESTLAB_CORPORA:
        raise ValueError("unknown corpus")
    from deid.synth import SyntheticCorpus            # here, not at the top: they load the detectors' libraries (D-58)
    from deid.synth_holdout import HoldoutCorpus

    return SyntheticCorpus(seed) if name == "original" else HoldoutCorpus(seed)


def sample_text(name: str) -> str:
    """One synthetic note to try the review with."""
    generator = corpus(name, secrets.randbelow(900_000) + 1)
    notes = generator.generate(8) if name == "original" else generator.generate(8, preview=True)
    return secrets.choice(notes).text


def score_note(note, result) -> dict:
    """Per-note counts: identifiers replaced, held for review (shown as a tag until decided), missed."""
    from deid.evaluate import scored_span

    text = note.text
    replaced, held = [False] * len(text), [False] * len(text)
    for f in result.findings:
        target = replaced if f.status in _REPLACED else held if f.status == "review" else None
        if target is not None:
            for i in range(f.start, min(f.end, len(text))):
                target[i] = True
    in_gold, ignored = [False] * len(text), [False] * len(text)
    for s, e in note.ignore:
        for i in range(s, e):
            ignored[i] = True
    out = {"by_category": {}, "missed_examples": [], "masked": 0, "masked_in_gold": 0}
    for gs, ge, entity in note.gold:
        for i in range(gs, ge):
            in_gold[i] = True
        s, e = scored_span(text, gs, ge, entity)
        row = out["by_category"].setdefault(entity, Counter())
        row["identifiers"] += 1
        if all(replaced[s:e]):
            row["replaced"] += 1
        elif all(r or h for r, h in zip(replaced[s:e], held[s:e])):
            row["held"] += 1
        else:
            row["missed"] += 1
            out["missed_examples"].append({"category": entity, "value": text[s:e],
                                           "context": text[max(0, s - 40):e + 40].replace("\n", " ")})
    for i, m in enumerate(replaced):
        if m and not ignored[i] and not text[i].isspace():
            out["masked"] += 1
            out["masked_in_gold"] += in_gold[i]
    return out


class TestLab:
    __test__ = False                                     # not a pytest class

    def __init__(self, engine_factory: Callable[[], object] | None, lock: threading.Lock):
        self.engine_factory = engine_factory
        self.lock = lock
        self._runs: dict[str, dict] = {}
        self._guard = threading.Lock()

    @property
    def available(self) -> bool:
        return self.engine_factory is not None

    def start(self, corpus_name: str, notes: int, seed: int | None = None) -> dict:
        low, high = TESTLAB_NOTES
        if corpus_name not in TESTLAB_CORPORA or not low <= notes <= high:
            raise ValueError("invalid run")
        with self._guard:
            if any(r["state"] == "running" for r in self._runs.values()):
                raise RuntimeError("busy")
            run = {"run_id": uuid.uuid4().hex, "state": "running", "corpus": corpus_name, "notes": notes,
                   "done": 0, "seed": seed or (secrets.randbelow(900_000) + 1), "result": None}
            self._runs = {k: v for k, v in self._runs.items() if v["state"] == "running"}   # keep the newest only
            self._runs[run["run_id"]] = run
        threading.Thread(target=self._work, args=(run,), name="clinicsafeai-testlab", daemon=True).start()
        return self.get(run["run_id"])

    def get(self, run_id: str) -> dict | None:
        with self._guard:
            run = self._runs.get(run_id)
            return None if run is None else {k: v for k, v in run.items()}

    def _work(self, run: dict) -> None:
        try:
            engine = self.engine_factory()
            notes = corpus(run["corpus"], run["seed"]).generate(run["notes"])
            totals: dict[str, Counter] = {}
            examples: list[dict] = []
            masked = masked_in_gold = 0
            started = time.perf_counter()
            for note in notes:
                data = note.text.encode("utf-8")
                doc = CanonicalDocument(f"lab-{uuid.uuid4().hex}", "txt", hashlib.sha256(data).hexdigest(),
                                        [ContentUnit("u000000", note.text, Locator("text", paragraph=0))])
                with self.lock:
                    result = engine.process_document(doc)
                    forget = getattr(engine, "forget", None)
                    if callable(forget):
                        forget(doc.job_id)
                scored = score_note(note, result)
                for category, row in scored["by_category"].items():
                    totals.setdefault(category, Counter()).update(row)
                examples += scored["missed_examples"]
                masked += scored["masked"]
                masked_in_gold += scored["masked_in_gold"]
                with self._guard:
                    run["done"] += 1
            elapsed = time.perf_counter() - started
            identifiers = sum(r["identifiers"] for r in totals.values())
            replaced = sum(r["replaced"] for r in totals.values())
            held = sum(r["held"] for r in totals.values())
            result = {
                "identifiers": identifiers, "replaced": replaced, "held_for_review": held,
                "missed": identifiers - replaced - held,
                "strict_recall": round(replaced / max(identifiers, 1), 4),
                "char_precision": round(masked_in_gold / max(masked, 1), 4),
                "ms_per_note": round(1000 * elapsed / max(len(notes), 1), 1),
                "by_category": {c: {k: int(r.get(k, 0)) for k in ("identifiers", "replaced", "held", "missed")}
                                for c, r in sorted(totals.items())},
                "missed_examples": examples[:20],
            }
            with self._guard:
                run.update(state="done", result=result)
        except Exception:                                # the type only; synthetic text is never logged
            with self._guard:
                run.update(state="failed")
