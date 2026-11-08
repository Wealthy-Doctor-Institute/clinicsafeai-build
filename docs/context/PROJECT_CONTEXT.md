# Project context: ClinicSafeAI PHI workstream

Status as of 2026-11-08. This file records the project inputs supplied by Xiao and how they relate to the code in this repository. Product owner requirements are still to come; nothing here is an approved requirement.

## 1. Source documents

| File | What it is | Date |
|---|---|---|
| `ClinicSafeAI_research_notes.pdf` (+ `.txt.md` extract) | Compiled research and conversation notes: HIPAA and BAA background, Safe Harbor identifiers, library options, desktop product concept, two candidate tech stacks and roadmaps, competitor review (Piixie, ProofAgent Nano), metrics appendix | Compiled by Xiao, early Nov 2026 |
| `ClinicSafeAI_PHI_Workstream_Plan_v0.2.pdf` (+ `.txt.md` extract) | Proposed implementation brief for the PHI component of the existing clinic MVP dashboard: architecture, canonical intermediate representation, detector composition, policy profiles, release states, three-person ownership, eight-week plan, gates G0-G4, build-versus-integrate scorecard | v0.2; public docs reviewed Nov 5, 2026 |

The text extracts omit embedded images. The plan's Figure 1 (processing stages) and Figure 2 (workstream dependencies) are on pages 3-4 of its PDF.

## 2. Product framing (from the plan, section "Product context")

- Two products: (1) the existing clinic MVP dashboard, to be made production-ready; (2) a later physician financial-planning app. PHI processing is a supporting component of (1).
- What ships first: a privacy-processing component plus a simple review workflow that the clinic dashboard calls. A standalone Windows/Mac build is optional and depends on clinic deployment requirements.
- The research notes' desktop-first concept (Tauri 2 + React, or PySide6) is superseded by the plan's direction: reuse the dashboard's stack once inspected; package as desktop only if the clinic requires it. The research notes recommend both Tauri and PySide6 in different sections; the plan resolves that by deferring the choice.
- First decision gate (G0): test Piixie and OpenMed against the same synthetic fixtures as the in-house baseline; prefer integrating an existing product if it meets format, security, accuracy, licensing and integration requirements.

## 3. How the plan maps to this repository (`deid/`)

This repository is effectively an early `privacy-core` (plan section 07, PHI Lead deliverable) plus a reviewer UI and an Azure deployment.

| Plan element | Status here | Notes |
|---|---|---|
| Detector interface, provenance, offset normalization | Built | `deid/pipeline.py` spans carry engine evidence; normalization keeps an index map back to source offsets |
| Presidio baseline + deterministic rules | Built | The `rules` engine is Presidio pattern recognizers plus custom regex; `rules+spacy` is the Presidio NER baseline |
| GLiNER-PII and OpenMed trials | Built and benchmarked | 40 synthetic notes, 510 identifiers: `reports/benchmark_synthetic.md`; per-type recall and leaks in the `.json` |
| Independent validation scan | Built | Rules + OpenMed verifier, different model family from the default detectors |
| Fail-closed gate | Partial | PASS/REVIEW with reasons; detector errors route to review. No BLOCKED state, no timeout handling, no unknown-field quarantine |
| Release states DRAFT ... EXPORTED / BLOCKED | Not built | Current model is per-request, no job store |
| Policy profiles | Partial | `safe_harbor` ~ SAFE_HARBOR_CANDIDATE; `surrogate` (keyed, consistent, date-shifted, non-reversible) is close to RESTRICTED_PSEUDONYMIZED but has no token vault; EXPERT_DETERMINATION not built |
| Human review | Partial | Acknowledgment before download and batch separation; no span correction or role-scoped approval workflow |
| Non-PHI audit receipt | Built | Structured stdout audit events, PHI-free (verified in container) |
| Pinned and verified model weights | Built | Revisions pinned; OpenMed SHA-256 integrity manifest enforced at load |
| Canonical intermediate representation, format adapters, OCR, permanent PDF redaction, metadata sanitization | Not built | Plan assigns to Dev 2; this repo accepts text only |
| Schema-aware rules for known columns (CSV/XLSX/SQL) | Not built | Current rules are free-text patterns |
| API boundary (create_job, get_manifest, get_findings, approve_job, export_job) | Not built | Current interfaces are Streamlit UI and CLI |
| Clinical preservation metric, peak memory per config | Not built | Latency measured; peak memory observed once (3.2 GB), not reported per config |
| Deployment | Azure Container Apps in the clinic tenant (Bicep) | The plan leaves hosting open pending the clinic MVP review; the Azure design may or may not match the dashboard's hosting |

## 4. Verification of key claims in the research notes

Checked 2026-11-08 against primary sources.

