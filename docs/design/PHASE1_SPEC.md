# ClinicSafeAI Phase 1 Specification

Version 0.1, 2026-11-08. Status: approved for implementation planning; open decisions are listed in `DECISIONS.md` and marked `[D-n]` where they affect a section.

This document is written for engineers and coding agents. Each requirement has an ID; reference it in commits, tests and pull requests. "Must" is mandatory, "should" is expected unless a decision record says otherwise.

Related documents:

- `CLAUDE.md`: invariants that apply to every change.
- `docs/design/DECISIONS.md`: open decisions and the defaults taken.
- `docs/design/REFERENCES.md`: open-source projects and libraries, verified.
- `docs/context/PROJECT_CONTEXT.md`: source documents, stated requirements, claim verification.
- Architecture and HIPAA evaluation (reader-facing): https://claude.ai/artifact/XRT9Y7DbpqGdGkgRaB6STZ

---

## 1. Goal and scope

**Goal.** A non-technical physician can take a clinical document, remove patient identifiers on their own computer, review the result side by side, download an AI-ready file, use it with an AI assistant covered by a BAA, and match the AI's answer back to the right patient, without writing code, calling APIs or configuring anything.

**In scope for phase 1**

- Windows and macOS installers; desktop mode and clinic-server mode.
- Input: TXT, CSV, DOCX, PDF with a text layer.
- Side-by-side review with corrections, attestation, approval.
- AI-ready downloads (.md, .txt, .csv) and clipboard copy.
- Encrypted vault for originals and token lookup tables; Restore names.
- Per-document summary report with accuracy evidence and HIPAA checks.
- In-app HIPAA methodology page.

**Out of scope for phase 1** (phase 2 or later)

- OCR, scanned PDFs, image files, full-face photograph detection.
- Cleaned files in their original format (redacted DOCX or PDF output).
- EHR, FHIR or HL7 integration; direct API calls to AI services.
- Expert Determination workflows; multi-clinic tenancy; enterprise SSO beyond decision D-2.

## 2. Users and roles

| Role | Mode | Can |
|---|---|---|
| Physician | Desktop | Everything on their own machine: process, review, approve, download, restore names |
| Reviewer | Server | Process, review, approve, download |
| Re-identifier | Server | Restore names (separate permission) |
| Administrator | Server | Manage accounts, retention, view audit log; cannot see document content unless also Reviewer |
| Support (our team) | Neither | No access to content or vault; receives only PHI-free support files |

## 3. Functional requirements

### R1. Installation and modes

- **R1.1** Must install from a single installer per platform (.msi or .exe for Windows; .dmg for macOS) with no options shown to the user.
- **R1.2** Desktop mode must start the engine as a Tauri sidecar bound to 127.0.0.1 on a random free port, protected by a per-launch bearer token passed from the shell to the UI. The port must not be reachable from other machines.
- **R1.3** Server mode must run the same engine as a Windows service or macOS launchd daemon, serve the UI over HTTPS on the clinic network, and require individual sign-in [D-2].
- **R1.4** A silent installer must be available for clinic IT (for example `msiexec /i ... /qn`, documented flags).
- **R1.5** Models must be bundled; first run must work with no internet connection.
- **R1.6** The app must refuse to start, with a plain-language message, when full-disk encryption is off (BitLocker on Windows, FileVault on macOS).

### R2. Import and review screen

- **R2.1** One main window with a drop zone ("Drop a file here") and a file picker. No settings on the main screen.
- **R2.2** Supported inputs: `.txt`, `.csv`, `.docx`, `.pdf` (text layer). Other types must be refused with a plain message.
- **R2.3** Left pane: original text with each detected identifier highlighted by category; nothing removed.
- **R2.4** Right pane: redacted text with each replacement highlighted in the same category colour.
- **R2.5** Selecting an item in either pane selects its counterpart; panes scroll together.
- **R2.6** Items needing review (low confidence, lower-case names, verifier findings) show in yellow with plain wording, for example "This looks like a person's name", and two actions: Keep it hidden (remove), Show it as written (keep). Any word replaced automatically offers the same two actions (D-41).
- **R2.7** The user can select missed text in the left pane and assign a category; the redaction and verification re-run for that document.
- **R2.8** For DOCX and PDF, text is shown with page or paragraph markers; rendered page view is out of scope.
- **R2.9** Colour is never the only signal: each highlight also carries a category label available on hover and to screen readers; keyboard navigation between items is required.

