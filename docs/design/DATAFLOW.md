# Data flow: components, functions and files

Version 0.1, 2026-11-09. This maps every step of the phase 1 flow to its component, function, file and dependencies. **Existing** means the code is in the repository today; **planned** means the name is proposed here and in the contracts, to be created in the milestone shown. If an implementation needs a different name, update this file in the same pull request.

Contracts referenced: `contracts/document.py`, `contracts/findings.py`, `contracts/jobs.py`, `contracts/vault.py`, `contracts/interfaces.py`, `contracts/api/openapi.yaml`, `contracts/schemas/report.schema.json`.

## 1. End-to-end data flow

Red-bordered boxes hold or show patient data (PHI). Only the approved, tokenized download leaves the machine.

```mermaid
flowchart TB
  classDef phi stroke:#c0392b,stroke-width:2px
  classDef shared fill:#eef3fb,stroke:#5b7db1
  classDef out stroke:#2e7d32,stroke-width:2px

  F["Clinic file (.txt .csv .docx .pdf)"]:::phi

  subgraph DEV3A["Dev 3: app/ (entry)"]
    UI1["app/ui Home: drop file"]
    API1["app/engine POST /jobs"]
    REG["app/engine/registry.py: pick adapter by type"]
  end

  subgraph DEV2["Dev 2: documents/"]
    AD["&lt;Format&gt;Adapter.read(bytes)"]
    INV["inventory.py: hidden parts, unsupported"]
  end

  CD["CanonicalDocument (units + locators)"]:::shared

  subgraph DEV1["Dev 1: deid/"]
    PE["engine.py PrivacyEngine.process_document"]
    PIPE["pipeline.py Deidentifier: normalize, detect, adjudicate"]
    TR["transform.py Transformer (tokenize mode)"]
    VA[("vault/: TokenVault (originals, token map)")]:::phi
    VER["pipeline.py residual() + verifier"]
    GATE["pipeline.py release_gate(): PASS / REVIEW / BLOCK"]
    REP["report.py build_report()"]
    AUD["audit.py event() (PHI-free)"]
  end

  DR["DocumentResult (findings, redacted units, gate)"]:::shared

  subgraph DEV3B["Dev 3: app/ (review, export)"]
    VIEW["GET /jobs/{id}/view"]:::phi
    UI2["app/ui Review: original | redacted + report"]:::phi
    DEC["POST /findings, POST /approve"]
    EXP["POST /jobs/{id}/export"]
  end

  subgraph DEV2B["Dev 2: documents/ (export)"]
    EW["export.py ExportWriter.write() + neutral_name()"]
  end

  RS["deid engine.py rescan_export(text, result)"]
  OUT["Download: deidentified_YYYY-MM-DD_NNNN, same type as the source (.txt/.docx/.pdf/.csv) or .md"]:::out
  AI["BAA-covered AI service (outside the app)"]
  RN["app/ui Restore names -> POST /restore -> TokenVault.restore()"]:::phi

  F --> UI1 --> API1 --> REG --> AD
  AD --> INV --> CD
  CD --> PE --> PIPE --> TR
  TR <--> VA
  TR --> VER --> GATE --> DR
  GATE --> AUD
  DR --> VIEW --> UI2 --> DEC
  DEC -->|apply_decision / add_finding| PE
  DEC --> EXP --> EW --> RS
  RS -->|no findings| OUT
  RS -->|finding: 409, back to review| UI2
  DR --> REP --> UI2
  OUT -.physician uploads.-> AI
  AI -.answer with tokens.-> RN
  RN <--> VA
```

## 2. Step-by-step map

