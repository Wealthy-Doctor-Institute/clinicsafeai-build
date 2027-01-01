"""The clinic's server: one vault, one engine and everyone who is signed in (R1.3, SEC-8, D-62).

No HTTP here: `app.py` turns this into routes. It is set up once, by whoever holds the set-up code, which is
written beside the vault at the first start, in a folder only the server's own account and the computer's
administrators can open. The first person is a manager and adds the others.
"""

from __future__ import annotations

import contextlib
import hmac
import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from contracts import VaultError
from deid.vault import retention
from deid.vault.clinic import UNTIL_REMOVED, Account, ClinicVault, new_recovery, recovery_opens
from deid.vault.keys import KeyStore
from deid.vault.store import MAX_RETENTION_DAYS

from ..problems import Problem
from ..registry import Registry
from ..workspace import _write_atomic
from . import tls
from .network import own_address
from .accounts import RECOVERY, SETUP, Accounts, digest, new_code
from .service import ClinicService, DownloadNames, Shared
from .sessions import SessionLimits, Sessions

BACKUP_HOURS = 4                         # the day's copy is made anew when it is older than this
BIG_VAULT = 1 << 30                      # ... unless the vault is larger: everyone waits while it is copied
BACKUPS_KEPT = 7
BIG_KEPT = 2                             # of a vault larger than BIG_VAULT, or the copies fill the disk
BACKUP_DAYS = 14                         # and none older than this, so that no copy outlasts a deletion for long
ACTIVITY_LIMIT = 1000
_BACKUP = re.compile(r"vault-(\d{4}-\d{2}-\d{2})\.db")
# What happens on its own while a screen is open says nothing about what a person did.
_ROUTINE = {"health", "job_status", "view", "page_view", "session", "history", "preferences", "word_lists", "table_risk",
            "clinic_status", "accounts", "activity", "report", "job_checked", "access_denied"}


@dataclass(frozen=True)
class ServerFiles:
    """Where the server keeps what it writes. None in tests: nothing is written."""

    home: Path
    vault: Path

    @property
    def setup_code(self) -> Path:
        return self.home / "setup-code.txt"

    @property
    def backups(self) -> Path:
        return self.home / "backup"

    @property
    def audit(self) -> Path:
        return self.home / "audit" / "audit.jsonl"


