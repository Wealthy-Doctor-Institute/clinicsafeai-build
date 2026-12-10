"""Workflow behind the local API: upload, review, approve, export, restore (spec sections 6, 10).

No HTTP here. `main.py` turns these methods into the routes of contracts/api/openapi.yaml. The
service reaches `documents/` and `deid/` only through the protocols in contracts/interfaces.py.
Every method takes `log`, a dict of PHI-free fields for the audit event of the call.
"""

from __future__ import annotations

import io
import json
import re
import threading
import time
from dataclasses import asdict
from datetime import date, datetime, timezone
from typing import Callable

from contracts import (
    CATEGORIES, CONTRACT_VERSION, EXPORT_RESCAN_REASON, VAULT_ERROR_STATUS, CoveredArea, DocumentResult,
    ExportNotPossible, GateState, JobState, PrivacyEngine, TokenVault, VaultAccess, VaultError, VaultState,
    export_header_text,
)
from deid import audit
from contracts import Cancelled, WordingRefused
from documents import pages as page_pictures
from documents.ocr import OcrUnavailable
from deid.release import release_gate
from deid.report import build_report, load_benchmark

from . import report_pdf

from .jobs import Job, JobStore
from .registry import FORMATS_BY_KIND, PAGE_FORMATS, SINGLE_PAGE_FORMATS, SOURCE_TYPES, Registry, kind_of
from .testlab import TestLab, sample_text
from .workspace import HistoryStore, PreferencesStore

