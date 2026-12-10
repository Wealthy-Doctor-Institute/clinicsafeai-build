# documents/: guidance for coding sessions (Dev 2)

- Output only `contracts.CanonicalDocument`; do not import from `deid/` or `app/`.
- Read from bytes in memory. Never write originals, extracted text or intermediate files to disk (CLAUDE.md invariant 4).
- Every piece of text in a file, including metadata, comments, tracked changes, annotations and hidden cells, must become a unit or an `unsupported` entry. Silent skipping is a defect.
- Export writers use `DocumentResult.redacted_units` only; they must never read `ContentUnit.text` of the original. Writers that keep the source's formatting (D-45) read the source's layout through an allow-list (run lengths, styles, positions) and place each character of the redacted text with `documents/_styled.py`; they never write a character of the source's text.
- The page writer (`page_writer.py`) draws from the original pixels and the units' character boxes only; it never writes original unit text into a page. The real-text PDF writer (D-45) draws a picture of each page with all its text removed and writes only the redacted text on it. Pictures go to Tesseract through standard input and its words come back through standard output (`ocr.py`); never pass a file path or write a picture, a page or OCR text to disk, and never log Tesseract's messages (they can quote the picture).
- A built app runs only its own or an installed Tesseract, never one found through the PATH (`ocr._candidates`).
- Downloads in the upload's own type (D-33, D-45): the Word and workbook writers build a new package from redacted units, rebuilding the source's layout element by element through allow-lists (`docx_layout.py`, `xlsx_layout.py`); the JSON writer takes only the shape from the upload, and a value or key from it only where the redacted text shows it unchanged. Never copy a part of the uploaded package into a download.
- Restoring a file (`restore.py`) works on a file the physician gives back and returns patient data: never log what it replaces, and match a code read from a page only by exact look-ups (at most two look-alike characters and 150 look-ups for one word, D-44), never by distance. A PDF the app made is restored from its text layer (D-45).
- Export file names come from one helper, `neutral_name()` in `documents/export.py` (to be written in M2), producing `deidentified_YYYY-MM-DD_NNNN.<ext>`; never derive a name from the source file.
- Test fixtures are generated synthetic files; never commit a real document.
- Run `python -m pytest -q tests/documents tests/contracts tests/integration` before opening a pull request.
