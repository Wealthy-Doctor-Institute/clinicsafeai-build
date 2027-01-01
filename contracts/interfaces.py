"""Interfaces each workstream implements (typing.Protocol, so no inheritance is required).

| Interface        | Implemented by | Lives in            | Called by        |
|------------------|----------------|---------------------|------------------|
| DocumentAdapter  | Dev 2          | documents/          | Dev 3 (app/engine) |
| ExportWriter     | Dev 2          | documents/          | Dev 3 (app/engine) |
| PageWriter       | Dev 2          | documents/          | Dev 3 (app/engine) |
| FileRestorer     | Dev 2          | documents/          | Dev 3 Restore names |
| PrivacyEngine    | Dev 1          | deid/               | Dev 3 (app/engine) |
| TokenVault       | Dev 1          | deid/vault/         | Dev 1 engine, Dev 3 Restore names |
| VaultAccess      | Dev 1          | deid/vault/         | Dev 3 (app/engine) |

Integration tests in tests/integration/ exercise these boundaries end to end.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol, runtime_checkable

from .document import Box, CanonicalDocument, CoveredArea, SourceType
from .findings import DocumentResult, Finding
from .vault import VaultState


@runtime_checkable
class DocumentAdapter(Protocol):
    """Reads one source format into a CanonicalDocument (R3)."""

    source_type: SourceType

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        """Parse bytes. Never writes to disk. Unreadable content goes to `unsupported`."""
        ...


class Cancelled(Exception):
    """Contract 0.8.0: the work was stopped through its `progress` callback (D-46)."""


class WordingRefused(ValueError):
    """Contract 0.8.0: wording the reviewer typed contains an identifier of `category` (D-46)."""

    def __init__(self, category: str) -> None:
        super().__init__(category)
        self.category = category


class ExportNotPossible(ValueError):
    """Raised by ExportWriter.write when this document cannot be written in the requested format
    (for example characters the PDF font cannot show). Nothing is released and the job does not
    change state; the physician chooses another format (D-25)."""


@runtime_checkable
class ExportWriter(Protocol):
    """Writes the approved redacted output in an AI-ready format (R5.2)."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str,
              header: str | None = None, source: bytes | None = None) -> bytes:
        """fmt is "md", "txt", "csv", "xlsx", "docx", "json" or "pdf" (one of the job's export formats,
        `contracts.EXPORT_FORMATS`). Uses result.redacted_units only; never original text. A "docx"
        or "xlsx" download is a new file built from the redacted text, never a copy of the source, so
        no hidden part, property or picture of the source can carry over (D-25, D-33). "pdf" here is
        the plain PDF built from the redacted text of a PDF that has a text layer (D-40): the engine
        service uses it only when page downloads (PageWriter) are not available on this computer.

        Contract 0.7.0 (D-45): a "docx", "xlsx" or "csv" download of a file of the same type keeps
        the source's formatting. The writer reads the layout from `source` through an allow-list
        (Word: page size and margins, paragraph and character styles, lists, tables with their widths,
        borders and shading, headers and footers; workbook: sheet order and names, cell positions,
        fonts, fills, borders, alignment, number formats, column widths, row heights, merged cells,
        frozen panes; CSV: delimiter, quoting, line ending, byte order mark) and writes the redacted
        text into it. No text of the source is taken from `source`: every piece of text comes from
        `result.redacted_units`, and anything not on the allow-list is left out (comments, tracked
        changes, properties, fields other than page numbers, links, notes, formulas, names, charts,
        embedded objects, unknown parts). A replacement takes the formatting of the text it replaces.

        `header` is the optional first line (R5.5), built by the caller with
        `contracts.export_header_text()`. The writer puts it on a line of its own before the
        content: as `<!-- header -->` for "md", as plain text for "txt". A header with any other
        format raises ValueError, because those downloads keep the shape of the source (R5.2). The
        caller re-scans everything after that first line (R5.4).

        `source` is the uploaded file. Only "json" uses it, for the shape (objects, lists, numbers)
        the redacted values go back into; a value is taken from the source only where the redacted
        text shows it unchanged (contract 0.4.0).

        Raises ExportNotPossible when this document cannot be written in this format."""
        ...

    def read_back(self, data: bytes, fmt: str) -> list[tuple[int | None, bytes]]:
        """What the re-scan reads of a written download (R5.4), as (table, UTF-8 text) pairs: the
        file itself for "md", "txt" and "csv" (table None), one CSV text per sheet for "xlsx"
        (table = sheet index, contract 0.3.0), and all text of a "docx", "json" or text-built "pdf"
        file read as an upload is (contract 0.4.0)."""
        ...


