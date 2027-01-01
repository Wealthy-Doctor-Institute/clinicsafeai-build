"""Structured audit events.

Each event is one JSON line on stdout. On Azure Container Apps, stdout is collected into
the environment's Log Analytics workspace (table ContainerAppConsoleLogs_CL), which is
access-controlled, retained per policy and queryable for audit review. The desktop app has no
console (a windowed build sends stdout nowhere), so it also keeps every event in a file next to
its vault: `keep_in_file`.

PHI never enters an event: events are built only from an allow-list of fields whose
values are identifiers of the workforce user, the session, counts, timings and
configuration. Note text, file contents and file names are never logged. Span
fingerprints (keyed HMAC of PHI values) are included only when explicitly enabled,
because they are derived from PHI (see 45 CFR 164.514(c)).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from contracts import ACCOUNT_ID, SHARED_ID

_ALLOWED_FIELDS = {
    "event", "outcome", "reason", "user_id", "user_name", "roles", "session_id", "request_id",
    "mode", "engines", "threshold", "chars", "documents", "entities_found", "by_entity",
    "residual_findings", "detect_ms", "total_ms", "error_type", "fingerprints", "app_version",
    "idle_minutes", "env", "gate", "gate_reasons", "review_items", "verify_engines", "approved", "passed_gate",
    "needs_review",
    "acknowledged", "file_type", "engine_version", "models", "account", "shared_id", "refused",
}
# "approved" records a reviewer's attestation (the desktop's approve call) and nothing else; a
# count of files that passed the automated checks is "passed_gate".
# Fields added for the desktop product take only values of a fixed shape, so free text (a file
# name, a detected value) cannot be passed through them (SEC-3).
_FILE_TYPES = {"txt", "csv", "docx", "pdf", "xlsx", "json", "image"}
_VERSION = re.compile(r"\d+\.\d+\.\d+(?:[.+-][0-9A-Za-z.]+)?")
_MODEL_TEXT = re.compile(r"[A-Za-z0-9._/-]{1,120}")

EVENTS = {"session_start", "access_denied", "deidentify", "batch", "raw_view", "evaluation",
          "idle_timeout", "config_error", "processing_error", "download",
          # engine service calls (spec section 10: one event per call)
          "health", "job_status", "job_deleted", "view", "decision", "finding_added", "approve", "approval_withdrawn",
          "report", "restore", "api_error",
          # page downloads (contract 0.3.0): page pictures and the areas a reviewer covers
          "page_view", "area_added", "area_removed",
          # vault calls (contract 0.2.0): no PIN, passphrase, token or value is ever a field
          "vault_status", "vault_setup", "vault_unlock", "vault_lock", "vault_pin", "vault_recover",
          "vault_retention", "patient_deleted",
          # workspace calls (contract 0.4.0): counts only, never a task's content
          "history", "history_cleared", "audit_report", "preferences", "preferences_changed",
          "testlab", "testlab_status", "testlab_sample",
          # contract 0.8.0 (D-46): a file checked in the background, wording typed by the reviewer
          "job_checked", "wording_edited",
          # contract 0.9.0 (D-47): table risk and the clinic's word lists (counts only, never a word)
          "table_risk", "word_lists", "word_lists_changed",
          # clinic server (contract 0.16.0, D-62): who did it is `user_id`, the account or file it was done to is
          # `account` or `shared_id`; all three are random ids
          "session", "sign_in", "sign_out", "first_sign_in", "password_changed", "clinic_setup", "clinic_recover",
          "clinic_status", "clinic_upkeep", "recovery_changed", "activity", "accounts", "account_added", "account_changed",
          "account_reset", "account_removed", "shared_files", "shared_download", "shared_restore", "shared_original",
          "shared_removed", "names_brought", "server_setup",
          # a desktop app joined to a server: the call was passed on, and the server's own log says what it was
          "connection", "connection_changed", "passed_on"}

class _StdoutHandler(logging.StreamHandler):
    """Writes to the current sys.stdout (resolved per record, so redirection is honored)."""

    @property
    def stream(self):
        return sys.stdout

    @stream.setter
    def stream(self, _value):
        pass


# Libraries whose records can quote document text: presidio-analyzer prints the words around each
# detection at DEBUG ("Context list is: ..."), Pillow prints a picture's tags (an Artist name), pdfminer
# and python-multipart quote what they could not parse. Logs never carry PHI (invariant 3, SEC-3), so
# these loggers write nothing at any level, whatever logging is set up later. Errors still raise.
DOCUMENT_LOGGERS = ("presidio-analyzer", "presidio-anonymizer", "PIL", "pdfminer", "multipart", "python_multipart",
                    "gliner", "gliner2", "spacy", "transformers", "huggingface_hub", "pypdfium2", "openpyxl")


def silence_document_loggers() -> None:
    for name in DOCUMENT_LOGGERS:
        logger = logging.getLogger(name)
        logger.setLevel(logging.CRITICAL + 1)
        logger.propagate = False
        if not logger.handlers:
            logger.addHandler(logging.NullHandler())


silence_document_loggers()

_logger = logging.getLogger("deid.audit")
if not _logger.handlers:
    _h = _StdoutHandler()
    _h.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_h)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False


FILE_MAX_BYTES = 5 * 1024 * 1024
FILE_BACKUPS = 20                    # about 100 MB of events before the oldest file is dropped


class _AuditFile(RotatingFileHandler):
    """Remembers, for each thread, whether its last event reached the file: a full disk loses it (D-65)."""

    _thread = threading.local()

    def _open(self):
        """Every file of the log is its owner's alone from the moment it exists, also the one a rotation starts."""
        stream = open(self.baseFilename, self.mode, encoding=self.encoding, errors=self.errors,
                      opener=lambda path, flags: os.open(path, flags, 0o600))
        if os.name == "posix":
            os.fchmod(stream.fileno(), 0o600)           # a file an earlier version left open to others
        return stream

    def emit(self, record) -> None:
        self._thread.lost = False
        super().emit(record)

    def handleError(self, record) -> None:
        self._thread.lost = True


