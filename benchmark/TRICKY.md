# Tricky-case set (D-43)

`deid/synth_tricky.py`: 522 invented cases with 443 identifiers and 182 look-alikes
that must stay as written. Families: names that are ordinary words (Will, Hope, May, Walker...) in name
and word positions and in every casing (Will, will, wIll, WILL), eponyms (Murphy's sign, Parkinson's),
clinical numbers that look like dates or IDs (BP 120/80, 5/5 strength, ICD-10 E11.9, NDC, G2P1), dates and
ages in many forms, contact details, ID numbers, places whose names are words (Normal, Reading, Mobile),
relatives, broken and OCR-damaged text, names from many languages, form labels and signatures.

Recall: identifiers replaced without the reviewer. Precision: replaced characters that are identifiers.
Held for review: hidden as "Needs your check" until the reviewer decides. Leaks: neither. Traps kept:
look-alikes left as written; traps asked: left as written but asked about.

    python -m deid.cli tricky                                                    # rules only
    DEID_MODELS_DIR=models python -m deid.cli tricky --engines rules,gliner2 --verify openmed

## Engine 1.3.1, 2026-12-08 (D-44)

After the fixes from the clinic's test plan, the same set gives:

- Shipped detectors (rules + GLiNER2, OpenMed second check): recall 97.5%, precision 97.3%, F1 97.4%,
  10 held for review, 1 leak (the known limit below), no look-alike replaced, 8 look-alikes asked
  about (11 before).
- Rules only: recall 58.7%, precision 99.0%, F1 73.7%, 176 leaks (45.6%, 98.7%, 62.4% and 234
  before). The rules for the person a visit note is about find more names without the models.

The tables below are the 2026-12-04 measurement.

## Shipped detectors (rules + GLiNER2, OpenMed second check), 2026-12-04

Before D-43: recall 96.6%, precision 89.7%, F1 93.0%, 15 leaks, 49 look-alikes replaced.

Detectors: rules+gliner2; second check: openmed

| Family | Cases | Identifiers | Recall | Precision | F1 | Held for review | Leaks | Traps | Traps kept | Traps asked |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ages | 9 | 7 | 100.0% | 59.0% | 74.2% | 0 | 0 | 4 | 100.0% | 0 |
| broken_text | 12 | 19 | 94.7% | 93.0% | 93.8% | 1 | 0 | 0 | 100.0% | 0 |
| casing | 13 | 18 | 72.2% | 96.5% | 82.6% | 5 | 0 | 12 | 100.0% | 2 |
| clinical_numbers | 13 | 0 | — | — | — | 0 | 0 | 36 | 100.0% | 0 |
| contacts | 9 | 12 | 100.0% | 96.5% | 98.2% | 0 | 0 | 0 | 100.0% | 0 |
| dates | 14 | 20 | 100.0% | 96.0% | 98.0% | 0 | 0 | 4 | 100.0% | 0 |
| eponyms | 12 | 4 | 100.0% | 78.6% | 88.0% | 0 | 0 | 23 | 100.0% | 0 |
| forms | 6 | 10 | 100.0% | 90.5% | 95.0% | 0 | 0 | 3 | 100.0% | 0 |
| ids | 11 | 14 | 100.0% | 91.0% | 95.3% | 0 | 0 | 0 | 100.0% | 0 |
| international_names | 9 | 12 | 100.0% | 98.1% | 99.1% | 0 | 0 | 0 | 100.0% | 0 |
| known_limits | 1 | 1 | 0.0% | 100.0% | 0.0% | 0 | 1 | 2 | 100.0% | 0 |
| name_variants | 4 | 10 | 80.0% | 91.9% | 85.5% | 2 | 0 | 0 | 100.0% | 0 |
| places | 9 | 12 | 100.0% | 90.5% | 95.0% | 0 | 0 | 3 | 100.0% | 0 |
| relatives | 6 | 9 | 77.8% | 100.0% | 87.5% | 2 | 0 | 1 | 100.0% | 0 |
| word_names | 295 | 295 | 100.0% | 100.0% | 100.0% | 0 | 0 | 0 | 100.0% | 0 |
| word_traps | 99 | 0 | — | — | — | 0 | 0 | 94 | 100.0% | 9 |
| **all** | 522 | 443 | 97.5% | 97.3% | 97.4% | 10 | 1 | 182 | 100.0% | 11 |

The one leak is the known limit: two names that are both ordinary words with no title, label, relative
or full name anywhere ("Will Mark the site. Will Mark consented."). Only a reviewer can tell.

## Rules only

Detectors: rules; second check: none

| Family | Cases | Identifiers | Recall | Precision | F1 | Held for review | Leaks | Traps | Traps kept | Traps asked |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ages | 9 | 7 | 57.1% | 100.0% | 72.7% | 0 | 3 | 4 | 100.0% | 0 |
| broken_text | 12 | 19 | 31.6% | 91.5% | 47.0% | 2 | 11 | 0 | 100.0% | 0 |
| casing | 13 | 18 | 33.3% | 97.7% | 49.7% | 3 | 9 | 12 | 100.0% | 0 |
| clinical_numbers | 13 | 0 | — | — | — | 0 | 0 | 36 | 100.0% | 0 |
| contacts | 9 | 12 | 91.7% | 97.8% | 94.7% | 0 | 1 | 0 | 100.0% | 0 |
| dates | 14 | 20 | 85.0% | 100.0% | 91.9% | 1 | 2 | 4 | 100.0% | 0 |
| eponyms | 12 | 4 | 100.0% | 100.0% | 100.0% | 0 | 0 | 23 | 100.0% | 0 |
| forms | 6 | 10 | 60.0% | 97.5% | 74.3% | 0 | 4 | 3 | 100.0% | 0 |
| ids | 11 | 14 | 78.6% | 97.5% | 87.0% | 0 | 3 | 0 | 100.0% | 0 |
| international_names | 9 | 12 | 25.0% | 100.0% | 40.0% | 0 | 9 | 0 | 100.0% | 0 |
| known_limits | 1 | 1 | 0.0% | 100.0% | 0.0% | 0 | 1 | 2 | 100.0% | 0 |
| name_variants | 4 | 10 | 20.0% | 100.0% | 33.3% | 0 | 8 | 0 | 100.0% | 0 |
| places | 9 | 12 | 83.3% | 89.7% | 86.4% | 0 | 2 | 3 | 100.0% | 0 |
| relatives | 6 | 9 | 44.4% | 100.0% | 61.5% | 1 | 4 | 1 | 100.0% | 0 |
| word_names | 295 | 295 | 40.0% | 100.0% | 57.1% | 0 | 177 | 0 | 100.0% | 0 |
| word_traps | 99 | 0 | — | — | — | 0 | 0 | 94 | 100.0% | 0 |
| **all** | 522 | 443 | 45.6% | 98.7% | 62.4% | 7 | 234 | 182 | 100.0% | 0 |

Names come from the models; the rules alone are a floor, kept so that a model failure still replaces
labelled identifiers and never replaces a look-alike.

The release gate (`tests/test_release_gate.py::test_release_gate_tricky_cases`) runs this set through the
shipped engine before every installer build: no identifier left visible and no look-alike replaced,
outside the known limits. These cases were written by hand to be hard; like the other synthetic sets they
do not replace validation on real notes (G4).