@runtime_checkable
class PageWriter(Protocol):
    """Downloads that keep the look of the pages, for PDF and picture files (contract 0.3.0).

    Built from the original pages (`source`, the uploaded bytes): every replaced item is painted
    over at its `ContentUnit.char_boxes` and shows its replacement, the reviewer's covered areas
    are painted over, and in each picture area of a page (`Page.pictures`) only the words read from
    it stay visible. The result has pages only: no text layer, no metadata, no form fields.

    Contract 0.7.0 (D-45): a "pdf" download has a text layer that holds the redacted text and
    nothing else. For a PDF with a text layer, each page is a picture of the page with all of its
    text removed (lines, shading, shapes; pictures and covered areas painted over as above) with
    every word of the redacted text drawn on it as real text, at its place and size, in the app's
    own fonts; a replacement is fitted into the space of the text it replaces. For a scan or a
    picture file, the page picture is as above and the redacted text lies over it as an invisible
    text layer at the places it was read. No font, metadata, note, link, form field, bookmark or
    attached file of the source is carried. `read_back` returns the text layer, followed by the
    text OCR reads on the page pictures (text drawn as shapes or pictures)."""

    formats: tuple[str, ...]                 # ("pdf", "png", "jpg", "tiff")

    def item_boxes(self, doc: CanonicalDocument, result: DocumentResult) -> list[tuple[str, int, Box]]:
        """Where each item is on its page, as (finding id, page, box), one box per line of the item."""
        ...

    def page_image(self, source: bytes, doc: CanonicalDocument, result: DocumentResult,
                   areas: list[CoveredArea], page: int, shared: bool) -> bytes:
        """PNG of one page for the review screen: as uploaded (shared=False, patient data) or as it
        will be shared (shared=True; items that still need a check are painted over)."""
        ...

    def write(self, source: bytes, doc: CanonicalDocument, result: DocumentResult,
              areas: list[CoveredArea], fmt: str) -> bytes:
        """The download: "pdf" (every page) or "png" (a picture file with one page)."""
        ...

    def read_back(self, data: bytes, fmt: str, labels: Sequence[str] = ()) -> bytes:
        """The text of a finished page download, read with OCR, for the re-scan (R5.4). `labels` are
        the replacements written on the pages: a replacement that OCR misread a little is put back to
        it, so it is not taken for a missed value. Raises when the text cannot be read (OCR not
        installed or failing), so the download is not released."""
        ...


