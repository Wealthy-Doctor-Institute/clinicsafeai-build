# CLAUDE.md: ClinicSafeAI PHI de-identification app

Read this file first in every coding session. It holds the rules that every change must respect. The full specification is `docs/design/PHASE1_SPEC.md`; references are in `docs/design/REFERENCES.md`; open decisions are in `docs/design/DECISIONS.md`; project inputs are in `docs/context/`.

## What we are building

A locally installed Windows and macOS application that lets non-technical physicians de-identify clinical documents (TXT, Word, CSV, PDF; images later) before using an AI assistant. One engine, two modes:

- **Desktop mode:** Tauri 2 window, Python engine as a sidecar bound to 127.0.0.1, single physician, works offline.
- **Clinic-server mode:** same engine as a background service on the clinic network, browser access, TLS, individual sign-in with MFA, roles.

The physician drops a file, sees the original with identifiers highlighted (left) and the redacted text (right), reviews yellow items, approves with an attestation, downloads an AI-ready file (.md, .txt or .csv), and later pastes the AI answer back to restore real names from an encrypted local vault.

The existing `deid/` package (v1.1.0) is the engine core. Reuse it; do not rewrite detection.

## Repository map and ownership

| Folder | Workstream | Contents |
|---|---|---|
| `contracts/` | Shared | Data types, protocols, report schema, API definition. Changes need all three owners (`contracts/README.md`) |
| `deid/` | Dev 1: privacy engine | Detection, transforms, verification, gate, audit, vault, report data |
| `documents/` | Dev 2: document processing | Format adapters, hidden-content inventory, export writers |
| `app/` | Dev 3: UI and workflow | Engine service, review UI, desktop shell, packaging |
| `tests/contracts/`, `tests/integration/` | Shared | Contract tests and cross-workstream tests |

Each workstream folder has its own `CLAUDE.md` with folder-specific rules. Workstream folders never import each other; only `app/engine` wires them together, through `contracts/interfaces.py`. Details: `docs/design/WORKSTREAMS.md`. Which function in which file handles each step, and how files depend on each other: `docs/design/DATAFLOW.md` (update it when a planned name changes).

## Non-negotiable invariants (HIPAA and safety)

Every pull request must keep all of these true. If a task seems to require breaking one, stop and ask.

1. **No PHI leaves the machine** except the approved, tokenized download or clipboard copy that the physician explicitly triggers. No telemetry, analytics, crash upload or network call may carry document content, file names, detected values or tokens-to-value mappings.
2. **No outbound network during processing.** Models are bundled and loaded from disk; set HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1, OPENMED_OFFLINE=1. Model files are SHA-256 verified before load; refuse to load on mismatch or missing manifest.
3. **Logs and audit records never contain PHI.** Allow-listed fields only: user, time, action, file type, counts by category, gate result, engine and model versions, error codes. Never raw text, file names, tokens or values. Add a test whenever a new log field is introduced.
4. **PHI at rest only in the encrypted vault.** Originals and the token lookup table live in a SQLCipher database whose key is held by the OS key store (Windows DPAPI, macOS Keychain). No plaintext PHI in temp files, caches, OCR output or crash dumps. Refuse to start if full-disk encryption (BitLocker or FileVault) is off.
5. **Tokens are random.** Generate re-identification tokens with a cryptographically secure random generator (`secrets`). Never derive a token from the identifier (no hashes, no HMAC, no encryption of the value): 45 CFR 164.514(c)(1). Consistency across documents comes from looking the identifier up in the vault.
6. **Safe Harbor transforms are fixed:** all 18 identifier categories replaced; dates reduced to year; year withheld when an age over 89 appears; ZIP reduced to 3 digits, or 000 for restricted areas. Date shifting is never used in Safe Harbor output.
7. **Fail closed.** Unsupported content, image-only PDF pages, detector errors or timeouts, verification findings or unreviewed items block release. The gate never returns "ready" by default.
8. **No compliance claims in the product.** Never label output "HIPAA compliant" or "de-identified". Use "Safe Harbor candidate" until the gate passes and a named reviewer attests.
9. **Downloads use neutral file names** (`deidentified_YYYY-MM-DD_NNNN.md`), never derived from the original name, and are re-scanned as written; saving is blocked on any finding.
10. **Server mode is never exposed without authentication.** Desktop mode binds only to 127.0.0.1 with a per-launch token.

## Engineering conventions

- Python 3.12 for the engine; TypeScript + React for the UI; Rust only for the Tauri shell.
- Keep the engine importable and testable without the UI. The UI talks to the engine only through the local HTTP API defined in the spec.
- Synthetic data only, in code, tests, fixtures, screenshots and issues. Never paste real patient data anywhere, including prompts to AI tools.
- `.claude/settings.json` denies Claude Code's file tools access to `real_data/`, `exports/`, vault and database files, `.env` files and keys. These rules do not restrict shell commands, so never place real data inside the repository tree, and never use shell commands to read such files.
- Pull requests follow `.github/pull_request_template.md`.
- Every requirement in the spec has an ID (for example `R2.3`, `SEC-4`). Reference the ID in commit messages and test names.
- Write the test first for any change to detection, transformation, gate, vault or export.
- Pin every dependency version and every model revision; record them in the report and the audit record.
- Professional, plain wording in UI text: no technical terms on physician screens (see spec section 7).

## Commands