### R3. Document handling

- **R3.1** Every adapter must emit a `CanonicalDocument` (section 6). The PHI engine must never parse file formats directly.
- **R3.2** TXT: UTF-8 with BOM handling; fall back to cp1252 with a warning; character offsets preserved.
- **R3.3** CSV: each cell is a content unit with row and column locators. Columns whose header matches a known identifier (for example MRN, DOB, Name, Phone, Email, Address, Member ID) are classified as that category for every row (schema rules). Unknown columns are scanned as free text.
- **R3.4** DOCX: body paragraphs, tables (cell locators), headers, footers, footnotes, comments, tracked insertions and deletions, and core properties (author, title, last modified by) must all appear in the inventory. If the library does not expose comments or tracked changes, read the document XML parts directly.
- **R3.5** PDF: extract text per page with block coordinates (PyMuPDF). Inventory metadata, annotations, form fields and embedded files. A page with images and no extractable text must mark the document BLOCKED ("This page is a scan; scanned pages are not supported yet").
- **R3.6** Hidden or non-body content (metadata, comments, tracked changes, annotations) is scanned like body text and shown in the review screen in a "Hidden content" section.
- **R3.7** Any content the adapter cannot read must be listed as unsupported and must block release.

### R4. De-identification engine

- **R4.1** Reuse `deid.pipeline.Deidentifier` (normalize, detect, adjudicate, transform, verify, gate). Default detectors: rules + GLiNER2-PII; default verifier: OpenMed. Engine selection is not exposed to physicians.
- **R4.2** Add a `tokenize` transformation mode that replaces linkable identifiers with vault tokens (section 9) and applies Safe Harbor generalization to dates, ages and ZIP codes. This becomes the default policy. The existing `surrogate` mode must be removed from the product build.
- **R4.3** Process one `CanonicalDocument` per job; detection runs per content unit; offsets map back to unit locators.
- **R4.4** Every finding keeps provenance: detector(s), score, category, unit, offsets.
- **R4.5** Gate states: `BLOCK` (unsupported content, detector error or timeout, scanned page), `REVIEW` (review items or verifier findings outstanding), `PASS` (no outstanding items). Approval requires `PASS` after review plus attestation.
- **R4.6** A per-document processing timeout must exist; exceeding it sets `BLOCK` with reason `timeout`.

### R5. Approval and export

- **R5.1** Approve requires: gate `PASS`, all review items resolved, attestation ticked ("I know of no remaining information that could identify the patient").
- **R5.2** Export formats [D-25]: the same type as the source by default (`.txt` for TXT, `.docx` for DOCX, `.pdf` for PDF, `.csv` for CSV with the same columns); `.md` and `.txt` as options for DOCX and PDF. `.docx` and `.pdf` downloads are new files built from the redacted text only.
- **R5.3** Export file name: `deidentified_YYYY-MM-DD_NNNN.<ext>`, never derived from the source name.
- **R5.4** The exported file must be re-scanned (rules + verifier) as written before saving (`.docx` and `.pdf` read back with the upload adapter); any finding blocks the save and returns the job to REVIEW. Text the reviewer kept is not a finding where it appears whole [D-25].
- **R5.5** Optional first line (default off) [D-7]: `<!-- Safe Harbor candidate, YYYY-MM-DD, engine X.Y.Z -->`; never names clinic, reviewer or patient.
- **R5.6** Copy to clipboard is allowed only after approval and shows a one-time note about clipboard history and sync.
- **R5.7** Before export, show the AI-service reminder (section 7.4).

