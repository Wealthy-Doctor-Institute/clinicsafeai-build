"""One person's files on the clinic's server (R1.3, SEC-6, D-62).

The same service as the desktop app (app/engine/service.py), once for each sign-in: its jobs, history and
settings belong to that person alone. The engine, the vault and the turn at the engine are shared, so a
patient has one code for the whole clinic. An approved download is also kept for everyone (Shared files).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

from contracts import DocumentResult, VaultState
from deid.vault.clinic import ClinicVault

from ..problems import Problem
from ..registry import Registry
from ..service import EngineService
from ..workspace import HistoryStore, PreferencesStore

MAX_NAMES_A_DAY = 9999
# What a word list may show to people who may not see names: the clinic's own people and places. Every other type is
# somebody's name, number or address.
CLINICS_OWN = ("DOCTOR", "HOSPITAL", "ORGANIZATION")


class DownloadNames:
    """The neutral download names of the whole clinic: two people never get the same one on a day."""

    def __init__(self, vault: ClinicVault) -> None:
        self._vault, self._lock = vault, threading.Lock()
        self._day, self._last = "", 0

    def next(self, extension: str) -> str:
        """`deidentified_YYYY-MM-DD_NNNN.<ext>` (R5.3). Raises ValueError when the day's numbers are used up."""
        today = date.today().isoformat()
        with self._lock:
            if today != self._day:
                self._day, self._last = today, self._vault.shared_names_on(today)
            if self._last >= MAX_NAMES_A_DAY:
                raise ValueError("no download numbers left today")
            self._last += 1
            return f"deidentified_{today}_{self._last:04d}.{extension}"


@dataclass(frozen=True)
class Shared:
    """What every sign-in works with together."""

    engine: object
    vault: ClinicVault
    registry: Registry
    turn: threading.Lock                         # one engine call at a time; a long check lets others in between
    names: DownloadNames
    home: Path | None                            # history and settings of each person; None keeps them in memory
    engine_version: str
    models_verified: Callable[[], bool] = lambda: False
    drive_encrypted: bool = False                # confirmed when the server started (R1.6)


class _SignedIn:
    """The vault as a signed-in person sees it: open while the sign-in is, with a role in place of a PIN."""

    def __init__(self, vault: ClinicVault) -> None:
        self._vault, self.open = vault, True

    def state(self) -> VaultState:
        return VaultState.UNLOCKED if self.open else VaultState.LOCKED

    def retention_days(self) -> int | None:
        return self._vault.retention_days if self.open else None


