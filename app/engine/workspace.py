"""Task history and workstation preferences (contract 0.4.0, contracts/workspace.py; D-35).

History holds facts about each task and never its content: a random task code, times, the source
type, the state, counts by category and versions (invariant 3). Every record is checked against
the contract before it is written, so a field that could carry text is refused, not stored. The
link from a job to its task code is kept in memory only. Beside the tasks it counts, for each day, how
many AI answers had their names put back (contract 0.17.0, D-64): a date and two numbers. Records and
counts older than the chosen number of days are removed when the history is read or written.

Both files live next to the vault (CLINICSAFEAI_HOME or the per-user folder) and are written
atomically (a temporary file in the same folder, then a rename). With no folder (tests), both stay
in memory.
"""

from __future__ import annotations

import json
import os
import secrets
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from contracts import (
    DEFAULT_PREFERENCES, EXPORT_RESCAN_REASON, HISTORY_SOURCES, validate_history_record, validate_preferences,
    validate_restored_day,
)
from contracts.workspace import parse_time

PATIENCE_SECONDS = 1.0
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"        # Crockford base32, as contracts.TASK_ID
# The words the History screen shows for each type, so a search for "Word" finds Word files (QA-032).
_SOURCE_WORDS = {"txt": "text", "csv": "csv", "docx": "word", "pdf": "pdf", "xlsx": "excel", "json": "json",
                 "image": "picture", "paste": "pasted text"}
_RESIDUAL_REASONS = ("verifier", "final_check", "download_check", EXPORT_RESCAN_REASON)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_task_id() -> str:
    return "T-" + "".join(secrets.choice(_ALPHABET) for _ in range(8))


def _put(tmp: str, path: Path) -> None:
    """Windows replaces no file that another program, a virus scanner say, has open: it lets go a moment later."""
    until = time.monotonic() + PATIENCE_SECONDS
    while True:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.05)