### R6. Report

- **R6.1** The on-screen report sits below the panes and has five parts: Document and run; Identified and redacted; Accuracy evidence; HIPAA checks; Release decision (schema in section 8).
- **R6.2** Two variants: `detailed` (on screen, includes original values; PHI; never exported by default) and `summary` (exportable as PDF and HTML; contains no original value, token-to-value mapping, file name or patient detail).
- **R6.3** Accuracy evidence shows four measures, each labeled: benchmark accuracy for this engine version (from the shipped benchmark file), per-item confidence with low-confidence count, verification result with reasons, reviewer corrections with agreement.
- **R6.4** HIPAA checks list all 18 Safe Harbor identifiers (A)-(R) with state `found_removed (n)`, `none_detected`, or `not_checkable_in_text`, plus the rules applied (date, age over 89, ZIP).
- **R6.5** The report must never say "HIPAA compliant" or "de-identified"; the policy label is "Safe Harbor candidate" until approval, then "Approved Safe Harbor candidate".

### R7. Vault and Restore names

- **R7.1** Originals and lookup tables are stored only in the encrypted vault (section 9).
- **R7.2** Restore names: the user pastes text containing tokens; the app replaces each known token with its stored value and shows the result; unknown tokens are left as is and flagged.
- **R7.3** Opening the vault or restoring names requires the computer sign-in plus an app PIN (desktop) or the Re-identifier permission (server).
- **R7.4** Retention: the clinic sets a retention period [D-8]; a daily job deletes expired originals and unused tokens; per-patient deletion is available to the Administrator or desktop user.
- **R7.5** Recovery key generated at setup, shown once for the clinic administrator to store; our team never receives it.

### R8. HIPAA methodology page

- **R8.1** A help page lists the method (Safe Harbor, 45 CFR 164.514(b)(2)), the 18 identifiers with how the app checks each, the conditions beyond the list (actual knowledge, re-identification codes, restricted ZIP areas, release), and the statement that the software supports but does not confer compliance. Content source: the evaluation document, section "HIPAA requirements and methodology the app publishes".

### R9. Managed operation (no-code)

- **R9.1** Automatic updates: signed app and model updates verified before install; offline update file as fallback; updates never upload anything except an update check with app version and OS.
- **R9.2** Licence activation by licence file; works offline.
- **R9.3** "Get help" builds a support file with versions, settings and error codes only, shows it to the user before sending, and never includes document text, file names, tokens or values.
- **R9.4** Optional opt-in health signal: app version, OS, error counts; default off.

## 4. Architecture

```mermaid
flowchart LR
  subgraph Desktop[Desktop mode]
    T[Tauri 2 shell] --> UI1[React UI]
    T -->|sidecar, 127.0.0.1 + token| E
  end
  subgraph Server[Clinic-server mode]
    B[Browser] -->|HTTPS + sign-in| E
  end
  E[Engine: FastAPI] --> D[documents: adapters -> CanonicalDocument]
  D --> P[deid pipeline: detect, adjudicate]
  P --> K[tokenize transform]
  K <--> V[(Encrypted vault: originals + lookup)]
  K --> VF[verify + gate]
  VF --> R[report builder]
  VF --> X[export: .md/.txt/.csv + re-scan]
  E --> A[(PHI-free audit log)]
```

### 4.1 Target repository layout

Organized by workstream (decision D-15; ownership in `docs/design/WORKSTREAMS.md`):

