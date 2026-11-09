# documents/: document processing (Dev 2)

Turns files into `contracts.CanonicalDocument` and turns approved results into AI-ready downloads. Never decides what is PHI; that is `deid/`.

## Responsibilities

| Item | Requirement | Contract |
|---|---|---|
| TXT adapter (UTF-8 with BOM handling, cp1252 fallback with warning) | R3.2 | `DocumentAdapter` |
| CSV adapter (cell units with row and column locators; known-header schema rules) | R3.3 | `DocumentAdapter` |
| DOCX adapter (body, tables, headers, footers, footnotes, comments, tracked changes, core properties) | R3.4 | `DocumentAdapter` |
| PDF adapter (text per page with blocks, metadata, annotations, form fields, embedded files; scanned-page detection) | R3.5 | `DocumentAdapter` |
| Hidden-content inventory and unsupported list | R3.6, R3.7 | `CanonicalDocument.unsupported` |
| Export writers: `.md` (documents), `.txt`, `.csv` (CSV input); neutral file names | R5.2, R5.3 | `ExportWriter` |
| Synthetic fixture generator for all four formats, with a gold file of seeded identifiers | Spec 13 | `tests/fixtures/synthetic/` |

## Planned layout

```
documents/
  txt_adapter.py
  csv_adapter.py
  docx_adapter.py
  pdf_adapter.py
  inventory.py      # hidden content and unsupported parts
  export.py         # ExportWriter implementations and neutral naming
```

## Acceptance (milestone M2)

Every identifier seeded in the visible and hidden parts of the generated fixtures appears in a unit of the adapter output; a scanned-page PDF fixture produces an `unsupported` entry that makes the gate return BLOCK; `CanonicalDocument.validate()` returns no problems for every fixture.