@runtime_checkable
class PrivacyEngine(Protocol):
    """Detection, transformation, verification and gate over canonical units (R4)."""

    def process_document(self, doc: CanonicalDocument,
                         progress: Callable[[int, int], bool] | None = None) -> DocumentResult:
        """Contract 0.8.0: `progress(done, total)` is called as units are checked; when it returns
        False the work stops and `Cancelled` is raised (D-46)."""
        ...

    def apply_decision(self, result: DocumentResult, finding_id: str, action: str,
                       scope: str = "one") -> DocumentResult:
        """action is "remove" or "keep" for a review item, or "undo" for an item the reviewer added
        (contract 0.3.0), which takes it out again; "reopen" (contract 0.8.0) returns a decided item
        to the state the check gave it, so a decision can be undone and done again. Re-runs
        replacement and verification. A kept item stays kept while it is kept: the second check
        does not send it back to review (D-25).

        Contract 0.12.0 (D-53): with scope "same", "remove" and "keep" also decide every item of
        the finding's group that is still to check (`Finding.group`), and the file is worked out
        again once; "reopen" with scope "same" takes back exactly the items that the last such
        decision on this finding changed. Items already decided, or replaced without a question,
        are left as they are. Raises ValueError for another scope."""
        ...

    def add_finding(self, doc: CanonicalDocument, result: DocumentResult, unit_id: str,
                    start: int, end: int, category: str) -> DocumentResult: ...

    def add_findings(self, doc: CanonicalDocument, result: DocumentResult, places: list[tuple[str, int, int]],
                     category: str) -> DocumentResult:
        """Contract 0.14.0 (D-56): mark many places, (unit_id, start, end) each, in one step: the file
        is worked out again once, and `apply_decision(finding_id, "undo", scope="same")` on any of the
        items takes them all back. Raises ValueError, with nothing marked, when one cannot be."""
        ...

    def retype_finding(self, result: DocumentResult, finding_id: str, category: str) -> DocumentResult:
        """Contract 0.8.0: give an item another type (a PERSON that is the PATIENT); it gets the
        code of its new type and counts as decided by the reviewer (D-46)."""
        ...

    def reword(self, doc: CanonicalDocument, result: DocumentResult, unit_id: str, start: int, end: int,
               text: str) -> DocumentResult:
        """Contract 0.8.0: the reviewer's own wording in place of characters start..end of a unit
        (category "WORDING"; empty text deletes them). The span holds items whole or none; raises
        WordingRefused with the category found when `text` itself contains an identifier (D-46)."""
        ...

    def rescan_export(self, data: bytes, result: DocumentResult | None = None,
                      table: int | None = None) -> list[Finding]:
        """Final scan of the text of the written export, as UTF-8 (R5.4). Any finding blocks the save.

        With `result` (the job's current result), text the reviewer kept (status "kept_by_user") is
        permitted where it appears whole: the physician's Keep is final (D-25); and a CSV export is
        checked cell by cell under that job's column plans (D-27). `table` names the sheet of a
        spreadsheet read back as CSV (ExportWriter.read_back, contract 0.3.0). Every other
        identifier still blocks."""
        ...


@runtime_checkable
class FileRestorer(Protocol):
    """Puts the stored details back into a file, such as an AI service's answer, and returns a file
    of the same type (contract 0.4.0, D-33). Works in memory; the result holds patient data and
    goes only to the person who entered the PIN."""

    kinds: tuple[str, ...]                   # "txt", "md", "csv", "json", "docx", "xlsx", "pdf", "png", ...

    def restore(self, data: bytes, kind: str, lookup: Callable[[str], str | None]) -> tuple[bytes, int, list[str]]:
        """Replace every token (`contracts.TOKEN_PATTERN`) that `lookup` knows. Returns (file,
        tokens replaced, tokens not known). Raises ValueError for a file it cannot read. A PDF or a
        picture is read with OCR; without it the call raises, as PageWriter.read_back does.
        Contract 0.7.0: a PDF with a text layer (every "pdf" page download made by the app) is
        restored from that text layer, exactly, and keeps its layout (D-45); OCR is used only for a
        page that has no text layer."""
        ...


@runtime_checkable
class TokenVault(Protocol):
    """Random re-identification tokens and their mapping (spec section 9; 45 CFR 164.514(c))."""

    def token_for(self, category: str, value: str, doc_id: str) -> str:
        """Return the existing token for (category, normalized value) or issue a new random one.

        Contract 0.13.0 (D-54): for a name type (PATIENT, DOCTOR, PERSON) the vault first looks for
        the person: a full name of two or more words that reduces to a known person's name key
        (order, titles, credentials, accents and case ignored, a generational suffix kept) gets that
        person's oldest token for this type. One person has at most one token per type. Initials and
        single words are never joined across files. Tokens stay random (SEC-5) and no token is
        reissued. Optional ability, used when an implementation has it: `joined_in(doc_id) -> int`,
        the number of this document's name tokens that were joined to a person another document
        wrote differently."""
        ...

    def restore(self, text: str) -> tuple[str, int, list[str]]:
        """Replace known tokens with values. Returns (text, restored_count, unknown_tokens).

        Contract 0.6.0: a token whose case or spacing changed on the way back is read as that token;
        each value comes back as the document the tokens belong to wrote it; `unknown_tokens` lists,
        as written, the tokens this vault does not hold and what looks like a damaged token (a
        missing bracket or character). Nothing is guessed.

        F-19, F-21: a token is read by its type and characters (`contracts.codes`), also escaped,
        emphasised, with another dash or without both brackets. `unknown_tokens` also lists a token
        that stands for different values in different documents when the text does not say which."""
        ...


