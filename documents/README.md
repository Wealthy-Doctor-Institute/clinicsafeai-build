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

## Layout

```
documents/
  _text.py          # decoding shared by the TXT and CSV adapters
  txt_adapter.py    # TxtAdapter: one unit per paragraph
  csv_adapter.py    # CsvAdapter: one unit per cell, column categories from known headers
  docx_adapter.py   # DocxAdapter: standard library only (zipfile, ElementTree)
  pdf_adapter.py    # planned; the PDF library is not chosen yet (see docs/design/REFERENCES.md)
  inventory.py      # Inventory (builds the CanonicalDocument), hidden content, unsupported parts
  export.py         # DocumentWriter, MarkdownWriter, TextWriter, CsvWriter, neutral_name()
```

## Rules the code follows

- A unit is hidden when the reader of the file would not see its text: properties, comments, text removed by tracked changes, author names, field codes, picture descriptions, links to outside files, any other XML part. Hidden units go through detection like any other unit and are shown in review, but are not written to the download.
- A unit whose whole text is one known identifier (a CSV cell in a known column, an author name in the properties) carries `column_category`, so the privacy engine replaces the whole text.
- Descriptions in `unsupported` and `warnings` are fixed sentences; they never quote file content or part names.
- Word parts are classified in `inventory.classify_docx_part()`: read, no text, picture (warning), swept for text, or unsupported (blocks release). A part that is not recognised is unsupported.
- XML with a document type declaration, packages over the size limits, and files that are not Word packages are unsupported.

## Acceptance (milestone M2)

Every identifier seeded in the visible and hidden parts of the generated fixtures appears in a unit of the adapter output; a scanned-page PDF fixture produces an `unsupported` entry that makes the gate return BLOCK; `CanonicalDocument.validate()` returns no problems for every fixture.
