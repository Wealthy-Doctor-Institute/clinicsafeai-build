"""Write a folder of synthetic files for a demo, with plain names in the order of the demo script
(docs/demo/DEMO_RUNBOOK.md). Every file is synthetic (tests/fixtures/synthetic/generate.py and
deid/synth.py); nothing here is real patient data.

    python scripts/make_demo_files.py --out demo_files
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMES = {
    "note.txt": "1 Progress note.txt",
    "referral_letter.txt": "2 Referral letter.txt",
    "note.docx": "3 Clinic letter with comments.docx",
    "patients.csv": "4 Patient list.csv",
    "note.pdf": "5 Visit summary.pdf",
    "note_scanned.pdf": "6 Scanned page.pdf",
    "note_embedded.docx": "7 Word file with an embedded object (blocked).docx",
    "note_scan_text_layer.pdf": "8 Scan with a text layer.pdf",
}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    out = Path(parser.parse_args(argv).out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        subprocess.run([sys.executable, "-m", "tests.fixtures.synthetic.generate", "--out", work], check=True, cwd=ROOT)
        subprocess.run([sys.executable, str(ROOT / "tests" / "e2e" / "synth_letter.py"), "--out", work], check=True)
        for source, name in NAMES.items():
            shutil.copyfile(Path(work) / source, out / name)
    (out / "README.txt").write_text(
        "Invented files for trying ClinicSafeAI. Every patient, clinician and number in them is made up.\n"
        "\n"
        "1 to 5: a note, a referral letter, a Word letter with comments, a patient list and a PDF visit summary.\n"
        "6: a scanned page (a picture of text). ClinicSafeAI reads it with text recognition and checks it like\n"
        "   the others. On a computer without text recognition it is refused (\"Can't be shared yet\").\n"
        "7: a Word file with an embedded object. It is refused on purpose (\"Can't be shared yet\"): ClinicSafeAI\n"
        "   never shares a part of a file it cannot read.\n"
        "8: a scanned PDF that also has a text layer, read with a warning.\n", encoding="utf-8")
    print(f"Wrote {len(NAMES)} synthetic files to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