```
contracts/       Shared (all three): CanonicalDocument, Finding, DocumentResult, JobState, GateState,
                 protocols (DocumentAdapter, ExportWriter, PrivacyEngine, TokenVault),
                 schemas/report.schema.json, api/openapi.yaml, examples/
deid/            Dev 1, privacy engine: pipeline, recognizers, taxonomy, transforms (incl. tokenize),
                 verify, gate, audit, model integrity; deid/vault/ (SQLCipher store, tokens, keys,
                 retention); deid/report.py (report data per contracts schema)
documents/       Dev 2, document processing: txt/csv/docx/pdf adapters, hidden-content inventory,
                 export writers (.md/.txt/.csv) and neutral naming
app/             Dev 3, UI and workflow:
  engine/          FastAPI service implementing contracts/api/openapi.yaml; jobs; auth; server mode
  ui/              React + TypeScript (Vite): screens, components, API client; report rendering
  desktop/         Tauri 2 project (src-tauri/), sidecar configuration
  packaging/       PyInstaller spec, Windows service and macOS launchd files, CI workflows, signing
benchmark/       <engine_version>.json produced by `python -m deid.cli evaluate` (Dev 1), shipped per release
tests/
  contracts/       contract tests (shared)
  integration/     cross-workstream tests (shared)
  fixtures/synthetic/  generated fixtures (Dev 2 generator; never real data)
docs/design/     this specification, decisions, references, workstreams
streamlit_app.py, Dockerfile, infra/   earlier Azure prototype (decision D-6), not part of phase 1
```

### 4.2 Process model

- Desktop: Tauri starts the frozen engine binary (`externalBin` sidecar), reads the port and token from its stdout handshake line, and passes them to the UI. On window close, the shell stops the engine; in-memory jobs are discarded.
- Server: the engine runs as a service; TLS certificate per decision D-9; sessions expire after the configured idle time.
- The UI never touches files directly in server mode; uploads go through the API.

## 5. Engine changes to `deid/`

| Change | Detail | Requirement |
|---|---|---|
| `tokenize` mode | New transformer mode: names, IDs, contact details, addresses, facility names become vault tokens; dates to year; age over 89 to `90+` with year withheld; ZIP to 3 digits or 000 | R4.2, SEC-5 |
| Remove `surrogate` from product | Keep code for research use behind a build flag, excluded from installers | R4.2 |
| Gate `BLOCK` state | Add BLOCK with reasons: `unsupported_content`, `scanned_page`, `detector_error`, `timeout` | R4.5 |
| Unit-aware processing | `process_document(doc: CanonicalDocument) -> DocumentResult` iterating units, keeping locators | R4.3 |
| Schema rules | Column-level classification for CSV known headers | R3.3 |
| Restricted ZIP list | Replace the 2000 Census list with current Census data before release; keep source and date in `taxonomy.py` | SEC-6 |
| Integrity check | Extend the OpenMed SHA-256 manifest check to GLiNER2-PII and spaCy | SEC-2 |

## 6. Data model

```python
# Implemented in contracts/document.py and contracts/findings.py (field names are binding)
@dataclass
class Locator:
    kind: Literal["text", "page_block", "docx_part", "csv_cell", "metadata"]
    page: int | None = None          # PDF, 1-based
    bbox: tuple[float, float, float, float] | None = None   # PDF block coordinates
    part: str | None = None          # DOCX: "body", "header1", "footer1", "comments", "tracked_insert", "core_props"
    paragraph: int | None = None
    table: int | None = None
    row: int | None = None
    col: int | None = None           # CSV or DOCX table
    field: str | None = None         # metadata field name

@dataclass
class ContentUnit:
    unit_id: str                     # stable within the job
    text: str
    locator: Locator
    hidden: bool                     # True for metadata, comments, tracked changes, annotations
    column_category: str | None = None   # whole unit is one identifier of this category: a CSV cell in a
                                         # known column (R3.3), an author name, a properties date, a link target

@dataclass
class CanonicalDocument:
    job_id: str
    source_type: Literal["txt", "csv", "docx", "pdf"]
    sha256: str                      # of the original bytes
    units: list[ContentUnit]
    unsupported: list[str]           # human-readable descriptions, no content
    warnings: list[str]

@dataclass
class Finding:
    finding_id: str
    unit_id: str
    start: int
    end: int                         # offsets within unit.text
    category: str                    # canonical type, e.g. PATIENT, MRN
    safe_harbor_ref: str | None      # "A".."R"
    score: float
    detectors: list[str]
    status: Literal["auto", "review", "removed_by_user", "kept_by_user", "added_by_user"]
    replacement: str                 # token, generalized value or tag
```

