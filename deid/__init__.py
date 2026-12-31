"""PHI de-identification engine: Presidio orchestration with rules, spaCy, GLiNER2-PII, OpenMed
and NVIDIA GLiNER-PII detectors, all running locally."""

from . import models

models.enforce_offline()       # before any model library is imported (invariant 2)

from . import audit  # noqa: E402,F401  (silences the loggers that can quote document text, SEC-3)

__all__ = ["DeidConfig", "Deidentifier", "DeidResult", "Span", "ENGINES", "DEFAULT_ENGINES"]
__version__ = "1.7.1"


def __getattr__(name: str):
    """The pipeline is loaded when something asks for it: it brings spaCy and torch, seconds the vault
    and the PIN screen do not need to wait for (R1.2, D-58)."""
    if name in __all__:
        from . import pipeline
        return getattr(pipeline, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
