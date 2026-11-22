"""Shared interface contracts for the three ClinicSafeAI workstreams.

Every workstream imports these types; none of them may redefine them. A change here is a
contract change: it needs its own pull request, a CONTRACT_VERSION bump, updated schemas and
tests, and approval from every workstream owner (see contracts/README.md).

Spec references: docs/design/PHASE1_SPEC.md sections 6 (data model), 8 (report), 10 (API).
"""

CONTRACT_VERSION = "0.4.0"

from .document import (  # noqa: E402
    Box, CanonicalDocument, ContentUnit, CoveredArea, Locator, LocatorKind, Page, SourceType,
)
from .findings import (  # noqa: E402
    CATEGORIES,
    SAFE_HARBOR_IDENTIFIERS,
    TOKEN_PATTERN,
    TOKENIZED_CATEGORIES,
    DocumentResult,
    Finding,
    FindingStatus,
    export_header_text,
)
from .jobs import ALLOWED_TRANSITIONS, EXPORT_RESCAN_REASON, GateState, JobState, can_transition  # noqa: E402
from .vault import VAULT_ERROR_CODES, VAULT_ERROR_STATUS, VaultError, VaultState  # noqa: E402
from .interfaces import (  # noqa: E402
    DocumentAdapter, ExportWriter, FileRestorer, PageWriter, PrivacyEngine, TokenVault, VaultAccess,
)

__all__ = [
    "CONTRACT_VERSION",
    "Box", "CanonicalDocument", "ContentUnit", "CoveredArea", "Locator", "LocatorKind", "Page", "SourceType",
    "CATEGORIES", "SAFE_HARBOR_IDENTIFIERS", "TOKEN_PATTERN", "TOKENIZED_CATEGORIES",
    "DocumentResult", "Finding", "FindingStatus", "export_header_text",
    "ALLOWED_TRANSITIONS", "EXPORT_RESCAN_REASON", "GateState", "JobState", "can_transition",
    "VAULT_ERROR_CODES", "VAULT_ERROR_STATUS", "VaultError", "VaultState",
    "DocumentAdapter", "ExportWriter", "FileRestorer", "PageWriter", "PrivacyEngine", "TokenVault", "VaultAccess",
]
