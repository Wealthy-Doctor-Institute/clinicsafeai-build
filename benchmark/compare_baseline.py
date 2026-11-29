"""Head-to-head: our engine against a rules + Presidio + spaCy-small baseline, on the same notes.

The baseline reproduces the detection stack of the other ClinicSafeAI prototype as far as it can
be seen from its installed files (no code was decompiled): Presidio analyzer 2.2.366, spaCy
`en_core_web_sm` 3.8.0 and a "speed first: rules + Presidio" mode. Its own rules are not
visible, so this baseline gets generous ones of its own (labelled MRN and IDs, street addresses,
ZIP codes, ages over 89). That makes the comparison conservative: the real prototype can only
be equal to or weaker than this baseline where these rules help.

Both systems are scored the same way as deid/evaluate.py: a gold identifier counts as found only
when every character of it is replaced (strict), titles and credentials are not scored (D-23),
states are neutral. Synthetic notes only.

    DEID_MODELS_DIR=models python benchmark/compare_baseline.py --n 40 --out benchmark/compare_baseline.json

Needs the models (for our engine) and en_core_web_sm (for the baseline, not part of the product):
    pip install "en_core_web_sm @ https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deid.evaluate import scored_span  # noqa: E402
from deid.synth import SyntheticCorpus  # noqa: E402
from deid.synth_holdout import HoldoutCorpus  # noqa: E402

# Generous rules for the baseline (see the module docstring).
_BASELINE_RULES = [
    ("MRN", r"(?i)\b(?:MRN|medical record|patient id|record)\s*[:#]?\s*([A-Z]{0,3}-?\d[\d-]{4,})"),
    ("ID", r"(?i)\b(?:accession|rx|acct|account|member|group|claim|serial|dea|license|plate)\s*(?:no\.?|number|#|:)?\s*#?\s*([A-Z0-9][A-Z0-9-]{4,})"),
    ("ADDRESS", r"\b\d{1,6}\s+(?:[A-Z][a-z]+\s){1,3}(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Court|Ct|Way|Boulevard|Blvd|Place|Pl|Estates?|Summit|Lake|Mall|Square|Parkway|Ridge|Ville|Trail|Path|Crossing|Pike)\.?(?:,?\s+(?:Apt|Suite|Unit)\.?\s*\w+)?"),
    ("ZIP", r"\b\d{5}(?:-\d{4})?\b"),
    ("AGE", r"\b(?:9\d|1[01]\d)\b(?=\s*(?:-?year|yo|y/o|,|\.|$))"),
]


def baseline_masker():
    from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    nlp = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy", "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}]}).create_engine()
    analyzer = AnalyzerEngine(nlp_engine=nlp, supported_languages=["en"])
    for label, pattern in _BASELINE_RULES:
        analyzer.registry.add_recognizer(PatternRecognizer(
            supported_entity=f"RULE_{label}", patterns=[Pattern(label, pattern, 0.85)]))
    compiled = [(label, re.compile(p)) for label, p in _BASELINE_RULES]

    def mask(text: str) -> list[tuple[int, int]]:
        spans = [(r.start, r.end) for r in analyzer.analyze(text=text, language="en", score_threshold=0.35)
                 if r.entity_type not in ("NRP",)]
        for _label, rx in compiled:           # value group only, where the rule has one
            for m in rx.finditer(text):
                spans.append(m.span(1) if m.re.groups else m.span())
        return spans, spans
    return mask


def our_masker():
    from deid.pipeline import DeidConfig, Deidentifier
    from deid.taxonomy import CLINICAL_TERMS

    deid = Deidentifier(DeidConfig(engines=("rules", "gliner2"), threshold=0.30, mode="safe_harbor",
                                   residual_scan=True, verify_engines=("openmed",), allow_list=tuple(CLINICAL_TERMS)))

    def mask(text: str) -> list[tuple[int, int]]:
        res = deid.process(text, group_id="bench", doc_id="bench")
        replaced = [res.to_original(r.start, r.end) for r in res.replacements if r.action != "keep"]
        # Items the gate holds for review are shown as a category tag until the reviewer decides
        # (R2.6): not replaced yet, but not visible in the output either.
        held = replaced + [res.to_original(i["start"], i["end"]) for i in res.review]
        return replaced, held
    return mask


def score(notes, mask) -> dict:
    gold_total = gold_hit = visible = masked_chars = masked_in_gold = 0
    per_type_total, per_type_hit, leaks = Counter(), Counter(), Counter()
    examples = []
    t0 = time.perf_counter()
    for note in notes:
        replaced, held = mask(note.text)
        masked, shown_hidden = [False] * len(note.text), [False] * len(note.text)
        for spans, flags in ((replaced, masked), (held, shown_hidden)):
            for s, e in spans:
                for i in range(max(s, 0), min(e, len(note.text))):
                    flags[i] = True
        in_gold, ignored = [False] * len(note.text), [False] * len(note.text)
        for s, e in note.ignore:
            for i in range(s, e):
                ignored[i] = True
        for gs, ge, ent in note.gold:
            for i in range(gs, ge):
                in_gold[i] = True
            s, e = scored_span(note.text, gs, ge, ent)
            gold_total += 1
            per_type_total[ent] += 1
            if all(masked[s:e]):
                gold_hit += 1
                per_type_hit[ent] += 1
            else:
                leaks[ent] += 1
                visible += not all(shown_hidden[s:e])
                if len(examples) < 40:
                    examples.append({"note_id": note.note_id, "type": ent, "context":
                                     note.text[max(0, s - 30):e + 30].replace("\n", " "), "value": note.text[s:e]})
        for i, m in enumerate(masked):
            if m and not ignored[i] and not note.text[i].isspace():
                masked_chars += 1
                masked_in_gold += in_gold[i]
    return {"notes": len(notes), "gold": gold_total, "found": gold_hit, "missed": gold_total - gold_hit,
            "visible_in_output": visible,
            "strict_recall": round(gold_hit / max(gold_total, 1), 4),
            "char_precision": round(masked_in_gold / max(masked_chars, 1), 4),
            "ms_per_note": round(1000 * (time.perf_counter() - t0) / max(len(notes), 1), 1),
            "recall_by_type": {t: round(per_type_hit[t] / per_type_total[t], 3) for t in sorted(per_type_total)},
            "missed_by_type": dict(leaks), "missed_examples": examples}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--only", choices=["ours", "baseline"], default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    sets = {"original (seed 7)": SyntheticCorpus(7).generate(args.n),
            "holdout (seed 101)": HoldoutCorpus(101).generate(args.n),
            "holdout (seed 202)": HoldoutCorpus(202).generate(args.n)}
    systems = {"ours": our_masker, "baseline": baseline_masker}
    if args.only:
        systems = {args.only: systems[args.only]}
    out = {}
    for name, make in systems.items():
        mask = make()
        out[name] = {label: score(notes, mask) for label, notes in sets.items()}
        for label, r in out[name].items():
            print(f"{name:9s} {label:20s} recall {r['strict_recall']:.1%}  precision {r['char_precision']:.1%}  "
                  f"missed {r['missed']}/{r['gold']} (visible {r['visible_in_output']})  {r['ms_per_note']:.0f} ms/note", flush=True)
    if args.out:
        prev = json.loads(Path(args.out).read_text()) if Path(args.out).exists() else {}
        prev.update(out)
        Path(args.out).write_text(json.dumps(prev, indent=2) + "\n")


if __name__ == "__main__":
    main()