**Job states:** `DRAFT -> DETECTED -> NEEDS_REVIEW -> APPROVED -> EXPORTED`, any state `-> BLOCKED`. UI wording in section 7.3. When the re-scan of a download finds something (R5.4), an `APPROVED` or `EXPORTED` job returns to `NEEDS_REVIEW` with gate `REVIEW` and the reason `export_rescan`; it can be approved again only after the reviewer removes, keeps or adds an item and the gate is `PASS`.

## 7. User experience

### 7.1 Screens

1. **Home:** drop zone, recent jobs list (file type, time, state; no file names in server mode lists visible to other users).
2. **Review:** top bar (file name on this machine only, policy label, gate badge); left pane original; right pane redacted; legend; report panel below; actions Remove, Keep, Add, Approve, Download for AI, Copy.
3. **Restore names:** paste box, Restore button, result pane, Save or Copy.
4. **Help:** HIPAA methodology page (R8.1), support.
5. **Settings (Administrator only):** retention, accounts (server), updates.

### 7.2 Category colours

Name, Date, ID number, Place, Contact (phone, fax, email, URL, IP), Needs review (warning colour). Each has a text label; colours come from a single theme file.

### 7.3 Wording rules

| Internal | Physician sees |
|---|---|
| REVIEW | Needs your check |
| PASS | Ready to share |
| BLOCK | Can't be shared yet |
| span, finding | item |
| confidence 0.21 | (report only) "Low confidence" |
| detector error | "Something went wrong while checking this file. Please try again or contact support." |

Every error message says what to do next. No technical terms on physician screens.

### 7.4 AI-service reminder (shown before first export each session)

"Use your practice's AI service covered by a Business Associate Agreement, such as ChatGPT for Clinicians or Claude for Healthcare on a HIPAA-enabled plan. Do not use a personal account. Refer to patients only by their codes, for example [PATIENT-7K3Q9F]."

## 8. Report schema

```json
{
  "schema_version": "1.0",
  "variant": "summary | detailed",
  "document": {"source_type": "docx", "units": 42, "hidden_units": 3, "processed_at": "ISO-8601",
               "engine_version": "x.y.z",
               "models": [{"name": "gliner2-privacy-filter-PII-multi", "revision": "<commit>", "sha256": "<hash>"}],
               "policy": "Safe Harbor candidate"},
  "identified": [{"safe_harbor_ref": "A", "category": "PATIENT", "count": 3,
                  "action": "tokenized | generalized | tagged | kept_permitted", "detectors": ["gliner2", "rules"]}],
  "accuracy": {
    "benchmark": {"dataset": "synthetic, 40 notes, 510 identifiers", "strict_recall": 0.973, "precision": 0.940,
                  "per_category": {"PATIENT": 0.0}, "source_file": "benchmark/x.y.z.json"},
    "confidence": {"threshold": 0.30, "low_confidence_count": 1},
    "verification": {"status": "PASS | REVIEW | BLOCK", "reasons": {"near_miss": 1}},
    "reviewer": {"added": 0, "removed": 0, "kept": 0, "agreement": 1.0}
  },
  "hipaa_checks": [{"ref": "A", "name": "Names", "state": "found_removed | none_detected | not_checkable_in_text", "count": 3}],
  "rules_applied": ["dates_to_year", "age_over_89", "zip3_restricted_000"],
  "release": {"gate": "PASS", "reviewer": "<user id>", "approved_at": "ISO-8601", "attestation": true},
  "detailed_only": {"findings": [{"finding_id": "...", "category": "PATIENT", "original": "<PHI>", "replacement": "[PATIENT-7K3Q9F]", "locator": {}}]}
}
```

- Numbers in `benchmark` are read from the shipped benchmark file; never hard-coded.
- `detailed_only` is omitted from the summary variant; a test must assert the summary contains no seeded identifier.

## 9. Vault and tokens

