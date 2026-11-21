"""Release decisions shared by every output path (CLI, Streamlit, desktop engine and service).

`release_gate` decides the gate of a document, and the functions below decide what a gate status
allows, so a new screen cannot treat BLOCK as reviewable (invariant 7, R4.5). Unknown or missing
statuses are treated as BLOCK. "Passed the checks" (gate PASS) is not an approval: only a
reviewer's attestation in the review screen approves a file.
"""

from __future__ import annotations

from collections.abc import Mapping

from contracts import GateState

STATUSES = ("PASS", "REVIEW", "BLOCK")
BLOCK_REASONS = ("unsupported_content", "scanned_page", "detector_error", "timeout")   # R4.5
PASSED_FOLDER = "passed_checks"


def release_gate(reasons: Mapping[str, int], blocks: Mapping[str, int] | None = None) -> GateState:
    """The gate of one document: BLOCK when a blocking reason is present, whether reported as a
    block or among the reasons; REVIEW while any other reason is outstanding; PASS when none is.
    The pipeline (CLI, Streamlit), the desktop engine and the engine service all decide it here."""
    if blocks or any(key in BLOCK_REASONS for key in reasons):
        return GateState.BLOCK
    return GateState.REVIEW if reasons else GateState.PASS


def gate_status(result) -> str:
    """The gate status of a DeidResult (or a gate dict); anything unexpected is BLOCK."""
    gate = result if isinstance(result, dict) else getattr(result, "gate", None)
    status = gate.get("status") if isinstance(gate, dict) else None
    return status if status in STATUSES else "BLOCK"


def download_allowed(status: str, acknowledged: bool) -> bool:
    """PASS always; REVIEW only after the reviewer acknowledges the flagged items; BLOCK never."""
    if status == "PASS":
        return True
    if status == "REVIEW":
        return bool(acknowledged)
    return False


def batch_folder(status: str, include_review: bool) -> str | None:
    """Zip folder for a batch result, or None when the file must be left out. Files that passed
    the checks go in passed_checks/: nobody has approved them."""
    if status == "PASS":
        return PASSED_FOLDER
    if status == "REVIEW" and include_review:
        return "needs_review"
    return None
