"""Workflow behind the local API: upload, review, approve, export, restore (spec sections 6, 10).

No HTTP here. `main.py` turns these methods into the routes of contracts/api/openapi.yaml. The
service reaches `documents/` and `deid/` only through the protocols in contracts/interfaces.py.
Every method takes `log`, a dict of PHI-free fields for the audit event of the call.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import io
import json
import re
import secrets
import threading
import time
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from typing import Callable

from contracts import (
    CATEGORIES, CONTRACT_VERSION, EXPORT_RESCAN_REASON, Cancelled, CoveredArea, DocumentResult, ExportNotPossible,
    GateState, JobState, PrivacyEngine, TokenVault, VaultAccess, VaultError, VaultState, WordingRefused,
    export_header_text,
)
from deid import audit
from deid.plain_text import normalize_text
from deid.release import release_gate
from deid.remember import ordinary_word, replace_ok
from deid.report import build_report, load_benchmark
from deid.vault.tokens import list_key
from documents import pages as page_pictures
from documents.ocr import OcrUnavailable
from documents.restore import FetchesContent

from . import report_pdf
from .jobs import Job, JobStore
from .late import EngineNotReady
from .problems import SAVE_FIRST, Problem, not_the_file
from .registry import FORMATS_BY_KIND, PAGE_FORMATS, SINGLE_PAGE_FORMATS, SOURCE_TYPES, Registry, kind_of
from .testlab import TestLab, sample_text
from .views import redacted_highlights, view_json
from .workspace import HistoryStore, PreferencesStore

MEDIA_TYPES = {"md": "text/markdown", "txt": "text/plain", "csv": "text/csv", "json": "application/json",
               "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
               "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
               "pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "tiff": "image/tiff"}
TEXT_FORMATS = ("md", "txt", "csv")
MAX_AREAS = 500                        # areas a reviewer can cover in one file
PREVIEW_DPI = 110                      # the download preview, as the page pictures of the review screen
MAX_REFUSED = 200                      # reasons kept for files refused in the background
MAX_LISTED = 2000                      # words on each list made in Settings
MAX_REMEMBERED = 100_000               # choices remembered from reviews: years of a busy clinic
MAX_EXPORT_CANDIDATES = 100            # bound the extra review work after a refused download
# One check reads at most this much text (QA-027): far more than a chart, and the detectors' own
# limit for one stretch of text. More is refused when the file is added, with a message that says so.
MAX_TEXT_CHARACTERS = 1_000_000
# Word and Excel files that can hold macros: named when refused, so the physician knows why (QA-031).
MACRO_EXTENSIONS = (".docm", ".dotm", ".xlsm", ".xltm", ".xlsb")

# SEC-7 automatic lock: after this long without an authenticated call the engine locks the vault
# and discards the open files, as the Lock button does. The review screen locks itself after the
# same time without input and, while someone works, makes a status call at most once a minute.
IDLE_LOCK_SECONDS = 15 * 60

_LISTS_KEY = secrets.token_bytes(32)         # see EngineService._lists_version
_MODELS_NOT_LOADED = ("This file was not checked: the checking models could not be loaded. Close ClinicSafeAI and open "
                      "it again. If this message comes back, ask your IT support.")


def _words(n: int) -> str:
    return "1 word" if n == 1 else f"{n} words"


@dataclass(frozen=True)
class _Review:
    """The decisions on a file at one moment. A download is written from it, checked against it and kept
    under its `state`, so what is saved is never older or newer than what was approved (R5.4, D-58)."""

    result: DocumentResult
    areas: list[CoveredArea]
    state: int


class _StoredCodes:
    """The details the vault holds for the codes of one file being restored (D-33). `used` keeps every
    answer: the detail, or None for a code this computer does not hold, or that can stand for more than one."""

    _MARK = "\u241e"                                # between codes: a sign no stored detail holds

    def __init__(self, vault: TokenVault) -> None:
        self.vault = vault
        self.used: dict[str, str | None] = {}

    def __call__(self, token: str) -> str | None:
        if token not in self.used:
            text, count, _ = self.vault.restore(token)
            self.used[token] = text if count == 1 else None
        return self.used[token]

    def many(self, tokens: list[str]) -> dict[str, str | None]:
        """Several codes in one question to the vault, not one each (D-58)."""
        self.used.update(self._together(tokens))
        return {token: self(token) for token in tokens}

    def settle(self) -> bool:
        """Asks for every code of the file together, and says whether an answer changed. The codes of a file say together
        which document they come from, and so which spelling or which of two values each stands for (`TokenVault.restore`)."""
        before = dict(self.used)
        self.used.update(self._together(list(before)))
        return self.used != before

    def _together(self, tokens: list[str]) -> dict[str, str | None]:
        text, _, _ = self.vault.restore(self._MARK.join(tokens))
        values = text.split(self._MARK)
        return {token: None if value == token else value for token, value in zip(tokens, values)} if len(values) == len(tokens) else {}


class EngineService:
    clears_lists = True                      # locking takes the clinic's lists out of the engine's memory (SEC-6)
    one_reviewer = True                      # False: others change the word lists too, so a save says which it changes

    def __init__(self, engine: PrivacyEngine, vault: TokenVault, registry: Registry, token: str,
                 pin_check: Callable[[str], bool] | None = None,
                 models_verified: Callable[[], bool] = lambda: False, engine_version: str = "",
                 vault_access: VaultAccess | None = None, idle_lock_seconds: float = IDLE_LOCK_SECONDS,
                 history: HistoryStore | None = None, preferences: PreferencesStore | None = None,
                 lab_engine: Callable[[], object] | None = None, drive_encrypted: bool = False,
                 turn: threading.Lock | None = None, user_id: str = "local", reviewer: str = "local"):
        self.engine = engine
        self.vault = vault
        self.access = vault_access
        self.registry = registry
        self.token = token
        self.pin_check = pin_check           # None until the vault PIN exists (M3): restore is refused
        self.models_verified = models_verified
        self.engine_version = engine_version
        self.drive_encrypted = drive_encrypted       # confirmed at start-up (R1.6), False under the development switch
        self.jobs = JobStore()
        self._lock = turn if turn is not None else threading.Lock()     # one engine call at a time
        self.user_id, self.reviewer = user_id, reviewer      # in the audit log, and in the report of an approval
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
        self._unwanted: set[str] = set()         # files never opened whose codes are still to leave the vault
        self._downloads: dict[str, tuple[int, bytes]] = {}       # job -> (state, PDF download), see _pdf_download
        self._writing = threading.Lock()         # one PDF download written at a time; decisions go on meanwhile
        self._lists_session = -1                 # vault session whose word lists the engine has (D-47)
        self.idle_lock_seconds = idle_lock_seconds
        self._last_activity, self._last_seen = time.monotonic(), time.time()

    # -- automatic lock (SEC-7) --------------------------------------------------------------
    def record_activity(self) -> None:
        """An authenticated call arrived: the screen is in use."""
        self._last_activity, self._last_seen = time.monotonic(), time.time()

    def lock_if_idle(self, now: float | None = None) -> dict | None:
        """Lock the vault, discarding the open files, once `idle_lock_seconds` have passed since
        the last authenticated call. Returns the audit fields of the lock, or None when it did not lock."""
        if self.access is None or self.access.state() is not VaultState.UNLOCKED:
            return None
        idle = (time.monotonic() if now is None else now) - self._last_activity
        # A Mac's monotonic clock stands still while the computer sleeps; the clock on the wall does not
        # (D-56). A wall clock set back only leaves the first count.
        if max(idle, time.time() - self._last_seen) < self.idle_lock_seconds:
            return None
        log: dict = {}
        self.vault_lock(log)
        return log

    def clean_up_if_due(self) -> dict | None:
        """The day's clean-up by age (R7.4), for an app that stays unlocked for days (F-39). Returns its audit fields, or
        None while the vault is locked and until 24 hours have passed since the last one."""
        removed = self.access.purge_if_due() if self.access is not None else None
        if removed is None:
            return None
        self._lists_session = -1                 # a remembered word may have gone with it: the next file asks for the lists
        return {"documents": removed["documents"]}

    # -- status ------------------------------------------------------------------------------
    def health(self, log: dict) -> dict:
        verified = bool(self.models_verified())
        return {"status": "ok" if verified else "degraded", "engine_version": self.engine_version,
                "contract_version": CONTRACT_VERSION, "models_verified": verified,
                "models_loading": bool(getattr(self.engine, "loading", False)),       # behind the PIN screen (D-58)
                "text_recognition": self._ocr_available(), "drive_encrypted": self.drive_encrypted}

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
                raise self._not_read(file_name)
            log["file_type"] = adapter.source_type
            if not self.jobs.room_for(len(data)):
                raise Problem("too_many_files")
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

    @staticmethod
    def _not_read(file_name: str | None) -> Problem:
        """Why a type of file is not read, and what to save it as (R3.7). Only its extension is used."""
        extension = "." + file_name.lower().rsplit(".", 1)[-1] if isinstance(file_name, str) else ""
        if extension in MACRO_EXTENSIONS:
            return Problem("macro_file")
        return Problem("unsupported_type", message=SAVE_FIRST.get(extension))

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
                audit.event("job_checked", outcome=outcome, user_id=self.user_id, request_id=audit.new_id(), **log)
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
        """Reads and checks a file and opens it. One that is not opened, for whatever reason, leaves nothing in the
        engine or the vault (F-41)."""
        opened = False
        try:
            out = self._open_file(job, adapter, data, log, origin, session, background)
            opened = True
            return out
        finally:
            if not opened:
                if job.reached_engine:
                    self._forget(job.job_id)
                    self._unwanted.add(job.job_id)
                    self._drop_codes()

    def _forget(self, job_id: str) -> None:
        forget = getattr(self.engine, "forget", None)
        if callable(forget):
            forget(job_id)

    def _drop_codes(self) -> None:
        """Takes out of the vault what was saved for files that were never opened. What a locked vault cannot take
        now goes after the next unlock."""
        forget = getattr(self.vault, "forget_document", None)    # an optional ability
        for job_id in list(self._unwanted):
            try:
                if callable(forget):
                    forget(job_id)
            except Exception:                                    # locked or out of reach: kept for later
                continue
            self._unwanted.discard(job_id)

    def _open_file(self, job: Job, adapter, data: bytes, log: dict, origin: str, session: int,
                   background: bool) -> dict:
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
        self._wait_for_engine(job, session)
        if job.cancelled:
            raise Cancelled()
        self._load_word_lists(needed=True)       # the clinic's lists, for this and every later file (D-47)
        job.reached_engine = True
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
            code = not_the_file(exc)
            if code:                            # nothing is wrong with the file: it is added again once there is room
                self.jobs.delete(job.job_id)
                raise Problem(code) from None
            blocks = {"detector_error": 1}
            job.result = DocumentResult(job.job_id, [], {u.unit_id: "" for u in job.doc.units},
                                        release_gate(blocks, blocks).value, blocks, self.engine_version)
        with self._admission:
            if session != self._vault_session:  # the vault locked while this file was read or checked
                self._discard(job.job_id)
                raise Problem("vault_locked")
            if job.cancelled or self.jobs.get(job.job_id) is not job:
                raise Cancelled()
            job.progress = None
            self.jobs.transition(job, JobState.DETECTED)
            blocked = job.result.gate == GateState.BLOCK.value
            self.jobs.transition(job, JobState.BLOCKED if blocked else JobState.NEEDS_REVIEW)
            source = "paste" if origin == "paste" and job.source_type == "txt" else job.source_type
            # Before a delete or a lock can run, so that either finds the record and marks it discarded.
            self.history.start(job.job_id, source, job.result, self.engine_version or "0.0.0", job.state.value)
        log.update(audit.from_document_result(job.result, job.source_type))
        self._touch_lists(job.job_id)
        return self._job_json(job)

    def _wait_for_engine(self, job: Job, session: int) -> None:
        """A file added while the models are still being loaded waits here, outside every lock, so the
        rest of the app goes on (app/engine/late.py). It stops waiting when it is discarded or the vault
        locks. Where a model could not be loaded the file is not opened: nothing is checked by less than
        the whole engine."""
        wait = getattr(self.engine, "wait", None)
        if not callable(wait):
            return
        try:
            wait(lambda: job.cancelled or session != self._vault_session)
        except EngineNotReady:
            self.jobs.delete(job.job_id)
            raise self._models_not_loaded() from None
        if session != self._vault_session:       # locked while it waited, even if unlocked again since (SEC-6)
            self._discard(job.job_id)
            raise Problem("vault_locked")

    @staticmethod
    def _models_not_loaded() -> Problem:
        return Problem("internal_error", message=_MODELS_NOT_LOADED)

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
        with self._admission:
            self._discard(job_id)

    def abandon(self, job_id: str) -> None:
        """Closes a file that was opened for a caller who has gone away; nothing of it is kept."""
        with self._admission:
            if self.jobs.get(job_id) is not None:
                self._discard(job_id)
                self._unwanted.add(job_id)
                self._drop_codes()

    def close(self) -> None:
        """The app quits: every file that is open is discarded, a check on its way stops."""
        with self._admission:
            self._close_files()

    def close_documents(self, doc_ids: set[str]) -> None:
        """Discards these files if they are open here: their patient was deleted."""
        for job_id in doc_ids:
            job = self.jobs.get(job_id)
            if job is not None:
                job.cancelled = True             # a check on its way stops at its next unit
                with self._admission:
                    self._discard(job_id)

    def _discard(self, job_id: str) -> None:
        self._downloads.pop(job_id, None)
        job = self.jobs.get(job_id)
        self.jobs.delete(job_id)
        self.history.discard(job_id, job.state.value if job is not None else "DRAFT")
        self._forget(job_id)

    def view(self, job_id: str, log: dict) -> dict:
        job = self._job(job_id)
        log["file_type"] = job.source_type
        writer = self.registry.page_writer
        return view_json(job, writer.item_boxes(job.doc, job.result) if writer is not None and job.doc.pages else [])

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
        """The page of the PDF download as it will be written (contract 0.8.0, D-45, D-46). The page alone
        is written for it where the writer can (D-58): a 100-page file was written whole after every
        decision before its page showed."""
        if "pdf" not in self._formats(job):
            raise Problem("page_not_found")
        one = getattr(self.registry.page_writer, "download_page", None)
        review = self._review(job)
        cached = self._downloads.get(job.job_id)
        if callable(one) and (cached is None or cached[0] != review.state):
            data, page = one(job.source, job.doc, review.result, review.areas, page)
        else:
            data = self._pdf_download(job, review)
        picture = page_pictures.render_pdf_page(data, page, PREVIEW_DPI)
        buffer = io.BytesIO()
        picture.save(buffer, format="PNG", compress_level=1)     # for this computer's screen: quick, not small
        return buffer.getvalue()

    @staticmethod
    def _review_state(result: DocumentResult, areas: list[CoveredArea]) -> int:
        """Changes with every decision, mark, wording and covered area: what a download depends on."""
        return hash((tuple((f.finding_id, f.status, f.category, f.replacement) for f in result.findings), tuple(areas)))

    def _review(self, job: Job) -> _Review:
        """The review as it is now, copied between two decisions: decisions go on while a file is written."""
        with self._lock:
            result = replace(job.result, findings=[replace(f) for f in job.result.findings],
                             redacted_units=dict(job.result.redacted_units), gate_reasons=dict(job.result.gate_reasons))
            areas = list(job.areas)
        return _Review(result, areas, self._review_state(result, areas))

    @contextlib.contextmanager
    def _turn(self, job: Job):
        """The turn at the engine for a change to a review. Raises job_not_found when the file was discarded while
        this waited: nothing of it is worked out, or written to the vault, any more (R7.4). Raises wrong_state when
        it is no longer open for review, as after an approval that came first: this is the check that counts (F-40)."""
        with self._lock:
            if self.jobs.get(job.job_id) is not job:
                raise Problem("job_not_found")
            if job.state is not JobState.NEEDS_REVIEW:
                raise Problem("wrong_state")
            yield

    def _still(self, job: Job, review: _Review, *states: JobState) -> None:
        """
        That a file just written and checked is still what the reviewer sees. Call it holding the lock.

        Args:
            job (Job): The job.
            review (_Review): What the file was written from.
            states (JobState): What the job may be in.

        Raises:
            Problem: changed_meanwhile; nothing is approved or saved then.
        """
        if (job.state not in states or self.jobs.get(job.job_id) is not job
                or self._review_state(job.result, job.areas) != review.state):
            raise Problem("changed_meanwhile")

    def _pdf_download(self, job: Job, review: _Review) -> bytes:
        """The PDF download on the file's pages, written once for each state of the review and kept in
        memory with the job, for its preview, the check before approval and the download itself."""
        state = review.state
        cached = self._downloads.get(job.job_id)
        if cached is None or cached[0] != state:
            with self._writing:
                # The page view asks for several pages at once after a decision: the first request writes
                # the download, the others find it here (a 100-page file was written once per page shown,
                # one after another, and the next decision waited behind them; plan rerun of 2026-12-10).
                cached = self._downloads.get(job.job_id)
                if cached is None or cached[0] != state:
                    data = self.registry.page_writer.write(job.source, job.doc, review.result, review.areas, "pdf")
                    cached = (state, data)
                    self._downloads[job.job_id] = cached
                    if self.jobs.get(job.job_id) is not job:     # closed or locked meanwhile: nothing stays (SEC-6)
                        self._downloads.pop(job.job_id, None)
        return cached[1]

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
        with self._turn(job):
            if len(job.areas) >= MAX_AREAS:
                raise Problem("too_many_areas")
            number = max((int(a.area_id[1:]) for a in job.areas), default=0) + 1
            box = (round(left, 2), round(top, 2), round(right, 2), round(bottom, 2))
            job.areas.append(CoveredArea(f"a{number}", page, box))
        return self._job_json(job)

    def remove_area(self, job_id: str, area_id: str, log: dict) -> dict:
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        log["file_type"] = job.source_type
        with self._turn(job):
            kept = [a for a in job.areas if a.area_id != area_id]
            if len(kept) == len(job.areas):
                raise Problem("area_not_found")
            job.areas = kept
        return self._job_json(job)

    # -- review ------------------------------------------------------------------------------
    def resolve_finding(self, job_id: str, finding_id: str, action: str, log: dict,
                        category: str | None = None, scope: str = "one", remember: bool = False) -> dict:
        """
        Decides an item (R2.6): remove, keep, undo, reopen, or retype with a category (D-46).

        Args:
            job_id (str): The job.
            finding_id (str): The item.
            action (str): remove, keep, undo, reopen or retype.
            log (dict): The call's audit fields; counts only.
            category (str | None): With retype, the new type.
            scope (str): "one", or "same" for every item of its group still to check (D-53).
            remember (bool): With remove or keep, also remember the decision for later files
                (D-53); keep only for an ordinary word.

        Returns:
            dict: The job.

        Raises:
            Problem: finding_not_found, unknown_category, not_a_review_item, cannot_remember.
        """
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        finding = next((f for f in job.result.findings if f.finding_id == finding_id), None)
        if finding is None:
            raise Problem("finding_not_found")
        if action == "retype" and (category not in CATEGORIES or category == "WORDING"):
            raise Problem("unknown_category")
        entry = self._to_remember(job, finding, action) if remember and action in ("remove", "keep") else None
        before = {f.finding_id: (f.status, f.category) for f in job.result.findings}
        try:
            with self._turn(job):
                if action == "retype":
                    job.result = self.engine.retype_finding(job.result, finding_id, category)
                else:
                    job.result = self.engine.apply_decision(job.result, finding_id, action, scope)
        except ValueError:
            raise Problem("not_a_review_item") from None
        after = {f.finding_id: (f.status, f.category) for f in job.result.findings}
        self._forget_taught(job, {fid for fid, state in before.items() if after.get(fid) != state})
        if entry is not None:
            self._remember(job, finding_id, entry)
        log["review_items"] = sum(before.get(fid, ("", ""))[0] != status for fid, (status, _) in after.items())
        return self._reviewed(job, log)

    def _to_remember(self, job: Job, finding, action: str) -> tuple[str, str | None, str]:
        """What a decision teaches the clinic's lists: (text, type, "replace" or "keep"). Raises
        cannot_remember before anything is decided (D-53)."""
        value = self._finding_text(job, finding)
        fits = replace_ok(finding.category, value) if action == "remove" else ordinary_word(finding.category, value)
        if not fits or not callable(getattr(self._list_store(), "remember", None)):
            raise Problem("cannot_remember")
        return (value, finding.category, "replace") if action == "remove" else (value, None, "keep")

    def _remember(self, job: Job, finding_id: str, entry: tuple[str, str | None, str]) -> None:
        """Keeps a decision for later files, and with the job, so that taking it back forgets it."""
        try:
            with self._lock:                     # not between another save's reading and writing of the lists
                self._list_store().remember(*entry, job.job_id)
        except (VaultError, ValueError):
            raise Problem("cannot_remember") from None
        job.taught[finding_id] = (entry[0], entry[2])
        self._load_word_lists(again=True)

    def _forget_taught(self, job: Job, changed: set[str]) -> None:
        """A decision that was taken back, turned round or given another type is no longer
        remembered for later files (D-56): before, "Show it as written" undone here still showed the
        word, unasked, in the next file."""
        taught = [job.taught.pop(finding_id) for finding_id in changed if finding_id in job.taught]
        forget = getattr(self._list_store(), "forget_remembered", None) if taught else None
        if not callable(forget):
            return
        for text, kind in taught:
            try:
                with self._lock:
                    forget(text, kind, job.job_id)
            except VaultError as exc:
                raise Problem.from_vault(exc) from None
        self._load_word_lists(again=True)

    def _reviewed(self, job: Job, log: dict) -> dict:
        """After every change a reviewer makes: the history has its new counts and the call's audit
        fields are filled. Returns the job as the screen gets it."""
        self.history.update(job.job_id, job.result, job.state.value)
        log.update(file_type=job.source_type, gate=job.result.gate)
        return self._job_json(job)

    @staticmethod
    def _finding_text(job: Job, finding) -> str:
        unit = next(u for u in job.doc.units if u.unit_id == finding.unit_id)
        return unit.text[finding.start:finding.end]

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
        return self._mark(job, [(unit_id, start, end)], category, everywhere, log)

    def _mark(self, job: Job, places: list[tuple[str, int, int]], category: str, everywhere: bool, log: dict) -> dict:
        """
        Marks places as one step (contract 0.14.0), with `everywhere` also every other place where
        the same words stand on their own.

        Args:
            job (Job): A job open for review.
            places (list[tuple[str, int, int]]): (unit_id, start, end) of each.
            category (str): The type to give them.
            everywhere (bool): Whether to mark the same words in the rest of the file.
            log (dict): The call's audit fields.

        Returns:
            dict: The job.

        Raises:
            Problem: invalid_selection; nothing is marked then.
        """
        text = {u.unit_id: u.text for u in job.doc.units}
        if everywhere:
            for words in dict.fromkeys(text[unit_id][start:end].strip() for unit_id, start, end in places):
                places = places + self._same_words(job, words, places)
        try:
            with self._turn(job):
                job.result = self.engine.add_findings(job.doc, job.result, places, category)
        except ValueError:
            raise Problem("invalid_selection") from None
        return self._reviewed(job, log)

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
        return self._mark(job, [(unit.unit_id, start, end) for unit, start, end in runs], category, everywhere, log)

    def add_edit(self, job_id: str, unit_id: str, start: int, end: int, text: str, log: dict) -> dict:
        """Type over the shared wording (contract 0.8.0, D-46). Patient data in the request."""
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        log["file_type"] = job.source_type
        if not any(u.unit_id == unit_id for u in job.doc.units):
            raise Problem("unit_not_found")
        if len(text) > 2000:
            raise Problem("invalid_request")
        try:
            with self._turn(job):
                job.result = self.engine.reword(job.doc, job.result, unit_id, start, end, text)
        except WordingRefused as refused:
            raise Problem("wording_has_identifier", reasons={refused.category: 1}) from None
        except ValueError as exc:
            code = "edit_cuts_item" if type(exc).__name__ == "EditCutsItem" else "invalid_selection"
            raise Problem(code) from None
        return self._reviewed(job, log)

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
            with self._turn(job):
                job.result = coarsen(job.doc, job.result, sheet, column, action)
        except ValueError:
            raise Problem("column_not_found") from None
        return self._reviewed(job, log)

    # -- the clinic's word lists (contract 0.9.0, D-47) ---------------------------------------
    def _list_store(self):
        for holder in (self.access, self.vault):
            if callable(getattr(holder, "word_lists", None)) and callable(getattr(holder, "set_word_lists", None)):
                return holder
        raise Problem("word_lists_not_available")

    def word_lists(self, log: dict) -> dict:
        self._require_unlocked()
        try:
            lists = self._list_store().word_lists()
        except VaultError as exc:
            raise Problem.from_vault(exc) from None
        shown = {"always": [e for e in lists.get("always", []) if not self._hidden(e)], "never": lists.get("never", []),
                 "remembered": [e for e in lists.get("remembered", []) if not self._hidden(e)]}
        hidden = sum(len(lists.get(k, [])) - len(shown[k]) for k in ("always", "remembered"))
        return {**shown, "hidden": hidden, "version": self._lists_version(lists)}

    def _hidden(self, entry: dict) -> bool:
        """Whether this person may not see an entry of the lists (clinic/service.py)."""
        return False

    @staticmethod
    def _lists_version(lists: dict) -> str:
        """Tells one state of the lists from another. The key is new at each start, so it says nothing of the words."""
        text = json.dumps([lists.get(k, []) for k in ("always", "never", "remembered")], sort_keys=True)
        return hmac.new(_LISTS_KEY, text.encode(), hashlib.sha256).hexdigest()[:24]

    def set_word_lists(self, lists: dict, log: dict) -> dict:
        self._require_unlocked()
        always, never = lists.get("always"), lists.get("never")
        remembered = lists.get("remembered", [])
        if not isinstance(always, list) or not isinstance(never, list) or len(always) > MAX_LISTED or len(never) > MAX_LISTED \
                or not all(isinstance(e, dict) and isinstance(e.get("text"), str) and isinstance(e.get("category"), str)
                           for e in always) or not all(isinstance(t, str) for t in never) \
                or not isinstance(remembered, list) or len(remembered) > MAX_REMEMBERED \
                or not all(isinstance(e, dict) and isinstance(e.get("text"), str) and e.get("action") in ("replace", "keep")
                           for e in remembered):
            raise Problem("invalid_word_lists")
        clean = {"always": [{"text": " ".join(e["text"].split()), "category": e["category"]} for e in always],
                 "never": [" ".join(t.split()) for t in never]}
        if "remembered" in lists:                 # removal only: a review is the way in (D-53)
            clean["remembered"] = [{"text": e["text"], "category": e.get("category"), "action": e["action"]}
                                   for e in remembered]
        replaced, shown = {list_key(e["text"]) for e in clean["always"]}, {list_key(t) for t in clean["never"]}
        if replaced & shown:
            raise Problem("invalid_word_lists", message="The same word is on both lists. Keep it on one of them, then "
                                                        "save again.")
        store = self._list_store()
        try:
            with self._lock:                      # read, given to the engine and written with nobody in between (D-62)
                self._save_lists(store, lists, clean, replaced, shown)
        except ValueError:
            raise Problem("invalid_word_lists") from None
        except VaultError as exc:
            raise Problem.from_vault(exc) from None
        log["documents"] = len(clean["always"]) + len(clean["never"])
        return self.word_lists(log)

    def _save_lists(self, store, lists: dict, clean: dict, replaced: set[str], shown: set[str]) -> None:
        """Replaces the lists. Call it holding the turn. Raises word_lists_changed when they are no longer the ones the
        change was made from, and ValueError for an entry that cannot be used."""
        before = store.word_lists()
        version = lists.get("version")
        if version != self._lists_version(before) and (version is not None or not self.one_reviewer):
            raise Problem("word_lists_changed")
        unseen = [e for k in ("always", "remembered") for e in before.get(k, []) if self._hidden(e)]
        if {list_key(e["text"]) for e in unseen} & (replaced | shown):         # one answer, and nothing is undone unseen
            raise Problem("invalid_word_lists", message="A word on this list was set by somebody who may see names. Please ask "
                                                        "them to change it.")
        clean["always"] += [e for e in before.get("always", []) if self._hidden(e)]
        known = before.get("remembered", [])
        kept = known
        if "remembered" in clean:
            wanted = {(e["text"].lower(), e["category"] or None, e["action"]) for e in clean["remembered"]}
            kept = [e for e in kept if (e["text"].lower(), e["category"], e["action"]) in wanted or self._hidden(e)]
        # The newest choice wins: a word set by hand takes the place of the opposite one a review taught (D-56).
        kept = [e for e in kept if list_key(e["text"]) not in (shown if e["action"] == "replace" else replaced)]
        if "remembered" in clean or len(kept) < len(known):
            clean["remembered"] = kept
        ready, session = not getattr(self.engine, "loading", False), self._vault_session
        self._give_engine(clean["always"], clean["never"], kept, session)
        store.set_word_lists(clean)
        self._lists_session = session if ready else None      # the models still load: the first file brings the lists

    def _give_engine(self, always: list[dict], never: list[str], remembered: list[dict], session: int) -> None:
        """
        Hands the lists to the engine; remembered "replace" entries join the always-list and
        remembered "keep" entries are asked words (D-53). When the vault was locked meanwhile, `session` is
        over and the lists leave memory again (SEC-6).

        Raises:
            ValueError: When the engine cannot use an entry.
        """
        set_lists = getattr(self.engine, "set_word_lists", None)
        if not callable(set_lists):
            return
        pairs = [(e["text"], e["category"]) for e in always]
        pairs += [(e["text"], e["category"]) for e in remembered if e["action"] == "replace"]
        asked = [e["text"] for e in remembered if e["action"] == "keep"]
        if asked:
            set_lists(pairs, never, asked=asked)
        else:
            set_lists(pairs, never)
        if session != self._vault_session and self.clears_lists:
            set_lists([], [])

    def _load_word_lists(self, again: bool = False, needed: bool = False) -> None:
        """
        Gives the engine the lists kept in the vault, once in each unlocked session.

        Args:
            again (bool): Load them even if this session already has, after a change.
            needed (bool): A file is about to be checked. Without the words the clinic always replaces it would be
                checked less strictly than the clinic asked, and nobody would be told (D-71).

        Raises:
            Problem: `word_lists_unreadable`, when they are needed and cannot be read or used.
        """
        if self._lists_session == self._vault_session and not again:
            return
        ready, session = not getattr(self.engine, "loading", False), self._vault_session
        try:
            store = self._list_store()
        except Problem:
            return                               # a mode without lists
        try:
            with self._lock:                     # read in one's turn: lists saved while this waited are not undone (D-62)
                lists = store.word_lists()
                self._give_engine(lists.get("always", []), lists.get("never", []), lists.get("remembered", []), session)
        except (Problem, VaultError, ValueError, KeyError, TypeError):
            self._lists_session = None           # the next file asks for them again
            locked = self.access is not None and self.access.state() is not VaultState.UNLOCKED
            if needed and not locked:            # a vault locked meanwhile discards the file anyway (SEC-6)
                raise Problem("word_lists_unreadable") from None
            return
        self._lists_session = session if ready else None      # an engine still loading has only checked them

    def _touch_lists(self, job_id: str) -> None:
        """Tells the vault which list entries a file used, so retention keeps them (D-53)."""
        hits = getattr(self.engine, "list_hits", None)
        try:
            touch = getattr(self._list_store(), "touch_remembered", None)
            if callable(hits) and callable(touch):
                touch(hits(job_id))
        except (Problem, VaultError, ValueError):
            pass                                 # retention may then remove an entry sooner, never later

    @staticmethod
    def _same_words(job: Job, words: str, marked: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
        """Every other place with the same words, standing on their own, that neither an item nor a
        place about to be marked covers. Words are compared in the plain form (F-03)."""
        if not any(ch.isalnum() for ch in words):
            return []
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(re.escape(w) for w in normalize_text(words)[0].split()) + r"(?!\w)", re.IGNORECASE)
        taken: dict[str, list[tuple[int, int]]] = {}
        for unit_id, start, end in [(f.unit_id, f.start, f.end) for f in job.result.findings] + marked:
            taken.setdefault(unit_id, []).append((start, end))
        found = []
        for unit in job.doc.units:
            plain, _, places = normalize_text(unit.text)
            found += [(unit.unit_id, *places.original(*m.span())) for m in pattern.finditer(plain)]
        return [(unit_id, start, end) for unit_id, start, end in found
                if not any(a < end and start < b for a, b in taken.get(unit_id, ()))]

    def approve(self, job_id: str, attestation: bool, log: dict) -> dict:
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        log.update(file_type=job.source_type, gate=job.result.gate)
        if attestation is not True and set(job.result.gate_reasons) == {EXPORT_RESCAN_REASON}:
            raise Problem("attestation_required")
        if (set(job.result.gate_reasons) == {EXPORT_RESCAN_REASON} and job.result.gate != GateState.BLOCK.value
                and not any(f.status == "review" for f in job.result.findings)):
            # A stopped download sent the file back with nothing left to decide. Reading it again
            # and confirming once more is the reviewer's action (R5.4): the next download is
            # checked again as it is written, in whatever type is chosen (QA-013).
            job.result.gate_reasons = {}
            job.result.gate = release_gate({}).value
        if job.result.gate != GateState.PASS.value:
            raise Problem("not_ready", dict(job.result.gate_reasons))
        if attestation is not True:
            raise Problem("attestation_required")
        review = self._review(job)
        self._check_before_approval(job, review, log)
        with self._lock:                        # the attestation stands for what was checked, and for nothing newer
            self._still(job, review, JobState.NEEDS_REVIEW)
            self.jobs.transition(job, JobState.APPROVED)
            job.approved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.history.update(job_id, state=job.state.value, approved=True)
        log["approved"] = True
        return self._job_json(job)

    def withdraw_approval(self, job_id: str, log: dict) -> dict:
        """
        Takes an approval back, so the file can be changed and approved again (R4.5, contract
        0.14.0). Every decision stays; a file already downloaded is not affected.

        Raises:
            Problem: not_approved, when there is no approval to take back.
        """
        job = self._job(job_id)
        with self._lock:
            if job.state not in (JobState.APPROVED, JobState.EXPORTED):
                raise Problem("not_approved")
            self.jobs.transition(job, JobState.NEEDS_REVIEW)
        out = self._reviewed(job, log)
        self.history.update(job_id, approved=False)
        return out

    def _check_before_approval(self, job: Job, review: _Review, log: dict) -> None:
        """D-51: write the download in the file's own type and check it before the approval
        stands, so words that read as identifying only once laid out (beside a code, on a joined
        line) are asked about now, not after the physician has confirmed. A download that cannot
        be made or checked here is left to the export, which checks every format as written."""
        formats = self._formats(job)
        if not formats:
            return
        try:
            page_download = self._page_download(job, formats[0])
            _, hits = self._written_hits(job, review, formats[0], page_download, None)
        except Problem:                         # no download in its own type now: the export decides
            return
        except Exception as exc:                # the export checks again and fails closed
            log["error_type"] = type(exc).__name__
            return
        with self._lock:
            self._still(job, review, JobState.NEEDS_REVIEW)
            _, added, _ = self._sort_hits(job, hits)
        if added:
            self.history.update(job.job_id, job.result, job.state.value, approved=False)
            raise Problem("download_check", {"download_check": added},
                          message=(f"Before approving, the download was checked as it will be written. "
                                   f"{_words(added)} read{'s' if added == 1 else ''} as identifying "
                                   "once the file is laid out. "
                                   f"{'It is' if added == 1 else 'They are'} highlighted to check. "
                                   "Then confirm again."))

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
        review = self._review(job)
        page_download = self._page_download(job, fmt)
        header_text = export_header_text(date.today().isoformat(), self.engine_version) if header else None
        data = None
        stopped_message = None
        leftover = 0
        try:
            data, hits = self._written_hits(job, review, fmt, page_download, header_text)
            with self._lock:
                self._still(job, review, JobState.APPROVED, JobState.EXPORTED)
                leftover, added, foreign = self._sort_hits(job, hits)
            if added:
                stopped_message = (f"The final check found {_words(added)} that read{'s' if added == 1 else ''} as "
                                   "identifying in the download. "
                                   f"{'It is' if added == 1 else 'They are'} highlighted to check. "
                                   "Then confirm again.")
            elif foreign:
                # Text this format added (not in the approved version): nothing in the review fixes it.
                stopped_message = ("This download held text that is not in the version you approved. "
                                   "No file was saved. Confirm again and choose another format, "
                                   "such as text (.txt).")
            else:
                leftover = 0                     # only approved words no review item can hold (D-51)
        except ExportNotPossible:               # nothing written: the physician picks another format
            log["error_type"] = "ExportNotPossible"
            raise Problem("format_not_possible") from None
        except Problem:
            raise
        except Exception as exc:                # an export that cannot be checked is not released
            log["error_type"] = type(exc).__name__
            leftover = 1
            stopped_message = "The final check could not finish. No file was saved. Please retry or choose another format."
        if leftover:
            # Back to review with a gate that cannot pass as it stands; the reason clears the next
            # time the engine works out the gate after a reviewer action (R5.4, contract 0.2.0).
            with self._lock:
                self.jobs.transition(job, JobState.NEEDS_REVIEW)
                if job.result.gate != GateState.BLOCK.value:
                    job.result.gate_reasons = {EXPORT_RESCAN_REASON: leftover}
                job.result.gate = release_gate(job.result.gate_reasons).value
            self.history.update(job_id, job.result, job.state.value, approved=False)
            raise Problem("export_blocked", {"verifier": leftover}, message=stopped_message)
        try:
            name = self.jobs.next_export_name(fmt)
        except ValueError:                      # the daily numbering of download names is used up
            raise Problem("export_not_available") from None
        with self._lock:
            self._still(job, review, JobState.APPROVED, JobState.EXPORTED)
            self.jobs.transition(job, JobState.EXPORTED)
        self.history.update(job_id, job.result, job.state.value, download=fmt)
        return data, name, MEDIA_TYPES[fmt]

    def _page_download(self, job: Job, fmt: str) -> bool:
        """Whether `fmt` is written from the pages; refuses a download that cannot be made."""
        page_download = fmt in PAGE_FORMATS
        if page_download and not self._ocr_available() and self._plain_pdf(job, fmt):
            page_download = False                # D-40: a new PDF from the redacted text of a typed PDF
        if (self.registry.page_writer if page_download else self.registry.writer) is None:
            raise Problem("export_not_available")
        if not page_download and self._covered_text(job):
            raise Problem("covered_text")       # an area is painted over on pages only; its text would be in this file
        if page_download and not self._ocr_available():
            raise Problem("needs_ocr")           # its re-scan reads the pages with OCR
        return page_download

    def _written_hits(self, job: Job, review: _Review, fmt: str, page_download: bool,
                      header_text: str | None) -> tuple[bytes, list[tuple[str, object]]]:
        """Write the download from `review` and read it back as the final check does (R5.4). Returns the
        bytes and every hit with its words, approved words included (D-51 decides on those)."""
        result = review.result
        if page_download and fmt == "pdf":
            data = self._pdf_download(job, review)
        elif page_download:
            data = self.registry.page_writer.write(job.source, job.doc, result, review.areas, fmt)
        else:
            data = self.registry.writer.write(job.doc, result, fmt, header=header_text, source=job.source)
        # Approving checks the download, and downloading checks it again. Where nothing was decided in
        # between and the bytes are the same, what was read in exactly these bytes still holds (D-58).
        written = (review.state, fmt, bool(header_text), hashlib.sha256(data).digest())
        if job.checked is not None and job.checked[0] == written:
            return data, list(job.checked[1])
        if page_download:
            labels = [f.replacement for f in result.findings if f.replacement and f.status != "kept_by_user"]
            from documents.page_writer import ocr_areas
            areas = ocr_areas(job.source, job.doc) if fmt == "pdf" else None
            pieces = [(None, self.registry.page_writer.read_back(data, fmt, labels, areas))]
        else:
            # The header line is fixed text (label, date, version): everything after it is re-scanned.
            content = data.split(b"\n", 1)[1] if header_text else data
            pieces = self.registry.writer.read_back(content, fmt)
        hits = []
        with self._lock:
            for table, text in pieces:
                found = self._rescan(text, result, table)
                if found:
                    text_read = text.decode("utf-8")
                    hits.extend((text_read[h.start:h.end], h) for h in found)
        job.checked = (written, tuple(hits))
        return data, hits

    def _rescan(self, text: bytes, result, table):
        try:
            return self.engine.rescan_export(text, result, table, permit_approved=False)
        except TypeError:                       # an engine without D-51 (tests' reference engines)
            return self.engine.rescan_export(text, result, table)

    def _sort_hits(self, job: Job, hits: list) -> tuple[int, int, int]:
        """D-51: a hit on words of the approved version becomes a review item where the words can be
        found in the file; text that is not in the approved version always stops the save. Returns
        (all hits, review items added, hits outside the approved version)."""
        if not hits:
            return 0, 0, 0
        in_approved = getattr(self.engine, "in_approved_version", None)
        foreign = sum(1 for value, _ in hits if not (callable(in_approved) and in_approved(value, job.result)))
        foreign += max(0, len(hits) - MAX_EXPORT_CANDIDATES)
        review_hits = getattr(self.engine, "review_export_hits", None)
        added = 0
        if callable(review_hits):
            before = sum(1 for f in job.result.findings if f.status == "review")
            job.result = review_hits(job.doc, job.result, hits[:MAX_EXPORT_CANDIDATES])
            added = sum(1 for f in job.result.findings if f.status == "review") - before
        return len(hits), added, foreign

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
                for h in redacted_highlights(unit.text, redacted, findings):
                    replacements[h["finding_id"]] = redacted[h["start"]:h["end"]]
        approved = job.approved_at is not None
        joined_in = getattr(self.vault, "joined_in", None)      # an optional ability (contract 0.13.0)
        try:
            joined = int(joined_in(job.job_id)) if callable(joined_in) else 0
        except (VaultError, ValueError, RuntimeError):
            joined = 0
        return build_report(
            job.doc, job.result, processed_at=job.processed_at or datetime.now(timezone.utc).isoformat(),
            approved_at=job.approved_at, reviewer=self.reviewer if approved else None, attestation=approved,
            threshold=float(getattr(self.engine, "threshold", 0.30)), benchmark=load_benchmark(self.engine_version),
            variant=variant, replacements=replacements, joined=joined)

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
        self.history.count_restored(restored)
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

        lookup = _StoredCodes(self.vault)
        try:
            out, restored, unknown = self.registry.restorer.restore(data, kind, lookup)
            # One code can stand for several spellings (one record per person, D-54), in an older vault for two
            # values (F-19). Which document these codes come from shows only once all of them are known: where that
            # changes what one stands for, the file is restored again (QA-021, D-56).
            if lookup.settle():
                out, restored, unknown = self.registry.restorer.restore(data, kind, lookup)
        except OcrUnavailable:
            raise Problem("needs_ocr") from None
        except FetchesContent:
            raise Problem("restore_fetches") from None
        except VaultError as exc:
            raise Problem.from_vault(exc) from None
        except Exception as exc:                    # a file that cannot be read is not guessed at
            log["error_type"] = type(exc).__name__
            raise Problem("restore_unreadable") from None
        self.history.count_restored(restored)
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
        # optional abilities of a vault, each in the status only while it says something
        for name, ability in (("wait_seconds", "wait_seconds"), ("recovery_needed", "recovery_needed"),
                              ("unlock_with", "unlock_with"), ("choose_password", "choose_password_next"),
                              ("old_key_left", "old_key_left")):
            ask = getattr(access, ability, None)
            if said := ask() if callable(ask) else None:
                out[name] = said
        return out

    def _check_pin(self, pin) -> None:
        self._do(self._vault().check_pin, pin if isinstance(pin, str) else "")

    def _do(self, action, *args):
        """Every call to the vault goes through here. The open files never outlive an open vault (SEC-6): where the call
        closed it, as five wrong PINs do on any route, they are discarded as with Lock."""
        access = self._vault()
        was_open = access.state() is VaultState.UNLOCKED
        try:
            return action(*args)
        except VaultError as exc:
            raise Problem.from_vault(exc) from None
        finally:
            if was_open and access.state() is not VaultState.UNLOCKED:
                self.vault_lock({})

    def vault_status(self, log: dict) -> dict:
        return self._status()

    def vault_setup(self, password: str, pin: str, retention_days, log: dict) -> dict:
        passphrase = self._do(self._vault().setup, password, pin, retention_days)
        return {"recovery_passphrase": passphrase, "vault": self._status()}

    def vault_sign_in(self, password: str, log: dict) -> dict:
        self._do(self._vault().sign_in, password)
        return self._status()

    def vault_unlock(self, pin: str, log: dict) -> dict:
        self._do(self._vault().unlock, pin)
        self._drop_codes()
        return self._status()

    def vault_lock(self, log: dict) -> dict:
        access = self._vault()
        # Lock closes every open file: the originals held in memory are discarded with their jobs,
        # so no client holding the launch token can read them while the PIN screen shows (SEC-6).
        # Discard first, then lock, so a failure to lock never leaves patient text readable.
        with self._admission:
            discarded = self._close_files()
            set_lists = getattr(self.engine, "set_word_lists", None)
            if callable(set_lists):
                set_lists([], [])                # the lists leave memory with the PIN screen
            access.lock()
        log["documents"] = len(discarded)
        return self._status()

    def _close_files(self) -> list[str]:
        """Discards every open file and starts a new vault session, so a check still on its way ends with
        nothing. Call it holding `_admission`. Returns the ids of the jobs."""
        self._vault_session += 1
        discarded = []
        for job in self.jobs.all():
            if job.result is None:
                self._unwanted.add(job.job_id)
            self._discard(job.job_id)
            discarded.append(job.job_id)
        self._refused.clear()
        self._lists_session = -1
        self._drop_codes()                       # while the vault is still open
        return discarded

    def vault_change_pin(self, password: str, new_pin: str, log: dict) -> dict:
        self._do(self._vault().change_pin, password, new_pin)
        return self._status()

    def vault_change_password(self, password: str | None, new_password: str, log: dict) -> dict:
        """A new password; without the one from before, the first one of a vault of 1.7.1 or earlier (F-08)."""
        if password is None:
            self._do(self._vault().choose_password, new_password)
        else:
            self._do(self._vault().change_password, password, new_password)
        return self._status()

    def vault_recover(self, passphrase: str, new_password: str, new_pin: str, log: dict) -> dict:
        self._do(self._vault().recover, passphrase, new_password, new_pin)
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
        return {"items": items, "restored": self.history.restored(),
                "retention_days": self.preferences.get()["history_retention_days"]}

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
