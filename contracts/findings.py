"""Findings and categories (spec sections 6, 9.1; 45 CFR 164.514(b)(2)(i)(A)-(R)).

Produced by Dev 1 (privacy engine), displayed by Dev 3 (review screen), used by Dev 2 export
writers only through `DocumentResult.redacted_units`.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Literal

# Safe Harbor identifier references and names, as listed in 45 CFR 164.514(b)(2)(i).
SAFE_HARBOR_IDENTIFIERS: dict[str, str] = {
    "A": "Names",
    "B": "Geographic subdivisions smaller than a state",
    "C": "Dates (except year) and ages over 89",
    "D": "Telephone numbers",
    "E": "Fax numbers",
    "F": "Email addresses",
    "G": "Social Security numbers",
    "H": "Medical record numbers",
    "I": "Health plan beneficiary numbers",
    "J": "Account numbers",
    "K": "Certificate and license numbers",
    "L": "Vehicle identifiers and serial numbers",
    "M": "Device identifiers and serial numbers",
    "N": "Web URLs",
    "O": "IP addresses",
    "P": "Biometric identifiers",
    "Q": "Full-face photographs and comparable images",
    "R": "Any other unique identifying number, characteristic or code",
}

# Canonical categories and their Safe Harbor reference (None = not one of the 18, handled by policy).
CATEGORIES: dict[str, str | None] = {
    "PATIENT": "A", "DOCTOR": "A", "PERSON": "A",
    "STREET": "B", "CITY": "B", "ZIP": "B", "LOCATION": "B", "HOSPITAL": "B",
    "DATE": "C", "AGE": "C",
    "PHONE": "D", "FAX": "E", "EMAIL": "F", "SSN": "G", "MRN": "H", "HEALTH_PLAN": "I",
    "ACCOUNT": "J", "LICENSE": "K", "VEHICLE": "L", "DEVICE": "M", "URL": "N", "IP": "O",
    "BIOMETRIC": "P", "ID": "R", "USERNAME": "R",
    "ORGANIZATION": None, "STATE": None, "COUNTRY": None, "PROFESSION": None,
    # Contract 0.8.0 (D-46): the reviewer's own wording over a span ("Type over the shared
    # wording"); not an identifier, never tokenized, checked for identifiers when it is typed.
    "WORDING": None,
}

# Categories replaced by vault tokens (spec 9.1). DATE, AGE and ZIP are generalized, never tokenized.
TOKENIZED_CATEGORIES: frozenset[str] = frozenset({
    "PATIENT", "PERSON", "DOCTOR", "MRN", "HEALTH_PLAN", "ACCOUNT", "LICENSE", "SSN", "PHONE",
    "FAX", "EMAIL", "URL", "IP", "DEVICE", "VEHICLE", "STREET", "CITY", "LOCATION", "HOSPITAL",
    "ORGANIZATION", "ID", "USERNAME", "BIOMETRIC",
})

# The token a TokenVault issues (spec 9.1): the category and six Crockford Base32 characters (no I,
# L, O or U). Restoring a file finds tokens with this pattern (contract 0.4.0).
TOKEN_PATTERN = r"\[([A-Z_]+)-([0-9A-HJKMNP-TV-Z]{6})\]"

FindingStatus = Literal["auto", "review", "removed_by_user", "kept_by_user", "added_by_user"]


@dataclass
class Finding:
    finding_id: str
    unit_id: str
    start: int                   # offsets within ContentUnit.text
    end: int
    category: str                # key of CATEGORIES
    score: float
    detectors: list[str]
    status: FindingStatus
    replacement: str             # token, generalized value or tag
    safe_harbor_ref: str | None = None
    review_reason: str | None = None   # e.g. "low_confidence", "lowercase_name", "verifier"
    # Contract 0.12.0 (D-53): items of the same type and value form a group, valid for this file
    # only ("g12"); one decision can cover the group. None for an item no decision applies to.
    group: str | None = None
    group_size: int = 1

    def __post_init__(self) -> None:
        if self.category not in CATEGORIES:
            raise ValueError(f"unknown category {self.category!r}")
        if not (0 <= self.start < self.end):
            raise ValueError("finding offsets must satisfy 0 <= start < end")
        if self.safe_harbor_ref is None:
            self.safe_harbor_ref = CATEGORIES[self.category]


@dataclass
class DocumentResult:
    """Output of PrivacyEngine.process_document for one CanonicalDocument."""

    job_id: str
    findings: list[Finding]
    redacted_units: dict[str, str]          # unit_id -> redacted text
    gate: str                               # GateState value
    gate_reasons: dict[str, int] = field(default_factory=dict)
    engine_version: str = ""
    models: list[dict] = field(default_factory=list)   # {"name", "revision", "sha256"}

    def to_dict(self) -> dict:
        return asdict(self)


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_VERSION = re.compile(r"[0-9A-Za-z.+-]{1,32}")


# Every download format a source type can have (R5.2, decisions D-25, D-32, D-33). A job offers a
# subset, the type of the uploaded file first (`Job.export_formats`): a .md upload is "md" then
# "txt", a .jpg picture "jpg", then "pdf", "png", "md", "txt". "pdf", "png", "jpg" and "tiff" keep
# the look of the pages (contracts.PageWriter); a PDF with a text layer can also be written as a
# new PDF from its redacted text when pictures cannot be read on this computer (D-40).
EXPORT_FORMATS: dict[str, tuple[str, ...]] = {
    "txt": ("txt", "md"),
    "csv": ("csv",),
    "docx": ("docx", "md", "txt"),
    "xlsx": ("xlsx", "md", "txt"),
    "json": ("json", "md", "txt"),
    "pdf": ("pdf", "md", "txt"),
    "image": ("png", "jpg", "tiff", "pdf", "md", "txt"),
}


def export_header_text(on_date: str, engine_version: str) -> str:
    """Text of the optional first line of a download (R5.5, D-7). Names no clinic, reviewer or
    patient: only the fixed label, the date of the download (YYYY-MM-DD) and the engine version."""
    if not _ISO_DATE.fullmatch(on_date or ""):
        raise ValueError("on_date must be YYYY-MM-DD")
    if not _VERSION.fullmatch(engine_version or ""):
        raise ValueError("engine_version must be a plain version string")
    return f"Safe Harbor candidate, {on_date}, engine {engine_version}"
