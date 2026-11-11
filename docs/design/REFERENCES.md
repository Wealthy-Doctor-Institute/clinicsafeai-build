# References: open-source projects and libraries

Checked 2026-11-08 by opening each project page or its package or index page. Star counts and activity change; re-check before relying on them. "Use" says how each relates to this project. Licences must be re-verified at the pinned version before anything is bundled in an installer (decision D-4 and spec section 14).

## 1. Engine building blocks (in use or planned)

| Project | Link | Licence | What it is | Use here |
|---|---|---|---|---|
| Presidio | [github.com/data-privacy-stack/presidio](https://github.com/data-privacy-stack/presidio) (moved from Microsoft to the Data Privacy Stack organization in 2026) | MIT | PII detection and anonymization framework for text, images and structured data; about 11.4k stars per [OSS Insight](https://ossinsight.io/analyze/data-privacy-stack/presidio) | Analyzer framework and pattern recognizers behind the `rules` engine. Move history: [Data Privacy Stack](https://www.everydev.ai/developers/data-privacy-stack) |
| OpenMed | [github.com/maziyarpanahi/openmed](https://github.com/maziyarpanahi/openmed); [PyPI](https://pypi.org/project/openmed/) | Apache-2.0 (SDK; models carry their own terms) | Local-first clinical NER and HIPAA PII de-identification models | Default verifier (OpenMed-PII-SuperClinical-Small-44M-v1, pinned revision) with SHA-256 integrity manifest |
| GLiNER2 | [github.com/fastino-ai/GLiNER2](https://github.com/fastino-ai/GLiNER2) | Apache-2.0 | Schema-based information extraction; about 2.4k stars. PII checkpoint `fastino/gliner2-privacy-filter-PII-multi` (42 entity types) | Default detector |
| GLiNER | [github.com/urchade/GLiNER](https://github.com/urchade/GLiNER) | Apache-2.0 | Generalist lightweight NER; about 4.1k stars; lists PII models | Model family background; alternative PII checkpoints |
| NVIDIA GLiNER-PII | [huggingface.co/nvidia/gliner-PII](https://huggingface.co/nvidia/gliner-PII) | See model card | GLiNER PII model | Optional detector; with GLiNER2 it exceeded memory on the 8 GB test machine |
| PyMuPDF | [github.com/pymupdf/PyMuPDF](https://github.com/pymupdf/PyMuPDF) | Check at pin (dual licence) | PDF parsing and redaction; `apply_redactions()` physically removes text, per [Artifex](https://artifex.com/blog/advanced-text-manipulation-using-pymupdf) | PDF adapter (text, blocks, metadata, annotations); phase 2 redacted-PDF output |
| Tauri 2 sidecar | [v2.tauri.app/develop/sidecar](https://v2.tauri.app/develop/sidecar) | MIT or Apache-2.0 (Tauri) | Bundles an external binary via `externalBin` with target-triple file names and a shell permission | Desktop shell running the frozen Python engine |
| Tauri + Python sidecar example | [github.com/dieharders/example-tauri-python-server-sidecar](https://github.com/dieharders/example-tauri-python-server-sidecar) ([index](https://awesome.ecosyste.ms/projects/github.com%2Fdieharders%2Fexample-tauri-python-server-sidecar)) | Not stated on the index page | Tauri app bundling a Next.js frontend with a FastAPI sidecar | Starting template for M5 packaging; check licence before copying code |

The DOCX adapter (M2) reads the package with the Python standard library (`zipfile`, `xml.etree.ElementTree`); python-docx is not used, because it does not expose comments, tracked changes or unknown parts and would add a dependency. The PDF adapter (M2) uses pdfminer.six 20260107 (MIT, licence read from the installed package metadata on 2026-11-11) instead of PyMuPDF, which is AGPL-3.0 or commercial; decided 2026-11-11, "for now". pdfminer.six reads text with block positions, annotations, form fields and properties; it does not render pages or remove text from a PDF, so redacted PDF output (not in phase 1) would need another library.

Candidates not yet verified (select and check in M2-M3): a maintained SQLCipher Python binding (vault), `keyring` (OS key store), Argon2 binding (PIN).

Engine service libraries, selected and checked in M1 (2026-11-10, licence read from the installed package metadata): Starlette 1.10.0 (BSD-3-Clause), Uvicorn 0.54.0 (BSD-3-Clause), python-multipart 0.0.33 (Apache-2.0); test only: httpx 0.28.1 (BSD-3-Clause). FastAPI 0.162.4 (MIT) was checked and not used: it ships a telemetry module and requires `opentelemetry-api`, which can export request traces when an exporter and an `OTEL_*` endpoint variable are present (CLAUDE.md invariant 1). The service is written directly on Starlette, which FastAPI itself builds on.

## 2. Closest existing applications (patterns to learn from)

| Project | Link | Licence | Closest to | Notes |
|---|---|---|---|---|
| Philter Desktop | [github.com/philterd/PhilterDesktop](https://github.com/philterd/PhilterDesktop) | Apache-2.0 source; paid product subscription; "Philter" is a trademark | Offline desktop redaction of PDF, Word, Excel, CSV, text and email with on-device OCR | Windows only, C#/.NET. Useful patterns: redaction queue, side-by-side diff view, policy editor, image-based PDF redaction (no recoverable text layer). Uses the Phileas engine and a GLiNER name model |
| Philterd suite | [philterd.ai/open-source-software](https://philterd.ai/open-source-software/) | Apache-2.0 | Philter Workspace (human-in-the-loop review), Philter Scope (precision and recall scoring of policies), Philter AI Proxy (redacts prompts before they reach LLM providers), Phinder (finds PII in local files) | Reference designs for review workflow, scoring and an AI proxy |
| LLM Guard | [github.com/protectai/llm-guard](https://github.com/protectai/llm-guard); [Anonymize docs](https://protectai.github.io/llm-guard/input_scanners/anonymize) | Check repository | Anonymize scanner with a Vault, plus a Deanonymize output scanner that restores values | Closest analogue to our token vault and Restore names flow; Presidio-based |
| LangChain reversible anonymizer | [API reference](https://api.python.langchain.com/en/latest/data_anonymizer/langchain_experimental.data_anonymizer.presidio.PresidioReversibleAnonymizer.html) | MIT (LangChain) | `PresidioReversibleAnonymizer` keeps a deanonymizer mapping to restore originals | Pattern reference only; page not opened in this check (documentation redirects) |
| Clinical Note Deidentifier | [github.com/Hang1205/clinical-note-deidentifier](https://github.com/Hang1205/clinical-note-deidentifier) | MIT (wrapper) | Offline Tkinter GUI, Presidio + spaCy, preview and review, counts-only audit | Very small project (v1.0.0, 2 commits, macOS untested); useful for its explicit limitations list, not as a dependency |
| CliniDeID | [github.com/Clinacuity/CliniDeID](https://github.com/Clinacuity/CliniDeID) | GPL-3.0-or-later; models non-commercial only | Safe Harbor de-identification with tags or surrogates; JavaFX GUI; Windows, Mac, Linux | Beta. Do not bundle: copyleft licence and non-commercial model terms conflict with a commercial installer |
| Philter (UCSF) | [github.com/bchsi/philter-ucsf](https://github.com/bchsi/philter-ucsf) ([index](https://science.ecosyste.ms/projects/62474)) | BSD-3-Clause | Command-line clinical-note PHI filter with i2b2 evaluation mode | Last push over a year ago; reference for evaluation design |
| robust-deid | [github.com/obi-ml-public/ehr_deidentification](https://github.com/obi-ml-public/ehr_deidentification); [PyPI](https://pypi.org/project/robust-deid) | MIT | Transformer de-identification of clinical notes with recall-biased thresholding; models `obi/deid_roberta_i2b2`, `obi/deid_bert_i2b2` | Last release July 13, 2023; candidate extra detector to benchmark |

## 3. Regulations and guidance

- [45 CFR 164.514](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-E/section-164.514): Safe Harbor (b)(2), Expert Determination (b)(1), re-identification codes (c)
- [45 CFR 164.312](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-C/section-164.312): technical safeguards
- [45 CFR 164.308](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-C/section-164.308), [164.310](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-C/section-164.310), [164.302](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-C/section-164.302)
- [45 CFR 164.402](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-D/section-164.402): unsecured PHI
- [45 CFR 164.502](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-E/section-164.502): minimum necessary, re-identified information
- [45 CFR 160.103](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-160/subpart-A/section-160.103): business associate definition
- [HHS de-identification guidance](https://www.hhs.gov/hipaa/for-professionals/special-topics/de-identification/index.html)
- [OpenAI: HIPAA-eligible products](https://help-lb.openai.com/en/articles/20001069-hipaa-eligible-products-and-functionality)
- [Anthropic: BAA for commercial customers](https://support.claude.com/en/articles/8114513-business-associate-agreements-baa-for-commercial-customers)
- [Fierce Healthcare: Claude for Healthcare launch](https://www.fiercehealthcare.com/ai-and-machine-learning/jpm26-anthropic-launches-claude-healthcare-targeting-health-systems-payers)