def _days(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not UNTIL_REMOVED <= value <= MAX_RETENTION_DAYS:
        raise Problem("invalid_retention")
    return value


@dataclass
class ClinicServer:
    """Everything the routes of the server work with."""

    vault: ClinicVault
    key_store: KeyStore
    engine: object
    registry: Registry
    files: ServerFiles
    port: int
    engine_version: str
    hosts: list[str] = field(default_factory=lambda: ["localhost", "127.0.0.1"])
    models_verified: Callable[[], bool] = lambda: False
    limits: SessionLimits = SessionLimits()
    drive_encrypted: bool = False                                           # confirmed at the start (R1.6)
    find_hosts: Callable[[], list[str]] | None = None                       # asks again: an address can change or come late
    new_certificate: Callable[[tls.Identity], None] = lambda identity: None  # gives it to the running web server

    def __post_init__(self) -> None:
        self.accounts = Accounts(self.vault)
        self.shared = Shared(self.engine, self.vault, self.registry, threading.Lock(), DownloadNames(self.vault),
                             self.files.home, self.engine_version, self.models_verified, self.drive_encrypted)
        self.sessions = Sessions(self._service, self.limits)
        self.identity = self._identity()
        self._setting_up, self._copying = threading.Lock(), threading.Lock()
        self._keeper = ClinicService(self.shared, "server", "")               # opens no file: gives the engine the lists
        self._setup_digest = None if self.is_set_up else self._write_setup_code()
        self._write_connect()

    def _service(self, account_id: str) -> ClinicService:
        account = self.accounts.get(account_id)
        return ClinicService(self.shared, account_id, account.name if account else account_id)

    def _identity(self) -> tls.Identity:
        text = self.vault.setting_text("identity")
        identity = tls.Identity.from_text(text) if text else tls.new_identity(self.hosts)
        if not tls.current(identity, self.hosts):
            identity = tls.renewed(identity, self.hosts)
        self.vault.set_setting_text("identity", identity.text())
        return identity

    def look_at_hosts(self, quick: bool = False) -> None:
        """
        Keeps up with the names and addresses of this computer and with the days of the certificate. A new
        certificate comes from the same authority: nobody has to connect again.

        Args:
            quick (bool): Only when the computer uses another address than the one given to others: asking for its names can
                take a slow name server half a minute.
        """
        if quick and (self.find_hosts is None or own_address() in (None, self.number())):
            return
        hosts = self.find_hosts() if self.find_hosts is not None else self.hosts
        known = hosts == self.hosts
        self.hosts = hosts
        if not tls.current(self.identity, hosts):
            self.identity = self._identity()
            self.new_certificate(self.identity)
        elif known:
            return
        self._write_connect()

    def number(self) -> str | None:
        """The address an invitation carries beside the name: the first number (app/ui/src/invitation.ts `addressLine`)."""
        return next((h for h in self.hosts if re.fullmatch(r"[\d.]+", h) and h != "127.0.0.1"), None)

    # -- set-up ---------------------------------------------------------------------------------------
    @property
    def is_set_up(self) -> bool:
        return self.vault.setting_text("set_up") is not None

    @property
    def name(self) -> str:
        return self.vault.setting_text("name") or ""

    def _write_setup_code(self) -> str:
        """The set-up code stays the same until it is used: it was shown once, when the server was installed. What is
        in the file counts only when this server wrote it."""
        kept = self.vault.setting_text("setup_code")
        try:
            if kept and hmac.compare_digest(kept, digest(self.files.setup_code.read_text(encoding="utf-8"))):
                return kept
        except (OSError, UnicodeDecodeError):
            pass
        code = new_code()
        self.files.home.mkdir(parents=True, exist_ok=True)
        with open(os.open(self.files.setup_code, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
            out.write(code + "\n")
        self.vault.set_setting_text("setup_code", digest(code))
        return digest(code)

    def _write_connect(self) -> None:
        """How to reach this server, for the program that installs it: nothing secret (app/launcher/clinic_server.py)."""
        about = self.status()
        _write_atomic(self.files.home / "connect.json", {k: about[k] for k in ("addresses", "port", "check_code")})

    def set_up(self, code, clinic, name, login, password, days) -> tuple[str, str]:
        """
        The first manager. Nothing counts as set up until the authenticator's first code is right (`finish`).

        Args:
            code (str): The set-up code.
            clinic (str): The clinic's name, shown at sign-in.
            name (str): The manager's name.
            login (str): The manager's login.
            password (str): The manager's password.
            days (int): How long records are kept (D-8: the clinic chooses).

        Returns:
            tuple[str, str]: The enrolment and the authenticator secret, as `Accounts.begin`.

        Raises:
            Problem: clinic_set_up, setup_refused, sign_in_wait, or what is wrong with a field.
        """
        with self._setting_up:
            return self._first_manager(code, clinic, name, login, password, days)

    def _first_manager(self, code, clinic, name, login, password, days) -> tuple[str, str]:
        if self.is_set_up:
            raise Problem("clinic_set_up")
        self.accounts.allowed(SETUP)
        if not hmac.compare_digest(self._setup_digest or "", digest(code)):
            raise self.accounts.wrong(SETUP, "setup_refused")
        self.accounts.right(SETUP)
        clinic = " ".join(clinic.split()) if isinstance(clinic, str) else ""
        if not 1 <= len(clinic) <= 80:
            raise Problem("invalid_account")
        days = _days(days)
        for account in self.accounts.all():                # a set-up that was left half done starts again
            self.vault.remove_account(account.account_id)
        account, start_code = self.accounts.add(login, name, ["check", "restore", "manage"])
        try:
            enrolment = self.accounts.begin(account.login, start_code, password)
        except Problem:
            self.vault.remove_account(account.account_id)
            raise
        self.vault.set_setting_text("name", clinic)
        self.vault.set_retention_days(days)
        return enrolment

    def finish(self, enrolment, code) -> tuple[Account, str | None]:
        """Ends a first sign-in. Returns the account and, when this set the server up, its recovery passphrase."""
        with self._setting_up:
            account = self.accounts.finish(enrolment, code)
            if self.is_set_up:
                return account, None
            passphrase = self.new_recovery()
            self.vault.set_setting_text("set_up", datetime.now(timezone.utc).isoformat(timespec="seconds"))
            self.vault.set_setting_text("setup_code", None)
            self._setup_digest = None
            self.files.setup_code.unlink(missing_ok=True)
            with contextlib.suppress(Exception):           # the passphrase has to be shown, whatever the disk says: the
                self.back_up()                             # day's upkeep tries again, and Settings shows the last copy
            return account, passphrase

    def new_recovery(self) -> str:
        """A new recovery passphrase, for the vault and for every copy the server keeps."""
        with self._copying:
            return new_recovery(self.files.vault, self.key_store, self._backup_files())

    def recover(self, passphrase, login) -> str:
        """
        A manager who cannot sign in, with nobody else to ask: the recovery passphrase gives a new first
        sign-in code.

        Raises:
            Problem: recovery_failed whatever was wrong; sign_in_wait after five in a row.
        """
        with self.accounts.one_at_a_time:
            self.accounts.allowed(RECOVERY)
            account = self.vault.account_by_login(" ".join(str(login).split()).lower())
            right = recovery_opens(self.files.vault, self.key_store, passphrase if isinstance(passphrase, str) else "")
            if not right or account is None or not account.active or "manage" not in account.roles:
                raise self.accounts.wrong(RECOVERY, "recovery_failed")
            self.accounts.right(RECOVERY)
            code = self.accounts.reset(account.account_id)[1]
        self.sessions.close_account(account.account_id)
        return code

    # -- managing -----------------------------------------------------------------------------------------
    def status(self) -> dict:
        """What a manager sees of the server; no patient data."""
        return {"name": self.name, "addresses": [h for h in self.hosts if h not in ("localhost", "127.0.0.1")],
                "port": self.port, "check_code": tls.check_code(self.identity.authority),
                "retention_days": self.vault.retention_days, "engine_version": self.engine_version,
                "signed_in": self.sessions.count(), "last_backup": self.last_backup(),
                "models_failed": getattr(self.engine, "failure", None) is not None}

    def people(self) -> dict[str, str]:
        """Everyone's name by account id, also of people who were removed: the log and the shared files name them."""
        return {**{a.account_id: a.name for a in self.accounts.all()}, **self.vault.former_accounts()}

    def set_retention(self, days) -> None:
        self.vault.set_retention_days(_days(days))

    def delete_patient(self, token) -> dict[str, int]:
        """Deletes a patient here and in the server's own copies: they are made anew, without the patient (R7.4).
        Copies the clinic keeps elsewhere are the clinic's to replace (docs/install/SERVER.md)."""
        token = token if isinstance(token, str) else ""
        try:
            # In one's turn, so that no decision is being worked out meanwhile. Files of the patient that a colleague
            # has open are discarded: the next decision or download would write the patient back.
            with self.shared.turn, self.vault.batch():
                self.sessions.close_documents(self.vault.documents_of(token))
                removed = self.vault.delete_patient(token)
                if any(removed.values()):
                    self.vault.set_setting_text("copies_due", "yes")             # until a copy without the patient is made
        except ValueError:
            raise Problem.from_vault(VaultError("invalid_token")) from None
        if any(removed.values()):
            self._keeper.reload_lists()
            with contextlib.suppress(Exception):            # the patient is deleted: a full disk does not unsay it. The
                self.back_up()                              # copies are made anew by the upkeep, until it works
        return removed

    # -- upkeep ---------------------------------------------------------------------------------------------
    def keep_up(self) -> dict | None:
        """The day's upkeep: retention, a copy of the vault, the certificate. Returns the counts of a purge."""
        self.look_at_hosts()
        removed = retention.purge_if_due(self.vault)
        if removed is not None:                  # also when only a remembered word went, which is not counted
            self._keeper.reload_lists()
        if self.is_set_up:                       # before that there is nothing to copy, and no passphrase that opens it
            self.back_up()
        return removed

    def last_backup(self) -> str | None:
        days = [m.group(1) for p in self._backup_files() if (m := _BACKUP.fullmatch(p.name))]
        return max(days, default=None)

    def _backup_files(self) -> list[Path]:
        folder = self.files.backups
        return sorted(p for p in folder.iterdir() if _BACKUP.fullmatch(p.name)) if folder.is_dir() else []

    def back_up(self, again: bool = False) -> Path | None:
        """
        One encrypted copy a day, the newest seven kept (two of a large vault) and none for longer than two weeks. It opens with the recovery passphrase on any computer.

        Args:
            again (bool): Make today's copy anew and keep no older one, after a patient was deleted.

        Returns:
            Path | None: The copy, or None when today's is new enough.
        """
        with self._copying:
            due = self.vault.setting_text("copies_due") is not None
            copy = self._copy(self.files.backups / f"vault-{date.today().isoformat()}.db", again or due)
            if due:
                self.vault.set_setting_text("copies_due", None)
            return copy

    def _copy(self, target: Path, again: bool) -> Path | None:
        if not again and target.exists() and (time.time() - target.stat().st_mtime < BACKUP_HOURS * 3600
                                              or self.files.vault.stat().st_size > BIG_VAULT):
            return None
        self.files.backups.mkdir(parents=True, exist_ok=True)
        waiting = target.with_suffix(".tmp")
        waiting.unlink(missing_ok=True)
        self.vault.copy_to(waiting)
        waiting.replace(target)
        record = self.files.vault.with_name(self.files.vault.name + ".recovery")
        if record.is_file():
            shutil.copyfile(record, target.with_name(target.name + ".recovery"))
        # A vault set aside when a copy was put back (app/launcher/clinic_server.py) goes the same way.
        for aside in self.files.home.glob("vault-before-*"):
            if again or time.time() - aside.stat().st_mtime > BACKUPS_KEPT * 86_400:
                aside.unlink(missing_ok=True)
        # Today's stays whatever is there. One with a later date was made while the clock was ahead, or the clock is behind
        # now: it goes once the copies of two days show that this date goes on.
        most = BIG_KEPT if self.files.vault.stat().st_size > BIG_VAULT else BACKUPS_KEPT
        copies, oldest = self._backup_files(), f"vault-{date.today() - timedelta(days=BACKUP_DAYS)}.db"
        kept = [c for c in copies if oldest <= c.name <= target.name][-most:]
        kept += [c for c in copies if c.name > target.name] if len(kept) == 1 else []
        for old in [c for c in copies if c not in ([target] if again else kept)]:
            old.unlink(missing_ok=True)
            old.with_name(old.name + ".recovery").unlink(missing_ok=True)
        return target

    # -- the activity log ---------------------------------------------------------------------------------------
    def activity(self, account_id: str | None = None, limit: int = ACTIVITY_LIMIT) -> list[dict]:
        """
        Who did what, newest first, from the audit file: no patient data is in it (SEC-3).

        Args:
            account_id (str | None): Only what this person did, or what was done to the account.
            limit (int): At most so many.

        Returns:
            list[dict]: ts, event, outcome, user_id and, where it applies, account, shared_id, file_type, documents.
        """
        kept = ("ts", "event", "outcome", "user_id", "reason", "account", "shared_id", "file_type", "documents")
        out: list[dict] = []
        for path in [self.files.audit, *(self.files.audit.with_name(f"{self.files.audit.name}.{n}") for n in range(1, 100))]:
            if not path.is_file() or len(out) >= limit:
                break
            for line in reversed(path.read_text(encoding="utf-8").splitlines()):
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                begun = event.get("event") == "first_sign_in" and event.get("user_id") == "unknown" and event.get("outcome") == "ok"
                if begun or event.get("event") in _ROUTINE or (account_id and account_id not in (event.get("user_id"), event.get("account"))):
                    continue
                out.append({k: event[k] for k in kept if k in event})
                if len(out) >= limit:
                    break
        return out

    def close(self) -> None:
        self.sessions.close_all()
        self.vault.close()


