"""Release decisions shared by every output path (CLI, Streamlit, engine service).

One place decides what a gate status allows, so a new screen cannot treat BLOCK as reviewable
(invariant 7, R4.5). Unknown or missing statuses are treated as BLOCK.
"""

from __future__ import annotations

STATUSES = ("PASS", "REVIEW", "BLOCK")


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
    """Zip folder for a batch result, or None when the file must be left out."""
    if status == "PASS":
        return "approved"
    if status == "REVIEW" and include_review:
        return "needs_review"
    return None
