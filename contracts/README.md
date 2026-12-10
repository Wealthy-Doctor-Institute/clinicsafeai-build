# contracts/: shared interfaces and schemas

Owned jointly by all three workstreams. Everything that crosses a workstream boundary is defined here once and imported everywhere else.

| File | Defines | Spec |
|---|---|---|
| `document.py` | `CanonicalDocument`, `ContentUnit`, `Locator` (Dev 2 produces, Dev 1 consumes) | Section 6, R3 |
| `findings.py` | `Finding`, `DocumentResult`, categories, Safe Harbor identifiers (A)-(R), tokenized categories | Sections 6, 9.1 |
| `jobs.py` | `JobState`, `GateState`, allowed transitions, the `export_rescan` gate reason | R4.5, R5.4, section 6 |
| `vault.py` | `VaultState`, `VaultError` and its stable codes | R7, section 9.4 |
| `interfaces.py` | `DocumentAdapter`, `ExportWriter`, `PageWriter`, `FileRestorer` (Dev 2), `PrivacyEngine`, `TokenVault`, `VaultAccess` (Dev 1) | Sections 3-5, 9 |
| `workspace.py` | History record and preferences of the desktop workspace, with their validators (Dev 3 stores, facts only: no names, file names, text or codes) | Section 10, D-35 |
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

- **0.8.0** (2026-12-09, decision D-46): editing in the document's own layout, and files checked in the background. Category `WORDING` (the reviewer's own wording over a span; never tokenized). `JobState.PROCESSING` and the job's `progress` (`done`, `total`, `queued`); `POST /jobs?wait=false` answers 202 and checks the file in the background, one file at a time; `DELETE /jobs/{id}` stops a file still being checked. `PrivacyEngine.process_document(doc, progress)` (`progress(done, total)` returns False to stop: `Cancelled`), `apply_decision` action `reopen`, `retype_finding` and `reword` (`WordingRefused` names the category found in typed wording). API: `resolve_finding` actions `reopen` and `retype` (with `category`); adding an item by a box drawn on a page (`page`, `box`); `POST /jobs/{id}/edits` (type over the shared wording); the page version `download` (the page of the PDF download as it will be written). Problem codes: `wording_has_identifier`, `edit_cuts_item`, `nothing_there`, `cancelled`.
- **0.7.0** (2026-12-09, decision D-45): downloads that keep the source's formatting, and tables read by column. New module `tables.py`: the header vocabulary shared by adapters and engine (`header_category`, `clinical_header`, `measure_like`, `find_header_row`, `key_value_table`); `HEADER_CATEGORIES` moves here from the CSV adapter. `Page.drawings` (shapes read with OCR, never painted beyond their replaced words); a `page_block` may carry `table`, `row` and `col` (a table found on a PDF page). `ExportWriter.write` keeps the formatting of a .docx, .xlsx or .csv source through an allow-list; `PageWriter` "pdf" downloads have a text layer (real text over the page's look for PDFs with text, an invisible layer for scans and pictures); `FileRestorer` restores such a PDF from its text layer. Invariant 9 reworded accordingly (D-45).
- **0.6.0** (2026-12-08, decision D-44): changes from the clinic's test plan. Changed behaviour: the wrong PIN that starts the five-minute wait is itself answered with `pin_locked` (before: `wrong_pin`, and `pin_locked` only on the next try); `RetentionDays` is at most 3650; `TokenVault.restore` reads a code whose case or spacing changed as that code, lists what looks like a damaged code among the pieces it left, and gives each value back as the document the codes belong to wrote it. Added: `VaultStatus.pin_wait_seconds` (present while the wait runs, so the lock screen can show it before a PIN is typed); the vault error code `recovery_locked` (five wrong recovery passphrases start the same wait); `Job.page_codes_short` (replaced items a page download shows by their type only, because the whole code does not fit at a readable size). Optional abilities, used when an implementation has them: `VaultAccess.pin_wait_seconds()` and `PageWriter.codes_not_shown(doc, result)`. Problem codes of the service added: `macro_file`, `empty_file`, `nothing_read`, `text_too_long`, `covered_text`.
- **0.5.0** (2026-11-27, decision D-40): the two 0.4.0 contracts joined into one. From the desktop line: `contracts/workspace.py` (history record and its validator, preferences and their validator), the job's `task_id`, the `origin` field when a job is created (`file` or `paste`), and the routes `/history`, `/history/{task_id}/audit`, `/preferences` and `/testlab`. Changed on joining: history sources and default download formats cover `json` and `image`; the default download format may be `same` (the file's own type), which is the default for every source; `EXPORT_FORMATS` lists, per source type, the file's own type first; `PrivacyEngine.rescan_export(data, result=None, table=None)` is the one re-scan signature; `resolve_finding` actions are `remove`, `keep` and `undo`, and Keep is final (D-25); the first line (export header) applies to `.txt` and `.md` only.
- **0.4.0** (2026-11-21, decision D-33): downloads in the upload's own type. `ExportWriter.write(source=)` and the formats `docx` and `json`; `ExportWriter.read_back` for them; `PageWriter.formats` adds `jpg` and `tiff`. `TOKEN_PATTERN` (the token a `TokenVault` issues) and the `FileRestorer` protocol. API: the job's `export_formats` (its own type first), the download formats `docx`, `json`, `jpg` and `tiff`, and `POST /restore/file` (a file with the names put back, in the same type).
- **0.3.0** (2026-11-21, decision D-32): source types `xlsx`, `json` and `image`; locator kinds `picture` (text read with OCR) and `xlsx_cell`; `ContentUnit.char_boxes`, `Page` and `CanonicalDocument.pages` for files read page by page; `CoveredArea`; the `PageWriter` protocol (PDF and PNG downloads that keep the look of the page) and `ExportWriter.read_back`; `PrivacyEngine.apply_decision` action `undo` and `rescan_export(table=)`. API: `/jobs/{id}/pages/{page}`, `/jobs/{id}/areas`, the view's `pages`, `page_boxes` and `areas`, `everywhere` when adding an item, and the download formats `xlsx`, `pdf` and `png`.
- **0.2.0**: vault routes, report JSON and PDF, the `export_rescan` path back to review, the export header line.