@runtime_checkable
class VaultAccess(Protocol):
    """Setup, unlocking and upkeep of the encrypted vault (R7, spec 9.4). Desktop mode.

    Every refusal is a `contracts.VaultError` with a stable code. No method returns or logs a
    PIN, a token-to-value mapping or an original; `setup` returns the recovery passphrase once.
    """

    def state(self) -> VaultState: ...

    def setup(self, password: str, pin: str, retention_days: int) -> str:
        """Create the vault and leave it unlocked. Returns the recovery passphrase, which is
        shown once and stored nowhere (R7.5). `retention_days` has no default (D-8)."""
        ...

    def sign_in(self, password: str) -> None:
        """Open the vault with the password (0.19.0, F-08). Raises wrong_password, and password_locked
        for the fifth wrong one in a row and each one after it. Raises recovery_needed when the vault
        is here but this computer holds no way to its key (0.11.0), vault_other_version for a vault
        written by another version of the app, vault_damaged for a damaged file, and
        key_store_unavailable when the key store does not answer.

        Optional abilities, used when an implementation has them, and none of them raises:
        `recovery_needed() -> bool` (0.11.0), `unlock_with() -> "password" | "pin" | "earlier_pin" | None`,
        `choose_password_next() -> bool`, `wait_seconds() -> int | None` and `old_key_left() -> bool` (0.19.0)."""
        ...

    def unlock(self, pin: str) -> None:
        """Open the vault again after a lock, in the same run of the app (R7.3). Raises wrong_pin, and
        password_needed for the fifth wrong PIN in a row, twelve hours after the sign-in and when
        nobody has signed in since the app started. With a vault of 1.7.1 or earlier the vault stays
        locked until `choose_password`."""
        ...

    def choose_password(self, password: str) -> None:
        """The first password of a vault of 1.7.1 or earlier, after its PIN was accepted (0.19.0)."""
        ...

    def lock(self) -> None:
        """Close the vault. Safe to call in any state. The PIN opens it again for a while."""
        ...

    def close(self) -> None:
        """Close the vault and forget its key: the password is asked for next (0.19.0)."""
        ...

    def check_pin(self, pin: str) -> None:
        """Ask for the PIN again before Restore names or per-patient deletion (R7.3). Five wrong ones
        in a row close the vault and raise password_needed."""
        ...

    def change_pin(self, password: str, new_pin: str) -> None: ...

    def change_password(self, password: str, new_password: str) -> None: ...

    def recover(self, recovery_passphrase: str, new_password: str, new_pin: str) -> None:
        """Regain access with the recovery passphrase, with a new password and PIN; leaves the vault
        unlocked. Raises recovery_failed, and recovery_locked for five wrong passphrases in a row
        (0.6.0). A vault written by another version of the app is answered with vault_other_version
        and a damaged one with vault_damaged; neither is counted as a wrong passphrase."""
        ...

    def retention_days(self) -> int | None:
        """The retention period, or None when the vault is not unlocked."""
        ...

    def set_retention_days(self, days: int) -> None: ...

    def delete_patient(self, token: str) -> dict[str, int]:
        """Per-patient deletion by patient token (R7.4). Returns counts only:
        {"documents": n, "tokens": n, "decisions": n}."""
        ...

    def purge_if_due(self) -> dict[str, int] | None:
        """Daily retention purge (R7.4). Returns counts, or None when it is not due or the
        vault is not unlocked."""
        ...
