"""Interfaces each workstream implements (typing.Protocol, so no inheritance is required).

| Interface        | Implemented by | Lives in            | Called by        |
|------------------|----------------|---------------------|------------------|
| DocumentAdapter  | Dev 2          | documents/          | Dev 3 (app/engine) |
| ExportWriter     | Dev 2          | documents/          | Dev 3 (app/engine) |
| PrivacyEngine    | Dev 1          | deid/               | Dev 3 (app/engine) |
| TokenVault       | Dev 1          | deid/vault/         | Dev 1 engine, Dev 3 Restore names |

Integration tests in tests/integration/ exercise these boundaries end to end.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .document import CanonicalDocument, SourceType
from .findings import DocumentResult, Finding


@runtime_checkable
class DocumentAdapter(Protocol):
    """Reads one source format into a CanonicalDocument (R3)."""

    source_type: SourceType

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        """Parse bytes. Never writes to disk. Unreadable content goes to `unsupported`."""
        ...


@runtime_checkable
class ExportWriter(Protocol):
    """Writes the approved redacted output in an AI-ready format (R5.2)."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str) -> bytes:
        """fmt is "md", "txt" or "csv". Uses result.redacted_units only; never original text."""
        ...


@runtime_checkable
class PrivacyEngine(Protocol):
    """Detection, transformation, verification and gate over canonical units (R4)."""

    def process_document(self, doc: CanonicalDocument) -> DocumentResult: ...

    def apply_decision(self, result: DocumentResult, finding_id: str, action: str) -> DocumentResult:
        """action is "remove" or "keep"; re-runs replacement and verification for that unit."""
        ...

    def add_finding(self, doc: CanonicalDocument, result: DocumentResult, unit_id: str,
                    start: int, end: int, category: str) -> DocumentResult: ...

    def rescan_export(self, data: bytes) -> list[Finding]:
        """Final scan of the written export (R5.4). Any finding blocks the save."""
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
