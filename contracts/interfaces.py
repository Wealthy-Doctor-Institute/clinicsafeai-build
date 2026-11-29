"""Interfaces each workstream implements (typing.Protocol, so no inheritance is required).

| Interface        | Implemented by | Lives in            | Called by        |
|------------------|----------------|---------------------|------------------|
| DocumentAdapter  | Dev 2          | documents/          | Dev 3 (app/engine) |
| ExportWriter     | Dev 2          | documents/          | Dev 3 (app/engine) |
| PrivacyEngine    | Dev 1          | deid/               | Dev 3 (app/engine) |
| TokenVault       | Dev 1          | deid/vault/         | Dev 1 engine, Dev 3 Restore names |
| VaultAccess      | Dev 1          | deid/vault/         | Dev 3 (app/engine) |

Integration tests in tests/integration/ exercise these boundaries end to end.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .document import CanonicalDocument, SourceType
from .findings import DocumentResult, Finding
from .vault import VaultState


@runtime_checkable
class DocumentAdapter(Protocol):
    """Reads one source format into a CanonicalDocument (R3)."""

    source_type: SourceType

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        """Parse bytes. Never writes to disk. Unreadable content goes to `unsupported`."""
        ...


class ExportNotPossible(ValueError):
    """Raised by ExportWriter.write when this document cannot be written in the requested format
    (for example characters the PDF font cannot show). Nothing is released and the job does not
    change state; the physician chooses another format (D-25)."""


@runtime_checkable
class ExportWriter(Protocol):
    """Writes the approved redacted output in an AI-ready format (R5.2)."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str,
              header: str | None = None) -> bytes:
        """fmt is one of `contracts.EXPORT_FORMATS[doc.source_type]`: "txt", "md", "csv", "docx"
        or "pdf". Uses result.redacted_units only; never original text. A "docx" or "pdf" download is
        a new file built from the redacted text (paragraphs, tables, pages), never a copy of the
        source file, so no hidden part, property or picture of the source can carry over (D-25).

        `header` is the optional first line (R5.5), built by the caller with
        `contracts.export_header_text()`. The writer puts it before the content on a line of its
        own: as `<!-- header -->` for "md", as plain text for "txt", as the first paragraph for
        "docx" and "pdf". A header with "csv" raises ValueError, because a CSV download keeps
        exactly the source columns (R5.2). The caller re-scans everything after that first line
        (R5.4), reading a "docx" or "pdf" download back with the source type's DocumentAdapter.
        Raises ExportNotPossible when this document cannot be written in this format."""
        ...


@runtime_checkable
class PrivacyEngine(Protocol):
    """Detection, transformation, verification and gate over canonical units (R4)."""

    def process_document(self, doc: CanonicalDocument) -> DocumentResult: ...

    def apply_decision(self, result: DocumentResult, finding_id: str, action: str) -> DocumentResult:
        """action is "remove" or "keep"; re-runs replacement and verification for that unit.
        A kept item stays kept: the second check does not send it back to review (D-25)."""
        ...

    def add_finding(self, doc: CanonicalDocument, result: DocumentResult, unit_id: str,
                    start: int, end: int, category: str) -> DocumentResult: ...

    def rescan_export(self, data: bytes, result: DocumentResult | None = None) -> list[Finding]:
        """Final scan of the text of the written export, as UTF-8 (R5.4). Any finding blocks the save.

        With `result`, text the reviewer kept (status "kept_by_user") is permitted where it appears
        whole: the physician's Keep is final (D-25). Every other identifier still blocks."""
        ...


@runtime_checkable
class TokenVault(Protocol):
    """Random re-identification tokens and their mapping (spec section 9; 45 CFR 164.514(c))."""

    def token_for(self, category: str, value: str, doc_id: str) -> str:
        """Return the existing token for (category, normalized value) or issue a new random one."""
        ...

    def restore(self, text: str) -> tuple[str, int, list[str]]:
        """Replace known tokens with values. Returns (text, restored_count, unknown_tokens)."""
        ...


@runtime_checkable
class VaultAccess(Protocol):
    """Setup, unlocking and upkeep of the encrypted vault (R7, spec 9.4). Desktop mode.

    Every refusal is a `contracts.VaultError` with a stable code. No method returns or logs a
    PIN, a token-to-value mapping or an original; `setup` returns the recovery passphrase once.
    """

    def state(self) -> VaultState: ...

    def setup(self, pin: str, retention_days: int) -> str:
        """Create the vault and leave it unlocked. Returns the recovery passphrase, which is
        shown once and stored nowhere (R7.5). `retention_days` has no default (D-8)."""
        ...

    def unlock(self, pin: str) -> None:
        """Open the vault for issuing tokens (R7.3). Raises wrong_pin or pin_locked."""
        ...

    def lock(self) -> None:
        """Close the vault. Safe to call in any state."""
        ...

    def check_pin(self, pin: str) -> None:
        """Ask for the PIN again before Restore names or per-patient deletion (R7.3). Counts
        towards the five-attempt lock."""
        ...

    def change_pin(self, current_pin: str, new_pin: str) -> None: ...

    def recover(self, recovery_passphrase: str, new_pin: str) -> None:
        """Regain access with the recovery passphrase and set a new PIN; leaves the vault unlocked."""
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
