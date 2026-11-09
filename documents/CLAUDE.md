# documents/: guidance for coding sessions (Dev 2)

- Output only `contracts.CanonicalDocument`; do not import from `deid/` or `app/`.
- Read from bytes in memory. Never write originals, extracted text or intermediate files to disk (CLAUDE.md invariant 4).
- Every piece of text in a file, including metadata, comments, tracked changes, annotations and hidden cells, must become a unit or an `unsupported` entry. Silent skipping is a defect.
- Export writers use `DocumentResult.redacted_units` only; they must never read `ContentUnit.text` of the original.
- Export file names come from one helper, `neutral_name()` in `documents/export.py` (to be written in M2), producing `deidentified_YYYY-MM-DD_NNNN.<ext>`; never derive a name from the source file.
- Test fixtures are generated synthetic files; never commit a real document.
- Run `python -m pytest -q tests/documents tests/contracts tests/integration` before opening a pull request.
