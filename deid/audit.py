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
import sys
import uuid
from datetime import datetime, timezone

_ALLOWED_FIELDS = {
    "event", "outcome", "reason", "user_id", "user_name", "roles", "session_id", "request_id",
    "mode", "engines", "threshold", "chars", "documents", "entities_found", "by_entity",
    "residual_findings", "detect_ms", "total_ms", "error_type", "fingerprints", "app_version",
    "idle_minutes", "env", "gate", "gate_reasons", "review_items", "verify_engines", "approved", "needs_review",
    "acknowledged",
}

EVENTS = {"session_start", "access_denied", "deidentify", "batch", "raw_view", "evaluation",
          "idle_timeout", "config_error", "processing_error", "download"}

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


def event(name: str, **fields) -> dict:
    """Build and emit one audit event. Unknown fields raise, so PHI cannot slip in by accident."""
    if name not in EVENTS:
        raise ValueError(f"unknown audit event {name!r}")
    unknown = set(fields) - _ALLOWED_FIELDS
    if unknown:
        raise ValueError(f"fields not allowed in audit events: {sorted(unknown)}")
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
