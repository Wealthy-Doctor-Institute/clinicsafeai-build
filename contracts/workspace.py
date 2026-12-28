"""Workspace contracts (0.4.0): task history, app preferences and the Test lab (D-35).

History holds facts about a task and never its content. Every field below has a fixed shape (a
random task code, a time, a source type, a state, counts by category, versions), so no free text,
file name, detected value or token can be stored in it (invariant 3). Preferences hold settings of
this workstation only. The Test lab runs the engine on synthetic notes and reports scores.
Standard library only.
"""

from __future__ import annotations

import re
from datetime import date, datetime

from .findings import CATEGORIES, EXPORT_FORMATS
from .jobs import GateState, JobState

# -- history ------------------------------------------------------------------------------------
HISTORY_SOURCES: tuple[str, ...] = ("txt", "csv", "docx", "pdf", "xlsx", "json", "image", "paste")
TASK_ID = re.compile(r"T-[0-9A-HJKMNP-TV-Z]{8}")          # random, Crockford base32: never from the file
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")
_VERSION = re.compile(r"[0-9A-Za-z.+-]{1,32}")
HISTORY_COUNTS = ("entities", "review_open", "kept", "removed", "added", "residual", "downloads")
HISTORY_FIELDS: frozenset[str] = frozenset({
    "task_id", "created_at", "updated_at", "source", "state", "gate", "by_category", "last_format",
    "approved", "engine_version", *HISTORY_COUNTS,
})
HISTORY_RETENTION_DAYS = (1, 365)        # inclusive range a clinic may choose; default 30
DEFAULT_HISTORY_RETENTION_DAYS = 30


def validate_history_record(record: dict) -> list[str]:
    """Problems with one history record (empty = valid). Unknown fields are refused, so content
    cannot be added under a new name."""
    problems = [f"field not allowed: {name}" for name in sorted(set(record) - HISTORY_FIELDS)]
    missing = HISTORY_FIELDS - set(record)
    problems += [f"missing field: {name}" for name in sorted(missing)]
    if problems:
        return problems
    if not isinstance(record["task_id"], str) or not TASK_ID.fullmatch(record["task_id"]):
        problems.append("task_id must be a random task code")
    for name in ("created_at", "updated_at"):
        if not isinstance(record[name], str) or not _TIME.fullmatch(record[name]):
            problems.append(f"{name} must be an ISO 8601 time")
    if record["source"] not in HISTORY_SOURCES:
        problems.append("source must be one of " + ", ".join(HISTORY_SOURCES))
    if record["state"] not in {s.value for s in JobState} | {"DISCARDED"}:
        problems.append("state must be a job state or DISCARDED")
    if record["gate"] not in {g.value for g in GateState}:
        problems.append("gate must be a gate state")
    for name in HISTORY_COUNTS:
        value = record[name]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            problems.append(f"{name} must be a whole number")
    by_category = record["by_category"]
    if not isinstance(by_category, dict) or any(
            key not in CATEGORIES or isinstance(n, bool) or not isinstance(n, int) or n < 0
            for key, n in by_category.items()):
        problems.append("by_category must map categories to counts")
    formats = {f for fs in EXPORT_FORMATS.values() for f in fs}
    if record["last_format"] is not None and record["last_format"] not in formats:
        problems.append("last_format must be a download format")
    if not isinstance(record["approved"], bool):
        problems.append("approved must be true or false")
    if not isinstance(record["engine_version"], str) or not _VERSION.fullmatch(record["engine_version"]):
        problems.append("engine_version must be a version")
    return problems


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


RESTORED_FIELDS: frozenset[str] = frozenset({"day", "answers", "codes"})


def validate_restored_day(entry: dict) -> list[str]:
    """Problems with the count of one day (contract 0.17.0, D-64): how many AI answers had their names put
    back on this computer, and how many codes that were. A date and two numbers, so nothing of the answers
    can be stored in it."""
    if not isinstance(entry, dict) or set(entry) != RESTORED_FIELDS:
        return ["a day holds exactly: " + ", ".join(sorted(RESTORED_FIELDS))]
    problems = []
    try:
        if date.fromisoformat(entry["day"]).isoformat() != entry["day"]:
            raise ValueError
    except (TypeError, ValueError):
        problems.append("day must be a date")
    for name in ("answers", "codes"):
        value = entry[name]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            problems.append(f"{name} must be a whole number")
    return problems


# -- preferences --------------------------------------------------------------------------------
SAME_FORMAT = "same"
LANGUAGES: tuple[str, ...] = ("en", "zh-CN")
DENSITIES: tuple[str, ...] = ("standard", "compact")
DEFAULT_PREFERENCES: dict = {
    "language": "en",
    "density": "standard",
    "clipboard_warning": True,              # remind the physician that the clipboard is shared
    "history_retention_days": DEFAULT_HISTORY_RETENTION_DAYS,
    # "same": the type of the uploaded file (D-33), or one of EXPORT_FORMATS[source type]
    "default_formats": {source: SAME_FORMAT for source in EXPORT_FORMATS},
}


def validate_preferences(prefs: dict) -> dict:
    """A complete, valid preferences object from a partial one (missing keys take the default).
    Raises ValueError naming the first problem; never echoes a value."""
    if not isinstance(prefs, dict):
        raise ValueError("preferences must be an object")
    unknown = set(prefs) - set(DEFAULT_PREFERENCES)
    if unknown:
        raise ValueError("unknown preference: " + sorted(unknown)[0])
    out = {**DEFAULT_PREFERENCES, "default_formats": dict(DEFAULT_PREFERENCES["default_formats"])}
    for key, value in prefs.items():
        if key == "default_formats":
            if not isinstance(value, dict):
                raise ValueError("default_formats must be an object")
            for source, fmt in value.items():
                if source not in EXPORT_FORMATS or fmt not in (SAME_FORMAT, *EXPORT_FORMATS[source]):
                    raise ValueError("default_formats has a format that is not available for its file type")
                out["default_formats"][source] = fmt
        else:
            out[key] = value
    if out["language"] not in LANGUAGES:
        raise ValueError("language must be one of " + ", ".join(LANGUAGES))
    if out["density"] not in DENSITIES:
        raise ValueError("density must be one of " + ", ".join(DENSITIES))
    if not isinstance(out["clipboard_warning"], bool):
        raise ValueError("clipboard_warning must be true or false")
    days = out["history_retention_days"]
    low, high = HISTORY_RETENTION_DAYS
    if isinstance(days, bool) or not isinstance(days, int) or not low <= days <= high:
        raise ValueError(f"history_retention_days must be a whole number from {low} to {high}")
    return out


# -- Test lab -----------------------------------------------------------------------------------
TESTLAB_CORPORA: tuple[str, ...] = ("original", "holdout")
TESTLAB_NOTES = (4, 40)                  # inclusive range of notes per run