### 9.1 Token format

`[<CATEGORY>-<6 chars>]`, chars from Crockford Base32 (no I, L, O, U), generated with `secrets.choice`. Example: `[PATIENT-7K3Q9F]`, `[MRN-X2P8DM]`. Collisions are checked against the vault before issue. Categories with tokens: PATIENT, PERSON, DOCTOR, MRN, HEALTH_PLAN, ACCOUNT, LICENSE, SSN, PHONE, FAX, EMAIL, URL, IP, DEVICE, VEHICLE, STREET, CITY, LOCATION, HOSPITAL, ORGANIZATION, ID, USERNAME, BIOMETRIC. Dates, ages and ZIP codes are generalized, never tokenized.

### 9.2 Consistency

Lookup key = `(category, normalized_value)`; normalization: Unicode NFC, casefold, collapse whitespace, strip surrounding punctuation; for IDs and phone numbers, digits only. If the key exists, reuse the token; otherwise issue a new one. Name variants within one document are linked to the full name before lookup (`deid/names.py`): "Johnson, Mary", "Ms. Johnson" and "Mary" after "Patient: Mary Johnson" all use the key of "Mary Johnson", so the AI sees one person and Restore names returns the full name. A part shared by two full names (two Johnsons) is still replaced but linked to neither; a doctor is never linked to a patient or relative; a part that is also a common word ("May", "Will") becomes a review item. Capitalized mentions of a known name part that no detector reported are added as findings with the detector `propagation`. Across documents, the same full name gets the same token (two patients with the same full name share one token; see D-17).

### 9.3 Schema (SQLCipher)

```sql
CREATE TABLE documents (
  doc_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, source_type TEXT NOT NULL,
  original BLOB NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE TABLE tokens (
  token TEXT PRIMARY KEY, category TEXT NOT NULL, norm_key TEXT NOT NULL,
  value TEXT NOT NULL, created_at TEXT NOT NULL, last_used_at TEXT NOT NULL,
  UNIQUE (category, norm_key)
);
CREATE TABLE token_documents (token TEXT NOT NULL, doc_id TEXT NOT NULL, PRIMARY KEY (token, doc_id));
CREATE TABLE decisions (
  doc_id TEXT NOT NULL, finding_id TEXT NOT NULL, status TEXT NOT NULL,
  reviewer TEXT NOT NULL, decided_at TEXT NOT NULL
);
```

### 9.4 Keys

- Vault key: 256-bit random, stored in the OS key store via the `keyring` library (Windows Credential Manager, macOS Keychain); never written to disk in plaintext.
- App PIN (desktop): verified with Argon2id before the vault opens; five failed attempts lock for 5 minutes.
- Recovery key: the vault key wrapped by a recovery passphrase shown once at setup.

## 10. Local API (engine)

All endpoints are under `/v1`, JSON unless noted, and require `Authorization: Bearer <token>` (desktop) or a session cookie (server). Responses never include PHI except where marked PHI.