| # | Step | Component (owner) | Function | File | Status | Input -> Output | Depends on |
|---|---|---|---|---|---|---|---|
| 0 | Start the app | Launcher and engine service (Dev 3) | `app.launcher.core.main` -> `native.run_native` (app window, D-35; fallback `window.run_window` and the browser) -> `app.engine.desktop.build`: `check_disk` (R1.6), `key_store`, models verified and loaded (`warm_up`), `HistoryStore`, `PreferencesStore`, `Desktop.start` on 127.0.0.1 | `app/launcher/core.py`, `native.py`, `window.py`; `app/engine/desktop.py`, `disk.py` | Done (app window, D-35) | double-click -> app window at `127.0.0.1:<port>/#token=` | `deid/models.py`, `deid/vault/access.py`, pywebview |
| 1 | Drop, pick or paste | UI (Dev 3) | `Home` upload; pasted text sent as `pasted.txt` with `origin=paste` | `app/ui/src/screens/Home.tsx` | Done (M4; paste in 0.4.0) | file or text -> multipart request | `openapi.yaml` client |
| 2 | Create job | Engine service (Dev 3) | `create_job()` route `POST /jobs`; `EngineService._nothing_to_check()` (D-44: an empty file, a damaged or protected one, a scan with no readable text, a file that can hold macros and more than `MAX_TEXT_CHARACTERS` are refused with the reason and leave no task) | `app/engine/main.py`, `service.py` | Existing (M1); refusals D-44 | bytes -> `Job` (DRAFT), or a `Problem` | `jobs.py`, `registry.py`, `deid/audit.py` |
| 3 | Track job state | Engine service (Dev 3) | `JobStore.create/get/transition()`; checks in the background (D-46): `create_job(wait=False)`, `_work()` (one file at a time, in order), `_check()`, `_progress()` (progress, stopping, and a review call on another file between units), `_refused` (the reason a file was refused, given until the file is removed) | `app/engine/jobs.py`, `service.py` | Existing (M1); D-46 | job id -> state, progress | `contracts.jobs.can_transition`, `PrivacyEngine.process_document(progress)` |
| 4 | Choose adapter | Engine service (Dev 3) | `adapter_for(source_type)` | `app/engine/registry.py` | Existing (M1) | extension -> `DocumentAdapter` | `documents/*_adapter.py` |
| 5 | Parse file | Documents (Dev 2) | `TxtAdapter.read` (also .md), `CsvAdapter.read`, `DocxAdapter.read`, `PdfAdapter.read`, `XlsxAdapter.read`, `JsonAdapter.read`, `ImageAdapter.read` | `documents/txt_adapter.py`, `csv_adapter.py`, `docx_adapter.py`, `pdf_adapter.py`, `xlsx_adapter.py`, `json_adapter.py`, `image_adapter.py` | Existing (M2; XLSX, JSON, pictures D-32; D-45: a sheet's header found under a title row with `contracts.tables.find_header_row()`, shapes apart from pictures as `Page.drawings`, tables found on PDF pages by `_table_cells()`; turned text read in lines along its own direction by `_turned_blocks()`; faces, barcodes and QR codes in pictures found by `picture_checks.find_marks()` (`_Reader.check_picture()`, `ImageAdapter._marks()`) as `Page.marks`, a code's content a hidden unit, D-47) | bytes -> `CanonicalDocument` (with pages and character boxes for PDF and pictures) | `contracts.document`; `documents/_text.py` `decode()`; standard library (`zipfile`, `xml.etree`) for DOCX and XLSX; pdfminer.six for PDF |
| 5a | Read pictures | Documents (Dev 2) | `ocr.read_words()`, `ocr.blocks()`; `pages.render_pdf_page()` | `documents/ocr.py`, `documents/pages.py` | Done (D-32) | picture pixels (in memory) -> words with boxes and confidence | Tesseract program through standard input and output (no file, no network); pypdfium2, Pillow |
| 5b | Columns and fields named in any writing | Shared, Documents (Dev 2) | `contracts.tables.column_categories()` (one decision per column from its header, the other headers and its values, D-49), `field_category()`, `header_words()`, `name_shaped()`; `CsvAdapter` and `XlsxAdapter` set `column_category` through it; `PdfAdapter._field_category()` (a form field's tooltip or name); `_drawing_size()` refuses a page whose drawing unpacks past 16 MB (D-50) | `contracts/tables.py`; `documents/csv_adapter.py`, `xlsx_adapter.py`, `pdf_adapter.py` | Done (D-49, D-50, contract 0.10.0) | headers, values -> category per column | `contracts/tables.py` |
| 6 | Inventory hidden content | Documents (Dev 2) | `Inventory`, `collect_hidden()`, `unsupported_parts()`, `classify_docx_part()` | `documents/inventory.py` | Existing (M2) | parsed file -> hidden units, `unsupported` list | adapters |
| 7 | Validate document | Shared | `CanonicalDocument.validate()` | `contracts/document.py` | Existing | document -> problems list | none |
| 8 | Process document | Privacy engine (Dev 1) | `ClinicPrivacyEngine.process_document()`; tables by column: `_plan_columns()` (CSV and sheets, header under a title row), `_plan_cell_tables()` (Word and PDF tables, label-value rows), `plan_columns()`/`header_plan()` (`deid/columns.py`: whole identifier columns, `clinical` columns that keep measurements), `left_as_written()` (column names and measurements the re-scan permits) | `deid/engine.py`, `deid/columns.py`, `contracts/tables.py` | Existing (M1); D-45 | `CanonicalDocument` -> `DocumentResult` | `pipeline.py`, `transform.py`, `vault/`, `contracts.findings` |
| 9 | Normalize text | Privacy engine (Dev 1) | `normalize_text()` | `deid/pipeline.py` | Existing | unit text -> normalized text + index map | none |
| 10 | Detect candidates | Privacy engine (Dev 1) | `Deidentifier.detect_with_review()`, `raw_results()` (`_nlp_artifacts()`: spaCy reads a text over 10,000 characters in pieces of about 5,000, joined into one document, so one long line keeps memory bounded, D-50); `retype()` (a type the value contradicts is corrected), `_plausible()`; `second_look()`, `weak_common_word()`, `everyday_word()`, `table_label()` (a column name or a letterhead monogram is not a name, D-45), `identifying_details()` (details that identify without a name are asked about, D-44) | `deid/pipeline.py`, `deid/precision.py` | Existing; D-43, D-44 | text -> spans + review items | `recognizers.py`, `taxonomy.py` (`drug_like`, `US_STATES`, `COUNTRY_CODES`) |
| 11 | Run detectors | Privacy engine (Dev 1) | `ClinicalRegexRecognizer.analyze`, `table_hits()` (record-number columns of a pasted table, D-44), `Gliner2Recognizer`, `OpenMedRecognizer` | `deid/recognizers.py` | Existing | text -> recognizer results | Presidio, GLiNER2, OpenMed, bundled models |
| 11a | Fields and names that are words | Privacy engine (Dev 1) | `field_hits()` (a value under a label that names a person or a record number, any casing: "NOK: hope turner", "patient/firstName: will"), `context_name_hits()` (a given name that is a word, where the words around it show a person), `SafeUrlRecognizer` (web addresses in linear time; Presidio's `UrlRecognizer` dropped, D-50); `context.person_context()`, `person_after()`, `person_before()`, `word_use()`, `caps_line()`, `in_label()`; `precision.second_look()` (grammar before casing), `used_as_word()`, `weak_common_word()`; `pipeline._labelled_field()` | `deid/recognizers.py`, `deid/context.py`, `deid/precision.py`, `deid/pipeline.py` | Done (D-49, D-50) | unit text -> spans | `contracts/tables.py` |
| 12 | Adjudicate spans | Privacy engine (Dev 1) | `merge_spans()`, `join_name_parts()` | `deid/pipeline.py` | Existing | raw spans -> final spans | `taxonomy.py` |
| 12a | Link and propagate names | Privacy engine (Dev 1) | `NameIndex` (`add`, `owner`, `resolve`, `mentions`; accents, transliteration, short forms, misspellings, initials, Jr. and Sr. kept apart, D-44), `name_key()`, `generation()`, `initials_of()`, `initials_context()`, `alias_context()`, `written_like_a_name()`; `link_names()`; `ClinicPrivacyEngine._link_names()` | `deid/names.py`; `deid/pipeline.py`; `deid/engine.py` | Done | spans of a document -> linked spans (one full name per person) + added mentions | `pipeline.py` |
| 13 | Map labels | Privacy engine (Dev 1) | `to_canonical()`, `SAFE_HARBOR_CATEGORY` | `deid/taxonomy.py` | Existing | engine label -> category | `contracts.findings.CATEGORIES` (test-enforced match) |
| 14 | Replace identifiers | Privacy engine (Dev 1) | `Transformer.replace()` with new `tokenize` mode | `deid/transform.py` | Existing (`tokenize` added in M1) | span -> token, year, ZIP3 or tag | `vault/` (`token_for`) |
| 15 | Issue or reuse token | Privacy engine (Dev 1) | `InMemoryTokenVault.token_for()` (M1), `SqlCipherVault.token_for()` (M3; also stores the value as this document writes it, vault schema 2, D-44), `new_token()`, `normalize_value()` | `deid/vault/memory.py`, `deid/vault/store.py`, `deid/vault/tokens.py` | Existing (M1 in memory, M3 encrypted) | (category, value) -> random token | `secrets`; SQLCipher, keyring (M3) |
| 16 | Verify output | Privacy engine (Dev 1) | `Deidentifier.residual()` | `deid/pipeline.py` | Existing | redacted text -> residual findings | `recognizers.py` (rules + OpenMed) |
| 17 | Release gate | Privacy engine (Dev 1) | `Deidentifier.release_gate()` (+ BLOCK reasons) | `deid/pipeline.py` | Existing (BLOCK added in M1) | findings + review + unsupported -> `GateState` | `contracts.jobs.GateState` |
| 18 | Audit event | Privacy engine (Dev 1) | `audit.event()`, `audit.from_result()` | `deid/audit.py` | Existing | action + counts -> PHI-free log line | allow-listed fields |
| 18a | Silence loggers that quote text | Privacy engine (Dev 1), Documents (Dev 2) | `audit.silence_document_loggers()` (presidio-analyzer, Pillow, pdfminer, python-multipart and model libraries write nothing at any level, D-50); `documents/_quiet.py` | `deid/audit.py`, `documents/_quiet.py` | Done (D-50) | none | none |
| 19 | Show panes | Engine service + UI (Dev 3) | `get_view()` route; `ReviewScreen` | `app/engine/main.py`; `app/ui/src/screens/Review.tsx` | Done (M1 route, M4 screen) | `DocumentResult` + units -> highlighted panes | `openapi.yaml` `UnitView` |
| 19a | Show pages | Engine service + UI (Dev 3) | `get_page()` route, `PageWriter.page_image`; `PageView` | `app/engine/main.py`; `app/ui/src/components/PageView.tsx` | Done (D-32) | page number + version -> PNG in the browser's memory (blob URL), item boxes, covered areas | `openapi.yaml` `/jobs/{job_id}/pages/{page}`, `/areas` |
| 20 | Resolve or add items | Engine service (Dev 3) -> engine (Dev 1) | `resolve_finding()` (remove, keep, undo; `reopen` and `retype` D-46), `add_finding()` (by characters, or by a box on a page: `add_finding_on_page()`, D-46), `add_edit()` (type over the shared wording, D-46) routes -> `PrivacyEngine.apply_decision()` (`_reopen()`), `retype_finding()`, `add_finding()`, `reword()` (`_identifier_in()` refuses typed identifiers: `WordingRefused`; `EditCutsItem`) | `app/engine/main.py`, `service.py`; `deid/engine.py` | Existing (M1); D-46 | decision -> updated `DocumentResult`, gate | `jobs.py` |
| 20c | Table risk | Engine service (Dev 3) -> engine (Dev 1) | `table_risk()`, `coarsen()` routes -> `ClinicPrivacyEngine.table_risk()`, `coarsen_column()` -> `deid/risk.py` `table_risk()` (k = 5 on the version to share), `columns()`, `coarsen()`, `column_cells()`; `reword_many()` | `app/engine/service.py`; `deid/engine.py`, `deid/risk.py` | Done (D-47) | table + result -> rows at risk, suggestions; a column made coarser as the reviewer's wording | `contracts.tables` |
| 20d | Clinic word lists | Engine service (Dev 3) -> vault, engine (Dev 1) | `word_lists()`, `set_word_lists()` routes, `_load_word_lists()` (once per unlocked session; dropped on lock) -> `DesktopVault.word_lists()` / `SqlCipherVault.word_lists()` (meta row, encrypted), `ClinicPrivacyEngine.set_word_lists()`, `_from_lists()` (always), `_finding()` (never: kept, reason `clinic_list`), `never_word_ok()` | `app/engine/service.py`; `deid/engine.py`, `deid/vault/store.py`, `access.py`, `memory.py` | Done (D-47) | lists -> findings of every later file | `contracts.CATEGORIES` |
| 20b | Preview the download | Engine service (Dev 3) | `page_image(version="download")` -> `_download_page()` (the PDF download written once per state of the review, a page drawn at 110 dpi) | `app/engine/service.py` | Done (D-46) | job -> PNG of a page of the PDF download | `PageWriter.write`, `documents/pages.py` |
| 21 | Build report | Privacy engine (Dev 1) | `build_report(doc, result, ...)`, `load_benchmark(version)` | `deid/report.py` | Done (M4) | result -> report dict (summary or detailed) | `report.schema.json`, `benchmark/<version>.json` |
| 22 | Render report | UI (Dev 3) | `ReportView`; summary PDF (`render`) | `app/ui/src/components/ReportView.tsx`; `app/engine/report_pdf.py` | Done (M4; HTML export not yet) | report dict -> screen, PDF, HTML | report schema |
| 23 | Approve | Engine service (Dev 3) | `approve()` route | `app/engine/main.py` | Existing (M1) | attestation -> APPROVED or 409 | `jobs.py`, gate |
| 24 | Write download | Documents (Dev 2) | `DocumentWriter.write` (chooses `MarkdownWriter`, `TextWriter`, `CsvWriter` or `XlsxWriter`); `neutral_name()` | `documents/export.py` | Existing (M2) | `DocumentResult.redacted_units` -> bytes, file name | `contracts.interfaces.ExportWriter` |
| 24a | Write page download | Documents (Dev 2) | `PageDownloadWriter.write`, `read_back`, `codes_not_shown`; `_item_boxes()`, `_choose()` (a code is written only where it stays readable, else the item's type, D-44), `_label()`; for "pdf" `write_pdf_layout()` (D-45): `textless()` (the page without its text), `char_styles()` (font, size, colour and origin of each character, `pdf_adapter.py`), `_Plan.unit()`/`line()`/`place()` (each line laid out: a replacement takes the room it needs), `_paint()`; `LayoutError` falls back to pictures | `documents/page_writer.py`, `pdf_layout.py` | Done (D-32, D-44, D-45) | original pixels + character boxes + findings + covered areas -> PNG, JPEG or TIFF of pictures only, or a PDF of real redacted text on each page's look; read back for the re-scan: a PDF's text layer exactly (`text_layer()`) and OCR of its pages drawn without text (`pictures_without_text()`), pictures with OCR | `contracts.interfaces.PageWriter`, `ocr.py`, `pages.py`, PDFium |
| 24b | Write same-type download | Documents (Dev 2) | `write_docx_layout()` and `write_xlsx_layout()` (the source's layout through allow-lists, D-45; `LayoutError` falls back to `DocxWriter.write` / `XlsxWriter.write`), `CsvWriter.write(source=)` with `csv_dialect()` and `read_back_csv()`, `JsonWriter.write(source=)`; `documents/_styled.py` `owners()`, `applied()` place each redacted character in the source's runs | `documents/docx_layout.py`, `xlsx_layout.py`, `_styled.py`, `docx_writer.py`, `export.py`, `json_writer.py` | Done (D-33, D-45) | redacted units + the source's layout -> .docx, .xlsx, .csv or .json; read back with the matching adapter | `contracts.interfaces.ExportWriter` |
| 24d | Keep only the programs' own names and the pixels | Documents (Dev 2) | `_names.builtin_style_name()`, `known_font()` (a Word style or Excel cell style keeps its name only when it is the program's own; an unknown font name is left out, D-50); `pages.pixels_only()` (a picture download carries no comment, XMP, EXIF or colour profile); `page_writer.drawable()` (page formats are not offered for a page too large to draw) | `documents/_names.py`, `docx_layout.py`, `xlsx_layout.py`, `pages.py`, `page_writer.py`, `pdf_layout.py` | Done (D-50) | layout, pictures -> download | none |
| 24c | Write plain PDF (fallback) | Documents (Dev 2) | `PdfTextWriter.write`, `read_back_pdf_text` (through `DocumentWriter`, format "pdf") | `documents/pdf_text_writer.py` | Done (D-25, D-40) | redacted units of a typed PDF -> new PDF, used when page downloads cannot be re-scanned (no text recognition) | `pdf_adapter.py` (read back) |
| 25 | Re-scan download | Privacy engine (Dev 1) | `PrivacyEngine.rescan_export(data, result, table)`: kept text permitted (D-25), CSV and sheets cell by cell (D-27) | `deid/engine.py` | Existing (M1) | bytes -> findings (must be empty) | `pipeline.py` `residual()` |
| 26 | Return file | Engine service (Dev 3) | `export()` route | `app/engine/main.py` | Existing (M1) | bytes -> HTTP download, job EXPORTED | `jobs.py`, `audit.py` |
| 27 | Restore names | UI + engine (Dev 3) -> vault (Dev 1) | `Restore`; `restore()` route -> `VaultAccess.check_pin()`, `TokenVault.restore()` -> `restore_codes()`, `canonical_token()`, `tokens_in()` (a code in another case is that code; a damaged one is reported; each value as its document wrote it, D-44) | `app/ui/src/screens/Restore.tsx`; `app/engine/service.py`; `deid/vault/access.py`, `tokens.py`, `store.py`, `memory.py` | Done (desktop PIN); role check M5 | text with tokens -> text with names | `contracts.VaultAccess` |
| 27a | Set up, unlock, lock, recover the vault; PIN, retention, delete a patient | UI + engine (Dev 3) -> vault (Dev 1) | `Setup`, `Unlock` (shows the wait after five wrong PINs), `Recover`, `Settings`; `/v1/vault/*` routes -> `DesktopVault` (`pin_wait_seconds`, `recover` with a limit on wrong passphrases) -> `VaultKeys.check_pin`, `pin_locked_until`, `recovery_allowed`, `recovery_failed` | `app/ui/src/screens/Vault.tsx`; `app/engine/main.py`, `service.py`; `deid/vault/access.py` | Done (contract 0.2.0) | PIN, passphrase, days, patient code -> vault state | `contracts.VaultAccess`, `VAULT_ERROR_STATUS` |
| 27b | Restore names in a file | Engine service + Documents | `restore_file()` route, `FileRestore.restore`; a PDF whose codes are text `_restore_text_layer()` -> `pdf_layout.replace_text()` (each code replaced in its text object, D-45); on pages `_restore_picture()` (a page is read again at another size while a code-shaped word is not restored), `_restore_words()`, `_code_on_page()`, `_one_code()` (a code cut in two), `_page_token()`, `_look_alikes()` (a bounded number of exact look-ups), `_UNREAD_CODE` (D-44) | `app/engine/main.py`, `service.py`; `documents/restore.py` | Done (D-33) | file + PIN -> same type of file with the stored details; counts only in the audit | `openapi.yaml` `/restore/file`, `contracts.interfaces.FileRestorer` |
| 28 | Authenticate | Engine service (Dev 3) | `authorized()`, `new_token()` (desktop), `require_session()` (server) | `app/engine/auth.py` | Desktop token existing (M1); sessions planned M5 | request -> user or 401 | `deid/security.py` (`Principal`, `authorize`) |
| 29 | Settings and model integrity | Privacy engine (Dev 1) | `load_settings()`, `validate()`; OpenMed manifest check | `deid/security.py`; `deid/recognizers.py`; `scripts/fetch_models.py` | Existing | environment -> `Settings`; model files -> verified or refused | bundled models |
| 30 | Benchmark | Privacy engine (Dev 1) | `run_benchmark()`, `evaluate()` | `deid/evaluate.py`, `deid/synth.py`, `deid/cli.py` | Existing | synthetic corpus -> `benchmark/<version>.json` | detectors |
| 31 | Desktop shell | Desktop (Dev 3) | `native.run_native`: pywebview window, private mode; `BRIDGE_SCRIPT` gives each page its save function (the library's own needs `eval`, refused by the screen's policy; D-40); `Bridge.save_file(name, data, ticket)` (system "Save as", neutral names only) answers with the event `clinicsafeai-saved`; page side `saveThroughWindow` | `app/launcher/native.py`, `app/ui/src/desktop.ts` | Done (D-35; replaces the Tauri plan) | app start -> engine on 127.0.0.1 in a window | PyInstaller build (`app/launcher/clinicsafeai.spec`) |
| 32 | History | Engine service (Dev 3) | `HistoryStore.start/update/discard/list/clear`, `history_audit()`; routes `/history`, `/history/{task_id}/audit` | `app/engine/workspace.py`, `service.py`, `main.py`; `app/ui/src/screens/History.tsx` | Done (0.4.0, D-35) | job events -> fixed-shape records (no content) -> table, audit JSON | `contracts.validate_history_record` |
| 33 | Preferences | Engine service + UI (Dev 3) | `PreferencesStore.get/update`; routes `/preferences`; `Workstation`, `I18n` | `app/engine/workspace.py`; `app/ui/src/screens/Workstation.tsx`, `src/i18n.ts` | Done (0.4.0, D-35) | settings -> `preferences.json` next to the vault | `contracts.validate_preferences` |
| 34 | Test lab | Engine service (Dev 3) -> engine (Dev 1) | `TestLab.start/get`, `score_note`, `sample_text`; routes `/testlab/*` | `app/engine/testlab.py`; `app/ui/src/screens/TestLab.tsx` | Done (0.4.0, D-37) | synthetic notes -> scores (in-memory vault per run) | `deid/synth.py`, `deid/synth_holdout.py`, `deid/evaluate.scored_span` |

## 3. File dependency graph

Arrows point from a file to what it imports or calls; dashed boxes are planned. Layers run top to bottom: the app wires the two workstreams together, both workstreams depend only on `contracts/` and their own libraries, and workstream folders never import each other.

```mermaid
flowchart TB
  classDef planned stroke-dasharray:5 4
  classDef ext fill:#f4f4f4,stroke:#999

  subgraph A["app/ (Dev 3)"]
    ADESK["desktop/src-tauri"]:::planned
    AUI["ui/ (React)"]:::planned
    AMAIN["engine/main.py"]:::planned
    AJOBS["engine/jobs.py"]:::planned
    AREG["engine/registry.py"]:::planned
    AAUTH["engine/auth.py"]:::planned
  end

  subgraph D["documents/ (Dev 2)"]
    DAD["*_adapter.py"]:::planned
    DINV["inventory.py"]:::planned
    DEXP["export.py"]:::planned
  end

  subgraph E["deid/ (Dev 1)"]
    EENG["engine.py"]:::planned
    EREP["report.py"]:::planned
    EPIPE["pipeline.py"]
    ETR["transform.py"]
    EVAULT["vault/"]:::planned
    EREC["recognizers.py"]
    ETAX["taxonomy.py"]
    EAUD["audit.py"]
    ESEC["security.py"]
  end

  subgraph C["contracts/ (shared)"]
    CDOC["document.py"]
    CFIN["findings.py"]
    CJOB["jobs.py"]
    CINT["interfaces.py"]
    CAPI["api/openapi.yaml"]
    CREP["schemas/report.schema.json"]
  end

    FAST["FastAPI"]:::ext
    PDF["pdfminer.six"]:::ext
    PRES["Presidio"]:::ext
    GL2["GLiNER2-PII"]:::ext
    OM["OpenMed"]:::ext
    SQLC["SQLCipher + keyring"]:::ext

  ADESK --> AMAIN
  AUI -->|calls API per| CAPI
  AMAIN --> AJOBS
  AMAIN --> AREG
  AMAIN --> AAUTH
  AREG --> DAD
  AMAIN --> DEXP
  AMAIN --> EENG
  AMAIN --> EREP
  AMAIN --> EAUD
  AAUTH --> ESEC
  AJOBS --> CJOB
  AMAIN --> FAST

  DAD --> DINV
  DAD --> CDOC
  DEXP --> CFIN
  DAD --> DOCX
  DAD --> PDF

  EENG --> EPIPE
  EENG --> ETR
  EENG --> EVAULT
  EENG --> CINT
  EREP --> CREP
  EPIPE --> EREC
  EPIPE --> ETR
  EPIPE --> ETAX
  EPIPE --> EAUD
  EREC --> PRES
  EREC --> GL2
  EREC --> OM
  EVAULT --> SQLC
  ETAX -.must equal.-> CFIN
```

## 4. API sequence: review, export, restore

```mermaid
sequenceDiagram
  autonumber
  actor P as Physician
  participant UI as app/ui
  participant S as app/engine (main.py)
  participant J as jobs.py
  participant DA as documents adapter
  participant PE as deid engine.py
  participant V as deid vault
  participant EW as documents export.py

  P->>UI: drop file
  UI->>S: POST /jobs (file)
  S->>J: create (DRAFT)
  S->>DA: read(bytes)
  DA-->>S: CanonicalDocument
  S->>PE: process_document(doc)
  PE->>V: token_for(category, value)
  V-->>PE: random token
  PE-->>S: DocumentResult (gate)
  S->>J: transition DRAFT -> DETECTED -> NEEDS_REVIEW (or BLOCKED)
  UI->>S: GET /jobs/{id}/view
  S-->>UI: panes (PHI, never logged)
  P->>UI: Remove / Keep / Add
  UI->>S: POST /findings
  S->>PE: apply_decision / add_finding
  PE-->>S: updated result, gate
  P->>UI: tick attestation, Approve
  UI->>S: POST /approve
  S->>J: transition -> APPROVED (only if gate PASS)
  P->>UI: Download for AI
  UI->>S: POST /export {format}
  S->>EW: write(doc, result, fmt)
  EW-->>S: bytes, neutral name
  S->>PE: rescan_export(text, result)
  alt no findings
    S->>J: transition -> EXPORTED
    S-->>UI: file download
  else finding
    S->>J: transition -> NEEDS_REVIEW
    S-->>UI: 409, item highlighted
  end
  Note over P,UI: physician uses the file in a BAA-covered AI service
  P->>UI: paste AI answer, Restore names
  UI->>S: POST /restore (PIN or role)
  S->>V: restore(text)
  V-->>S: text with names (PHI)
  S-->>UI: restored text, unknown tokens flagged
```

## 5. File index by owner

| File | Owner | Status | Main functions | Called by |
|---|---|---|---|---|
| `contracts/document.py` | Shared | Existing | `CanonicalDocument.validate/to_dict/from_dict` | all |
| `contracts/findings.py` | Shared | Existing | `Finding`, `DocumentResult`, `CATEGORIES` | all |
| `contracts/jobs.py` | Shared | Existing | `can_transition()` | `app/engine/jobs.py` |
| `contracts/interfaces.py` | Shared | Existing | protocols | `app/engine`, implementers |
| `deid/pipeline.py` | Dev 1 | Existing | `normalize_text`, `merge_spans`, `join_name_parts`, `raw_results`, `_nlp_artifacts` (D-50), `Deidentifier.detect_with_review/transform/residual/release_gate/process` | `deid/engine.py`, `deid/cli.py`, `streamlit_app.py` |
| `deid/names.py` | Dev 1 | New | `name_key`, `NameIndex`, `promotable`, `COMMON_WORDS` | `deid/pipeline.py`, `deid/engine.py` |
| `deid/recognizers.py` | Dev 1 | Existing | `ClinicalRegexRecognizer`, `Gliner2Recognizer`, `NvidiaGlinerRecognizer`, `OpenMedRecognizer`, `chunk_text` | `pipeline.py` |
| `deid/transform.py` | Dev 1 | Existing | `Transformer.replace` (+ `tokenize` M1) | `pipeline.py` |
| `deid/taxonomy.py` | Dev 1 | Existing | `to_canonical`, category maps, `RESTRICTED_ZIP3` | `pipeline.py`, `transform.py` |
| `deid/audit.py` | Dev 1 | Existing | `event`, `from_result`, `new_id` | `pipeline.py`, `app/engine` |
| `deid/security.py` | Dev 1 | Existing | `load_settings`, `validate`, `Principal`, `authorize` | `app/engine/auth.py`, `cli.py` |
| `deid/evaluate.py`, `synth.py`, `cli.py` | Dev 1 | Existing | `run_benchmark`, `evaluate`, `SyntheticCorpus.generate`, `main` | benchmark job, tests |
| `deid/engine.py` | Dev 1 | Existing (M1) | `ClinicPrivacyEngine.process_document/apply_decision/add_finding/rescan_export/forget` (implements `contracts.PrivacyEngine`) | `app/engine/main.py` |
| `deid/models.py` | Dev 1 | Existing (M1) | `enforce_offline`, `model_path`, `verify_model_dir`, `verify_spacy`, `records`, `all_verified` | `deid/__init__.py`, `deid/recognizers.py`, `deid/pipeline.py`, `deid/engine.py` |
| `deid/vault/` (`memory.py`, `store.py`, `tokens.py`, `keys.py`, `retention.py`, `access.py`) | Dev 1 | `memory.py`, `tokens.py` (M1); `store.py`, `keys.py`, `retention.py` (M3); `access.py` `DesktopVault` (contract 0.2.0 `VaultAccess` + `TokenVault`), used by `app/engine` | `token_for`, `restore`, `new_token`, `restore_codes`, `canonical_token`, `tokens_in`; `SqlCipherVault` (`store_document`, `record_decision`, `purge`, `delete_patient`), `create_vault`, `open_vault`, `recover_vault`, `VaultKeys`, `KeyringKeyStore`, `purge_if_due` | `deid/engine.py`, `app/engine` (restore) |
| `deid/report.py` | Dev 1 | Done (M4) | `build_report`, `load_benchmark` (reads `benchmark/<version>.json`, written by `scripts/benchmark_file.py`) | `app/engine/service.py` |
| `deid/names.py` | Dev 1 | Done | `NameIndex`, `name_key`, `promotable`, `relative_context`, `labelled_context`, `generation`, `initials_of`, `initials_context`, `alias_context`, `written_like_a_name`, `fold` | `deid/pipeline.py`, `deid/engine.py` |
| `documents/txt_adapter.py`, `csv_adapter.py`, `docx_adapter.py`, `pdf_adapter.py`, `xlsx_adapter.py`, `json_adapter.py`, `image_adapter.py` | Dev 2 | Existing (M2) | `<Format>Adapter.read` | `app/engine/registry.py` |
| `documents/ocr.py`, `pages.py`, `page_writer.py` | Dev 2 | Done (D-32) | `read_words`, `blocks`, `read_back`; `render_pdf_page`, `picture_frames`; `PageDownloadWriter` (`codes_not_shown`), `OUTPUT_DPI` 200 | adapters, `app/engine/main.py` `default_registry()` |
| `documents/picture_checks.py` | Dev 2 | Done (D-47) | `find_marks()` (faces with OpenCV's Haar cascades, barcodes and QR codes with their content), `warning()` | `pdf_adapter.py`, `image_adapter.py` |
| `documents/pdf_layout.py` | Dev 2 | Done (D-45) | `write_pdf_layout`, `textless`, `text_layer`, `pictures_without_text`, `standard_font`, `drawable`; `page_text_objects`, `replace_text` (Restore names in a PDF's text layer) | `page_writer.py`, `restore.py` |
| `deid/context.py` | Dev 1 | New (D-49) | `person_context`, `person_after`, `person_before`, `word_use`, `caps_line`, `in_label`, `PERSON_VERBS`, `GIVEN_WORD_NAMES` | `precision.py`, `names.py`, `recognizers.py` |
| `documents/_names.py`, `documents/_quiet.py` | Dev 2 | New (D-50) | `builtin_style_name`, `known_font`, `FONT_FAMILIES`; loggers silenced on import | `docx_layout.py`, `xlsx_layout.py`; `documents/__init__.py` |
| `documents/inventory.py` | Dev 2 | Existing (M2) | `Inventory`, `collect_hidden`, `unsupported_parts` | adapters |
| `documents/xlsx_adapter.py` | Dev 2 | New (0.4.0, D-38) | `XlsxAdapter.read`, `classify_part`, `serial_to_text` | `app/engine/registry.py` |
| `deid/synth_holdout.py`, `benchmark/compare_baseline.py` | Dev 1 | New (D-36) | `HoldoutCorpus.generate`; baseline and our scores on the same notes | Test lab, benchmark |
| `app/engine/workspace.py`, `app/engine/testlab.py` | Dev 3 | New (0.4.0, D-35, D-37) | `HistoryStore`, `PreferencesStore`, `counts`; `TestLab`, `score_note`, `sample_text` | `service.py`, `desktop.py` |
| `app/launcher/native.py` | Dev 3 | New (D-35) | `run_native`, `Bridge.save_file`, `BRIDGE_SCRIPT`, `available` | `app/launcher/core.py` |
| `app/ui/src/desktop.ts` | Dev 3 | New (D-40) | `saveThroughWindow`, `SAVED_EVENT` | `app/ui/src/api.ts` |
| `app/launcher/engine_process.py` | Dev 3 | New (D-40) | `EngineProcess.start`, `url`, `stop`; `child_command` (the engine as `--engine-child`, read through a pipe) | `app/launcher/native.py`, `app/launcher/core.py` (`run_engine_child`) |
| `app/launcher/window_check.py` | Dev 3 | New (D-40) | `run_flow` (a synthetic note through the screen inside the app window, build workflow only) | `app/launcher/native.py` |
| `app/ui/src/clipboard.ts` | Dev 3 | New (D-40) | `copyText` | `app/ui/src/screens/Review.tsx`, `Restore.tsx` |
| `documents/pdf_text_writer.py` | Dev 2 | New (D-25, D-40) | `PdfTextWriter.write`, `read_back_pdf_text` | `documents/export.py` |
| `documents/export.py` | Dev 2 | Existing (M2), D-25 | `DocumentWriter`, `MarkdownWriter`, `TextWriter`, `CsvWriter`, `DocxWriter`, `PdfWriter`, `neutral_name` | `app/engine/main.py` `default_registry()`, `app/engine/jobs.py` |
| `app/engine/main.py` | Dev 3 | Existing (M1) | `create_app`, `serve`, `run`; routes in `openapi.yaml` (Starlette) | UI, desktop shell |
| `app/engine/service.py` | Dev 3 | Existing (M1) | `EngineService` (upload, view, review, approve, export, restore; `_nothing_to_check`, `_covered_text`), `Problem`, `PROBLEMS`, `MAX_TEXT_CHARACTERS`, `MACRO_EXTENSIONS` | `main.py` |
| `app/engine/jobs.py` | Dev 3 | Existing (M1) | `JobStore`, `Job`, `next_export_name` (numbers the day's downloads, name from `documents.export.neutral_name`) | `main.py` |
| `app/engine/registry.py` | Dev 3 | Existing (M1) | `Registry.register/adapter_for`, `EXPORT_FORMATS` | `main.py` |
| `app/engine/auth.py` | Dev 3 | Desktop existing (M1); sessions planned M5 | `authorized`, `new_token`; `require_session` (M5) | `main.py` |
| `app/engine/launch.py` | Dev 3 | Done | `vault_path`, `setup` (terminal), `browser_url`, `announce` | `main.py` `run()` |
| `app/engine/report_pdf.py` | Dev 3 | Done (M4) | `render` (summary report as PDF 1.4, standard library only) | `service.py` |
| `app/ui/` | Dev 3 | Done (M4 screens; desktop shell M5) | `App`, `Home`, `Review`, `Restore`, `Help`, `Setup`, `Unlock`, `Settings`, `ReportView`, `api.ts` | served by `main.py` with `--ui` |
| `app/engine/report_render.py` | Dev 3 | Planned M4 | summary PDF and HTML | `main.py` |
| `app/ui/` | Dev 3 | Planned M4 | `Home`, `Review`, `Restore`, `Help`, `ReportPanel` | physician |
| `app/desktop/src-tauri/` | Dev 3 | Replaced by `app/launcher/native.py` (D-35) | | |
| `streamlit_app.py`, `Dockerfile`, `infra/` | Legacy | Existing | Azure prototype (decision D-6) | not part of phase 1 |
