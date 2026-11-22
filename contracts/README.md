# contracts/: shared interfaces and schemas

Owned jointly by all three workstreams. Everything that crosses a workstream boundary is defined here once and imported everywhere else.

| File | Defines | Spec |
|---|---|---|
| `document.py` | `CanonicalDocument`, `ContentUnit`, `Locator` (Dev 2 produces, Dev 1 consumes) | Section 6, R3 |
| `findings.py` | `Finding`, `DocumentResult`, categories, Safe Harbor identifiers (A)-(R), tokenized categories | Sections 6, 9.1 |
| `jobs.py` | `JobState`, `GateState`, allowed transitions, the `export_rescan` gate reason | R4.5, R5.4, section 6 |
| `vault.py` | `VaultState`, `VaultError` and its stable codes | R7, section 9.4 |
| `interfaces.py` | `DocumentAdapter`, `ExportWriter`, `PageWriter` (Dev 2), `PrivacyEngine`, `TokenVault`, `VaultAccess` (Dev 1) | Sections 3-5, 9 |
| `schemas/report.schema.json` | Report JSON (JSON Schema 2020-12), usable from Python and TypeScript | Section 8, R6 |
| `api/openapi.yaml` | Local engine HTTP API between the UI and the engine service | Section 10 |
| `examples/` | Synthetic examples that must validate against the schemas | Tests |

## Rules for changing a contract

1. A contract change gets its own pull request; do not mix it with implementation.
2. Bump `CONTRACT_VERSION` in `__init__.py` (semantic versioning: breaking change = minor bump while below 1.0).
3. Update the schema, the example and `tests/contracts/` in the same pull request.
4. Every workstream owner listed in `.github/CODEOWNERS` approves. For phase 1 one owner holds all three workstream roles.
5. No PHI in examples or tests: synthetic values only.

## Dependencies

Standard library only, so every workstream can import contracts without pulling in models or UI tooling. Schema validation in tests uses `jsonschema` and `PyYAML` (see `requirements-dev.txt`).

## Versions

- **0.4.0** (2026-11-21, decision D-33): downloads in the upload's own type. `ExportWriter.write(source=)` and the formats `docx` and `json`; `ExportWriter.read_back` for them; `PageWriter.formats` adds `jpg` and `tiff`. `TOKEN_PATTERN` (the token a `TokenVault` issues) and the `FileRestorer` protocol. API: the job's `export_formats` (its own type first), the download formats `docx`, `json`, `jpg` and `tiff`, and `POST /restore/file` (a file with the names put back, in the same type).
- **0.3.0** (2026-11-21, decision D-32): source types `xlsx`, `json` and `image`; locator kinds `picture` (text read with OCR) and `xlsx_cell`; `ContentUnit.char_boxes`, `Page` and `CanonicalDocument.pages` for files read page by page; `CoveredArea`; the `PageWriter` protocol (PDF and PNG downloads that keep the look of the page) and `ExportWriter.read_back`; `PrivacyEngine.apply_decision` action `undo` and `rescan_export(table=)`. API: `/jobs/{id}/pages/{page}`, `/jobs/{id}/areas`, the view's `pages`, `page_boxes` and `areas`, `everywhere` when adding an item, and the download formats `xlsx`, `pdf` and `png`.
- **0.2.0**: vault routes, report JSON and PDF, the `export_rescan` path back to review, the export header line.
