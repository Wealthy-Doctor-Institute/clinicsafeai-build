# PHI De-identification Service

> **Phase 1 (ClinicSafeAI desktop app):** start with `CLAUDE.md`, then `docs/design/WORKSTREAMS.md` (who owns `deid/`, `documents/`, `app/` and `contracts/`), `docs/design/PHASE1_SPEC.md`, `docs/design/DECISIONS.md` and `docs/design/REFERENCES.md`. Project inputs are in `docs/context/`.


A de-identification service that de-identifies free-text clinical notes. It runs several detection engines side by side under Microsoft Presidio, merges their findings so nothing flagged by any engine is missed, and applies HIPAA Safe Harbor style transformations or consistent surrogates. Every document gets a residual-risk scan and an audit record.

> **Status:** version 1.0.0, hardened for deployment on Azure Container Apps (see `docs/DEPLOYMENT.md`). The infrastructure template is compiled and linted but has not yet been deployed; run the pilot checks first. Output is not "de-identified" under HIPAA until the pipeline is validated on your own annotated notes and the result is documented under Safe Harbor (45 CFR 164.514(b)(2)) or Expert Determination (164.514(b)(1)).

## What is included

| Component | File | Purpose |
|---|---|---|
| Detection engines | `deid/recognizers.py` | Clinical regex rules, spaCy, Fastino GLiNER2-PII, NVIDIA GLiNER-PII, Azure Health Data Services |
| Taxonomy | `deid/taxonomy.py` | One canonical label set, mapped to the 18 Safe Harbor identifiers (A)-(R); restricted ZIP3 list |
| Pipeline | `deid/pipeline.py` | Normalize, detect, filter, adjudicate (union, near misses), transform, verify, release gate |
| Transformations | `deid/transform.py` | Safe Harbor generalization, keyed consistent surrogates, per-patient date shift |
| Evaluation | `deid/evaluate.py`, `deid/synth.py` | Strict entity recall, character recall and precision, leak listing; synthetic corpus or your JSONL |
| Web UI | `streamlit_app.py` | Single note, batch zip, evaluation tab; sign-in gate, idle timeout, audited downloads |
| Security | `deid/security.py` | Fail-closed settings, Entra identity from platform headers, role-based authorization |
| Audit | `deid/audit.py` | One JSON event per action on stdout, allow-listed fields only (no PHI) |
| CLI | `deid/cli.py` | Folder in, folder out, plus `audit.jsonl`; benchmark runner |
| Container | `Dockerfile`, `scripts/fetch_models.py`, `.streamlit/config.toml` | Pinned base image and model commits, offline runtime, non-root, hardened Streamlit settings |
| Infrastructure | `infra/main.bicep`, `infra/modules/`, `infra/entra-app-roles.json` | VNet, NSG, Key Vault, registry, private endpoints, Log Analytics, Container Apps with Entra sign-in |
| Runbook | `docs/DEPLOYMENT.md` | Entra setup, deployment, image, pilot checks, audit queries, rotation |
| Tests | `tests/` | 65 unit tests (pipeline stages, release gate, review regressions, security, audit); rules engine only, no model download |

## Architecture

```mermaid
flowchart LR
    A[Clinical note] --> B1[rules: clinical regex + Presidio patterns]
    A --> B2[spaCy NER]
    A --> B3[GLiNER2-PII]
    A --> B4[NVIDIA GLiNER-PII]
    A --> B5[Azure AHDS TAG]
    B1 & B2 & B3 & B4 & B5 --> C[Normalize to canonical types + plausibility filter]
    C --> D[Union overlapping spans - recall first]
    D --> E{Mode}
    E -->|safe_harbor| F1[Tags, year-only dates, ZIP3, 90+]
    E -->|surrogate| F2[Keyed surrogates, per-patient date shift]
    E -->|tag| F3[Type labels]
    F1 & F2 & F3 --> G[Residual scan of output]
    G --> H[De-identified text]
    G --> I[Audit record: types, offsets, engines, keyed fingerprints - no raw PHI]
```

Design decisions:

- **Union over voting.** If any engine flags a character, it is transformed. A missed identifier costs more than an over-redacted word. The recommended default threshold of 0.30 follows the same reasoning.
- **Engines are called directly.** Presidio's `AnalyzerEngine.analyze()` drops overlapping results, which throws away the labelled-rule evidence needed to type a span correctly (FAX vs PHONE, Member ID vs MRN). The pipeline runs each recognizer itself and keeps Presidio's context enhancement.
- **Labelled rules decide types for structured identifiers.** Models decide types for names and locations.
- **Surrogate names are mapped per token.** "Maria L. Gonzalez", "Ms. Gonzalez" and "Gonzalez, Maria" all get the same surrogate surname. Family relationships survive. Re-identification by name does not.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
python -m spacy download en_core_web_lg
export DEID_SECRET="$(openssl rand -hex 32)"   # keep in a secrets manager in production

