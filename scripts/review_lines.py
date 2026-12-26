"""The lines of the review of 1.6.0 (tests/fixtures/review_lines_2026_12_22.tsv) through the whole check,
each as a file of its own, against what 1.5.1 did with them (R4.4, D-59). Synthetic data only.

    DEID_MODELS_DIR=models python scripts/review_lines.py          # what 1.5.1 hid or asked about and is visible now
    DEID_MODELS_DIR=models python scripts/review_lines.py --all    # every marked detail

The exit code is 1 while anything that 1.5.1 hid or asked about is left as written with nothing asked.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from contracts import CanonicalDocument, ContentUnit, Locator  # noqa: E402
from deid.engine import ClinicPrivacyEngine  # noqa: E402

LINES = ROOT / "tests" / "fixtures" / "review_lines_2026_12_22.tsv"
_REPLACED = ("auto", "removed_by_user", "added_by_user")


def read(line: str) -> tuple[list[str], str, list[tuple[int, int]]]:
    """(what 1.5.1 did with each detail, the text, where the details are)."""
    before, marked = line.split("\t", 1)
    text, spans, at = "", [], 0
    for m in re.finditer(r"\[\[(.*?)\]\]", marked):
        text += marked[at:m.start()]
        spans.append((len(text), len(text) + len(m.group(1))))
        text, at = text + m.group(1), m.end()
    return before.split(","), text + marked[at:], spans


def outcome(text: str, span: tuple[int, int], findings) -> str:
    """hidden, asked, partly or visible: every letter and figure of the detail counts."""
    need = {i for i in range(*span) if text[i].isalnum()}
    hidden = {i for f in findings if f.status in _REPLACED for i in range(f.start, f.end)}
    asked = {i for f in findings if f.status == "review" for i in range(f.start, f.end)}
    if need <= hidden:
        return "hidden"
    if need <= hidden | asked:
        return "asked"
    return "partly" if need & (hidden | asked) else "visible"


def main() -> int:
    options = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    options.add_argument("--all", action="store_true", help="print every marked detail")
    show_all = options.parse_args().all
    engine = ClinicPrivacyEngine()
    tally, lost, group = Counter(), 0, ""
    for line in LINES.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            group = line
            continue
        before, text, spans = read(line)
        document = CanonicalDocument("line", "txt", "0" * 64, [ContentUnit("u0", text, Locator("text", paragraph=0))])
        result = engine.process_document(document)
        engine.forget("line")
        for old, span in zip(before, spans, strict=True):
            now = outcome(text, span, result.findings)
            tally[old, now] += 1
            worse = old in ("hidden", "asked") and now in ("partly", "visible")
            lost += worse
            if worse or show_all:
                if group:
                    print(group)
                    group = ""
                print(f"  {now:8} was {old:8} {text[slice(*span)]!r:18} {text}")
    print("\n(1.5.1, now):", dict(sorted(tally.items())))
    print(f"hidden or asked about in 1.5.1 and visible now: {lost} of {sum(tally.values())}")
    return 1 if lost else 0


if __name__ == "__main__":
    raise SystemExit(main())
