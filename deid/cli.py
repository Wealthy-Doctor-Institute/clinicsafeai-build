"""Command-line interface.

  python -m deid.cli deidentify --in notes/ --out deid_out/ --engines rules,gliner2 --mode safe_harbor
  python -m deid.cli evaluate --n 40 --report reports/benchmark.md
  python -m deid.cli evaluate --jsonl my_annotated_notes.jsonl --configs rules,gliner2
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import warnings
from pathlib import Path


def _quiet():
    warnings.filterwarnings("ignore")
    logging.basicConfig(level=logging.ERROR)
    for name in ("transformers", "presidio-analyzer", "huggingface_hub"):
        logging.getLogger(name).setLevel(logging.ERROR)


def cmd_deidentify(a) -> int:
    from .pipeline import DeidConfig, Deidentifier

    src, dst = Path(a.input), Path(a.output)
    files = sorted(src.glob("**/*.txt")) if src.is_dir() else [src]
    if not files:
        print(f"No .txt files found under {src}", file=sys.stderr)
        return 2
    dst.mkdir(parents=True, exist_ok=True)
    from .security import ConfigError, load_settings
    try:
        settings = load_settings()       # fails closed in production (e.g., missing Key Vault secret)
    except ConfigError as exc:
        print(f"Refusing to run: {exc}", file=sys.stderr)
        return 3
    engines = tuple(a.engines.split(","))
    if set(engines) - set(settings.allowed_engines):
        print(f"Engines not allowed here: {sorted(set(engines) - set(settings.allowed_engines))}", file=sys.stderr)
        return 3
    deid = Deidentifier(DeidConfig(engines=engines, mode=a.mode, threshold=a.threshold, secret=settings.secret))
    audit_path = dst / "audit.jsonl"
    residual_total = 0
    with audit_path.open("w") as audit:
        for f in files:
            rel = f.relative_to(src) if src.is_dir() else Path(f.name)
            default_group = rel.parts[0] if src.is_dir() and len(rel.parts) > 1 else rel.stem
            group = a.group or default_group
            res = deid.process(f.read_text(encoding="utf-8", errors="replace"), group_id=group, doc_id=str(rel))
            out = dst / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(res.text, encoding="utf-8")
            rec = dict(res.audit)
            rec["residual"] = [{k: v for k, v in r.items() if k != "text"} for r in res.residual]
            audit.write(json.dumps(rec) + "\n")
            residual_total += len(res.residual)
            print(f"{rel}: {res.audit['entities_found']} spans, {len(res.residual)} residual, {res.audit['total_ms']} ms")
    print(f"\nWrote {len(files)} file(s) to {dst}. Audit log: {audit_path}")
    if residual_total:
        print(f"WARNING: {residual_total} residual finding(s) need human review.", file=sys.stderr)
        return 1
    return 0


def cmd_evaluate(a) -> int:
    from .evaluate import DEFAULT_CONFIGS, run_benchmark, to_markdown

    # --configs "rules+gliner2,rules+gliner2/openmed": engines, optionally "/" and verifier engines
    def parse(c):
        eng, _, ver = c.partition("/")
        return (tuple(eng.split("+")), tuple(ver.split("+"))) if ver else tuple(eng.split("+"))
    configs = [parse(c) for c in a.configs.split(",")] if a.configs else DEFAULT_CONFIGS
    results = run_benchmark(n=a.n, seed=a.seed, configs=configs, jsonl=a.jsonl, threshold=a.threshold)
    md = to_markdown(results)
    print(md)
    if a.report:
        p = Path(a.report)
        p.parent.mkdir(parents=True, exist_ok=True)
        corpus = a.jsonl or f"synthetic corpus, n={a.n}, seed={a.seed}"
        p.write_text(f"# De-identification benchmark\n\nCorpus: {corpus}. Threshold: {a.threshold}. "
                     f"Mode: safe_harbor.\n\n{md}\n")
        p.with_suffix(".json").write_text(json.dumps(
            [{**r.row(), "recall_by_type": r.recall_by_type, "leaks_by_type": r.leaks_by_type,
              "leak_examples": r.leak_examples} for r in results], indent=2))
        print(f"\nReport written to {p} and {p.with_suffix('.json')}")
    return 0


def main(argv=None) -> int:
    _quiet()
    ap = argparse.ArgumentParser(prog="deid", description="PHI de-identification prototype")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("deidentify", help="De-identify a .txt file or a folder of .txt files")
    d.add_argument("--in", dest="input", required=True)
    d.add_argument("--out", dest="output", required=True)
    d.add_argument("--engines", default="rules,gliner2", help="comma list: rules,spacy,gliner2,nvidia,ahds")
    d.add_argument("--mode", default="safe_harbor", choices=["safe_harbor", "surrogate", "tag"])
    d.add_argument("--threshold", type=float, default=0.3)
    d.add_argument("--group", default=None, help="patient group id for consistent surrogates/date shift "
                   "(default: first sub-folder name, else file stem)")
    d.set_defaults(func=cmd_deidentify)

    e = sub.add_parser("evaluate", help="Benchmark engine combinations")
    e.add_argument("--n", type=int, default=40)
    e.add_argument("--seed", type=int, default=7)
    e.add_argument("--jsonl", default=None, help="annotated notes (see deid/evaluate.py for format)")
    e.add_argument("--configs", default=None, help="e.g. rules,rules+gliner2,rules+gliner2+nvidia")
    e.add_argument("--threshold", type=float, default=0.3)
    e.add_argument("--report", default=None)
    e.set_defaults(func=cmd_evaluate)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