class ClinicService(EngineService):
    """The files of one sign-in."""

    clears_lists = False                         # the engine and the clinic's lists serve the others still signed in
    one_reviewer = False
    sees_names = False                           # the role `restore`, asked at each call (app.py `guarded`)

    def __init__(self, shared: Shared, account_id: str, name: str) -> None:
        folder = shared.home / "people" / account_id if shared.home is not None else None
        preferences = PreferencesStore(folder / "preferences.json" if folder else None)
        history = HistoryStore(folder / "history.json" if folder else None,
                               retention_days=lambda: preferences.get()["history_retention_days"])
        access = _SignedIn(shared.vault)
        super().__init__(shared.engine, shared.vault, shared.registry, token="", models_verified=shared.models_verified,
                         engine_version=shared.engine_version, vault_access=access, history=history,
                         preferences=preferences, turn=shared.turn, user_id=account_id, reviewer=name,
                         drive_encrypted=shared.drive_encrypted)
        self._shared = shared
        self.jobs.next_export_name = shared.names.next

    def close(self) -> None:
        """The person signed out: every file that was open is discarded, a check on its way stops."""
        with self._admission:
            self.access.open = False
            self._close_files()

    @staticmethod
    def _models_not_loaded() -> Problem:
        return Problem("models_not_loaded")

    def _hidden(self, entry: dict) -> bool:
        """Names in the word lists are for people who may see names. A "keep" entry of a review has no type: only
        ordinary words are remembered that way (deid/remember.py)."""
        return not self.sees_names and entry.get("category") is not None and entry["category"] not in CLINICS_OWN

    def reload_lists(self) -> None:
        """Gives the shared engine the lists as they are in the vault now."""
        self._load_word_lists(again=True)

    # -- a role takes the place of the PIN (app.py asks for it before the call) --------------------------
    def _check_pin(self, pin) -> None:
        return None

    # -- shared files ----------------------------------------------------------------------------------------
    def export(self, job_id: str, fmt: str, header: bool, log: dict) -> tuple[bytes, str, str]:
        """The download, kept for the clinic as it is saved. One that is stopped sends the file back to review: what was
        shared of it in another type holds the same text and no longer stands (R5.4)."""
        try:
            data, name, media_type = super().export(job_id, fmt, header, log)
        except Problem as problem:
            if problem.code == "export_blocked":
                self.vault.unshare_document(job_id)
            raise
        with self.vault.batch():                 # a patient is deleted before this, or together with what it shares
            job = self._job(job_id)
            self.vault.share(job_id, name, fmt, job.source_type, data, _taken_out(job.result), self.user_id,
                             original=(job.kind or fmt, job.source))
        return data, name, media_type

    def withdraw_approval(self, job_id: str, log: dict) -> dict:
        """The file is changed again: what was shared of it no longer stands."""
        out = super().withdraw_approval(job_id, log)
        self.vault.unshare_document(job_id)
        return out

    def shared_list(self, query: str, names: bool, log: dict) -> tuple[list, int]:
        """
        The clinic's shared files, newest first.

        Args:
            query (str): Words to find.
            names (bool): Whether this person may see patients' names.
            log (dict): The call's audit fields.

        Returns:
            tuple[list[SharedFile], int]: Without their bytes, and how many there are in all.
        """
        self._require_unlocked()
        files, total = self.vault.shared_files(names, query)
        log["documents"] = len(files)
        return files, total

    def shared_file(self, file_id: str, names: bool, log: dict) -> tuple[bytes, str, str, int, int]:
        """
        One shared file, as it was saved or with the real names back in it.

        Args:
            file_id (str): The file.
            names (bool): With real names.
            log (dict): The call's audit fields.

        Returns:
            tuple[bytes, str, str, int, int]: Bytes, name, media type, codes replaced, codes not known.

        Raises:
            Problem: shared_not_found, or what Restore names refuses.
        """
        from ..service import MEDIA_TYPES

        self._require_unlocked()
        found = self.vault.shared_file(file_id)
        if found is None:
            raise Problem("shared_not_found")
        file, data = found
        log.update(file_type=file.source_type, shared_id=file.file_id)
        if not names:
            return data, file.name, MEDIA_TYPES[file.kind], 0, 0
        return self.restore_file(file.name, data, None, log)

    def shared_original(self, file_id: str, log: dict) -> tuple[bytes, str, str]:
        """The file as it was before names were taken out: bytes, neutral name, media type. Raises shared_not_found."""
        from ..service import MEDIA_TYPES

        self._require_unlocked()
        found = self.vault.shared_original(file_id)
        if found is None:
            raise Problem("shared_not_found")
        name, kind, data = found
        log["shared_id"] = file_id
        return data, f"{name.rsplit('.', 1)[0].replace('deidentified_', 'original_')}.{kind}", MEDIA_TYPES[kind]

    def unshare(self, file_id: str, manages: bool, log: dict) -> None:
        """Takes a shared file away: who made it, or a manager. Raises shared_not_found or not_allowed."""
        found = self.vault.shared_file(file_id)
        if found is None:
            raise Problem("shared_not_found")
        log["shared_id"] = file_id
        if found[0].made_by != self.user_id and not manages:
            raise Problem("not_allowed")
        self.vault.unshare(file_id)


def _taken_out(result: DocumentResult) -> int:
    return sum(f.status not in ("kept_by_user", "review") for f in result.findings)
