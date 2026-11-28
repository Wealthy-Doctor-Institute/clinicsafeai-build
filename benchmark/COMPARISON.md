# Accuracy comparison: ClinicSafeAI engine against a rules + Presidio + spaCy-small baseline

Decision D-36. Synthetic notes only. Raw numbers: `compare_baseline.json`; script: `compare_baseline.py`.

## What was compared

- **Our engine**: rules, GLiNER2 and the OpenMed second check, with name linking (the product
  configuration of `deid/engine.py`), models verified against `MANIFEST.json`.
- **Baseline**: Presidio analyzer 2.2.366 with spaCy `en_core_web_sm` 3.8.0, the stack bundled in
  the other ClinicSafeAI prototype (its "speed first: rules + Presidio" mode). Its own rules could
  not be seen without decompiling it, which we did not do, so the baseline was given generous rules
  of its own: labelled MRNs and IDs, street addresses, ZIP codes and ages over 89. The other
  prototype can be expected to do the same as this baseline or worse.

Scoring is the same for both (as `deid/evaluate.py`): an identifier counts as found only when every
character is replaced; titles and credentials are not scored (D-23); state names are neutral.

## Results (40 notes per set)

| Set | Identifiers | Our strict recall | Our precision | Baseline strict recall | Baseline precision | Baseline identifiers left in the output |
|---|---|---|---|---|---|---|
| Reference styles (seed 7) | 510 | 100.0% | 94.6% | 86.9% | 81.8% | 67 |
| New styles (seed 101) | 435 | 100.0% | 98.1% | 85.5% | 82.4% | 63 |
| New styles (seed 202) | 435 | 100.0% | 98.0% | 84.8% | 82.2% | 66 |

Before the seven rules of D-36, our engine scored 93.6% (seed 101) and 92.6% (seed 202) on the new
styles; the reference set was already at 100%.

Where the baseline misses most, recall by type on the three sets: street addresses 30%, 27%, 0%;
clinicians' names 90%, 68%, 70%; dates 91%, 83%, 77%; patients' names 82%, 84%, 87%; phone numbers
93%, 80%, 76%. Our engine is at 100% for every type on all three sets.

Speed on two CPU cores: about 0.5 to 0.65 s per note for our engine with the models, about 0.02 s
for the baseline.

## Limits

Both corpora are synthetic, and both were written by this team, so the numbers show behaviour on
the formats they contain. They do not replace validation on a sample of real, annotated clinic
documents (G4). The Test lab in the app runs the same check on the physician's own computer.
