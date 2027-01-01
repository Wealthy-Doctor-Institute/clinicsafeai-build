"""Shared interface contracts for the three ClinicSafeAI workstreams.

Every workstream imports these types; none of them may redefine them. A change here is a
contract change: it needs its own pull request, a CONTRACT_VERSION bump, updated schemas and
tests, and approval from every workstream owner (see contracts/README.md).

Spec references: docs/design/PHASE1_SPEC.md sections 6 (data model), 8 (report), 10 (API).
"""

CONTRACT_VERSION = "0.19.0"

from .clinic import ACCOUNT_ID, LOGIN, ROLES, SHARED_ID  # noqa: E402
from .document import (  # noqa: E402
    MARK_KINDS, Box, CanonicalDocument, ContentUnit, CoveredArea, Locator, LocatorKind, Page, SourceType,
)
from .findings import (  # noqa: E402
    CATEGORIES,
    SAFE_HARBOR_IDENTIFIERS,
    EXPORT_FORMATS,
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
    Cancelled, DocumentAdapter, ExportNotPossible, ExportWriter, FileRestorer, PageWriter, PrivacyEngine, TokenVault,
    VaultAccess, WordingRefused,
)
from .workspace import (  # noqa: E402
    DEFAULT_HISTORY_RETENTION_DAYS, DEFAULT_PREFERENCES, DENSITIES, HISTORY_COUNTS, HISTORY_FIELDS,
    HISTORY_RETENTION_DAYS, HISTORY_SOURCES, LANGUAGES, SAME_FORMAT, TASK_ID, TESTLAB_CORPORA, TESTLAB_NOTES,
    validate_history_record, validate_preferences, validate_restored_day,
)

__all__ = [
    "CONTRACT_VERSION",
    "ACCOUNT_ID", "LOGIN", "ROLES", "SHARED_ID",
    "MARK_KINDS", "Box", "CanonicalDocument", "ContentUnit", "CoveredArea", "Locator", "LocatorKind", "Page", "SourceType",
    "CATEGORIES", "SAFE_HARBOR_IDENTIFIERS", "TOKEN_PATTERN", "TOKENIZED_CATEGORIES",
    "DocumentResult", "EXPORT_FORMATS", "Finding", "FindingStatus", "export_header_text",
    "ALLOWED_TRANSITIONS", "EXPORT_RESCAN_REASON", "GateState", "JobState", "can_transition",
    "VAULT_ERROR_CODES", "VAULT_ERROR_STATUS", "VaultError", "VaultState",
    "Cancelled", "DocumentAdapter", "ExportNotPossible", "ExportWriter", "FileRestorer", "PageWriter",
    "PrivacyEngine", "TokenVault", "VaultAccess", "WordingRefused",
    "DEFAULT_HISTORY_RETENTION_DAYS", "DEFAULT_PREFERENCES", "DENSITIES", "HISTORY_COUNTS", "HISTORY_FIELDS",
    "HISTORY_RETENTION_DAYS", "HISTORY_SOURCES", "LANGUAGES", "SAME_FORMAT", "TASK_ID", "TESTLAB_CORPORA",
    "TESTLAB_NOTES", "validate_history_record", "validate_preferences", "validate_restored_day",
]
