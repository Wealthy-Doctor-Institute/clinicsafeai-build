"""Evaluation harness: recall-first metrics on gold-annotated notes.

Metrics
-------
entity recall (strict)  share of gold PHI spans whose every character was transformed
                        (action other than "keep"). A partially masked name is a leak.
char recall             share of gold PHI characters transformed.
char precision          share of transformed characters that fall inside gold PHI
                        (neutral "ignore" regions such as state names are excluded).
leaks                   gold spans not fully transformed, listed by type.

Input can be the built-in synthetic corpus or a JSONL file of real annotated notes:
{"note_id": "...", "text": "...", "gold": [[start, end, "ENTITY"], ...], "ignore": [[s, e], ...]}
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .pipeline import DeidConfig, Deidentifier
from .synth import Note, SyntheticCorpus
from .taxonomy import CLINICAL_TERMS


@dataclass
class EvalResult:
    engines: tuple[str, ...]
    notes: int
    gold_entities: int
    entity_recall: float
    char_recall: float
    char_precision: float
    ms_per_note: float
    recall_by_type: dict[str, float]
    leaks_by_type: dict[str, int]
    leak_examples: list[dict] = field(default_factory=list)
    verify_engines: tuple[str, ...] = ()
    review_rate: float = 0.0           # share of notes the release gate sent to review
    leaky_notes: int = 0               # notes with at least one leaked gold identifier
    leaky_notes_caught: int = 0        # of those, sent to review by the gate
    leaks_held_for_review: int = 0     # leaks fully covered by review items, which the product shows
                                       # as a category tag until the reviewer decides (R2.6)

    def row(self) -> dict:
        return {"engines": "+".join(self.engines), "verify": "+".join(self.verify_engines) or "rules",
                "entity_recall": round(self.entity_recall, 4),
                "char_recall": round(self.char_recall, 4), "char_precision": round(self.char_precision, 4),
                "ms_per_note": round(self.ms_per_note, 1), "leaks": sum(self.leaks_by_type.values()),
                "leaks_visible": sum(self.leaks_by_type.values()) - self.leaks_held_for_review,
                "review_rate": round(self.review_rate, 3), "leaky_notes": self.leaky_notes,
                "leaky_notes_caught": self.leaky_notes_caught}


def load_jsonl(path: str | Path) -> list[Note]:
    notes = []
    for line in Path(path).read_text().splitlines():
        if line.strip():
            d = json.loads(line)
            notes.append(Note(d["note_id"], d["text"], [tuple(g) for g in d["gold"]],
                              [tuple(i) for i in d.get("ignore", [])]))
    return notes


# Scoring convention (decision D-23, as in the i2b2 de-identification guidelines): a title before a
# name and credentials after it are not identifiers. A gold name is scored without them, so a
# replaced name whose "Mrs." or "MD" stays readable is a hit. Generational suffixes (Jr., III) are
# part of the name and are still scored.
_GOLD_TITLE = re.compile(r"(?:Mr|Mrs|Ms|Mx|Miss|Dr|Prof)\.?\s+")
_GOLD_CREDENTIALS = re.compile(r"(?:,?\s+(?:MD|M\.D\.|DO|DDS|DMD|DVM|PhD|Ph\.D\.|RN|NP|PA-C|FNP|APRN|Esq\.?))+$")
_NAME_TYPES = {"PATIENT", "PERSON", "DOCTOR"}


def scored_span(text: str, start: int, end: int, entity: str) -> tuple[int, int]:
    if entity not in _NAME_TYPES:
        return start, end
    value = text[start:end]
    if m := _GOLD_TITLE.match(value):
        if m.end() < len(value):
            start += m.end()
            value = value[m.end():]
    if (m := _GOLD_CREDENTIALS.search(value)) and m.start() > 0:
        end = start + m.start()
    return start, end


def evaluate(notes: list[Note], engines: tuple[str, ...], verify_engines: tuple[str, ...] = (),
             threshold: float = 0.3, mode: str = "safe_harbor", max_examples: int = 15) -> EvalResult:
    # The same allow list as the product engine (deid/engine.py), so the numbers describe what ships.
    deid = Deidentifier(DeidConfig(engines=engines, threshold=threshold, mode=mode, residual_scan=True,
                                   verify_engines=verify_engines, allow_list=tuple(CLINICAL_TERMS)))
    reviewed = leaky = caught = held = 0
    gold_total = gold_hit = 0
    gold_chars = gold_chars_hit = 0
    masked_chars = masked_in_gold = 0
    per_type_total, per_type_hit = Counter(), Counter()
    leaks: Counter = Counter()
    examples: list[dict] = []
    t0 = time.perf_counter()
    for note in notes:
        res = deid.process(note.text, group_id=note.note_id, doc_id=note.note_id)
        is_review = res.gate["status"] == "REVIEW"
        reviewed += is_review
        note_leaked = False
        masked = [False] * len(note.text)
        for r in res.replacements:
            if r.action != "keep":
                o_start, o_end = res.to_original(r.start, r.end)
                for i in range(o_start, o_end):
                    masked[i] = True
        held_back = list(masked)
        for item in res.review:
            o_start, o_end = res.to_original(item["start"], item["end"])
            for i in range(o_start, o_end):
                held_back[i] = True
        in_gold = [False] * len(note.text)
        ignored = [False] * len(note.text)
        for s, e in note.ignore:
            for i in range(s, e):
                ignored[i] = True
        for gs, ge, ent in note.gold:
            for i in range(gs, ge):
                in_gold[i] = True
            s, e = scored_span(note.text, gs, ge, ent)
            covered = sum(masked[s:e])
            gold_total += 1
            per_type_total[ent] += 1
            gold_chars += e - s
            gold_chars_hit += covered
            if covered == e - s:
                gold_hit += 1
                per_type_hit[ent] += 1
            else:
                leaks[ent] += 1
                held += all(held_back[s:e])
                note_leaked = True
                if len(examples) < max_examples:
                    examples.append({"note_id": note.note_id, "entity": ent, "gold": note.text[s:e],
                                     "masked_chars": f"{covered}/{e - s}",
                                     "context": note.text[max(0, s - 40):e + 40].replace("\n", " ")})
        if note_leaked:
            leaky += 1
            caught += is_review
        for i, m in enumerate(masked):
            if m and not ignored[i] and not note.text[i].isspace():
                masked_chars += 1
                masked_in_gold += in_gold[i]
    elapsed = time.perf_counter() - t0
    return EvalResult(
        engines=engines, notes=len(notes), gold_entities=gold_total,
        entity_recall=gold_hit / max(gold_total, 1),
        char_recall=gold_chars_hit / max(gold_chars, 1),
        char_precision=masked_in_gold / max(masked_chars, 1),
        ms_per_note=1000 * elapsed / max(len(notes), 1),
        recall_by_type={t: per_type_hit[t] / per_type_total[t] for t in sorted(per_type_total)},
        leaks_by_type=dict(leaks), leak_examples=examples, verify_engines=verify_engines,
        review_rate=reviewed / max(len(notes), 1), leaky_notes=leaky, leaky_notes_caught=caught,
        leaks_held_for_review=held)


DEFAULT_CONFIGS: list = [
    ("rules",),
    ("rules", "spacy"),
    ("rules", "gliner2"),
    ("rules", "nvidia"),
    ("rules", "openmed"),
    ("rules", "gliner2", "openmed"),
    ("rules", "gliner2", "nvidia"),
    (("rules", "gliner2"), ("openmed",)),     # detect with GLiNER2, verify with OpenMed
]


def split_config(cfg) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """A config is either an engine tuple, or (engines, verify_engines)."""
    if cfg and isinstance(cfg[0], tuple):
        return tuple(cfg[0]), tuple(cfg[1])
    return tuple(cfg), ()


def run_benchmark(n: int = 40, seed: int = 7, configs=None, jsonl: str | None = None,
                  threshold: float = 0.3, isolate: bool = True) -> list[EvalResult]:
    """Each configuration runs in a fresh process so model memory is released between
    runs (NVIDIA GLiNER-PII alone peaks near 3.7 GB RSS on CPU)."""
    notes = load_jsonl(jsonl) if jsonl else SyntheticCorpus(seed).generate(n)
    configs = configs or DEFAULT_CONFIGS
    if not isolate:
        return [evaluate(notes, *split_config(cfg), threshold=threshold) for cfg in configs]
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor
    results = []
    for cfg in configs:
        engines, verify = split_config(cfg)
        label = "+".join(engines) + ("/" + "+".join(verify) if verify else "")
        try:
            with ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn")) as ex:
                results.append(ex.submit(evaluate, notes, engines, verify, threshold).result())
        except Exception as exc:  # e.g. a worker killed by the memory limit: report it, keep going
            print(f"configuration {label} failed: {type(exc).__name__}", flush=True)
            continue
        print(f"configuration {label} done: {results[-1].row()}", flush=True)
    return results


def to_markdown(results: list[EvalResult]) -> str:
    lines = ["| Detection engines | Verifier | Entity recall (strict) | Char recall | Char precision | Leaks | "
             "Leaks visible in output | Notes with a leak | Of those, sent to review | Review rate | ms/note |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        leaks = sum(r.leaks_by_type.values())
        lines.append(f"| {'+'.join(r.engines)} | {'+'.join(r.verify_engines) or 'rules'} | {r.entity_recall:.1%} | "
                     f"{r.char_recall:.1%} | {r.char_precision:.1%} | {leaks} | {leaks - r.leaks_held_for_review} | "
                     f"{r.leaky_notes} | {r.leaky_notes_caught} | {r.review_rate:.0%} | {r.ms_per_note:,.0f} |")
    types = sorted({t for r in results for t in r.recall_by_type})
    lines += ["", "Strict recall by entity type", "",
              "| Type | " + " | ".join("+".join(r.engines) + (f" / verify {'+'.join(r.verify_engines)}"
                                                              if r.verify_engines else "") for r in results) + " |",
              "|---|" + "---|" * len(results)]
    for t in types:
        lines.append(f"| {t} | " + " | ".join(f"{r.recall_by_type.get(t, float('nan')):.0%}" for r in results) + " |")
    return "\n".join(lines)