| Method and path | Request | Response |
|---|---|---|
| `GET /v1/health` | none | `{status, engine_version, contract_version, models_verified}` |
| `POST /v1/jobs` | multipart file | `{job_id, state}`; 423 if the vault is not set up or not unlocked |
| `GET /v1/jobs/{id}` | none | `{state, gate, source_type, unit_count, unsupported[], warnings[]}` |
| `GET /v1/jobs/{id}/view` | none | PHI: `{units:[{unit_id, locator, hidden, original, redacted, highlights_original[], highlights_redacted[]}]}` |
| `POST /v1/jobs/{id}/findings/{fid}` | `{action: "remove" or "keep"}` | updated finding, gate |
| `POST /v1/jobs/{id}/findings` | `{unit_id, start, end, category}` | new finding, gate |
| `POST /v1/jobs/{id}/approve` | `{attestation: true}` | `{state: "APPROVED"}` or 409 with reasons |
| `POST /v1/jobs/{id}/export` | `{format: "md", "txt" or "csv", header: bool}` (header with md and txt only) | file bytes, `Content-Disposition` neutral name; 409 if re-scan fails, and the job returns to review |
| `GET /v1/jobs/{id}/report?variant=summary` | none | report JSON; `variant=detailed` is PHI |
| `GET /v1/jobs/{id}/report.pdf` | none | summary PDF, neutral name `report_YYYY-MM-DD_NNNN.pdf` |
| `POST /v1/restore` | `{text}` plus PIN or role | PHI: `{text, restored: n, unknown_tokens: [..]}` |
| `DELETE /v1/jobs/{id}` | none | 204 |
| `GET /v1/vault` | none | `{state: "not_set_up", "locked" or "unlocked", retention_days}` |
| `POST /v1/vault/setup` | `{pin, retention_days}` (no default period) | 201 `{recovery_passphrase, vault}`; the passphrase is returned once |
| `POST /v1/vault/unlock` | `{pin}` | vault status; 403 wrong PIN; 423 after five wrong PINs, with `retry_after_seconds` |
| `POST /v1/vault/lock` | none | vault status |
| `POST /v1/vault/pin` | `{current_pin, new_pin}` | vault status |
| `POST /v1/vault/recover` | `{recovery_passphrase, new_pin}` | vault status; 403 if the passphrase does not open the vault |
| `PUT /v1/vault/retention` | `{retention_days}` | vault status |
| `POST /v1/vault/patients/delete` | `{token, pin}` (patient code in the body, never in the URL) | counts `{documents, tokens, decisions}` |

Every call writes one audit event (allow-listed fields only). A PIN, a recovery passphrase or a patient code is never logged, cached or echoed in an error. The `/v1/vault` paths are for desktop mode; server mode uses roles in place of the PIN [D-2].

## 11. Security and HIPAA controls

| ID | Control | Implementation | Reference |
|---|---|---|---|
| SEC-1 | No PHI egress | No network clients in engine except update check; CI test fails if a network library is imported outside `engine/updates.py` | Design invariant |
| SEC-2 | Model integrity | SHA-256 manifest per model; refuse load on mismatch | 164.312(c)(1) |
| SEC-3 | PHI-free audit | Allow-list in `deid/audit.py`; test with seeded identifiers | 164.312(b) |
| SEC-4 | Encryption at rest | SQLCipher vault; key in OS key store; full-disk encryption required | 164.312(a)(2)(iv), 164.402 |
| SEC-5 | Random tokens | `secrets` generator; no derivation from values | 164.514(c)(1) |
| SEC-6 | Safe Harbor rules | Year-only dates, 90+, ZIP3 with current restricted list | 164.514(b)(2)(i) |
| SEC-7 | Automatic logoff | Desktop: idle timeout clears open job; server: session timeout | 164.312(a)(2)(iii) |
| SEC-8 | Unique users and MFA | Server mode accounts [D-2] | 164.312(a)(2)(i), 164.312(d) |
| SEC-9 | Transmission | Desktop loopback only; server TLS 1.2+ | 164.312(e)(1) |
| SEC-10 | Fail closed | BLOCK on unsupported content, scanned pages, errors, timeouts | Design invariant |
| SEC-11 | Neutral export names and re-scan | R5.3, R5.4 | Design invariant |
| SEC-12 | No content in support files | R9.3 | 160.103 (limits our PHI access) |

## 12. Milestones and acceptance tests

**M0 Contracts** (done in the workstream-structure pull request): `contracts/` package, report schema, API definition, contract and integration test harness. Later contract changes follow `contracts/README.md`.

