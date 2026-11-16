"""Write the shipped benchmark file for this engine version: benchmark/<version>.json (R6.3).

The report reads its accuracy evidence from this file and never from code. It is the production
detection setup (rules + GLiNER2) on the reproducible synthetic corpus, scored by strict entity
recall. Needs the verified models:

    DEID_MODELS_DIR=models python scripts/benchmark_file.py --n 40 --seed 7
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deid import __version__, models  # noqa: E402
from deid.evaluate import run_benchmark  # noqa: E402

ENGINES = ("rules", "gliner2")

parser = argparse.ArgumentParser()
parser.add_argument("--n", type=int, default=40)
parser.add_argument("--seed", type=int, default=7)
parser.add_argument("--threshold", type=float, default=0.30)
parser.add_argument("--out", default=str(ROOT / "benchmark"))
a = parser.parse_args()

result = run_benchmark(n=a.n, seed=a.seed, configs=[ENGINES], threshold=a.threshold, isolate=False)[0]
data = {
    "engine_version": __version__,
    "engines": "+".join(ENGINES),
    "dataset": f"synthetic, {a.n} notes, {result.gold_entities} identifiers, seed {a.seed}",
    "strict_recall": round(result.entity_recall, 4),
    "precision": round(result.char_precision, 4),
    "per_category": {k: round(v, 4) for k, v in sorted(result.recall_by_type.items())},
    "leaks": sum(result.leaks_by_type.values()),
    "leaks_visible_in_output": sum(result.leaks_by_type.values()) - result.leaks_held_for_review,
    "ms_per_note": round(result.ms_per_note),
    "threshold": a.threshold,
    "models": models.records() if hasattr(models, "records") else [],
    "measured_on": date.today().isoformat(),
    "command": f"DEID_MODELS_DIR=models python scripts/benchmark_file.py --n {a.n} --seed {a.seed}",
}
out = Path(a.out)
out.mkdir(parents=True, exist_ok=True)
(out / f"{__version__}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
print(json.dumps({k: data[k] for k in ("engine_version", "strict_recall", "precision", "leaks",
                                       "leaks_visible_in_output")}))
