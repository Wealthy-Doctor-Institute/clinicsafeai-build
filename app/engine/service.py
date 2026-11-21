"""Workflow behind the local API: upload, review, approve, export, restore (spec sections 6, 10).

No HTTP here. `main.py` turns these methods into the routes of contracts/api/openapi.yaml. The
service reaches `documents/` and `deid/` only through the protocols in contracts/interfaces.py.
Every method takes `log`, a dict of PHI-free fields for the audit event of the call.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict
from datetime import date, datetime, timezone
from typing import Callable

from contracts import (
    CATEGORIES, CONTRACT_VERSION, EXPORT_RESCAN_REASON, VAULT_ERROR_STATUS, DocumentResult, GateState, JobState,
    PrivacyEngine, TokenVault, VaultAccess, VaultError, VaultState, export_header_text,
)
from deid import audit
from deid.release import release_gate
from deid.report import build_report, load_benchmark

from . import report_pdf

from .jobs import Job, JobStore
from .registry import EXPORT_FORMATS, Registry

MEDIA_TYPES = {"md": "text/markdown", "txt": "text/plain", "csv": "text/csv"}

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
    "unsupported_type": (415, "This type of file is not supported yet. Please use a text, Word, CSV or PDF file."),
    "unreadable_file": (415, "This file could not be read. Please check that it opens normally, then try again."),
    "job_not_found": (404, "This file is no longer open. Please add it again."),
    "finding_not_found": (404, "That item is no longer in this file. Please refresh and try again."),
    "unit_not_found": (404, "That part of the file could not be found. Please refresh and try again."),
    "wrong_state": (409, "This file can't be changed right now. Please add it again to start over."),
    "not_a_review_item": (409, "That item can't be changed. Only items marked \"Needs your check\" can be kept."),
    "unknown_category": (422, "Please choose a type for the selected text from the list."),
    "invalid_selection": (422, "That selection could not be used. Please select the text again."),
    "not_ready": (409, "Some items still need your check. Please review them, then approve."),
    "attestation_required": (409, "Please tick the confirmation box before you approve."),
    "not_approved": (409, "This file has not been approved yet. Please review and approve it first."),
    "format_not_allowed": (422, "That download format is not available for this file. Please choose another."),
    "header_not_available": (422, "The header line is not available yet. Please download without it."),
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
    "invalid_pin": (422, "Please choose a PIN of 6 to 64 characters."),
    "invalid_retention": (422, "Please enter how many days to keep records: a whole number, 1 or more."),
    "invalid_token": (422, "Please enter a patient code, for example [PATIENT-7K3Q9F]."),
    "vault_not_available": (501, "The vault is not available in this mode."),
    "internal_error": (500, "Something went wrong while checking this file. Please try again or contact support."),
}


class Problem(Exception):
    """A refused request: stable code, plain-language message, optional reason counts."""

    def __init__(self, code: str, reasons: dict[str, int] | None = None, status: int | None = None,
                 retry_after_seconds: int | None = None):
        super().__init__(code)
        self.code = code
        self.status, self.message = PROBLEMS[code]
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
                 vault_access: VaultAccess | None = None, idle_lock_seconds: float = IDLE_LOCK_SECONDS):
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
                "contract_version": CONTRACT_VERSION, "models_verified": verified}

    # -- jobs --------------------------------------------------------------------------------
    def create_job(self, file_name: str | None, data: bytes, log: dict) -> dict:
        self._require_unlocked()                 # no codes can be issued while locked
        adapter = self.registry.adapter_for(file_name)      # the name is used for its extension only
        if adapter is None:
            raise Problem("unsupported_type")
        log["file_type"] = adapter.source_type
        job = self.jobs.create(adapter.source_type)
        job.processed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            job.doc = adapter.read(data, job.job_id)
        except Exception as exc:
            self.jobs.delete(job.job_id)
            log["error_type"] = type(exc).__name__
            raise Problem("unreadable_file") from None
        try:
            with self._lock:
                job.result = self.engine.process_document(job.doc)
        except Exception as exc:                # fail closed: the job exists but can never be released
            log["error_type"] = type(exc).__name__
            blocks = {"detector_error": 1}
            job.result = DocumentResult(job.job_id, [], {u.unit_id: "" for u in job.doc.units},
                                        release_gate(blocks, blocks).value, blocks, self.engine_version)
        self.jobs.transition(job, JobState.DETECTED)
        blocked = job.result.gate == GateState.BLOCK.value
        self.jobs.transition(job, JobState.BLOCKED if blocked else JobState.NEEDS_REVIEW)
        log.update(audit.from_document_result(job.result, job.source_type))
        return self._job_json(job)

    def get_job(self, job_id: str, log: dict) -> dict:
        job = self._job(job_id)
        log.update(file_type=job.source_type, gate=job.result.gate)
        return self._job_json(job)

    def delete_job(self, job_id: str, log: dict) -> None:
        job = self._job(job_id, allow_locked=True)   # removing patient data is allowed while locked
        self._discard(job_id)
        log["file_type"] = job.source_type

    def _discard(self, job_id: str) -> None:
        self.jobs.delete(job_id)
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
        return {"units": units}

    # -- review ------------------------------------------------------------------------------
    def resolve_finding(self, job_id: str, finding_id: str, action: str, log: dict) -> dict:
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        if not any(f.finding_id == finding_id for f in job.result.findings):
            raise Problem("finding_not_found")
        try:
            with self._lock:
                job.result = self.engine.apply_decision(job.result, finding_id, action)
        except ValueError:
            raise Problem("not_a_review_item") from None
        self.jobs.transition(job, JobState.NEEDS_REVIEW)
        log.update(file_type=job.source_type, gate=job.result.gate)
        return self._job_json(job)

    def add_finding(self, job_id: str, unit_id: str, start: int, end: int, category: str, log: dict) -> dict:
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        if not any(u.unit_id == unit_id for u in job.doc.units):
            raise Problem("unit_not_found")
        if category not in CATEGORIES:
            raise Problem("unknown_category")
        try:
            with self._lock:
                job.result = self.engine.add_finding(job.doc, job.result, unit_id, start, end, category)
        except ValueError:
            raise Problem("invalid_selection") from None
        self.jobs.transition(job, JobState.NEEDS_REVIEW)
        log.update(file_type=job.source_type, gate=job.result.gate)
        return self._job_json(job)

    def approve(self, job_id: str, attestation: bool, log: dict) -> dict:
        job = self._job(job_id, JobState.NEEDS_REVIEW)
        log.update(file_type=job.source_type, gate=job.result.gate)
        if job.result.gate != GateState.PASS.value:
            raise Problem("not_ready", dict(job.result.gate_reasons))
        if attestation is not True:
            raise Problem("attestation_required")
        self.jobs.transition(job, JobState.APPROVED)
        job.approved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        log["approved"] = True
        return self._job_json(job)

    # -- export ------------------------------------------------------------------------------
    def export(self, job_id: str, fmt: str, header: bool, log: dict) -> tuple[bytes, str, str]:
        """Returns (bytes, neutral file name, media type). The bytes are re-scanned as written;
        any finding stops the download and sends the job back to review (R5.4)."""
        job = self._job(job_id)
        log.update(file_type=job.source_type, gate=job.result.gate)
        if job.state not in (JobState.APPROVED, JobState.EXPORTED):
            raise Problem("not_approved")
        if fmt not in EXPORT_FORMATS[job.source_type]:
            raise Problem("format_not_allowed")
        if header and fmt == "csv":
            raise Problem("header_not_available")
        if self.registry.writer is None:
            raise Problem("export_not_available")
        header_text = export_header_text(date.today().isoformat(), self.engine_version) if header else None
        try:
            data = self.registry.writer.write(job.doc, job.result, fmt, header=header_text)
            # The header line is fixed text (label, date, version): everything after it is re-scanned.
            content = data.split(b"\n", 1)[1] if header_text else data
            with self._lock:
                leftover = len(self.engine.rescan_export(content, job_id=job_id))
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
            raise Problem("export_blocked", {"verifier": leftover})
        try:
            name = self.jobs.next_export_name(fmt)
        except ValueError:                      # the daily numbering of download names is used up
            raise Problem("export_not_available") from None
        self.jobs.transition(job, JobState.EXPORTED)
        return data, name, MEDIA_TYPES[fmt]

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
        if self.access is not None:
            self._require_unlocked()
            self._check_pin(pin)
        elif self.pin_check is None:
            raise Problem("restore_not_available")
        elif not pin or not self.pin_check(pin):
            raise Problem("pin_required")
        restored_text, restored, unknown = self.vault.restore(text)
        return {"text": restored_text, "restored": restored, "unknown_tokens": unknown}

    # -- vault (contract 0.2.0; R7.3-R7.5) ------------------------------------------------------
    def _vault(self) -> VaultAccess:
        if self.access is None:
            raise Problem("vault_not_available")
        return self.access

    def _status(self) -> dict:
        access = self._vault()
        return {"state": access.state().value, "retention_days": access.retention_days()}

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
        discarded = self.jobs.clear()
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

    # -- helpers -----------------------------------------------------------------------------
    def _require_unlocked(self) -> None:
        """Every operation on patient data needs an unlocked vault when a vault is configured.
        The openapi routes answer 423 for both not-set-up and locked."""
        if self.access is None:
            return
        state = self.access.state()
        if state is not VaultState.UNLOCKED:
            raise Problem("vault_not_set_up" if state is VaultState.NOT_SET_UP else "vault_locked", status=423)

    def _job(self, job_id: str, state: JobState | None = None, allow_locked: bool = False) -> Job:
        if not allow_locked:
            self._require_unlocked()
        job = self.jobs.get(job_id)
        if job is None:
            raise Problem("job_not_found")
        if state is not None and job.state is not state:
            raise Problem("wrong_state")
        return job

    @staticmethod
    def _job_json(job: Job) -> dict:
        return {"job_id": job.job_id, "state": job.state.value, "gate": job.result.gate,
                "gate_reasons": dict(job.result.gate_reasons), "source_type": job.source_type,
                "unit_count": len(job.doc.units), "unsupported": list(job.doc.unsupported),
                "warnings": list(job.doc.warnings)}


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
            continue                            # inside an earlier item
        expected = cursor_redacted + max(f.start - cursor_original, 0)
        position = expected if redacted.startswith(shown, expected) else redacted.find(shown, cursor_redacted)
        if position < 0:
            continue
        out.append(_highlight(f, position, position + len(shown)))
        cursor_original, cursor_redacted = f.end, position + len(shown)
    return out