# Web UI
DEID_ENV=development streamlit run streamlit_app.py      # local only: no sign-in, both roles

# CLI: one folder per patient keeps surrogates and date shifts consistent across that patient's notes
python -m deid.cli deidentify --in notes/ --out deid_out/ --engines rules,gliner2 --mode safe_harbor

# Benchmark
python -m deid.cli evaluate --n 40 --report reports/benchmark_synthetic.md
python -m deid.cli evaluate --jsonl my_annotated_notes.jsonl --configs rules+gliner2,rules+gliner2+nvidia
```

The first run downloads `fastino/gliner2-privacy-filter-PII-multi` (about 0.8 GB) and `nvidia/gliner-PII` (about 1.8 GB) from Hugging Face. After that, everything runs offline on CPU.

The CLI exits with code 1 when any residual finding needs review, so it can gate a batch job.

## Engines

| Engine | License | Runs where | Notes |
|---|---|---|---|
| `rules` | MIT (this code), Presidio MIT | Local | Always on. Labelled IDs, dates, ages, addresses, titled and field-labelled names |
| `spacy` | MIT | Local | General NER. Fast and helpful for names, but the most over-redaction in the benchmark |
| `gliner2` | Apache-2.0 | Local CPU | Best accuracy-to-cost ratio in this benchmark |
| `openmed` | Apache-2.0 (SDK and model) | Local CPU | OpenMed 3.1.0 with OpenMed-PII-SuperClinical-Small-44M-v1 (54 labels). Default verifier. Trained on NVIDIA Nemotron-PII, like NVIDIA GLiNER-PII |
| `nvidia` | NVIDIA Open Model License | Local CPU or GPU | Peak about 3.7 GB RSS on CPU. Review license terms before commercial use |
| `ahds` | Azure service terms | Remote (Azure tenant) | Set `AHDS_ENDPOINT` and an Azure credential (`az login` or managed identity). Text is chunked under the 50 KB synchronous limit. Confirm BAA coverage before sending PHI |

## Benchmark (synthetic corpus)

Run on 2 CPU cores, threshold 0.30 (OpenMed rows re-timed after OpenMed's model loader was shared across calls; detection results unchanged), mode safe_harbor, 40 notes, 510 gold identifiers. "Of those, sent to review" counts notes that leaked at least one identifier and that the release gate marked REVIEW.

| Detection engines | Verifier | Entity recall (strict) | Char recall | Char precision | Leaks | Notes with a leak | Of those, sent to review | Review rate | ms/note |
|---|---|---|---|---|---|---|---|---|---|
| rules | rules | 81.8% | 82.8% | 98.4% | 93 | 40 | 10 | 25% | 48 |
| rules+spacy | rules | 96.1% | 97.4% | 89.5% | 20 | 20 | 10 | 25% | 43 |
| rules+gliner2 | rules | 97.3% | 99.1% | 94.0% | 14 | 14 | 10 | 25% | 476 |
| rules+nvidia | rules | 94.9% | 97.5% | 96.9% | 26 | 24 | 21 | 57% | 1,165 |
| rules+openmed | rules | 95.9% | 96.7% | 96.7% | 21 | 21 | 10 | 25% | 260 |
| rules+gliner2+openmed | rules | 97.6% | 99.1% | 92.2% | 12 | 12 | 10 | 25% | 1,273 |
| rules+gliner2 | openmed | 97.3% | 99.1% | 94.0% | 14 | 14 | 10 | 30% | 676 |

Strict recall by entity type

| Type | rules | rules+spacy | rules+gliner2 | rules+nvidia | rules+openmed | rules+gliner2+openmed | rules+gliner2 / verify openmed |
|---|---|---|---|---|---|---|---|
| ACCOUNT | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| AGE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| CITY | 53% | 97% | 100% | 97% | 100% | 100% | 100% |
| DATE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| DEVICE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| DOCTOR | 98% | 100% | 98% | 98% | 98% | 98% | 98% |
| EMAIL | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| FAX | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| HEALTH_PLAN | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| HOSPITAL | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| IP | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| LICENSE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| MRN | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| ORGANIZATION | 0% | 90% | 100% | 100% | 65% | 100% | 100% |
| PATIENT | 67% | 100% | 100% | 97% | 98% | 100% | 100% |
| PERSON | 0% | 67% | 67% | 33% | 67% | 67% | 67% |
| PHONE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| SSN | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| STREET | 80% | 80% | 85% | 90% | 90% | 95% | 85% |
| URL | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| ZIP | 80% | 85% | 100% | 100% | 100% | 100% | 100% |

Findings:

- **Rules alone are not enough.** At 81.8% strict recall they miss untitled names and places. Structured identifiers (MRN, SSN, phone, dates, plan IDs, URLs) were caught in every configuration.
- **Default detectors: rules + GLiNER2-PII.** They reached 97.3% strict recall at about 0.5 s per note. Adding OpenMed as a third detector removed 2 of the 14 remaining leaks (both partial street addresses), at about 2.7 times the time and with lower precision. OpenMed alone is faster (0.26 s per note) but leaks more (21 versus 14), mainly organizations and untitled people.
- **Default verifier: OpenMed.** In this final run it found no additional leaks, raised the review rate from 25% to 30%, and added about 0.2 s per note (0.68 s in total). In an earlier run, a defect in my label trimming left partial URLs in the output; the rules verifier passed every affected note, while the OpenMed verifier sent 6 of 22 leaking notes to review. Catching defects in the pipeline itself is why the verifier comes from a different model family.
- **The gate caught 10 of the 14 leaking notes.** All 10 were lower-case relatives' names caught by a review-only rule. That pattern is deliberately present in the synthetic notes, so this rate is optimistic. The 4 uncaught leaks were 3 partial street addresses and 1 doctor's name.
- **Rules + GLiNER2 + NVIDIA** needed more than 5 GB and was stopped by the 8 GB test machine's memory limit in the final run; it is not a supported combination.

How to read the results:

- **Strict entity recall:** a gold identifier counts as protected only if every character was transformed.
- **Character precision:** the share of transformed characters that were real PHI. It measures over-redaction.
- **Corpus:** 40 Faker-generated notes across four templates (progress note, referral letter, telephone encounter, elderly admission). The templates include deliberate hard cases: untitled names in narrative, lower-case names, eponymous diseases that are not PHI (Sjogren, Raynaud), ages over 89, and unlabeled numbers. No real patient data was used.
- **Upper bound:** synthetic results are an upper bound. Real notes have typos, copy-forward text, tables and unusual formatting. Re-measure on a few hundred human-annotated notes from your own EHR before any production decision.

### Evaluating on your own notes

Create a JSONL file with one note per line:

```json
{"note_id": "n1", "text": "...", "gold": [[start, end, "PATIENT"], [start, end, "DATE"]], "ignore": [[start, end]]}
```

Use the canonical types in `deid/taxonomy.py`. Put state names and other permitted text under `ignore`. Run `python -m deid.cli evaluate --jsonl file.jsonl`. Keep the annotated file inside your secure environment.

## Transformation modes

| Mode | Behavior | Release path |
|---|---|---|
| `safe_harbor` | Identifiers become type tags. Dates keep the year only, and the year is withheld when the note documents an age over 89. ZIP keeps the first 3 digits, or 000 for restricted ZIP3 areas. Ages over 89 become 90+. States and ages of 89 or under are kept | Safe Harbor, once validation shows acceptable residual risk and there is no actual knowledge of re-identification |
| `surrogate` | Realistic, keyed, consistent replacements. Dates shifted by one offset per patient group, preserving intervals | Expert Determination required, because shifted dates are not permitted under Safe Harbor |
| `tag` | Every identifier becomes its type label | Internal review |

## Compliance notes

1. **Validation gate.** Run the evaluation harness on your own annotated sample. Prioritize missed identifiers over precision. Document the result.
2. **Restricted ZIP3 list.**
   - The list in `taxonomy.py` is the 17-code list from the HHS OCR 2012 guidance, based on the 2000 Census.
   - HHS states it should not be relied on when more current Census data exists.
   - Refresh it before production.
3. **Audit fingerprints.**
   - Fingerprints are HMAC values derived from PHI.
   - Under 164.514(c), a re-identification code must not be derived from information about the individual if it is disclosed.
   - Keep `audit.jsonl` inside the covered entity and never release it with the data.
4. **Secret key.** `DEID_SECRET` controls surrogate determinism. Rotating it changes all surrogates. Store it like a credential.
5. **Residual scan.** The scan only re-runs the deterministic rules, so it cannot find what the rules cannot see. It is a safety net, not proof of de-identification.
6. **Not covered:**
   - Quasi-identifier risk (rare diagnoses, small towns, unusual event sequences).
   - Images, scanned PDFs, DICOM and handwriting.
   - Names written entirely in lower case. These are the dominant residual leak in the benchmark, for every engine.
7. **Model licenses.** GLiNER2-PII is Apache-2.0. NVIDIA GLiNER-PII is under the NVIDIA Open Model License. Have counsel review it before commercial deployment.

## Production deployment

Production runs on Azure Container Apps in the clinic's own subscription. `docs/DEPLOYMENT.md` has every command; the architecture and design document explains why each choice was made.

| Setting (environment variable) | Production value | Effect |
|---|---|---|
| `DEID_ENV` | `production` (image default) | Fail closed: refuses to start without a strong `DEID_SECRET`; requires sign-in and an app role |
| `DEID_SECRET` | From Key Vault | HMAC key for surrogates and fingerprints; at least 32 characters |
| `DEID_ALLOWED_ENGINES` | `rules,gliner2,openmed` | Engines users may select; `rules` cannot be removed |
| `DEID_VERIFY_ENGINES` | `openmed` | Model that re-scans every output before the release gate; empty = rules-only verification |
| `DEID_USER_ROLE` / `DEID_ADMIN_ROLE` | `Deid.User` / `Deid.Admin` | Entra app roles checked on every session |
| `DEID_IDLE_TIMEOUT_MIN` | `15` | Session data cleared after inactivity (1 to 60) |
| `DEID_ALLOW_RAW_VIEW` | `false` | When `true`, admins may view original values; each view is audited |
| `DEID_AUDIT_FINGERPRINTS` | `false` | When `true`, audit events include keyed fingerprints of PHI values |
| `DEID_GLINER2_MODEL` / `DEID_NVIDIA_MODEL` / `DEID_OPENMED_MODEL` | `/opt/models/...` | Local model directories baked into the image. The OpenMed directory must contain `.openmed-integrity.json` (SHA-256 of every file, written by `scripts/fetch_models.py`); the service refuses to load OpenMed if it is missing or any hash differs |
| `OPENMED_OFFLINE` | `1` | OpenMed refuses network access |

Remaining work before go-live (also tracked in the design document):

- [ ] Annotate a few hundred real notes stratified by note type and specialty, then measure strict recall per entity type
- [ ] Add institution-specific rules: MRN formats, Epic CSN and encounter IDs, local facility and clinic names as a deny list
- [ ] Refresh the restricted ZIP3 list from current Census ZCTA data
- [ ] Run pilot checks 1 to 11 in `docs/DEPLOYMENT.md`
- [ ] Expert Determination before releasing surrogate-mode data or any data outside the covered entity
- [ ] Periodic re-validation when models, templates or EHR note formats change

## Project layout

```
phi-deid/
  streamlit_app.py        Streamlit UI (sign-in gate, idle timeout, audited actions)
  Dockerfile              pinned base image and models, offline runtime, non-root
  requirements.txt        development dependencies
  requirements-runtime.txt  image dependencies
  .streamlit/config.toml  hardened Streamlit settings
  deid/
    taxonomy.py           canonical types, Safe Harbor mapping, restricted ZIP3
    recognizers.py        rules, GLiNER2, NVIDIA GLiNER, AHDS recognizers; chunking
    pipeline.py           detection, merge, transform orchestration, residual scan
    transform.py          safe_harbor / surrogate / tag operators, date shifting
    security.py           settings, identity, authorization
    audit.py              structured audit events
    synth.py              synthetic annotated corpus
    evaluate.py           metrics and benchmark runner
    cli.py                command line
  scripts/fetch_models.py pinned model download at image build
  infra/
    main.bicep            Azure resources
    modules/private-endpoint.bicep
    entra-app-roles.json  Deid.User and Deid.Admin app roles
    main.parameters.example.json
  docs/
    how_it_works.md
    DEPLOYMENT.md         runbook, pilot checks, audit queries, rotation
  samples/rheum_followup.txt   synthetic sample note (fictitious)
  reports/                benchmark output
  tests/                  pipeline, security and audit tests
```

## References

- HHS OCR, Guidance Regarding Methods for De-identification of PHI (2012), copy: https://www.ttuhsc.edu/research/documents/hhs_deid_guidance.pdf
- Microsoft Presidio: https://microsoft.github.io/presidio/
- Fastino GLiNER2-PII: https://huggingface.co/fastino/gliner2-privacy-filter-PII-multi
- NVIDIA GLiNER-PII: https://huggingface.co/nvidia/gliner-PII
- Azure Health Data Services de-identification: https://learn.microsoft.com/azure/healthcare-apis/deidentification/overview