| Milestone | Owner | Delivers | Acceptance (all automated unless noted) |
|---|---|---|---|
| **M1 Engine service** | Dev 3 (`app/engine`), Dev 1 (`tokenize`, BLOCK, `PrivacyEngine`) | FastAPI app, jobs in memory, audit, `tokenize` mode, BLOCK state, in-memory `TokenVault` | API tests for every endpoint in `openapi.yaml`; existing tests pass; tokens never equal for different values and always equal for the same normalized value; no PHI in audit (seeded test); integration tests use the real `PrivacyEngine` |
| **M2 Document adapters** | Dev 2 (`documents/`) | Adapters for TXT, CSV, DOCX, PDF; inventory; scanned-page block; export writers; fixture generator | Generated fixtures with identifiers in body, tables, headers, footers, comments, tracked changes, metadata, PDF annotations: every seeded identifier appears in the adapter output and is detected; scanned page fixture returns BLOCK; integration tests use the real adapters |
| **M3 Vault** | Dev 1 (`deid/vault`) | SQLCipher store, keyring key, PIN, recovery key, retention job, Restore names | Vault file unreadable without key; restore round-trips all tokens; expired rows deleted; tokens random (statistical test on 10,000 issues) |
| **M4 Review UI and report** | Dev 3 (`app/ui`), Dev 1 (report data) | React UI screens 1-4; report on screen; summary PDF/HTML; exports | Playwright: drop fixture, resolve yellow item, approve, download; export name neutral; summary report validates against the schema and contains no seeded identifier; manual: physician completes flow on a synthetic file unaided |
| **M5 Packaging** | Dev 3 (`app/desktop`, `app/packaging`) | Tauri desktop app with sidecar; server service; CI builds for Windows and macOS; signed-update channel; ONNX trial (with Dev 1) | Clean VM install offline on Windows 11 and macOS; network capture during processing shows no outbound traffic; FDE-off refusal works |
| **M6 Validation** | All | Larger synthetic corpus across formats; benchmark file per version; privacy and security review | Benchmark report generated and shipped; authorized real-note validation per decision D-5; review sign-off |

M1 (Dev 1 and Dev 3) and M2 (Dev 2) run in parallel against the contracts; the integration tests are where they meet.

## 13. Test strategy and fixtures

- `tests/fixtures/synthetic/generate.py` builds TXT, CSV, DOCX and PDF fixtures from the synthetic generator in `deid/synth.py`, seeding identifiers in visible and hidden locations, and writes a gold JSON of seeded values and locations.
- Leak tests: for every fixture, assert no gold value appears in exports, summary reports, audit logs or support files.
- Golden tests for Safe Harbor transforms: dates, ages over 89, ZIP3 restricted list.
- Property tests for tokens: format, uniqueness, consistency, non-derivation (token unchanged when value changes in a new vault).
- UI tests with Playwright against the engine running in desktop mode.

## 14. Packaging and distribution

- Engine frozen with PyInstaller (or Nuitka if size requires) into a single directory per platform; Tauri `externalBin` with target-triple names (`engine-x86_64-pc-windows-msvc.exe`, `engine-aarch64-apple-darwin`, `engine-x86_64-apple-darwin`).
- macOS builds only on macOS CI runners; Windows builds on Windows runners.
- Code signing and notarization when certificates exist [D-4]; unsigned test builds until then.
- Installer size target: measure in M5; evaluate ONNX Runtime to drop PyTorch if the installer exceeds the agreed limit.

## 15. Known limitations (phase 1)

- Accuracy measured on synthetic notes only (97.3% strict recall, 40 notes, 510 identifiers, engine v1.1.0); real-world accuracy unknown until M6.
- Contextual identifiers (rare diagnoses, occupations, unique events) are not detected; reviewer attestation covers them.
- Name variants are linked within a document only when they match a full name found in it; a bare surname shared by two people gets its own token. Two different patients with the same full name share a token across documents (D-17).
- No OCR: scanned pages block release.

## 16. Glossary

- **Safe Harbor candidate:** output that passed automated checks under the Safe Harbor rules but has not yet been approved by a named reviewer.
- **Token:** random code that stands in for one identifier, mapped back only through the vault.
- **Vault:** encrypted local database holding originals and token mappings.
- **Gate:** the automated release decision: PASS, REVIEW or BLOCK.
- **Unit:** one piece of text from a document (paragraph, cell, header, metadata field) with its location.