```bash
uv venv --python 3.12 .venv && source .venv/bin/activate   # Python 3.12 is required (pyproject.toml)
pip install -r requirements-dev.txt      # engine dependencies, test tools, spaCy model (uv: uv pip install -r ...)
python -m ruff check .                   # lint
python -m pytest -q                      # all tests (rules engine only, no model download)
python -m pytest -q tests/contracts tests/integration   # shared contract and integration tests
python scripts/fetch_models.py --out models                        # pinned models plus MANIFEST.json (needs network, once)
DEID_MODELS_DIR=models python -m deid.cli evaluate --n 40          # synthetic benchmark (needs models)
```

```bash
DEID_MODELS_DIR=models python -m app.engine setup   # once: encrypted vault, PIN, retention period, recovery passphrase
DEID_MODELS_DIR=models python -m app.engine         # engine service, desktop mode: asks for the PIN, prints one start-up line with port and token
DEID_MODELS_DIR=models python -m app.engine --ui    # same, and serves the review screen (app/ui/dist) to this computer's browser
cd app/ui && npm ci && npm test && npm run build && npm run e2e   # review screen: unit tests, build, end-to-end flow
```

Commands for the desktop build are added when that part is built (spec section 12).

## Current state (2026-11-13)

- `deid/` v1.1.0: 7-stage pipeline, release gate, OpenMed verifier, PHI-free audit, model integrity check.
- M1 engine side (in progress): `deid/engine.py` `ClinicPrivacyEngine` implements `contracts.PrivacyEngine`; `tokenize` mode with random vault tokens; in-memory `TokenVault` in `deid/vault/`; BLOCK gate state; `surrogate` mode only with `DEID_RESEARCH_BUILD=1`; remote `ahds` engine removed. `deid/models.py` verifies every model (GLiNER2, OpenMed, NVIDIA, spaCy) against `MANIFEST.json` in `DEID_MODELS_DIR` before load, loads from local directories only and sets the offline flags on import; outside tests, the engine refuses to start without a manifest (tests set `DEID_DEV_UNVERIFIED_MODELS=1` in `tests/conftest.py`). Audit has `file_type`, `engine_version` and `models` fields; `cli deidentify` writes neutral file names and a filtered audit file. 
- M1 engine service: `app/engine` serves every route of `contracts/api/openapi.yaml` on Starlette, bound to 127.0.0.1 with a per-launch token, in-memory jobs and one PHI-free audit event per call. Not yet available: report data (M4), restore PIN (M3), server mode (M5).
- `contracts/` v0.2.0: shared types, protocols, report schema, API definition. Version 0.2.0 adds the vault endpoints and `VaultAccess` protocol, `report.pdf`, the `export_rescan` path back to review, the header option on `ExportWriter.write` and the whole-unit meaning of `column_category`; none of these is implemented in `deid/`, `documents/` or `app/` yet. 291 tests passing in total (146 engine and vault, 52 service, 48 documents, 23 contract, 22 integration).
- M3 vault (in progress): `deid/vault/store.py` `SqlCipherVault` (encrypted token table, originals, decisions; `purge()`, `delete_patient()`; retention period required at creation, no default), `keys.py` (`VaultKeys`: 256-bit key in the OS key store through `keyring`, Argon2id PIN with a five-attempt, five-minute lock kept in the key store; recovery passphrase wrapping a copy of the key in `<vault>.recovery`), `retention.py` `purge_if_due()`, and `create_vault()`, `open_vault()`, `recover_vault()`. Wired into `app/engine` through the terminal (`app/engine/launch.py`: `python -m app.engine setup` once, then the PIN at every start; Restore names checks the PIN). The vault endpoints (setup, unlock, PIN, recovery, retention) still need contract v0.2.0 (PR #12).
- Tooling: `pyproject.toml` (Python 3.12, ruff, pytest markers), `model_pins.json` (single source for model revisions), `.github/workflows/tests.yml` (lint and tests on Windows and macOS), repository guard tests in `tests/integration/test_repo_guards.py` (import boundaries, SEC-1 network libraries, pinned requirements).
- M2 documents side (in progress): `documents/` has `TxtAdapter`, `CsvAdapter` (known-header column categories) and `DocxAdapter` (standard library only; body, tables, headers, footers, footnotes, text boxes visible; comments, text removed by tracked changes, properties, author names, field codes, links and other XML parts as hidden units; embedded objects, macros and unknown parts listed as unsupported), `PdfAdapter` (pdfminer.six; text blocks per page with position, form field values visible; notes, links, properties, bookmarks and XMP hidden; a page with pictures or shapes but no text, such as a scan, is unsupported; a scan with a text layer is read with a warning; attached files, scripts and password-protected files are unsupported), `inventory.py`, and `export.py` (`DocumentWriter` for .md, .txt, .csv; `neutral_name()`; hidden units are not exported). Fixtures are generated in memory by `tests/fixtures/synthetic/generate.py`. `app/engine` `default_registry()` registers the four adapters and the writer, and download names come from `neutral_name()`.
- Names (D-16, spec 9.2): `deid/names.py` links name variants in a document to the full name (one token per person) and replaces later mentions no detector reported; rules added for accented names, relatives after family words, employers, territories; benchmark adds "Leaks visible in output". Rules + GLiNER2: 97.8% strict recall on the 40-note set (510 identifiers), 100% on the 531-identifier set.
- M4 review screen (in progress): `app/ui` (React 19, Vite 6): Files, Review, Restore names, How it works; served by `python -m app.engine --ui`; end-to-end flow test `app/ui/e2e/flow.mjs` with `tests/e2e/serve_e2e.py`. Not yet: report data and PDF, vault setup screens (need contract v0.2.0).
- 365 Python tests passing.
- `streamlit_app.py`, `Dockerfile` and `infra/` (Azure) belong to the earlier cloud prototype, kept pending decision D-6; they are not part of phase 1.
