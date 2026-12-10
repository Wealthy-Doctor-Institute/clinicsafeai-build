"""Job lifecycle and release gate states (spec R4.5, section 6).

Owned jointly: Dev 1 computes the gate, Dev 3 drives the job state machine and shows the
plain-language labels in spec section 7.3.
"""

from __future__ import annotations

from enum import Enum


class GateState(str, Enum):
    PASS = "PASS"        # physician sees: "Ready to share"
    REVIEW = "REVIEW"    # physician sees: "Needs your check"
    BLOCK = "BLOCK"      # physician sees: "Can't be shared yet"


class JobState(str, Enum):
    DRAFT = "DRAFT"
    PROCESSING = "PROCESSING"   # contract 0.8.0: read and checked in the background, with progress (D-46)
    DETECTED = "DETECTED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    APPROVED = "APPROVED"
    EXPORTED = "EXPORTED"
    BLOCKED = "BLOCKED"


ALLOWED_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.DRAFT: frozenset({JobState.PROCESSING, JobState.DETECTED, JobState.BLOCKED}),
    JobState.PROCESSING: frozenset({JobState.DETECTED, JobState.BLOCKED}),
    JobState.DETECTED: frozenset({JobState.NEEDS_REVIEW, JobState.BLOCKED}),
    # A reviewer may resolve items (stay), approve, or hit a blocking condition.
    JobState.NEEDS_REVIEW: frozenset({JobState.NEEDS_REVIEW, JobState.APPROVED, JobState.BLOCKED}),
    # A failed export re-scan (R5.4) sends the job back to review, on the first download
    # (APPROVED) and on a repeat download (EXPORTED) alike.
    JobState.APPROVED: frozenset({JobState.EXPORTED, JobState.NEEDS_REVIEW, JobState.BLOCKED}),
    JobState.EXPORTED: frozenset({JobState.EXPORTED, JobState.NEEDS_REVIEW}),
    JobState.BLOCKED: frozenset(),                         # fail closed: a blocked job is never released
}


# Gate reason set by the engine service when the re-scan of a written download finds something
# (R5.4). The job goes to NEEDS_REVIEW with gate REVIEW and gate_reasons {EXPORT_RESCAN_REASON: n},
# so it cannot be approved again as it stands. The reason is cleared the next time the reviewer
# removes, keeps or adds an item, when the engine works the gate out afresh.
EXPORT_RESCAN_REASON = "export_rescan"


def can_transition(current: JobState, new: JobState) -> bool:
    return new in ALLOWED_TRANSITIONS[current]
