# documents/: document processing (Dev 2)

Turns files into `contracts.CanonicalDocument` and turns approved results into AI-ready downloads. Never decides what is PHI; that is `deid/`.

## Responsibilities

| Item | Requirement | Contract |
|---|---|---|
| TXT adapter (UTF-8 with BOM handling, cp1252 fallback with warning) | R3.2 | `DocumentAdapter` |
| CSV adapter (cell units with row and column locators; known-header schema rules) | R3.3 | `DocumentAdapter` |
| DOCX adapter (body, tables, headers, footers, footnotes, comments, tracked changes, core properties) | R3.4 | `DocumentAdapter` |
| PDF adapter (text per page with blocks, metadata, annotations, form fields, embedded files; scanned-page detection) | R3.5 | `DocumentAdapter` |
| Picture adapter (PNG, JPEG, TIFF; text read with OCR; EXIF, PNG text and XMP hidden) | R3.1, D-32 | `DocumentAdapter` |
| XLSX adapter (cell units with sheet, row and column; formulas, comments, properties and sheet names hidden) and JSON adapter (values with key paths) | R3.1, D-32 | `DocumentAdapter` |
| Page downloads: PDF and PNG drawn from the original pixels, read back with OCR | R5.2-R5.4, D-32 | `PageWriter` |
| Hidden-content inventory and unsupported list | R3.6, R3.7 | `CanonicalDocument.unsupported` |
| Export writers: `.md`, `.txt`, `.csv` (CSV input), `.xlsx` (workbook input), `.docx` (Word input, rebuilt from redacted units), `.json` (JSON input, same structure); neutral file names | R5.2, R5.3, D-33 | `ExportWriter` |
| Restore names in a file: same type back; text, CSV, JSON, Word and Excel in place, PDF and pictures with OCR | R7.2, D-33 | `FileRestorer` |
| Synthetic fixture generator for all four formats, with a gold file of seeded identifiers | Spec 13 | `tests/fixtures/synthetic/` |

## Layout

```
documents/
  _text.py          # decoding shared by the TXT and CSV adapters
  txt_adapter.py    # TxtAdapter: one unit per paragraph
  csv_adapter.py    # CsvAdapter: one unit per cell, column categories from known headers
  docx_adapter.py   # DocxAdapter: standard library only (zipfile, ElementTree)
  pdf_adapter.py    # PdfAdapter: pdfminer.six; text pages with character boxes, pictures and scans read with OCR
  image_adapter.py  # ImageAdapter: PNG, JPEG, TIFF; one page per frame
  xlsx_adapter.py   # XlsxAdapter: standard library only; one unit per cell
  json_adapter.py   # JsonAdapter: one unit per value, "key.path: value"
  ocr.py            # Tesseract through standard input and output; words, confidence, boxes
  pages.py          # page pictures: PDF pages drawn with PDFium (pypdfium2), picture frames with Pillow
  page_writer.py    # PageDownloadWriter: PDF, PNG, JPEG and TIFF downloads painted from the original pixels
  docx_writer.py    # DocxWriter: a new Word file from the redacted units
  json_writer.py    # JsonWriter: the uploaded JSON structure with the redacted values
  restore.py        # FileRestore: codes back to the stored details, in the same type of file
  inventory.py      # Inventory (builds the CanonicalDocument), hidden content, unsupported parts
  export.py         # DocumentWriter, MarkdownWriter, TextWriter, CsvWriter, XlsxWriter, neutral_name()
```

## Rules the code follows

- A unit is hidden when the reader of the file would not see its text: properties, comments, text removed by tracked changes, author names, field codes, picture descriptions, links to outside files, any other XML part. Hidden units go through detection like any other unit and are shown in review, but are not written to the download.
- A unit whose whole text is one known identifier (a CSV cell in a known column, an author name in the properties) carries `column_category`, so the privacy engine replaces the whole text.
- Descriptions in `unsupported` and `warnings` are fixed sentences; they never quote file content or part names.
- Word parts are classified in `inventory.classify_docx_part()`: read, no text, picture (warning), swept for text, or unsupported (blocks release). A part that is not recognised is unsupported.
- PDF pages are handled by what they hold. Text layer: one unit per text block with page and position (left, top, right, bottom in points from the top-left corner) and a box for each character. Pictures (embedded images and clusters of drawn shapes) are read with OCR at 300 dpi; a word a scan's own text layer has at the same place too is not read twice, and only such a word keeps the scan's pixels in a page download; where the two differ, the line as it was read becomes a unit too; a page with no text (a scan, or text drawn as outlines) is read as a whole. Words under OCR confidence 60 are left out and counted in a warning; pictures with no readable text are named in a warning. Without Tesseract: a page with no text is unsupported, naming the page, and pictures get the not-read warning. Text plus a picture covering half the page or more (a scan with a recognised-text layer): read, with a warning naming the page. Text that comes out as character codes: unsupported.
- A page download is drawn from the original page: replaced items are painted light grey with the replacement written in, a picture keeps only the words that were read (the rest painted white), the reviewer's areas are painted dark grey, and the file holds pictures only. Its re-scan reads it back with OCR (`PageDownloadWriter.read_back`).
- PDF form field values are visible units, because they are part of what the reader sees; notes, link targets, properties, bookmarks, XMP metadata and field names are hidden units. Attached files, scripts, XFA forms and password-protected files are unsupported.
- The pdfminer logger is silenced, because its warnings can quote values from the file.
- XML with a document type declaration, packages over the size limits, and files that are not Word packages are unsupported.

## Acceptance (milestone M2)

Every identifier seeded in the visible and hidden parts of the generated fixtures appears in a unit of the adapter output; a scanned-page PDF fixture is read with OCR, or without Tesseract produces an `unsupported` entry that makes the gate return BLOCK; `CanonicalDocument.validate()` returns no problems for every fixture.
