"""PHI de-identification engine: Presidio orchestration with rules, spaCy, GLiNER2-PII, OpenMed
and NVIDIA GLiNER-PII detectors, all running locally."""

from . import models

models.enforce_offline()       # before any model library is imported (invariant 2)

from . import audit  # noqa: E402,F401  (silences the loggers that can quote document text, SEC-3)

from .pipeline import DEFAULT_ENGINES, ENGINES, DeidConfig, Deidentifier, DeidResult, Span  # noqa: E402

__all__ = ["DeidConfig", "Deidentifier", "DeidResult", "Span", "ENGINES", "DEFAULT_ENGINES"]
__version__ = "1.3.1"
