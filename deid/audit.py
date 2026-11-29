"""Structured audit events.

Each event is one JSON line on stdout. On Azure Container Apps, stdout is collected into
the environment's Log Analytics workspace (table ContainerAppConsoleLogs_CL), which is
access-controlled, retained per policy and queryable for audit review.

PHI never enters an event: events are built only from an allow-list of fields whose
values are identifiers of the workforce user, the session, counts, timings and
configuration. Note text, file contents and file names are never logged. Span
fingerprints (keyed HMAC of PHI values) are included only when explicitly enabled,
because they are derived from PHI (see 45 CFR 164.514(c)).
"""

from __future__ import annotations

import json
import logging
import re
import sys
import uuid
from datetime import datetime, timezone

_ALLOWED_FIELDS = {
    "event", "outcome", "reason", "user_id", "user_name", "roles", "session_id", "request_id",
    "mode", "engines", "threshold", "chars", "documents", "entities_found", "by_entity",
    "residual_findings", "detect_ms", "total_ms", "error_type", "fingerprints", "app_version",
    "idle_minutes", "env", "gate", "gate_reasons", "review_items", "verify_engines", "approved", "needs_review",
    "acknowledged", "file_type", "engine_version", "models",
}
# Fields added for the desktop product take only values of a fixed shape, so free text (a file
# name, a detected value) cannot be passed through them (SEC-3).
_FILE_TYPES = {"txt", "csv", "docx", "pdf", "xlsx"}
_VERSION = re.compile(r"\d+\.\d+\.\d+(?:[.+-][0-9A-Za-z.]+)?")
_MODEL_TEXT = re.compile(r"[A-Za-z0-9._/-]{1,120}")

EVENTS = {"session_start", "access_denied", "deidentify", "batch", "raw_view", "evaluation",
          "idle_timeout", "config_error", "processing_error", "download",
          # engine service calls (spec section 10: one event per call)
          "health", "job_status", "job_deleted", "view", "decision", "finding_added", "approve",
          "report", "restore", "api_error",
          # vault calls (contract 0.2.0): no PIN, passphrase, token or value is ever a field
          "vault_status", "vault_setup", "vault_unlock", "vault_lock", "vault_pin", "vault_recover",
          "vault_retention", "patient_deleted",
          # workspace calls (contract 0.4.0): counts only, never a task's content
          "history", "history_cleared", "audit_report", "preferences", "preferences_changed",
          "testlab", "testlab_status", "testlab_sample"}

class _StdoutHandler(logging.StreamHandler):
    """Writes to the current sys.stdout (resolved per record, so redirection is honored)."""

    @property
    def stream(self):
        return sys.stdout

    @stream.setter
    def stream(self, _value):
        pass


_logger = logging.getLogger("deid.audit")
if not _logger.handlers:
    _h = _StdoutHandler()
    _h.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_h)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False


def new_id() -> str:
    return uuid.uuid4().hex


def _check_values(fields: dict) -> None:
    if fields.get("file_type") is not None and fields["file_type"] not in _FILE_TYPES:
        raise ValueError(f"file_type must be one of {sorted(_FILE_TYPES)}")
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
