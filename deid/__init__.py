"""PHI de-identification prototype: Presidio orchestration with rules, spaCy, GLiNER2-PII,
NVIDIA GLiNER-PII and Azure Health Data Services engines."""

from .pipeline import DEFAULT_ENGINES, ENGINES, DeidConfig, Deidentifier, DeidResult, Span

__all__ = ["DeidConfig", "Deidentifier", "DeidResult", "Span", "ENGINES", "DEFAULT_ENGINES"]
__version__ = "1.1.0"