def lost() -> bool:
    """Whether the event just made on this thread could not be written to the file that keeps them."""
    return getattr(_AuditFile._thread, "lost", False)


def keep_in_file(path: Path) -> Path:
    """Also append every event to `path` (JSON lines), rotated by size. The desktop app calls this
    once the disk-encryption check has passed (invariant 4); events are PHI-free by construction,
    and the folder is the user's own app-data folder. Calling it again for the same file is a no-op."""
    path = Path(path).resolve()
    for handler in _logger.handlers:
        if isinstance(handler, RotatingFileHandler) and Path(handler.baseFilename) == path:
            return path
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = _AuditFile(path, maxBytes=FILE_MAX_BYTES, backupCount=FILE_BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(handler)
    if os.name == "posix":
        for older in path.parent.glob(f"{path.name}.*"):
            os.chmod(older, 0o600)
    return path


def new_id() -> str:
    return uuid.uuid4().hex


def _check_values(fields: dict) -> None:
    if fields.get("file_type") is not None and fields["file_type"] not in _FILE_TYPES:
        raise ValueError(f"file_type must be one of {sorted(_FILE_TYPES)}")
    refused = fields.get("refused")
    if refused is not None and not (type(refused) is int and refused >= 0):
        raise ValueError("refused must be a count")
    for name, shape in (("account", ACCOUNT_ID), ("shared_id", SHARED_ID)):
        if fields.get(name) is not None and not (isinstance(fields[name], str) and shape.fullmatch(fields[name])):
            raise ValueError(f"{name} must be a random id")
    version = fields.get("engine_version")
    if version is not None and not (isinstance(version, str) and _VERSION.fullmatch(version)):
        raise ValueError("engine_version must be a version number")
    models = fields.get("models")
    if models is not None:
        ok = isinstance(models, list) and all(
            isinstance(m, dict) and set(m) <= {"name", "revision"}
            and all(isinstance(v, str) and (v == "" or _MODEL_TEXT.fullmatch(v)) for v in m.values())
            for m in models)
        if not ok:
            raise ValueError("models must be a list of {name, revision} identifiers")


def event(name: str, **fields) -> dict:
    """Build and emit one audit event. Unknown fields raise, so PHI cannot slip in by accident."""
    if name not in EVENTS:
        raise ValueError(f"unknown audit event {name!r}")
    unknown = set(fields) - _ALLOWED_FIELDS
    if unknown:
        raise ValueError(f"fields not allowed in audit events: {sorted(unknown)}")
    _check_values(fields)
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
           "log_type": "deid_audit", "event": name}
    rec.update({k: v for k, v in fields.items() if v is not None})
    _logger.info(json.dumps(rec, separators=(",", ":"), sort_keys=True))
    return rec


# What a caller who was never let in is refused with: they must not be able to fill the log.
NOT_LET_IN = frozenset({"unauthorized", "bad_host", "signed_out"})


class Refusals:
    """
    The events about callers who were not let in (F-31). The first few of each minute are written, then one line
    with the number of the others, so that no program without the way in can push real events out of the log.
    """

    def __init__(self, user_id: str = "local", per_minute: int = 10, clock=time.monotonic) -> None:
        """
        Args:
            user_id (str): Named in the line that counts the rest.
            per_minute (int): How many are written each minute.
            clock (Callable): Seconds, for tests.
        """
        self.user_id, self.per_minute, self.clock = user_id, per_minute, clock
        self._since, self._seen = 0.0, 0
        self._lock = threading.Lock()

    def event(self, name: str, **fields) -> None:
        """Writes the event, or only counts it when this minute has had its share."""
        self.settle()
        with self._lock:
            if not self._seen:
                self._since = self.clock()
            self._seen += 1
            if self._seen > self.per_minute:
                return
        event(name, **fields)

    def settle(self, closing: bool = False) -> None:
        """Ends a minute that is over, or with `closing` the current one, and says how many were not written."""
        with self._lock:
            if not self._seen or (not closing and self.clock() - self._since < 60):
                return
            rest, self._seen = self._seen - self.per_minute, 0
        if rest > 0:
            event("access_denied", outcome="denied", refused=rest, user_id=self.user_id, request_id=new_id())


def from_result(audit: dict, include_fingerprints: bool) -> dict:
    """Reduce a pipeline audit record to loggable fields (no offsets, no values)."""
    out = {k: audit[k] for k in ("mode", "engines", "threshold", "chars", "entities_found",
                                 "by_entity", "residual_findings", "review_items", "gate", "gate_reasons",
                                 "verify_engines", "detect_ms", "total_ms") if k in audit}
    if include_fingerprints:
        out["fingerprints"] = [s["fingerprint"] for s in audit.get("spans", [])]
    return out


def from_document_result(result, file_type: str) -> dict:
    """Loggable fields of a contracts.DocumentResult: counts, gate, versions. No job id, no
    offsets, no replacement tokens, no text."""
    by_entity: dict[str, int] = {}
    for f in result.findings:
        by_entity[f.category] = by_entity.get(f.category, 0) + 1
    return {
        "file_type": file_type,
        "engine_version": result.engine_version,
        "models": [{"name": m.get("name", ""), "revision": m.get("revision", "")} for m in result.models],
        "entities_found": len(result.findings),
        "by_entity": by_entity,
        "review_items": sum(f.status == "review" for f in result.findings),
        "gate": result.gate,
        "gate_reasons": dict(result.gate_reasons),
    }
