"""Write one synthetic referral letter (address with ZIP, phone, fax, dates, MRN, member ID, URL, NPI)
and its gold values for app/ui/e2e/formats.mjs. Synthetic data only (deid/synth.py, seed 7).

A letter like this is how the models' download re-scan problem with the three-digit ZIP was found
(D-19): the fixtures in tests/fixtures/synthetic have no ZIP code.

    python tests/e2e/synth_letter.py --out <folder>    # writes referral_letter.txt and letter_gold.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from deid.synth import SyntheticCorpus  # noqa: E402
from deid.taxonomy import SAFE_HARBOR_PERMITTED  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    out = Path(parser.parse_args(argv).out)
    out.mkdir(parents=True, exist_ok=True)
    note = SyntheticCorpus(seed=7).generate(2)[1]
    gold = [{"value": note.text[s:e], "category": cat, "hidden": False}
            for s, e, cat in note.gold if cat not in SAFE_HARBOR_PERMITTED]
    zip3 = next(note.text[s:s + 3] for s, e, cat in note.gold if cat == "ZIP")
    (out / "referral_letter.txt").write_text(note.text, encoding="utf-8")
    (out / "letter_gold.json").write_text(json.dumps({"referral_letter.txt": gold, "zip3": zip3}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