| Claim in the notes | Finding | Source |
|---|---|---|
| ChatGPT for Clinicians is HIPAA-eligible with a BAA | Confirmed: listed alongside ChatGPT for Healthcare, ChatGPT Enterprise with Regulated Workspace, and API with Modified Retention | [OpenAI: HIPAA-eligible products and functionality](https://help-lb.openai.com/en/articles/20001069-hipaa-eligible-products-and-functionality) |
| OpenAI API PHI use requires a BAA plus Modified Retention and eligible endpoints | Confirmed; 21 eligible endpoints listed, including `/v1/chat/completions` and `/v1/responses` | same |
| An individual clinician BAA does not cover the API or an organization | Not stated on that page. Consistent with the API being listed as a separate product with its own requirements; confirm with OpenAI in writing | same |
| Third-party GPTs and connected apps require separate review | Partly inconsistent: the page lists "GPTs" and "Apps / Connectors" among features covered by the BAA. A third party that receives PHI on the clinic's behalf is still a business associate needing its own agreement (45 CFR 160.103) | same; [45 CFR 160.103](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-160/subpart-A/section-160.103) |
| Anthropic offers BAAs for eligible commercial services; consumer plans not covered | Consistent: BAA covers the first-party API (Messages and listed APIs), Claude in Microsoft Foundry, and HIPAA-activated Enterprise plans; consumer plans (Free, Pro, Max, Ultra) are referred to a separate page. Covered models require 30-day retention, not zero data retention. Batch API, Files API, Skills API, Code Execution and Web Fetch are not covered | [Anthropic: BAA for commercial customers](https://support.claude.com/en/articles/8114513-business-associate-agreements-baa-for-commercial-customers) |
| Safe Harbor: 18 identifiers, dates to year, ages 90+ aggregated, ZIP3 rule, no actual knowledge | Consistent with the regulation | [45 CFR 164.514](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-E/section-164.514), [HHS guidance](https://www.hhs.gov/hipaa/for-professionals/special-topics/de-identification/index.html) |
| Presidio at `github.com/data-privacy-stack/presidio` (plan R3) | Confirmed: Presidio moved from Microsoft to the Data Privacy Stack organization in 2026, MIT license kept. PyPI package-name continuity not explicitly stated; verify before pinning | [Data Privacy Stack](https://www.everydev.ai/developers/data-privacy-stack) |
| "OpenMed: 50 PII entity types, audit reporting and configurable release gates" | Not re-verified. The OpenMed PII model used here (SuperClinical Small 44M) maps 54 labels in `deid/taxonomy.py` | openmed.life (not fetched in this pass) |
| SecureHealth AI capabilities (competitor table) | Not researched | none |

Citation gaps in the research notes: several references survived only as placeholders from the chat export ("GitHub+2", "OpenAI Help Center+1", "HHS.gov", appendix markers [1]-[3] and "PIIBench"). Restore the URLs before the notes are shared.

Not legal advice: the BAA scope findings above summarize vendor documentation as published on the date checked. Confirm coverage with each vendor and the clinic's privacy counsel.

## 5. Phase 1 requirements (stated by Xiao, 2026-11-08)

1. Installable app that physicians can install on their desktop or on a local server, Windows and Mac.
2. Simple interface after installation with drag-and-drop for local files. One window shows the original text with sensitive items highlighted but not redacted; a second window, side by side, shows the redacted text.
3. File types: Word, TXT, CSV, PDF first; image files later.
4. A summary report at the bottom of the screen: what was identified and redacted, the accuracy level, and the HIPAA regulations that were checked.
5. A list of all HIPAA requirements and the methodology followed.
6. No-code, intuitive experience: physicians never write code, call APIs or configure anything; installation, models, updates and support are handled behind the scenes by the vendor team.
7. The redacted output is a downloadable file the physician can feed to an LLM (evaluation proposes Markdown or text for documents, CSV for tables, neutral file names, final re-scan).
8. Save the original file and lookup tables so redacted identifiers (for example patient IDs) can be matched back to the real patient later (evaluation: random tokens, encrypted local vault, Restore names, 164.514(c)).
9. Recommend that physicians use a BAA-covered AI service even for redacted output; expected destinations are ChatGPT for Clinicians and Claude for Healthcare (BAA-covered only on a HIPAA-enabled Claude Enterprise plan or the Anthropic API).

Architecture and HIPAA evaluation against these requirements: https://claude.ai/artifact/XRT9Y7DbpqGdGkgRaB6STZ (recommends one local app with desktop and clinic-server modes on the v1.1.0 engine; decisions pending are listed in its "Gaps, risks and decisions" section).

## 6. Open decisions (from the plan's kickoff checklist, still unanswered)

1. What workflow does the current clinic dashboard solve, and what input and output does it need?
2. Where does the privacy component run: each physician laptop, a clinic server, or inside the existing app?
3. Which formats are required at launch; are scanned documents and medical imaging in scope?
4. Is cross-record linkage needed (pseudonymized profile) or only Safe Harbor candidates?
5. Do physicians copy sanitized output into an AI tool, or does the dashboard call an authorized API?
6. Who approves PHI handling, real-data testing, the release policy and pilot readiness?
7. Business model (from the research notes): individual purchase, clinic subscription, or bundled AI-adoption offering.
