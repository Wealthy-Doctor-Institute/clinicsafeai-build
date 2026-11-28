# CLAUDE.md: ClinicSafeAI PHI de-identification app

Read this file first in every coding session. It holds the rules that every change must respect. The full specification is `docs/design/PHASE1_SPEC.md`; references are in `docs/design/REFERENCES.md`; open decisions are in `docs/design/DECISIONS.md`; project inputs are in `docs/context/`.

## What we are building

A locally installed Windows and macOS application that lets non-technical physicians de-identify clinical documents (TXT, Word, Excel, CSV, PDF, or pasted text; images later) before using an AI assistant. One engine, two modes:

- **Desktop mode:** an app window of its own (pywebview with the system web view, D-35; replaces the planned Tauri 2 shell), Python engine bound to 127.0.0.1, single physician, works offline.
- **Clinic-server mode:** same engine as a background service on the clinic network, browser access, TLS, individual sign-in with MFA, roles.

The physician drops a file, sees the original with identifiers highlighted (left) and the redacted text (right), reviews yellow items, approves with an attestation, downloads an AI-ready file of the same type (.txt, .docx, .pdf, .xlsx or .csv; .md as an option), and later pastes the AI answer back to restore real names from an encrypted local vault.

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
7. **Fail closed.** Unsupported content, image-only pages that cannot be read with text recognition, detector errors or timeouts, verification findings or unreviewed items block release. Pictures with no readable text are never in a text download and are painted over in a page download (D-32). The gate never returns "ready" by default.
8. **No compliance claims in the product.** Never label output "HIPAA compliant" or "de-identified". Use "Safe Harbor candidate" until the gate passes and a named reviewer attests.
9. **Downloads use neutral file names** (`deidentified_YYYY-MM-DD_NNNN.<ext>`, the same type as the source by default), never derived from the original name, and are re-scanned as written; saving is blocked on any finding. Text the reviewer explicitly kept is not a finding where it appears whole (D-25); a `.docx` or `.pdf` download is a new file built from the redacted text, never a copy of the source.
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
DEID_MODELS_DIR=models python -m app.engine --ui    # engine service plus the review screen in this computer's browser; the screen sets up or unlocks the vault
DEID_MODELS_DIR=models python -m app.engine         # engine service only (desktop shell): one start-up line with port and token; vault starts locked
DEID_MODELS_DIR=models python -m app.engine setup   # optional: set up the vault from the terminal instead of the screen
DEID_MODELS_DIR=models python scripts/benchmark_file.py   # rewrite benchmark/<version>.json, which the report reads
cd app/ui && npm ci && npm test && npm run build && npm run e2e   # review screen: unit tests, build, end-to-end flow and every file type
python -m app.launcher                                    # the app window (pywebview; --browser: Tk window and the browser); uses models/ at the repository root
DEID_MODELS_DIR=models python benchmark/compare_baseline.py --n 40 --out benchmark/compare_baseline.json   # held-out sets and the Presidio baseline (D-36)
python scripts/build_launcher.py --models models --zip    # built app for this system (needs requirements-build.txt); see app/launcher/README.md
python scripts/build_installer.py                         # after build_launcher.py --models models: Setup.exe (Inno Setup 6) or .dmg in dist/installer/ (D-34)
DEID_DEV_UNVERIFIED_MODELS=0 DEID_MODELS_DIR=models python -m pytest -q -m models tests/test_release_gate.py   # accuracy release gate (D-39)
git tag v1.3.0 && git push origin v1.3.0                  # release: both installers, tested, on a draft GitHub release (D-39)
# Text in pictures and scanned pages needs Tesseract 5 (Windows: choco install tesseract or the UB Mannheim installer; macOS: brew install tesseract; Linux: apt install tesseract-ocr). Built apps carry their own: build_launcher.py --tesseract "C:/Program Files/Tesseract-OCR" (Windows) or --tesseract "$(brew --prefix)" (macOS, D-40)
```

The clinic installers (one file per system, D-34) are built by `.github/workflows/installers.yml`; physician guide `docs/install/INSTALL.md`. The app window is `app/launcher/native.py` (D-35), in place of the Tauri shell planned for M5.

## Current state (2026-11-27)

- `deid/` v1.1.0: 7-stage pipeline, release gate, OpenMed verifier, PHI-free audit, model integrity check.
- M1 engine side (in progress): `deid/engine.py` `ClinicPrivacyEngine` implements `contracts.PrivacyEngine`; `tokenize` mode with random vault tokens; in-memory `TokenVault` in `deid/vault/`; BLOCK gate state; `surrogate` mode only with `DEID_RESEARCH_BUILD=1`; remote `ahds` engine removed. `deid/models.py` verifies every model (GLiNER2, OpenMed, NVIDIA, spaCy) against `MANIFEST.json` in `DEID_MODELS_DIR` before load, loads from local directories only and sets the offline flags on import; outside tests, the engine refuses to start without a manifest (tests set `DEID_DEV_UNVERIFIED_MODELS=1` in `tests/conftest.py`). Audit has `file_type`, `engine_version` and `models` fields; `cli deidentify` writes neutral file names and a filtered audit file. 
- M1 engine service: `app/engine` serves every route of `contracts/api/openapi.yaml` on Starlette, bound to 127.0.0.1 with a per-launch token, in-memory jobs and one PHI-free audit event per call. Not yet available: report data (M4), restore PIN (M3), server mode (M5).
- `contracts/` v0.2.0: shared types, protocols, report schema, API definition. Implemented: vault endpoints (`deid/vault/access.py` `DesktopVault`, routes in `app/engine`), `report` and `report.pdf`, the `export_rescan` path back to review, the export header line. `column_category` is honoured for any unit by the engine; `documents/` sets it for CSV columns only so far.
- M3 vault (done for desktop): `deid/vault/store.py` `SqlCipherVault`, `keys.py` `VaultKeys` (256-bit key in the OS key store through `keyring`, Argon2id PIN with a five-attempt, five-minute lock, recovery passphrase), `retention.py`, and `access.py` `DesktopVault` (contract `VaultAccess` and `TokenVault`; starts locked; setup, unlock, lock, PIN, recovery, retention, per-patient deletion). `app/engine` serves the `/v1/vault` routes; the review screen sets up and unlocks the vault. Not yet: lock after idle time, originals written to the vault.
- Tooling: `pyproject.toml` (Python 3.12, ruff, pytest markers), `model_pins.json` (single source for model revisions), `.github/workflows/tests.yml` (lint and tests on Windows and macOS), repository guard tests in `tests/integration/test_repo_guards.py` (import boundaries, SEC-1 network libraries, pinned requirements).
- M2 documents side (in progress): `documents/` has `TxtAdapter`, `CsvAdapter` (known-header column categories) and `DocxAdapter` (standard library only; body, tables, headers, footers, footnotes, text boxes visible; comments, text removed by tracked changes, properties, author names, field codes, links and other XML parts as hidden units; embedded objects, macros and unknown parts listed as unsupported), `PdfAdapter` (pdfminer.six; text blocks per page with position, form field values visible; notes, links, properties, bookmarks and XMP hidden; a page with pictures or shapes but no text, such as a scan, is unsupported; a scan with a text layer is read with a warning; attached files, scripts and password-protected files are unsupported), `inventory.py`, and `export.py` (`DocumentWriter` for .md, .txt, .csv; `neutral_name()`; hidden units are not exported). Fixtures are generated in memory by `tests/fixtures/synthetic/generate.py`. `app/engine` `default_registry()` registers the four adapters and the writer, and download names come from `neutral_name()`.
- Names (D-16, spec 9.2): `deid/names.py` links name variants in a document to the full name (one token per person) and replaces later mentions no detector reported; rules added for accented names, relatives after family words, employers, territories; benchmark adds "Leaks visible in output". Rules + GLiNER2 with the OpenMed second check: 100% strict recall and 94.8% precision on the 40-note set (510 identifiers, seed 7), 100% on seeds 11 and 23 (D-23: relatives' lower-case first names after a family word, generational suffixes, scoring without titles and credentials); these sets come from one generator, so real-note validation (G4) is still needed.
- M4 (done for desktop in the browser): `deid/report.py` (report data; benchmark numbers from `benchmark/<version>.json`), `app/engine/report_pdf.py` (summary PDF), and `app/ui` (React 19, Vite 6): set up, unlock and recovery, Files, Review (two panes, review items, add missed text, report, approve, download with optional header line, copy), Restore names, Settings (PIN, retention, delete a patient), How it works. End-to-end tests `app/ui/e2e/flow.mjs` (every screen feature) and `formats.mjs` (the nine synthetic fixtures and a synthetic referral letter with a full address), with rules only and with the models. Not yet: the Tauri desktop shell and installer (M5), the report as HTML.
- Found with the models in end-to-end testing and fixed (D-18, D-19, D-21): CSV header labels were replaced; the download re-scan stopped correctly reviewed files over a kept year, the three-digit ZIP, a state code or a field label; GLiNER2 replaced clinical abbreviations (HPI, CBC). D-25 (2026-11-24) replaced D-22: the reviewer's Keep is final, and the download is the same type as the file (`.docx` and `.pdf` built from the redacted text and read back for the re-scan).
- 490 Python tests, 5 screen unit tests and both end-to-end suites passing (rules only and with the models); the desktop workflow builds and self-tests the app on Windows and macOS (real key store, SQLCipher, verified models, launcher window).
- Review screen design (2026-11-14): Public Sans for the interface and Source Serif 4 for document text, bundled with the app (`@fontsource`, OFL); Files screen with the four steps; progress steps on the review screen; How it works lists the 18 identifiers. Demo: `docs/demo/DEMO_RUNBOOK.md`, `scripts/make_demo_files.py`.
- One-click launcher and disk check (2026-11-14): `app/engine/disk.py` refuses to start unless BitLocker (Windows, no administrator rights needed) or FileVault (macOS) is on (R1.6); `app/engine/desktop.py` is the one start-up path (disk, key store, screen files, models verified and warmed up); `app/launcher` (Tk window, headless mode, `--self-test`) built with PyInstaller (`app/launcher/clinicsafeai.spec`, unsigned, models kept as a checked folder next to the app). `.github/workflows/desktop.yml` runs the key store, the browser tests and the built app on Windows and macOS.
- Pictures, scanned pages and more file types (2026-11-21, D-32, contract 0.3.0): `documents/ocr.py` (Tesseract through standard input and output), `pages.py` (PDFium page pictures), `page_writer.py` (PDF and PNG page downloads, read back with OCR), `image_adapter.py` (PNG, JPEG, TIFF), `xlsx_adapter.py`, `json_adapter.py`; Markdown is read as text; Word pictures and PDF pictures are read. The review screen marks a clicked word, can replace it everywhere, takes a mark back, and shows the pages with covered areas. End-to-end: `app/ui/e2e/marking.mjs`; `formats.mjs` covers 18 files.
- Same-type downloads and file restore (2026-11-21, D-33, contract 0.4.0): every file is offered first as its own type (`FORMATS_BY_KIND` in `app/engine/registry.py`; `documents/docx_writer.py`, `json_writer.py`, JPEG and TIFF in `page_writer.py`); `POST /v1/restore/file` returns the same type with the names put back (`documents/restore.py`). End-to-end: `marking.mjs` restores a downloaded file.
- Desktop app and workspace (2026-11-25, contract 0.4.0, D-35 to D-38): the app opens in its own window (`app/launcher/native.py`, pywebview: WebView2 or WKWebView; the Tk launcher and browser are the fallback, `--browser`); left sidebar with New file (add a file or paste text), History (`app/engine/workspace.py`, metadata only, checked against `contracts.validate_history_record`), Restore names, Test lab (`app/engine/testlab.py`, synthetic notes, in-memory vault per run), Settings (workstation preferences: language English or Simplified Chinese for the shell and the new screens, default download format, clipboard reminder, history retention, density) and How it works; Ctrl+1 to Ctrl+6. Excel files (`documents/xlsx_adapter.py`, `XlsxWriter`). Held-out benchmark (`deid/synth_holdout.py`) and seven rules it found: 100% strict recall on the reference set and both held-out sets with the models; `benchmark/compare_baseline.py` compares a rules + Presidio + spaCy-small baseline (84.8% to 86.9%). 606 Python tests (plus the release gate with the models), 8 screen unit tests and both end-to-end suites (rules only and with the models) pass.
- Release 1.2.0 (2026-11-25, D-39): `installers.yml` builds both installers only after lint, all tests, the accuracy release gate with the verified models, a clean install, the installed app's self-test, its window and every file type end to end with the models; the draft release holds both installers, `SHA256SUMS.txt`, `INSTALL.md` and `docs/release/v1.2.0.md`. GitHub Actions for the organization is blocked by billing until an owner fixes it.
- One build (2026-11-27, D-40, contract 0.5.0, engine 1.3.0): the document line (D-26 to D-33, `feat/mvp-desktop-complete`) and the desktop line (D-34 to D-39) are merged on `feat/unified-1.3.0`. Document reading, downloads and the re-scan follow the document line (`app/engine/registry.py` kinds and source types, `PageWriter`, `FileRestorer`); the app window, workspace, held-out benchmark, release gate and installers follow the desktop line. `rescan_export(data, result=None, table=None)` is the one re-scan signature; Keep stays final (D-25). `documents/pdf_text_writer.py` gives a typed PDF a PDF download where text recognition is missing; PDFs with pictures stay refused there. Preferences default to `same` (the file's own type). Built apps carry Tesseract (Windows: copied next to the program; macOS: collected by PyInstaller from Homebrew), and the Mac app is signed again (ad-hoc) after the models go inside it. The three workflows install Tesseract, so the picture and scan tests run on the build machines. Saving in the app window: pywebview's own page functions need `eval`, which the screen's content security policy refuses, so `app/launcher/native.py` defines the page's save function itself (`BRIDGE_SCRIPT`) and answers with an event (`app/ui/src/desktop.ts`); `--self-test-window` checks that round trip in the real window and, in the build workflow, takes a synthetic note from set-up to a download saved on disk inside the window (`app/launcher/window_check.py`; run so far with a Qt web view on Linux, rules only and with the models; WebView2 and WKWebView run in the workflows). A cancelled save is reported as not saved; Copy falls back to the older copy command (`app/ui/src/clipboard.ts`). `benchmark/1.3.0.json`: 100% strict recall, 94.6% precision on the reference set. Tests: 802 Python tests (plus the release gate with the models), 15 screen unit tests, end-to-end `flow`, `marking`, `formats` (20 files) and `claims`. Not yet run anywhere: the workflows themselves (GitHub Actions billing), so the Windows and macOS installers are still unbuilt and the macOS text-recognition bundling is untried.
- `streamlit_app.py`, `Dockerfile` and `infra/` (Azure) belong to the earlier cloud prototype, kept pending decision D-6; they are not part of phase 1.