def _write_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, separators=(",", ":"), sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())                    # or a power cut can leave the new name with an empty file
        _put(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def counts(result) -> dict:
    """History counts of a contracts.DocumentResult: no offsets, no values, no tokens."""
    by_category: dict[str, int] = {}
    status = {"review": 0, "kept_by_user": 0, "removed_by_user": 0, "added_by_user": 0}
    for f in result.findings:
        by_category[f.category] = by_category.get(f.category, 0) + 1
        if f.status in status:
            status[f.status] += 1
    reasons = result.gate_reasons or {}
    return {"entities": len(result.findings), "by_category": by_category, "review_open": status["review"],
            "kept": status["kept_by_user"], "removed": status["removed_by_user"], "added": status["added_by_user"],
            "residual": sum(int(reasons.get(key, 0)) for key in _RESIDUAL_REASONS), "gate": result.gate}


class HistoryStore:
    def __init__(self, path: Path | None = None, retention_days=lambda: DEFAULT_PREFERENCES["history_retention_days"]):
        self.path = path
        self.retention_days = retention_days
        self._lock = threading.Lock()
        self._records: dict[str, dict] = {}
        self._restored: dict[str, dict] = {}            # day -> its count
        self._tasks: dict[str, str] = {}                # job id -> task code, memory only
        self._audit_day, self._audit_count = "", 0
        self._saved = True                               # whether the file holds every record of this copy
        self._catch_up()

    # -- persistence ---------------------------------------------------------------------------
    def _read(self) -> tuple[dict[str, dict], dict[str, dict]] | None:
        """The records and the counts in the file, or None when there is none that can be read."""
        if self.path is None:
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None                                  # an unreadable history is started afresh
        data = data if isinstance(data, dict) else {}
        records, restored = ([*part] if isinstance(part, list) else [] for part in (data.get("records"), data.get("restored")))
        return ({r["task_id"]: r for r in records if isinstance(r, dict) and not validate_history_record(r)},
                {d["day"]: d for d in restored if not validate_restored_day(d)})

    def _catch_up(self) -> None:
        """Before every change and every reading: what the file holds now. Another running copy of the
        app writes the same file, and each used to overwrite the other's entries (D-56). While this
        copy could not save (a full disk), its own records stand."""
        if self._saved:
            found = self._read()
            if found is not None:
                self._records, self._restored = found

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            _write_atomic(self.path, {"version": 1, "records": list(self._records.values()),
                                      "restored": list(self._restored.values())})
            self._saved = True
        except OSError:                                  # a full or read-only disk: kept in memory, work goes on
            self._saved = False

    def _purge(self) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=int(self.retention_days()))
        for task_id in [t for t, r in self._records.items() if parse_time(r["updated_at"]) < cutoff]:
            del self._records[task_id]
        first = cutoff.astimezone().date().isoformat()                 # the days are this computer's
        self._restored = {day: count for day, count in self._restored.items() if day >= first}

    # -- updates from the engine service ---------------------------------------------------------
    def start(self, job_id: str, source: str, result, engine_version: str, state: str) -> str:
        if source not in HISTORY_SOURCES:
            raise ValueError("unknown history source")
        now = _now()
        record = {"task_id": new_task_id(), "created_at": now, "updated_at": now, "source": source, "state": state,
                  "downloads": 0, "last_format": None, "approved": False, "engine_version": engine_version,
                  **counts(result)}
        self._store(record)
        with self._lock:
            self._tasks[job_id] = record["task_id"]
        return record["task_id"]

    def update(self, job_id: str, result=None, state: str | None = None, download: str | None = None,
               approved: bool | None = None) -> None:
        with self._lock:
            task_id = self._tasks.get(job_id)
            record = dict(self._records.get(task_id, {})) if task_id else None
        if not record:
            return
        if result is not None:
            record.update(counts(result))
        if state is not None:
            record["state"] = state
        if download is not None:
            record["downloads"] += 1
            record["last_format"] = download
        if approved is not None:
            record["approved"] = approved
        record["updated_at"] = _now()
        self._store(record)

    def discard(self, job_id: str, state: str) -> None:
        """The physician closed or discarded the file: the record stays, its state says so."""
        if state not in ("EXPORTED",):
            self.update(job_id, state="DISCARDED")
        with self._lock:
            self._tasks.pop(job_id, None)

    def count_restored(self, codes: int) -> None:
        """One more AI answer with names put back today. An answer without a code of this computer is none."""
        if codes < 1:
            return
        today = date.today().isoformat()
        with self._lock:
            self._catch_up()
            before = self._restored.get(today, {"answers": 0, "codes": 0})
            self._restored[today] = {"day": today, "answers": before["answers"] + 1, "codes": before["codes"] + codes}
            self._purge()
            self._save()

    def task_of(self, job_id: str) -> str | None:
        with self._lock:
            return self._tasks.get(job_id)

    def _store(self, record: dict) -> None:
        problems = validate_history_record(record)
        if problems:                                     # never store a record the contract refuses
            raise ValueError("history record refused: " + problems[0].split(":")[0])
        with self._lock:
            self._catch_up()
            self._records[record["task_id"]] = record
            self._purge()
            self._save()

    # -- reading -----------------------------------------------------------------------------------
    def list(self, state: str | None = None, query: str | None = None) -> list[dict]:
        with self._lock:
            self._catch_up()
            self._purge()
            items = sorted(self._records.values(), key=lambda r: r["created_at"], reverse=True)
        if state:
            items = [r for r in items if r["state"] == state]
        if query:
            q = query.strip().upper()
            items = [r for r in items if q in r["task_id"] or q.lower() in r["source"]
                     or q.lower() in _SOURCE_WORDS.get(r["source"], "")]
        return [dict(r) for r in items]

    def restored(self) -> list[dict]:
        """The counts of `count_restored`, oldest day first."""
        with self._lock:
            self._catch_up()
            self._purge()
            return [dict(self._restored[day]) for day in sorted(self._restored)]

    def get(self, task_id: str) -> dict | None:
        with self._lock:
            record = self._records.get(task_id)
            return dict(record) if record else None

    def clear(self) -> int:
        with self._lock:
            self._catch_up()
            n = len(self._records)
            self._records.clear()
            self._restored.clear()
            self._save()
            return n

    def next_audit_name(self) -> str:
        today = date.today().isoformat()
        with self._lock:
            if today != self._audit_day:
                self._audit_day, self._audit_count = today, 0
            if self._audit_count >= 9999:
                raise ValueError("no audit report numbers left today")
            self._audit_count += 1
            return f"audit_{today}_{self._audit_count:04d}.json"


class PreferencesStore:
    def __init__(self, path: Path | None = None):
        self.path = path
        self._lock = threading.Lock()
        self._prefs = validate_preferences({})
        if path is not None and path.is_file():
            try:
                self._prefs = validate_preferences(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass                                     # unreadable or invalid: the defaults

    def get(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._prefs))

    def update(self, changes: dict) -> dict:
        with self._lock:
            merged = {**self._prefs, **changes}
            if isinstance(changes.get("default_formats"), dict):
                merged["default_formats"] = {**self._prefs["default_formats"], **changes["default_formats"]}
            prefs = validate_preferences(merged)         # ValueError: nothing changes
            if self.path is not None:
                _write_atomic(self.path, prefs)
            self._prefs = prefs
            return json.loads(json.dumps(prefs))
