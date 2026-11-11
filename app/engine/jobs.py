"""In-memory jobs and the job state machine (R4.5, spec section 6).

Jobs live only in this process: they are discarded on delete or when the engine stops (spec 4.2).
Nothing here is written to disk.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import date

from contracts import CanonicalDocument, DocumentResult, JobState, can_transition


class InvalidTransition(Exception):
    """The requested job state change is not allowed by contracts.jobs."""


@dataclass
class Job:
    job_id: str
    source_type: str
    state: JobState = JobState.DRAFT
    doc: CanonicalDocument | None = None
    result: DocumentResult | None = None
    approved_at: str | None = None           # UTC time of the attestation, for the report (M4)


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._export_day = ""
        self._export_count = 0

    def create(self, source_type: str) -> Job:
        job = Job(uuid.uuid4().hex, source_type)       # random id, never derived from the file
        with self._lock:
            self._jobs[job.job_id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def delete(self, job_id: str) -> bool:
        with self._lock:
            return self._jobs.pop(job_id, None) is not None

    @staticmethod
    def transition(job: Job, new: JobState) -> None:
        if not can_transition(job.state, new):
            raise InvalidTransition(f"{job.state.value} -> {new.value}")
        job.state = new

    def next_export_name(self, extension: str) -> str:
        """Neutral download name `deidentified_YYYY-MM-DD_NNNN.<ext>` (R5.3, invariant 9). The
        counter runs per day within one engine launch; documents.export.neutral_name replaces
        this in M2."""
        today = date.today().isoformat()
        with self._lock:
            if today != self._export_day:
                self._export_day, self._export_count = today, 0
            self._export_count += 1
            return f"deidentified_{today}_{self._export_count:04d}.{extension}"
