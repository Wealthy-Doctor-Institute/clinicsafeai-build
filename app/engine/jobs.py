"""In-memory jobs and the job state machine (R4.5, spec section 6).

Jobs live only in this process: they are discarded on delete or when the engine stops (spec 4.2).
Nothing here is written to disk.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import date

from contracts import CanonicalDocument, CoveredArea, DocumentResult, JobState, can_transition
from documents.export import neutral_name, restored_name


# What is open is in memory, so its number and its size have a limit (F-41). The screen takes 50 files at a time
# (app/ui/src/intake.ts): a second batch goes in while the first is still open.
MAX_OPEN_FILES = 200
MAX_OPEN_BYTES = 500 * 1024 * 1024
MAX_WAITING_FILES = 50


class InvalidTransition(Exception):
    """The requested job state change is not allowed by contracts.jobs."""


@dataclass
class Job:
    job_id: str
    source_type: str
    kind: str = ""                           # from the extension: txt, md, png, jpg, ... (D-33)
    state: JobState = JobState.DRAFT
    doc: CanonicalDocument | None = None
    result: DocumentResult | None = None
    approved_at: str | None = None           # UTC time of the attestation, for the report (M4)
    processed_at: str | None = None          # UTC time the file was checked, for the report
    # The uploaded bytes, kept in memory only while the file is open: page downloads and page
    # pictures are drawn from them (contract 0.3.0). Dropped with the job, as the text is.
    source: bytes = b""
    areas: list[CoveredArea] = field(default_factory=list)   # covered by the reviewer, in page downloads
    # (state of the findings, codes a page download shows by type only): counted again only after a decision
    page_codes: tuple[int, int] | None = None
    # The last download that was read back and checked, as (review state, format, header, digest of its
    # bytes), and what the check found (D-58): the same bytes are not read twice. In memory only.
    checked: tuple[tuple, tuple] | None = None
    # Contract 0.8.0 (D-46): (done, total) while checked in the background; set to stop the check.
    progress: tuple[int, int] | None = None
    cancelled: bool = False
    reached_engine: bool = False             # its text went to the engine, which may have saved codes for it
    # item -> (text, "replace" or "keep") of a decision remembered for later files, so that taking the
    # decision back forgets it (D-56). In memory only.
    taught: dict[str, tuple[str, str]] = field(default_factory=dict)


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

    def all(self) -> list[Job]:
        with self._lock:
            return list(self._jobs.values())

    def room_for(self, size: int) -> bool:
        """Whether one more file of `size` bytes can be opened."""
        with self._lock:
            waiting = sum(job.result is None for job in self._jobs.values())
            held = sum(len(job.source) for job in self._jobs.values())
            return (waiting < MAX_WAITING_FILES and len(self._jobs) - waiting < MAX_OPEN_FILES
                    and held + size <= MAX_OPEN_BYTES)

    @staticmethod
    def transition(job: Job, new: JobState) -> None:
        if not can_transition(job.state, new):
            raise InvalidTransition(f"{job.state.value} -> {new.value}")
        job.state = new
        if new is JobState.NEEDS_REVIEW:
            job.approved_at = None              # an attestation does not outlast a return to review (F-40)

    def next_report_name(self) -> str:
        """Neutral report name `report_YYYY-MM-DD_NNNN.pdf` (contract 0.2.0): nothing from the file."""
        today = date.today()
        with self._lock:
            if today.isoformat() != getattr(self, "_report_day", None):
                self._report_day, self._report_count = today.isoformat(), 0
            if self._report_count >= 9999:
                raise ValueError("no report numbers left today")
            self._report_count += 1
            return f"report_{today.isoformat()}_{self._report_count:04d}.pdf"

    def next_restored_name(self, extension: str) -> str:
        """Neutral name for a restored file, `restored_YYYY-MM-DD_NNNN.<ext>` (contract 0.4.0)."""
        today = date.today()
        with self._lock:
            if today.isoformat() != getattr(self, "_restore_day", None):
                self._restore_day, self._restore_count = today.isoformat(), 0
            name = restored_name(self._restore_count + 1, extension, today)
            self._restore_count += 1
            return name

    def next_export_name(self, extension: str) -> str:
        """Neutral download name from documents.export.neutral_name (R5.3, invariant 9). The
        counter runs per day within one engine launch. Raises ValueError after 9999 downloads in
        one day, the most the name format can number."""
        today = date.today()
        with self._lock:
            if today.isoformat() != self._export_day:
                self._export_day, self._export_count = today.isoformat(), 0
            name = neutral_name(self._export_count + 1, extension, today)
            self._export_count += 1
            return name