MEDIA_TYPES = {"md": "text/markdown", "txt": "text/plain", "csv": "text/csv", "json": "application/json",
               "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
               "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
               "pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "tiff": "image/tiff"}
TEXT_FORMATS = ("md", "txt", "csv")
MAX_AREAS = 500                  # areas a reviewer can cover in one file
MAX_EVERYWHERE = 2000            # places one "mark every place" can add
# One check reads at most this much text (QA-027): far more than a chart, and the detectors' own
# limit for one stretch of text. More is refused when the file is added, with a message that says so.
MAX_TEXT_CHARACTERS = 1_000_000
# Word and Excel files that can hold macros: named when refused, so the physician knows why (QA-031).
MACRO_EXTENSIONS = (".docm", ".dotm", ".xlsm", ".xltm", ".xlsb")

# SEC-7 automatic lock: after this long without an authenticated call the engine locks the vault
# and discards the open files, as the Lock button does. The review screen locks itself after the
# same time without input and, while someone works, makes a status call at most once a minute.
IDLE_LOCK_SECONDS = 15 * 60


# code -> (HTTP status, plain-language message that says what to do next; spec 7.3). No PHI.
PROBLEMS: dict[str, tuple[int, str]] = {
    "unauthorized": (401, "This request was not accepted. Please restart the app and try again."),
    "bad_host": (400, "This request was not accepted. Please restart the app and try again."),
    "not_found": (404, "That action is not available. Please restart the app and try again."),
    "method_not_allowed": (405, "That action is not available. Please restart the app and try again."),
    "invalid_request": (422, "That request could not be read. Please try again."),
    "file_too_large": (413, "This file is too large to check. Please split it into smaller files and try again."),
    "unsupported_type": (415, "This type of file is not supported yet. Please use a text, Word, Excel, CSV, PDF or "
                              "picture (PNG, JPEG, TIFF) file."),
    "unreadable_file": (415, "This file could not be read. Please check that it opens normally, then try again."),
    "macro_file": (415, "Word and Excel files that can hold macros (.docm, .xlsm) are not read, so this file can't "
                        "be shared. Save it as .docx or .xlsx, then add it again."),
    "empty_file": (422, "This file is empty: there is no text in it to check."),
    "nothing_read": (422, "No text could be read in this file, so it can't be checked or shared. A scanned page or "
                          "a picture needs text that can be read; handwriting is not read."),
    "page_too_large": (413, "This page is too large to show here. It can still be checked and shared as text."),
    "text_too_long": (413, "This is too much text to check in one go: more than 1,000,000 characters. Please "
                           "split it into smaller parts and check each one."),
    "covered_text": (409, "An area you covered holds text. Covered areas are painted over in a PDF or picture "
                          "download only, so this download would still contain that text. Choose the PDF or "
                          "picture download, or mark the words in the text so they are replaced everywhere."),
    "job_not_found": (404, "This file is no longer open. Please add it again."),
    "finding_not_found": (404, "That item is no longer in this file. Please refresh and try again."),
    "unit_not_found": (404, "That part of the file could not be found. Please refresh and try again."),
    "wrong_state": (409, "This file can't be changed right now. Please add it again to start over."),
    "not_a_review_item": (409, "That item can't be changed this way. A word you marked yourself is taken back "
                               "with Take back; any other replaced word can be kept hidden or shown as written."),
    "page_not_found": (404, "That page could not be found. Please refresh and try again."),
    "invalid_area": (422, "That area could not be used. Please draw it again on the page."),
    "area_not_found": (404, "That covered area is no longer in this file. Please refresh and try again."),
    "too_many_areas": (422, "No more areas can be covered in this file."),
    "needs_ocr": (422, "Reading PDF pages and pictures needs the text recognition component, which is not "
                       "installed on this computer. Please choose a text download, or contact support."),
    "restore_type": (415, "Names can be restored in the types of file this app works with: text, Word, Excel, "
                          "CSV, PDF and pictures (PNG, JPEG, TIFF). Please choose one of those."),
    "restore_unreadable": (422, "This file could not be read to restore names. Please check that it opens "
                                "normally, or paste the text instead."),
    "unknown_category": (422, "Please choose a type for the selected text from the list."),
    # editing (contract 0.8.0, D-46)
    "wording_has_identifier": (422, "Your wording contains a detail that identifies a person (a name, number, date "
                                    "or place). Please write it without that detail."),
    "edit_cuts_item": (422, "Your selection cuts through a replaced item. Please select the whole item, or text "
                            "beside it."),
    "nothing_there": (422, "There is no text in the box you drew. Please draw it around the words to mark."),
    "cancelled": (409, "This file was stopped before its check finished. Please add it again."),
    # picture checks, table risk, word lists (contract 0.9.0, D-47)
    "column_not_found": (422, "That column can't be made coarser. Choose a column of ages, years, ZIP codes, race or "
                              "diagnoses."),
    "invalid_word_lists": (422, "A word list could not be saved. Each always-replace entry needs a type; a never-replace "
                                "entry must be a word or a name, not a number, a date, an email or a web address."),
    "word_lists_not_available": (501, "Word lists are not available in this mode."),
    "invalid_selection": (422, "That selection could not be used. Please select the text again."),
    "not_ready": (409, "Some items still need your check. Please review them, then approve."),
    "attestation_required": (409, "Please tick the confirmation box before you approve."),
    "not_approved": (409, "This file has not been approved yet. Please review and approve it first."),
    "format_not_allowed": (422, "That download format is not available for this file. Please choose another."),
    "header_not_available": (422, "The header line is not available yet. Please download without it."),
    "format_not_possible": (422, "This file can't be saved in that format. Please choose Word or plain text instead."),
    "export_not_available": (501, "Downloads are not available in this version. Please contact support."),
    "export_blocked": (409, "The download was stopped because it may still contain patient details. "
                            "Please review the file again."),
    "report_not_available": (501, "The report is not available in this version yet."),
    "restore_not_available": (403, "Restoring names is not set up on this computer yet. Please contact support."),
    "pin_required": (403, "That PIN was not accepted. Please enter your PIN and try again."),
    # vault (contract 0.2.0, spec 9.4): codes from contracts.VAULT_ERROR_STATUS
    "vault_not_set_up": (409, "ClinicSafeAI is not set up on this computer yet. Please choose your PIN first."),
    "vault_exists": (409, "ClinicSafeAI is already set up on this computer."),
    "vault_locked": (423, "ClinicSafeAI is locked. Please enter your PIN to continue."),
    "wrong_pin": (403, "That PIN was not accepted. Please try again."),
    "pin_locked": (423, "Too many wrong PINs. Please wait a few minutes, then try again."),
    "recovery_failed": (403, "That recovery passphrase did not work. Please check it and try again."),
    "recovery_locked": (423, "Too many wrong recovery passphrases. Please wait a few minutes, then try again."),
    "invalid_pin": (422, "Please choose a PIN of 6 to 64 characters."),
    "invalid_retention": (422, "Please enter how many days to keep records: a whole number from 1 to 3650."),
    "invalid_token": (422, "Please enter a patient code, for example [PATIENT-7K3Q9F]."),
    "vault_not_available": (501, "The vault is not available in this mode."),
    "internal_error": (500, "Something went wrong while checking this file. Please try again or contact support."),
    # workspace (contract 0.4.0)
    "task_not_found": (404, "That task is no longer in the history. Please refresh the list."),
    "invalid_preferences": (422, "That setting could not be saved. Please check the values and try again."),
    "testlab_busy": (409, "A test is already running. Please wait for it to finish."),
    "testlab_not_found": (404, "That test result is no longer available. Please run the test again."),
    "testlab_not_available": (501, "The test lab is not available in this mode."),
}


MAX_REFUSED = 200                      # reasons kept for files refused in the background
PREVIEW_DPI = 110                      # the download preview, as the page pictures of the review screen


class Problem(Exception):
    """A refused request: stable code, plain-language message, optional reason counts."""

    def __init__(self, code: str, reasons: dict[str, int] | None = None, status: int | None = None,
                 retry_after_seconds: int | None = None, message: str | None = None):
        super().__init__(code)
        self.code = code
        self.status, self.message = PROBLEMS[code]
        if message:                         # fixed text from an adapter: why this file is not read. No PHI.
            self.message = message
        if status is not None:
            self.status = status
        self.reasons = reasons
        self.retry_after_seconds = retry_after_seconds

    @classmethod
    def from_vault(cls, exc: VaultError, status: int | None = None) -> "Problem":
        return cls(exc.code, status=status or VAULT_ERROR_STATUS[exc.code],
                   retry_after_seconds=exc.retry_after_seconds)

    def body(self) -> dict:
        out = {"code": self.code, "message": self.message}
        if self.reasons:
            out["reasons"] = self.reasons
        if self.retry_after_seconds is not None:
            out["retry_after_seconds"] = self.retry_after_seconds
        return out


class EngineService:
    def __init__(self, engine: PrivacyEngine, vault: TokenVault, registry: Registry, token: str,
                 pin_check: Callable[[str], bool] | None = None,
                 models_verified: Callable[[], bool] = lambda: False, engine_version: str = "",
                 vault_access: VaultAccess | None = None, idle_lock_seconds: float = IDLE_LOCK_SECONDS,
                 history: HistoryStore | None = None, preferences: PreferencesStore | None = None,
                 lab_engine: Callable[[], object] | None = None):
        self.engine = engine
        self.vault = vault
        self.access = vault_access
        self.registry = registry
        self.token = token
        self.pin_check = pin_check           # None until the vault PIN exists (M3): restore is refused
        self.models_verified = models_verified
        self.engine_version = engine_version
        self.jobs = JobStore()
        self._lock = threading.Lock()        # one engine call at a time (single reviewer per engine)
        self.preferences = preferences if preferences is not None else PreferencesStore()
        self.history = history if history is not None else HistoryStore(
            retention_days=lambda: self.preferences.get()["history_retention_days"])
        self.lab = TestLab(lab_engine, self._lock)
        # A lock and a new job never interleave: the unlock check and the job's registration, and
        # its result, happen under `_admission`, and every lock starts a new vault session. A file
        # still being read or checked when the vault locks is discarded when it finishes.
        self._admission = threading.Lock()
        self._vault_session = 0
        # Files checked in the background (contract 0.8.0, D-46): one at a time, in the order
        # they came; a refusal is kept until it has been asked for once.
        self._queue: list[tuple] = []
        self._queue_ready = threading.Condition()
        self._worker: threading.Thread | None = None
        self._refused: dict[str, Problem] = {}
        self._downloads: dict[str, tuple[int, bytes]] = {}       # job -> (state, PDF download) for previews
        self._lists_session = -1                 # vault session whose word lists the engine has (D-47)
        self.idle_lock_seconds = idle_lock_seconds
        self._last_activity = time.monotonic()

    # -- automatic lock (SEC-7) --------------------------------------------------------------
    def record_activity(self) -> None:
        """An authenticated call arrived: the screen is in use."""
        self._last_activity = time.monotonic()

    def lock_if_idle(self, now: float | None = None) -> dict | None:
        """Lock the vault, discarding the open files, once `idle_lock_seconds` have passed since
        the last authenticated call. Returns the audit fields of the lock, or None when it did not lock."""
        if self.access is None or self.access.state() is not VaultState.UNLOCKED:
            return None
        idle = (time.monotonic() if now is None else now) - self._last_activity
        if idle < self.idle_lock_seconds:
            return None
        log: dict = {}
        self.vault_lock(log)
        return log

    # -- status ------------------------------------------------------------------------------
    def health(self, log: dict) -> dict:
        verified = bool(self.models_verified())
        return {"status": "ok" if verified else "degraded", "engine_version": self.engine_version,
                "contract_version": CONTRACT_VERSION, "models_verified": verified,
                "text_recognition": self._ocr_available()}

    def _ocr_available(self) -> bool:
        """Whether pictures can be read (Tesseract installed): page downloads need it."""
        check = getattr(self.registry, "ocr_available", None)
        return bool(check()) if callable(check) else False

    # -- jobs --------------------------------------------------------------------------------
    def create_job(self, file_name: str | None, data: bytes, log: dict, origin: str = "file",
                   wait: bool = True) -> dict:
        """Read and check an uploaded file. With `wait` False (contract 0.8.0, D-46) the job is
        answered at once in state PROCESSING and checked in the background, one file at a time."""
        with self._admission:
            self._require_unlocked()             # no codes can be issued while locked
            adapter = self.registry.adapter_for(file_name)  # the name is used for its extension only
            if adapter is None:
                macros = isinstance(file_name, str) and file_name.lower().endswith(MACRO_EXTENSIONS)
                raise Problem("macro_file" if macros else "unsupported_type")
            log["file_type"] = adapter.source_type
            job = self.jobs.create(adapter.source_type)
            job.kind = kind_of(file_name) or ""
            session = self._vault_session
            if not wait:
                self.jobs.transition(job, JobState.PROCESSING)
                job.progress = (0, 0)
                job.source = data
                with self._queue_ready:
                    self._queue.append((job.job_id, adapter, data, origin, session))
                    self._queue_ready.notify()
                    if self._worker is None or not self._worker.is_alive():
                        self._worker = threading.Thread(target=self._work, name="checks", daemon=True)
                        self._worker.start()
                return self._job_json(job)
        return self._check(job, adapter, data, log, origin, session)

    def _work(self) -> None:
        """The background checks: one file at a time, in the order they came."""
        while True:
            with self._queue_ready:
                while not self._queue:
                    if not self._queue_ready.wait(timeout=60):
                        if not self._queue:
                            self._worker = None
                            return
                job_id, adapter, data, origin, session = self._queue.pop(0)
            job = self.jobs.get(job_id)
            if job is None or job.cancelled:
                continue
            log: dict = {"file_type": adapter.source_type}
            outcome = "ok"
            try:
                self._check(job, adapter, data, log, origin, session, background=True)
            except Cancelled:
                outcome = "refused"
                log["reason"] = "cancelled"
            except Problem as problem:
                outcome = "refused"
                log["reason"] = problem.code
                if not job.cancelled:
                    self._refused[job_id] = problem
                    while len(self._refused) > MAX_REFUSED:
                        self._refused.pop(next(iter(self._refused)))
            except Exception as exc:             # never let an error message reach a log
                outcome = "error"
                log["error_type"] = type(exc).__name__
                self._refused[job_id] = Problem("internal_error")
                self._discard(job_id)
            try:
                audit.event("job_checked", outcome=outcome, user_id="local", request_id=audit.new_id(), **log)
            except Exception:
                pass

    def _progress(self, job: Job) -> Callable[[int, int], bool]:
        def report(done: int, total: int) -> bool:
            job.progress = (done, total)
            if job.cancelled or self.jobs.get(job.job_id) is not job:   # stopped, or the vault locked
                return False
            # Let a review call on another file in between: the engine works one call at a time.
            self._lock.release()
            try:
                time.sleep(0)
            finally:
                self._lock.acquire()
            return not job.cancelled and self.jobs.get(job.job_id) is job
        return report

    def _check(self, job: Job, adapter, data: bytes, log: dict, origin: str, session: int,
               background: bool = False) -> dict:
        job.processed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        job.source = data
        try:
            job.doc = adapter.read(data, job.job_id)
        except Exception as exc:
            self.jobs.delete(job.job_id)
            log["error_type"] = type(exc).__name__
            raise Problem("unreadable_file") from None
        refusal = self._nothing_to_check(job.doc)
        if refusal is not None:                 # no task: there is nothing to review or share (QA-026, QA-027, QA-031)
            self.jobs.delete(job.job_id)
            log["error_type"] = refusal.code
            raise refusal
        if job.cancelled:
            raise Cancelled()
        self._load_word_lists()                  # the clinic's lists, for this and every later file (D-47)
        try:
            with self._lock:
                if background:
                    job.result = self.engine.process_document(job.doc, progress=self._progress(job))
                else:
                    job.result = self.engine.process_document(job.doc)
        except Cancelled:
            self.jobs.delete(job.job_id)
            raise
        except Exception as exc:                # fail closed: the job exists but can never be released
            log["error_type"] = type(exc).__name__
            blocks = {"detector_error": 1}
            job.result = DocumentResult(job.job_id, [], {u.unit_id: "" for u in job.doc.units},
                                        release_gate(blocks, blocks).value, blocks, self.engine_version)
        with self._admission:
            if session != self._vault_session:  # the vault locked while this file was read or checked
                self._discard(job.job_id)
                raise Problem("vault_locked")
            if job.cancelled or self.jobs.get(job.job_id) is not job:
                forget = getattr(self.engine, "forget", None)
                if callable(forget):
                    forget(job.job_id)
                raise Cancelled()
            job.progress = None
            self.jobs.transition(job, JobState.DETECTED)
            blocked = job.result.gate == GateState.BLOCK.value
            self.jobs.transition(job, JobState.BLOCKED if blocked else JobState.NEEDS_REVIEW)
        log.update(audit.from_document_result(job.result, job.source_type))
        source = "paste" if origin == "paste" and job.source_type == "txt" else job.source_type
        self.history.start(job.job_id, source, job.result, self.engine_version or "0.0.0", job.state.value)
        return self._job_json(job)

    @staticmethod
    def _nothing_to_check(doc) -> Problem | None:
        """Why a file that was read is not opened at all, or None. A file with no text of its own
        gives the reviewer nothing to check and nothing to share: an empty file, a damaged or
        protected one (the adapter's own fixed explanation is shown), or a scan or picture in
        which no text could be read. Too much text is refused before the detectors run."""
        visible = [u for u in doc.units if not u.hidden]
        if sum(len(u.text) for u in doc.units) > MAX_TEXT_CHARACTERS:
            return Problem("text_too_long")
        if visible:
            return None
        if doc.unsupported:
            return Problem("unreadable_file", message=f"{doc.unsupported[0]} This file can't be checked or shared.")
        return Problem("nothing_read" if doc.pages else "empty_file")

    def get_job(self, job_id: str, log: dict) -> dict:
        refused = self._refused.get(job_id)
        if refused is not None:                  # refused in the background: said with its reason until removed
            raise refused
        job = self._job(job_id, processing_ok=True)
        log.update(file_type=job.source_type, gate=job.result.gate if job.result else None)
        return self._job_json(job)

    def delete_job(self, job_id: str, log: dict) -> None:
        if self._refused.pop(job_id, None) is not None:
            return                               # a file refused in the background: its reason is removed
        job = self._job(job_id, allow_locked=True, processing_ok=True)   # removing patient data is allowed while locked
        log["file_type"] = job.source_type
        if job.state is JobState.PROCESSING:
            job.cancelled = True                 # the check stops at its next unit; nothing of it is kept
            with self._queue_ready:
                self._queue = [q for q in self._queue if q[0] != job_id]
            self.jobs.delete(job_id)
            return
        self._discard(job_id)

    def _discard(self, job_id: str) -> None:
        self._downloads.pop(job_id, None)
        job = self.jobs.get(job_id)
        self.jobs.delete(job_id)
        self.history.discard(job_id, job.state.value if job is not None else "DRAFT")
        forget = getattr(self.engine, "forget", None)
        if callable(forget):
            forget(job_id)

    def view(self, job_id: str, log: dict) -> dict:
        job = self._job(job_id)
        log["file_type"] = job.source_type
        by_unit: dict[str, list] = {}
        for finding in job.result.findings:
            by_unit.setdefault(finding.unit_id, []).append(finding)
        units = []
        for unit in job.doc.units:
            findings = sorted(by_unit.get(unit.unit_id, []), key=lambda f: (f.start, f.end))
            redacted = job.result.redacted_units.get(unit.unit_id, "")
            units.append({
                "unit_id": unit.unit_id, "locator": asdict(unit.locator), "hidden": unit.hidden,
                "original": unit.text, "redacted": redacted,
                "highlights_original": [_highlight(f, f.start, f.end) for f in findings],
                "highlights_redacted": _redacted_highlights(unit.text, redacted, findings),
            })
        writer = self.registry.page_writer
        boxes = writer.item_boxes(job.doc, job.result) if writer is not None and job.doc.pages else []
        return {"units": units,
                "pages": [{"number": p.number, "width": p.width, "height": p.height,
                           "marks": [{"kind": k, "box": list(b)} for k, b in p.marks]} for p in job.doc.pages],
                "page_boxes": [{"finding_id": f, "page": n, "box": list(b)} for f, n, b in boxes],
                "areas": [_area_json(a) for a in job.areas]}

    def page_image(self, job_id: str, page: int, version: str, log: dict) -> bytes:
        """One page as a PNG: as uploaded, or as it will be shared (contract 0.3.0). Patient data."""
        job = self._job(job_id)
        log["file_type"] = job.source_type
        writer = self.registry.page_writer
        if writer is None or not any(p.number == page for p in job.doc.pages):
            raise Problem("page_not_found")
        drawable = getattr(writer, "drawable", None)
        if callable(drawable) and not drawable(job.doc):
            raise Problem("page_too_large")
        if version == "download":
            return self._download_page(job, page)
        return writer.page_image(job.source, job.doc, job.result, list(job.areas), page, version == "shared")

    def _download_page(self, job: Job, page: int) -> bytes:
        """The page of the PDF download as it will be written (contract 0.8.0, D-45, D-46). The
        file is written once for each state of the review and kept in memory with the job."""
        if "pdf" not in self._formats(job):
            raise Problem("page_not_found")
        state = hash((tuple((f.finding_id, f.status, f.category, f.replacement) for f in job.result.findings),
                      tuple(job.areas)))
        cached = self._downloads.get(job.job_id)
        if cached is None or cached[0] != state:
            with self._lock:
                # The page view asks for several pages at once after a decision: the first request writes
                # the download, the others find it here (a 100-page file was written once per page shown,
                # one after another, and the next decision waited behind them; plan rerun of 2026-12-10).
                cached = self._downloads.get(job.job_id)
                if cached is None or cached[0] != state:
                    data = self.registry.page_writer.write(job.source, job.doc, job.result, list(job.areas), "pdf")
                    cached = (state, data)
                    self._downloads[job.job_id] = cached
        picture = page_pictures.render_pdf_page(cached[1], page, PREVIEW_DPI)
        buffer = io.BytesIO()
        picture.save(buffer, format="PNG")
        return buffer.getvalue()

    def add_area(self, job_id: str, page: int, box: list, log: dict) -> dict:
        """Cover an area of a page by hand; it is painted over in every page download."""
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        log["file_type"] = job.source_type
        info = next((p for p in job.doc.pages if p.number == page), None)
        if info is None:
            raise Problem("page_not_found")
        if len(box) != 4 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box):
            raise Problem("invalid_area")
        left, top = max(0.0, float(min(box[0], box[2]))), max(0.0, float(min(box[1], box[3])))
        right, bottom = min(info.width, float(max(box[0], box[2]))), min(info.height, float(max(box[1], box[3])))
        if right - left < 1 or bottom - top < 1:
            raise Problem("invalid_area")
        if len(job.areas) >= MAX_AREAS:
            raise Problem("too_many_areas")
        number = max((int(a.area_id[1:]) for a in job.areas), default=0) + 1
        job.areas.append(CoveredArea(f"a{number}", page, (round(left, 2), round(top, 2), round(right, 2), round(bottom, 2))))
        return self._job_json(job)

    def remove_area(self, job_id: str, area_id: str, log: dict) -> dict:
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        log["file_type"] = job.source_type
        kept = [a for a in job.areas if a.area_id != area_id]
        if len(kept) == len(job.areas):
            raise Problem("area_not_found")
        job.areas = kept
        return self._job_json(job)

    # -- review ------------------------------------------------------------------------------
    def resolve_finding(self, job_id: str, finding_id: str, action: str, log: dict,
                        category: str | None = None) -> dict:
        """remove, keep, undo, reopen; retype with a category (contract 0.8.0, D-46)."""
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        if not any(f.finding_id == finding_id for f in job.result.findings):
            raise Problem("finding_not_found")
        if action == "retype" and (category not in CATEGORIES or category == "WORDING"):
            raise Problem("unknown_category")
        try:
            with self._lock:
                if action == "retype":
                    job.result = self.engine.retype_finding(job.result, finding_id, category)
                else:
                    job.result = self.engine.apply_decision(job.result, finding_id, action)
        except ValueError:
            raise Problem("not_a_review_item") from None
        self.jobs.transition(job, JobState.NEEDS_REVIEW)
        self.history.update(job_id, job.result, job.state.value)
        log.update(file_type=job.source_type, gate=job.result.gate)
        return self._job_json(job)

    def add_finding(self, job_id: str, unit_id: str, start: int, end: int, category: str, log: dict,
                    everywhere: bool = False) -> dict:
        """Mark text the check missed. With `everywhere`, every other place in the file where the
        same words stand on their own (any case) is marked too (contract 0.3.0)."""
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        unit = next((u for u in job.doc.units if u.unit_id == unit_id), None)
        if unit is None:
            raise Problem("unit_not_found")
        if category not in CATEGORIES:
            raise Problem("unknown_category")
        try:
            with self._lock:
                job.result = self.engine.add_finding(job.doc, job.result, unit_id, start, end, category)
                if everywhere:
                    for other, a, b in self._same_words(job, unit.text[start:end]):
                        job.result = self.engine.add_finding(job.doc, job.result, other, a, b, category)
        except ValueError:
            raise Problem("invalid_selection") from None
        self.jobs.transition(job, JobState.NEEDS_REVIEW)
        self.history.update(job_id, job.result, job.state.value)
        log.update(file_type=job.source_type, gate=job.result.gate)
        return self._job_json(job)

    def add_finding_on_page(self, job_id: str, page: int, box: list, category: str, log: dict,
                            everywhere: bool = False) -> dict:
        """Mark the words whose middle is inside a box drawn on a page (contract 0.8.0, D-46): one
        item per run of such words in a unit."""
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        if category not in CATEGORIES or category == "WORDING":
            raise Problem("unknown_category")
        if not any(p.number == page for p in job.doc.pages):
            raise Problem("page_not_found")
        if len(box) != 4 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box):
            raise Problem("invalid_area")
        left, top, right, bottom = min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])
        runs = []
        for unit in job.doc.units:
            if unit.hidden or unit.locator.page != page or not unit.char_boxes:
                continue
            inside = [i for i, b in enumerate(unit.char_boxes)
                      if b and left <= (b[0] + b[2]) / 2 <= right and top <= (b[1] + b[3]) / 2 <= bottom
                      and not unit.text[i].isspace()]
            run: list[int] = []
            for i in inside:
                if run and any(unit.char_boxes[k] and not unit.text[k].isspace() for k in range(run[-1] + 1, i)):
                    runs.append((unit, run[0], run[-1] + 1))
                    run = []
                run.append(i)
            if run:
                runs.append((unit, run[0], run[-1] + 1))
        if not runs:
            raise Problem("nothing_there")
        try:
            with self._lock:
                for unit, start, end in runs:
                    job.result = self.engine.add_finding(job.doc, job.result, unit.unit_id, start, end, category)
                    if everywhere:
                        for other, a, b in self._same_words(job, unit.text[start:end]):
                            job.result = self.engine.add_finding(job.doc, job.result, other, a, b, category)
        except ValueError:
            raise Problem("invalid_selection") from None
        self.jobs.transition(job, JobState.NEEDS_REVIEW)
        self.history.update(job_id, job.result, job.state.value)
        log.update(file_type=job.source_type, gate=job.result.gate)
        return self._job_json(job)

    def add_edit(self, job_id: str, unit_id: str, start: int, end: int, text: str, log: dict) -> dict:
        """Type over the shared wording (contract 0.8.0, D-46). Patient data in the request."""
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        log["file_type"] = job.source_type
        if not any(u.unit_id == unit_id for u in job.doc.units):
            raise Problem("unit_not_found")
        if len(text) > 2000:
            raise Problem("invalid_request")
        try:
            with self._lock:
                job.result = self.engine.reword(job.doc, job.result, unit_id, start, end, text)
        except WordingRefused as refused:
            raise Problem("wording_has_identifier", reasons={refused.category: 1}) from None
        except ValueError as exc:
            code = "edit_cuts_item" if type(exc).__name__ == "EditCutsItem" else "invalid_selection"
            raise Problem(code) from None
        self.jobs.transition(job, JobState.NEEDS_REVIEW)
        self.history.update(job_id, job.result, job.state.value)
        log["gate"] = job.result.gate
        return self._job_json(job)

    # -- table risk (contract 0.9.0, D-47) ----------------------------------------------------
    def table_risk(self, job_id: str, log: dict) -> dict:
        job = self._job(job_id)
        log["file_type"] = job.source_type
        check = getattr(self.engine, "table_risk", None)
        empty = {"applies": False, "k": 5, "rows": 0, "at_risk": 0, "smallest_group": None, "columns": [], "suggestions": []}
        if not callable(check):
            return empty
        with self._lock:
            return check(job.doc, job.result)

    def coarsen(self, job_id: str, sheet: int, column: int, action: str, log: dict) -> dict:
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        log["file_type"] = job.source_type
        coarsen = getattr(self.engine, "coarsen_column", None)
        if not callable(coarsen):
            raise Problem("column_not_found")
        try:
            with self._lock:
                job.result = coarsen(job.doc, job.result, sheet, column, action)
        except ValueError:
            raise Problem("column_not_found") from None
        self.jobs.transition(job, JobState.NEEDS_REVIEW)
        self.history.update(job_id, job.result, job.state.value)
        log["gate"] = job.result.gate
        return self._job_json(job)

    # -- the clinic's word lists (contract 0.9.0, D-47) ---------------------------------------
    def _list_store(self):
        for holder in (self.access, self.vault):
            if callable(getattr(holder, "word_lists", None)) and callable(getattr(holder, "set_word_lists", None)):
                return holder
        raise Problem("word_lists_not_available")

    def word_lists(self, log: dict) -> dict:
        self._require_unlocked()
        try:
            return self._list_store().word_lists()
        except VaultError as exc:
            raise Problem.from_vault(exc) from None

    def set_word_lists(self, lists: dict, log: dict) -> dict:
        self._require_unlocked()
        always, never = lists.get("always"), lists.get("never")
        if not isinstance(always, list) or not isinstance(never, list) or len(always) > 2000 or len(never) > 2000 \
                or not all(isinstance(e, dict) and isinstance(e.get("text"), str) and isinstance(e.get("category"), str)
                           for e in always) or not all(isinstance(t, str) for t in never):
            raise Problem("invalid_word_lists")
        clean = {"always": [{"text": " ".join(e["text"].split()), "category": e["category"]} for e in always],
                 "never": [" ".join(t.split()) for t in never]}
        set_lists = getattr(self.engine, "set_word_lists", None)
        try:
            with self._lock:
                if callable(set_lists):
                    set_lists([(e["text"], e["category"]) for e in clean["always"]], clean["never"])
        except ValueError:
            raise Problem("invalid_word_lists") from None
        try:
            self._list_store().set_word_lists(clean)
        except VaultError as exc:
            raise Problem.from_vault(exc) from None
        self._lists_session = self._vault_session
        log["documents"] = len(clean["always"]) + len(clean["never"])
        return clean

    def _load_word_lists(self) -> None:
        """Give the engine the lists kept in the vault, once in each unlocked session."""
        if self._lists_session == self._vault_session:
            return
        set_lists = getattr(self.engine, "set_word_lists", None)
        if not callable(set_lists):
            return
        try:
            lists = self._list_store().word_lists()
            with self._lock:
                set_lists([(e["text"], e["category"]) for e in lists.get("always", [])], lists.get("never", []))
        except (Problem, VaultError, ValueError, KeyError, TypeError):
            return                               # no lists: every file is checked as before
        self._lists_session = self._vault_session

    @staticmethod
    def _same_words(job: Job, words: str) -> list[tuple[str, int, int]]:
        """Other places with the same words, standing on their own, that no item covers yet."""
        words = words.strip()
        if not any(ch.isalnum() for ch in words):
            return []
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(re.escape(w) for w in words.split()) + r"(?!\w)", re.IGNORECASE)
        taken: dict[str, list[tuple[int, int]]] = {}
        for f in job.result.findings:
            taken.setdefault(f.unit_id, []).append((f.start, f.end))
        out = []
        for unit in job.doc.units:
            for m in pattern.finditer(unit.text):
                if not any(a < m.end() and m.start() < b for a, b in taken.get(unit.unit_id, ())):
                    out.append((unit.unit_id, m.start(), m.end()))
                    if len(out) >= MAX_EVERYWHERE:
                        return out
        return out

    def approve(self, job_id: str, attestation: bool, log: dict) -> dict:
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        log.update(file_type=job.source_type, gate=job.result.gate)
        if attestation is not True and set(job.result.gate_reasons) == {EXPORT_RESCAN_REASON}:
            raise Problem("attestation_required")
        if set(job.result.gate_reasons) == {EXPORT_RESCAN_REASON} and job.result.gate != GateState.BLOCK.value:
            # A stopped download sent the file back with nothing left to decide. Reading it again
            # and confirming once more is the reviewer's action (R5.4): the next download is
            # checked again as it is written, in whatever type is chosen (QA-013).
            job.result.gate_reasons = {}
            job.result.gate = release_gate({}).value
        if job.result.gate != GateState.PASS.value:
            raise Problem("not_ready", dict(job.result.gate_reasons))
        if attestation is not True:
            raise Problem("attestation_required")
        self.jobs.transition(job, JobState.APPROVED)
        job.approved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.history.update(job_id, state=job.state.value, approved=True)
        log["approved"] = True
        return self._job_json(job)

    # -- export ------------------------------------------------------------------------------
    def export(self, job_id: str, fmt: str, header: bool, log: dict) -> tuple[bytes, str, str]:
        """Returns (bytes, neutral file name, media type). The bytes are re-scanned as written;
        any finding stops the download and sends the job back to review (R5.4). Text the reviewer
        kept is not a finding (D-25)."""
        job = self._job(job_id)
        log.update(file_type=job.source_type, gate=job.result.gate)
        if job.state not in (JobState.APPROVED, JobState.EXPORTED):
            raise Problem("not_approved")
        if fmt not in self._formats(job):
            raise Problem("format_not_allowed")
        if header and fmt not in ("md", "txt"):
            raise Problem("header_not_available")
        page_download = fmt in PAGE_FORMATS
        if page_download and not self._ocr_available() and self._plain_pdf(job, fmt):
            page_download = False                # D-40: a new PDF from the redacted text of a typed PDF
        if (self.registry.page_writer if page_download else self.registry.writer) is None:
            raise Problem("export_not_available")
        if not page_download and self._covered_text(job):
            raise Problem("covered_text")       # an area is painted over on pages only; its text would be in this file
        if page_download and not self._ocr_available():
            raise Problem("needs_ocr")           # its re-scan reads the pages with OCR
        header_text = export_header_text(date.today().isoformat(), self.engine_version) if header else None
        data = None
        try:
            if page_download:
                data = self.registry.page_writer.write(job.source, job.doc, job.result, list(job.areas), fmt)
                labels = [f.replacement for f in job.result.findings
                          if f.replacement and f.status != "kept_by_user"]
                pieces = [(None, self.registry.page_writer.read_back(data, fmt, labels))]
            else:
                data = self.registry.writer.write(job.doc, job.result, fmt, header=header_text, source=job.source)
                # The header line is fixed text (label, date, version): everything after it is re-scanned.
                content = data.split(b"\n", 1)[1] if header_text else data
                pieces = self.registry.writer.read_back(content, fmt)
            leftover = 0
            with self._lock:
                for table, text in pieces:
                    leftover += len(self.engine.rescan_export(text, job.result, table))
        except ExportNotPossible:               # nothing written: the physician picks another format
            log["error_type"] = "ExportNotPossible"
            raise Problem("format_not_possible") from None
        except Exception as exc:                # an export that cannot be checked is not released
            log["error_type"] = type(exc).__name__
            leftover = 1
        if leftover:
            # Back to review with a gate that cannot pass as it stands; the reason clears the next
            # time the engine works out the gate after a reviewer action (R5.4, contract 0.2.0).
            self.jobs.transition(job, JobState.NEEDS_REVIEW)
            job.approved_at = None              # the attestation no longer stands
            job.result.gate_reasons = {EXPORT_RESCAN_REASON: leftover}
            job.result.gate = release_gate(job.result.gate_reasons).value
            self.history.update(job_id, job.result, job.state.value, approved=False)
            raise Problem("export_blocked", {"verifier": leftover})
        try:
            name = self.jobs.next_export_name(fmt)
        except ValueError:                      # the daily numbering of download names is used up
            raise Problem("export_not_available") from None
        self.jobs.transition(job, JobState.EXPORTED)
        self.history.update(job_id, job.result, job.state.value, download=fmt)
        return data, name, MEDIA_TYPES[fmt]

    @staticmethod
    def _covered_text(job: Job) -> bool:
        """Whether an area the reviewer covered holds a character that a text download would still
        contain: a character read on that page, not replaced, whose box centre lies in the area."""
        if not job.areas or job.doc is None:
            return False
        replaced: dict[str, list[tuple[int, int]]] = {}
        for f in job.result.findings:
            if f.status != "kept_by_user":
                replaced.setdefault(f.unit_id, []).append((f.start, f.end))
        for unit in job.doc.units:
            if unit.hidden or not unit.char_boxes or not unit.locator.page:
                continue
            areas = [a.bbox for a in job.areas if a.page == unit.locator.page]
            if not areas:
                continue
            spans = replaced.get(unit.unit_id, ())
            for index, box in enumerate(unit.char_boxes):
                if box is None or unit.text[index].isspace() or any(a <= index < b for a, b in spans):
                    continue
                x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                if any(a[0] <= x <= a[2] and a[1] <= y <= a[3] for a in areas):
                    return True
        return False

    @staticmethod
    def _plain_pdf(job: Job, fmt: str) -> bool:
        """Whether a PDF download can be the plain PDF built from the redacted text (D-40): a PDF
        upload of which only typed text was read. Used only where pictures cannot be read on this
        computer, so a page download, whose re-scan needs text recognition, is not possible.
        Pictures in the file were not read and are not in this download (the file's warning says so)."""
        if fmt != "pdf" or job.source_type != "pdf" or job.doc is None:
            return False
        visible = [u for u in job.doc.units if not u.hidden]
        return bool(visible) and all(u.locator.kind != "picture" for u in visible)

    def report(self, job_id: str, variant: str, log: dict) -> dict:
        """Report JSON (R6). The detailed variant holds original values: PHI, on screen only."""
        job = self._job(job_id)
        log["file_type"] = job.source_type
        return self._report(job, variant)

    def report_pdf(self, job_id: str, log: dict) -> tuple[bytes, str]:
        """Summary report as a PDF with a neutral name (R6.2): never the detailed variant."""
        job = self._job(job_id)
        log["file_type"] = job.source_type
        data = report_pdf.render(self._report(job, "summary"))
        try:
            name = self.jobs.next_report_name()
        except ValueError:
            raise Problem("export_not_available") from None
        return data, name

    def _report(self, job: Job, variant: str) -> dict:
        replacements = None
        if variant == "detailed":
            replacements = {}
            by_unit: dict[str, list] = {}
            for finding in job.result.findings:
                by_unit.setdefault(finding.unit_id, []).append(finding)
            for unit in job.doc.units:
                redacted = job.result.redacted_units.get(unit.unit_id, "")
                findings = sorted(by_unit.get(unit.unit_id, []), key=lambda f: (f.start, f.end))
                for h in _redacted_highlights(unit.text, redacted, findings):
                    replacements[h["finding_id"]] = redacted[h["start"]:h["end"]]
        approved = job.approved_at is not None
        return build_report(
            job.doc, job.result, processed_at=job.processed_at or datetime.now(timezone.utc).isoformat(),
            approved_at=job.approved_at, reviewer="local" if approved else None, attestation=approved,
            threshold=float(getattr(self.engine, "threshold", 0.30)), benchmark=load_benchmark(self.engine_version),
            variant=variant, replacements=replacements)

    # -- restore -----------------------------------------------------------------------------
    def restore(self, text: str, pin: str | None, log: dict) -> dict:
        if len(text) > MAX_TEXT_CHARACTERS:
            raise Problem("text_too_long")
        if self.access is not None:
            self._require_unlocked()
            self._check_pin(pin)
        elif self.pin_check is None:
            raise Problem("restore_not_available")
        elif not pin or not self.pin_check(pin):
            raise Problem("pin_required")
        restored_text, restored, unknown = self.vault.restore(text)
        return {"text": restored_text, "restored": restored, "unknown_tokens": unknown}

    def restore_file(self, file_name: str | None, data: bytes, pin: str | None,
                     log: dict) -> tuple[bytes, str, str, int, int]:
        """Restore names in a file and return it in the same type (contract 0.4.0, D-33): (bytes,
        neutral name, media type, codes replaced, codes not on this computer). The PIN is checked
        before the file is read; nothing is written to disk."""
        kind = kind_of(file_name)                   # the name is used for its extension only
        if self.registry.restorer is None:
            raise Problem("restore_not_available")
        if kind is None or kind not in self.registry.restorer.kinds:
            raise Problem("restore_type")
        log["file_type"] = SOURCE_TYPES[kind]
        self.restore("", pin, log)                  # the same PIN checks as restoring pasted text

        def lookup(token: str) -> str | None:
            text, count, _ = self.vault.restore(token)
            return text if count == 1 else None

        try:
            out, restored, unknown = self.registry.restorer.restore(data, kind, lookup)
        except OcrUnavailable:
            raise Problem("needs_ocr") from None
        except VaultError as exc:
            raise Problem.from_vault(exc) from None
        except Exception as exc:                    # a file that cannot be read is not guessed at
            log["error_type"] = type(exc).__name__
            raise Problem("restore_unreadable") from None
        extension = "tiff" if kind in ("png", "jpg") and out[:4] in (b"II*\x00", b"MM\x00*") else kind
        return out, self.jobs.next_restored_name(extension), MEDIA_TYPES[extension], restored, len(unknown)

    # -- vault (contract 0.2.0; R7.3-R7.5) ------------------------------------------------------
    def _vault(self) -> VaultAccess:
        if self.access is None:
            raise Problem("vault_not_available")
        return self.access

    def _status(self) -> dict:
        access = self._vault()
        out = {"state": access.state().value, "retention_days": access.retention_days()}
        wait = getattr(access, "pin_wait_seconds", None)     # contract 0.6.0: an optional ability
        seconds = wait() if callable(wait) else None
        if seconds:
            out["pin_wait_seconds"] = int(seconds)
        return out

    def _check_pin(self, pin) -> None:
        try:
            self._vault().check_pin(pin if isinstance(pin, str) else "")
        except VaultError as exc:
            raise Problem.from_vault(exc) from None

    def _do(self, action, *args):
        try:
            return action(*args)
        except VaultError as exc:
            raise Problem.from_vault(exc) from None

    def vault_status(self, log: dict) -> dict:
        return self._status()

    def vault_setup(self, pin: str, retention_days, log: dict) -> dict:
        passphrase = self._do(self._vault().setup, pin, retention_days)
        return {"recovery_passphrase": passphrase, "vault": self._status()}

    def vault_unlock(self, pin: str, log: dict) -> dict:
        self._do(self._vault().unlock, pin)
        return self._status()

    def vault_lock(self, log: dict) -> dict:
        access = self._vault()
        # Lock closes every open file: the originals held in memory are discarded with their jobs,
        # so no client holding the launch token can read them while the PIN screen shows (SEC-6).
        # Discard first, then lock, so a failure to lock never leaves patient text readable.
        with self._admission:
            self._vault_session += 1
            discarded = self.jobs.clear()
            self._downloads.clear()
            self._refused.clear()
            set_lists = getattr(self.engine, "set_word_lists", None)
            if callable(set_lists):
                set_lists([], [])                # the lists leave memory with the PIN screen
            self._lists_session = -1
            forget = getattr(self.engine, "forget", None)
            if callable(forget):
                for job_id in discarded:
                    forget(job_id)
            access.lock()
        log["documents"] = len(discarded)
        return self._status()

    def vault_change_pin(self, current_pin: str, new_pin: str, log: dict) -> dict:
        self._do(self._vault().change_pin, current_pin, new_pin)
        return self._status()

    def vault_recover(self, passphrase: str, new_pin: str, log: dict) -> dict:
        self._do(self._vault().recover, passphrase, new_pin)
        return self._status()

    def vault_set_retention(self, days, log: dict) -> dict:
        self._do(self._vault().set_retention_days, days)
        return self._status()

    def vault_delete_patient(self, token: str, pin: str, log: dict) -> dict:
        access = self._vault()
        if access.state() is not VaultState.UNLOCKED:
            raise Problem("vault_locked")
        self._check_pin(pin)
        counts = self._do(access.delete_patient, token)
        log["documents"] = counts.get("documents", 0)
        return counts

    # -- workspace (contract 0.4.0): history, preferences, Test lab. No PHI in any of these. --------
    def history_list(self, state: str | None, query: str | None, log: dict) -> dict:
        items = self.history.list(state, query)
        log["documents"] = len(items)
        return {"items": items, "retention_days": self.preferences.get()["history_retention_days"]}

    def history_clear(self, log: dict) -> dict:
        deleted = self.history.clear()
        log["documents"] = deleted
        return {"deleted": deleted}

    def history_audit(self, task_id: str, log: dict) -> tuple[bytes, str]:
        record = self.history.get(task_id) if isinstance(task_id, str) else None
        if record is None:
            raise Problem("task_not_found")
        report = {
            "report": "ClinicSafeAI task audit report",
            "contains": "Facts about one task only: no patient details, file names, text or codes.",
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "engine_version": self.engine_version, "contract_version": CONTRACT_VERSION,
            "models_verified": bool(self.models_verified()), "task": record,
        }
        try:
            name = self.history.next_audit_name()
        except ValueError:
            raise Problem("export_not_available") from None
        return json.dumps(report, indent=2, sort_keys=True).encode("utf-8"), name

    def preferences_get(self, log: dict) -> dict:
        return self.preferences.get()

    def preferences_put(self, changes: dict, log: dict) -> dict:
        try:
            return self.preferences.update(changes)
        except ValueError:
            raise Problem("invalid_preferences") from None

    def testlab_start(self, corpus_name: str, notes: int, seed: int | None, log: dict) -> dict:
        if not self.lab.available:
            raise Problem("testlab_not_available")
        try:
            run = self.lab.start(corpus_name, notes, seed)
        except RuntimeError:
            raise Problem("testlab_busy") from None
        except ValueError:
            raise Problem("invalid_request") from None
        log["documents"] = notes
        return run

    def testlab_get(self, run_id: str, log: dict) -> dict:
        run = self.lab.get(run_id)
        if run is None:
            raise Problem("testlab_not_found")
        return run

    def testlab_sample(self, corpus_name: str, log: dict) -> dict:
        try:
            return {"text": sample_text(corpus_name)}
        except ValueError:
            raise Problem("invalid_request") from None

    # -- helpers -----------------------------------------------------------------------------
    def _require_unlocked(self) -> None:
        """Every operation on patient data needs an unlocked vault when a vault is configured.
        The openapi routes answer 423 for both not-set-up and locked."""
        if self.access is None:
            return
        state = self.access.state()
        if state is not VaultState.UNLOCKED:
            raise Problem("vault_not_set_up" if state is VaultState.NOT_SET_UP else "vault_locked", status=423)

    def _job(self, job_id: str, state: JobState | None = None, allow_locked: bool = False,
             processing_ok: bool = False) -> Job:
        if not allow_locked:
            self._require_unlocked()
        job = self.jobs.get(job_id)
        if job is None:
            raise Problem("job_not_found")
        if state is not None and job.state is not state:
            raise Problem("wrong_state")
        if job.result is None and not processing_ok:
            raise Problem("wrong_state")         # still being checked (contract 0.8.0)
        return job

    def _formats(self, job: Job) -> tuple[str, ...]:
        """Download formats for this file, its own type first (D-33). A one-picture format is not
        offered for a file with several pages."""
        kind = job.kind or {"image": "png"}.get(job.source_type, job.source_type)
        formats = FORMATS_BY_KIND.get(kind) or FORMATS_BY_KIND.get(job.source_type, ())
        pages = len(job.doc.pages) if job.doc is not None else 0
        formats = tuple(f for f in formats if f not in SINGLE_PAGE_FORMATS or pages == 1)
        drawable = getattr(self.registry.page_writer, "drawable", None)     # an optional ability
        if pages and callable(drawable) and not drawable(job.doc):
            formats = tuple(f for f in formats if f not in PAGE_FORMATS)     # a page too large to draw (SEC-10)
        return formats

    def _job_json(self, job: Job) -> dict:
        if job.result is None:                   # still being checked (contract 0.8.0, D-46)
            done, total = job.progress or (0, 0)
            with self._queue_ready:
                ahead = next((n for n, q in enumerate(self._queue) if q[0] == job.job_id), None)
            return {"job_id": job.job_id, "state": job.state.value, "gate": GateState.REVIEW.value, "gate_reasons": {},
                    "source_type": job.source_type, "unit_count": len(job.doc.units) if job.doc else 0,
                    "unsupported": [], "warnings": [], "export_formats": [], "task_id": None,
                    "progress": {"done": done, "total": total, "queued": 0 if ahead is None else ahead + 1}}
        out = {"job_id": job.job_id, "state": job.state.value, "gate": job.result.gate,
               "gate_reasons": dict(job.result.gate_reasons), "source_type": job.source_type,
               "unit_count": len(job.doc.units), "unsupported": list(job.doc.unsupported),
               "warnings": list(job.doc.warnings), "export_formats": list(self._formats(job)),
               "task_id": self.history.task_of(job.job_id)}
        count = getattr(self.registry.page_writer, "codes_not_shown", None)   # an optional ability (0.6.0)
        if callable(count) and job.doc.pages:
            state = hash(tuple((f.finding_id, f.status, f.replacement) for f in job.result.findings))
            if job.page_codes is None or job.page_codes[0] != state:        # 0.3 s for 100 pages: not for every answer
                job.page_codes = (state, int(count(job.doc, job.result)))
            out["page_codes_short"] = job.page_codes[1]
        return out


