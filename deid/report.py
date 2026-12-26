"""Per-document report data (R6.1-R6.5, spec section 8, contracts/schemas/report.schema.json).

`build_report()` turns one processed document into the report: document and run, what was
identified and how it was replaced, accuracy evidence, the 18 Safe Harbor checks and the release
decision. The summary variant carries counts, categories, versions and times only: never an
original value, a token, a file name or a job id. The detailed variant adds each finding with its
original text and replacement; it is PHI and is shown on screen only (R6.2).

Benchmark numbers are read from the shipped file `benchmark/<engine version>.json`; nothing here
hard-codes an accuracy figure.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

from contracts import CATEGORIES, SAFE_HARBOR_IDENTIFIERS, CanonicalDocument, DocumentResult

from .taxonomy import SAFE_HARBOR_PERMITTED

SCHEMA_VERSION = "1.0"
BENCHMARK_DIR = Path(__file__).resolve().parents[1] / "benchmark"

_GENERALIZED = {"DATE", "AGE", "ZIP"}             # dates to year, ages over 89 to 90+, ZIP to 3 digits
_REPLACED = ("auto", "removed_by_user", "added_by_user")
_NOT_IN_TEXT = {"P", "Q"}                         # biometrics and photographs: not checkable in text


def load_benchmark(engine_version: str, directory: Path | str | None = None) -> dict:
    """Benchmark evidence for this engine version from the shipped file (R6.3). Without a file,
    the report says so instead of showing a number."""
    folder = Path(directory or os.environ.get("DEID_BENCHMARK_DIR") or BENCHMARK_DIR)
    path = folder / f"{engine_version}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        unfamiliar = data.get("unfamiliar")       # notes by an author who had not seen the rules (D-60)
        return {
            "dataset": str(data["dataset"]),
            "strict_recall": float(data["strict_recall"]),
            "precision": float(data["precision"]),
            "per_category": {str(k): float(v) for k, v in data["per_category"].items()},
            "source_file": f"benchmark/{engine_version}.json",
            **({"unfamiliar": {"dataset": str(unfamiliar["dataset"]),
                               **{k: float(unfamiliar[k]) for k in ("hidden", "held", "visible", "precision")}}}
               if unfamiliar else {}),
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"dataset": f"No benchmark file for engine {engine_version}", "strict_recall": 0.0,
                "precision": 0.0, "per_category": {}, "source_file": ""}


def _action(category: str, status: str) -> str:
    if status == "review":
        return "tagged"                           # hidden behind a category tag until the reviewer decides
    if category in SAFE_HARBOR_PERMITTED:
        return "kept_permitted"
    return "generalized" if category in _GENERALIZED else "tokenized"


def build_report(doc: CanonicalDocument, result: DocumentResult, *, processed_at: str, approved_at: str | None,
                 reviewer: str | None, attestation: bool, threshold: float, benchmark: dict,
                 variant: str = "summary", replacements: dict[str, str] | None = None, joined: int = 0) -> dict:
    """Report data (R6). `joined` (contract 0.13.0, D-54): how many of the file's names were matched
    to a person an earlier file named; the report then lists the rule "names_joined_across_files"."""
    if variant not in ("summary", "detailed"):
        raise ValueError("variant must be summary or detailed")
    approved = bool(attestation and approved_at)

    rows: dict[tuple[str, str], dict] = {}
    for f in result.findings:
        if f.status not in _REPLACED and f.status != "review":
            continue                              # kept by the reviewer: counted under reviewer below
        action = _action(f.category, f.status)
        row = rows.setdefault((f.category, action), {
            "safe_harbor_ref": CATEGORIES.get(f.category), "category": f.category, "count": 0,
            "action": action, "detectors": set()})
        row["count"] += 1
        row["detectors"].update(f.detectors)
    identified = [{**r, "detectors": sorted(r["detectors"])}
                  for r in sorted(rows.values(), key=lambda r: (r["safe_harbor_ref"] or "Z", r["category"], r["action"]))]

    per_ref: dict[str, int] = {}
    for f in result.findings:
        ref = CATEGORIES.get(f.category)
        if ref and f.status in _REPLACED:
            per_ref[ref] = per_ref.get(ref, 0) + 1
    checks = []
    for ref, name in SAFE_HARBOR_IDENTIFIERS.items():
        count = per_ref.get(ref, 0)
        state = ("found_removed" if count else "not_checkable_in_text" if ref in _NOT_IN_TEXT else "none_detected")
        checks.append({"ref": ref, "name": name, "state": state, "count": count})

    replaced = {f.category for f in result.findings if f.status in _REPLACED}
    rules = [rule for rule, cats in (("dates_to_year", {"DATE"}), ("age_over_89", {"AGE"}),
                                     ("zip3_restricted_000", {"ZIP"})) if replaced & cats]
    if joined > 0:
        rules.append("names_joined_across_files")

    added = sum(f.status == "added_by_user" for f in result.findings)
    removed = sum(f.status == "removed_by_user" for f in result.findings)
    kept = sum(f.status == "kept_by_user" for f in result.findings)
    proposed = sum(f.status in ("auto", "removed_by_user", "kept_by_user") for f in result.findings)
    total = proposed + added
    # Share of items the engine got right as the reviewer judged them: an item the reviewer had to
    # add (missed) or keep (not identifying) counts against it.
    agreement = None if total == 0 else round(1 - (added + kept) / total, 4)

    units = [u for u in doc.units if not u.hidden]
    out = {
        "schema_version": SCHEMA_VERSION,
        "variant": variant,
        "document": {
            "source_type": doc.source_type, "units": len(units), "hidden_units": len(doc.units) - len(units),
            "processed_at": processed_at, "engine_version": result.engine_version,
            "models": [{"name": str(m.get("name", "")), "revision": str(m.get("revision", "")),
                        "sha256": str(m.get("sha256", ""))} for m in result.models],
            "policy": "Approved Safe Harbor candidate" if approved else "Safe Harbor candidate",
        },
        "identified": identified,
        "accuracy": {
            "benchmark": dict(benchmark),
            "confidence": {"threshold": float(threshold),
                           "low_confidence_count": sum(f.review_reason == "low_confidence" for f in result.findings)},
            "verification": {"status": result.gate, "reasons": dict(result.gate_reasons)},
            "reviewer": {"added": added, "removed": removed, "kept": kept, "agreement": agreement},
        },
        "hipaa_checks": checks,
        "rules_applied": rules,
        "release": {"gate": result.gate, "reviewer": reviewer if approved else None,
                    "approved_at": approved_at if approved else None, "attestation": approved},
    }
    if variant == "detailed":
        text = {u.unit_id: u for u in doc.units}
        out["detailed_only"] = {"findings": [
            {"finding_id": f.finding_id, "category": f.category,
             "original": text[f.unit_id].text[f.start:f.end] if f.unit_id in text else "",
             "replacement": (replacements or {}).get(f.finding_id, ""),
             "locator": asdict(text[f.unit_id].locator) if f.unit_id in text else {}}
            for f in result.findings]}
    return out