def _highlight(finding, start: int, end: int) -> dict:
    return {"finding_id": finding.finding_id, "start": start, "end": end, "category": finding.category,
            "status": finding.status, "review_reason": finding.review_reason}


def _redacted_highlights(original: str, redacted: str, findings: list) -> list[dict]:
    """Where each finding shows in the redacted text. `Finding` carries offsets in the original
    text only, so the position is worked out from the text between findings, which is the same in
    both panes; if that fails (invisible characters were removed), the replacement is searched for."""
    out = []
    cursor_original = cursor_redacted = 0
    for f in findings:
        shown = original[f.start:f.end] if f.status == "kept_by_user" else f.replacement
        if not shown:
            if f.category == "WORDING" and f.start >= cursor_original:   # wording that deletes text (D-46)
                cursor_redacted += f.start - cursor_original
                cursor_original = f.end
            continue                            # inside an earlier item
        expected = cursor_redacted + max(f.start - cursor_original, 0)
        position = expected if redacted.startswith(shown, expected) else redacted.find(shown, cursor_redacted)
        if position < 0:
            continue
        out.append(_highlight(f, position, position + len(shown)))
        cursor_original, cursor_redacted = f.end, position + len(shown)
    return out


def _area_json(area: CoveredArea) -> dict:
    return {"area_id": area.area_id, "page": area.page, "box": list(area.bbox)}
