"""Desktop vault access: contract 0.2.0 `VaultAccess` and `TokenVault` in one object (R7.3-R7.5, spec 9.4).

One encrypted vault per user. It starts locked; the PIN opens it for issuing tokens, and is asked
again before Restore names or per-patient deletion. Every refusal is a `contracts.VaultError` with
a stable code. Nothing here returns, logs or raises with a PIN, a passphrase or a stored value;
`setup()` returns the recovery passphrase once, and nothing keeps it.

A vault file can be on this computer while the way into it is not (D-52, contract 0.11.0): a new
computer or profile, key-store entries that are missing or could not be read, a key that belongs
to another vault, a file written by another version of the app, a key store that does not answer.
Each has its own code, and none is answered as "not set up": `recovery_needed`,
`vault_other_version`, `key_store_unavailable`.
"""

from __future__ import annotations

import math
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from contracts import VaultError, VaultState

from . import retention
from .keys import KeyStore, KeyStoreUnavailable, PinLocked, RecoveryFailed, VaultKeys, VaultLocked
from .store import (
    MAX_RETENTION_DAYS, SqlCipherVault, VaultKeyError, VaultOutOfReach, VaultVersionError, create_vault, open_vault,
    recover_vault,
)
from .tokens import TOKEN_RE

PIN_MIN, PIN_MAX = 6, 64          # contract 0.2.0 Pin (openapi.yaml)


def _check_new_pin(pin) -> None:
    if not isinstance(pin, str) or not PIN_MIN <= len(pin) <= PIN_MAX:
        raise VaultError("invalid_pin")


def _check_days(days) -> None:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_RETENTION_DAYS:
        raise VaultError("invalid_retention")


def _wait(until: datetime) -> int:
    return max(1, math.ceil((until - datetime.now(timezone.utc)).total_seconds()))


def _locked(exc: PinLocked, code: str = "pin_locked") -> VaultError:
    return VaultError(code, retry_after_seconds=_wait(exc.until))


@contextmanager
def _key_store():
    """A key store that does not answer is a refusal with its own code (D-52); before, it reached
    the screen as an internal error worded for a file check. A vault file another program holds (a
    backup, a scan for viruses) is answered alike: nothing was changed, try once more. A full disk
    goes on as it is: the service says so."""
    try:
        yield
    except KeyStoreUnavailable:
        raise VaultError("key_store_unavailable") from None
    except VaultOutOfReach as exc:
        if exc.disk_full:
            raise
        raise VaultError("key_store_unavailable") from None


class DesktopVault:
    """The vault file at `path`, its key and PIN in `key_store` (the OS key store in the app)."""

    def __init__(self, path, key_store: KeyStore) -> None:
        self._path = Path(path)
        self._store = key_store
        self._keys = VaultKeys(key_store)
        self._db: SqlCipherVault | None = None
        self._lock = threading.RLock()

    def __repr__(self) -> str:
        return f"DesktopVault(state={self.state().value})"

    @property
    def _recovery(self) -> Path:
        return self._path.with_name(self._path.name + ".recovery")

    def _exists(self) -> bool:
        return self._path.exists()

    def _open_db(self) -> SqlCipherVault:
        if self._db is not None:
            return self._db
        raise VaultError("vault_locked" if self._exists() else "vault_not_set_up")

    def _sync(self, older: bool = False) -> None:
        """Read the key store again before acting on it: another running copy of the app may have
        changed the PIN or the key (the macOS store keeps its entries in memory). With `older`, it
        also looks once more for the entries an earlier version kept (`MacKeychainStore.refresh`)."""
        refresh = getattr(self._store, "refresh", None)
        if callable(refresh):
            refresh(older=older)

    # -- VaultAccess ---------------------------------------------------------------------------
    def state(self) -> VaultState:
        if self._db is not None:
            return VaultState.UNLOCKED
        return VaultState.LOCKED if self._exists() else VaultState.NOT_SET_UP

    def setup(self, pin: str, retention_days: int) -> str:
        with self._lock, _key_store():
            if self._exists():
                raise VaultError("vault_exists")
            _check_new_pin(pin)
            _check_days(retention_days)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._sync()
            self._keys.vault_key()               # a key store that does not answer stops here, with nothing removed
            # A key, a PIN, counts of wrong tries or a recovery record without a vault file belong to
            # a vault that was deleted: nothing they open is left, so they are cleared rather than
            # blocking a fresh setup or carrying over to it. (D-52 for the record and the counts: the
            # set-up screen showed and set-up answered "already set up".)
            self._recovery.unlink(missing_ok=True)
            for suffix in ("-journal", "-wal", "-shm"):      # left by a crash beside a file since deleted:
                self._path.with_name(self._path.name + suffix).unlink(missing_ok=True)   # never played into a new one
            self._keys.forget()
            self._db, passphrase = create_vault(self._path, self._store, pin, retention_days)
            return passphrase

    def unlock(self, pin: str) -> None:
        with self._lock, _key_store():
            if not self._exists():
                raise VaultError("vault_not_set_up")
            # Read the key store again; if it holds no vault key, an earlier version's entries are
            # looked for once more (macOS): the Mac's window comes back and can be answered this time.
            self._sync(older=True)
            try:
                db = open_vault(self._path, self._store, pin if isinstance(pin, str) else "")
            except PinLocked as exc:
                raise _locked(exc) from None
            except VaultLocked:                  # this computer profile holds no key: recovery first
                raise VaultError("recovery_needed") from None
            except VaultVersionError:            # the key is right; the file is another version's
                raise VaultError("vault_other_version") from None
            except VaultKeyError:                # the key here is another vault's: recovery puts this one's back
                raise VaultError("recovery_needed") from None
            if db is None:
                raise VaultError("wrong_pin")
            if self._db is not None:
                db.close()
            else:
                self._db = db
            retention.purge_if_due(self._db)

    def lock(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def check_pin(self, pin: str) -> None:
        with self._lock, _key_store():
            if not self._exists():
                raise VaultError("vault_not_set_up")
            self._sync()
            try:
                ok = self._keys.check_pin(pin if isinstance(pin, str) else "")
            except PinLocked as exc:
                raise _locked(exc) from None
            except VaultLocked:
                raise VaultError("recovery_needed") from None
            if not ok:
                raise VaultError("wrong_pin")

    def change_pin(self, current_pin: str, new_pin: str) -> None:
        with self._lock, _key_store():
            _check_new_pin(new_pin)
            self.check_pin(current_pin)
            self._keys.set_pin(new_pin)

    def pin_wait_seconds(self) -> int | None:
        """How long until a PIN can be tried again, while the wait after five wrong PINs runs
        (contract 0.6.0); None otherwise. Lets the lock screen show the wait before a PIN is typed.
        Part of the status, so it never raises: a key store that does not answer gives None."""
        with self._lock:
            try:
                until = self._keys.pin_locked_until() if self._exists() else None
            except KeyStoreUnavailable:
                return None
            return _wait(until) if until is not None else None

    def recovery_needed(self) -> bool:
        """True while the vault is locked and this computer holds no key or PIN for it (contract
        0.11.0, D-52): a new computer or profile, or key-store entries that are missing or could not
        be read. The lock screen then offers the recovery passphrase first, because no PIN can open
        the vault. Part of the status: it never raises, and never looks again for an earlier
        version's entries (Unlock does), so no system window opens because the status was read."""
        with self._lock:
            if self._db is not None or not self._exists():
                return False
            try:
                return not self._keys.complete()
            except KeyStoreUnavailable:
                return False

    def recover(self, recovery_passphrase: str, new_pin: str) -> None:
        with self._lock, _key_store():
            _check_new_pin(new_pin)
            if not self._exists() or not isinstance(recovery_passphrase, str):
                raise VaultError("recovery_failed")
            self._sync()
            try:
                self._keys.recovery_allowed()
            except PinLocked as exc:
                raise _locked(exc, "recovery_locked") from None
            try:
                db = recover_vault(self._path, self._store, recovery_passphrase, new_pin)
            except VaultVersionError:            # the passphrase was right: not counted as a wrong one
                raise VaultError("vault_other_version") from None
            except (RecoveryFailed, VaultKeyError):
                # Wrong passphrases are counted like wrong PINs: the fifth in a row starts the wait.
                try:
                    self._keys.recovery_failed()
                except PinLocked as exc:
                    raise _locked(exc, "recovery_locked") from None
                raise VaultError("recovery_failed") from None
            self._keys.recovery_succeeded()
            self.lock()
            self._db = db

    def retention_days(self) -> int | None:
        with self._lock:
            return self._db.retention_days if self._db is not None else None

    def set_retention_days(self, days: int) -> None:
        with self._lock:
            db = self._open_db()
            _check_days(days)
            db.set_retention_days(days)

    def word_lists(self) -> dict:
        """The clinic's word lists (contract 0.9.0, D-47); the vault must be unlocked."""
        with self._lock:
            return self._open_db().word_lists()

    def set_word_lists(self, lists: dict) -> None:
        with self._lock:
            self._open_db().set_word_lists(lists)

    def joined_in(self, doc_id: str) -> int:
        """Names of a document matched to a person an earlier one named (contract 0.13.0, D-54)."""
        with self._lock:
            return self._open_db().joined_in(doc_id)

    def remember(self, text: str, category: str | None, action: str, doc_id: str) -> None:
        """A review decision remembered for later files (contract 0.12.0, D-53); unlocked only."""
        with self._lock:
            self._open_db().remember(text, category, action, doc_id)

    def forget_remembered(self, text: str, action: str, doc_id: str) -> None:
        """A remembered decision taken back with the decision itself (contract 0.14.0, D-56)."""
        with self._lock:
            self._open_db().forget_remembered(text, action, doc_id)

    def touch_remembered(self, entries) -> None:
        """List entries a file used, so retention keeps them (D-53)."""
        with self._lock:
            self._open_db().touch_remembered(entries)

    def delete_patient(self, token: str) -> dict[str, int]:
        with self._lock:
            db = self._open_db()
            match = TOKEN_RE.fullmatch(token) if isinstance(token, str) else None
            if not match or match.group(1) != "PATIENT":
                raise VaultError("invalid_token")
            return db.delete_patient(token)

    def purge_if_due(self, now: datetime | None = None) -> dict[str, int] | None:
        with self._lock:
            if self._db is None:
                return None
            return retention.purge_if_due(self._db, now=now)

    # -- TokenVault ----------------------------------------------------------------------------
    @contextmanager
    def batch(self):
        """One transaction for every code asked for inside the block (D-58): a file with a thousand names
        waited for a thousand writes to the disk. An optional ability, used when a vault has it."""
        with self._lock:
            with self._open_db().batch():
                yield

    def token_for(self, category: str, value: str, doc_id: str) -> str:
        with self._lock:
            return self._open_db().token_for(category, value, doc_id)

    def codes(self) -> list[dict]:
        with self._lock:
            return self._open_db().codes()

    def restore(self, text: str) -> tuple[str, int, list[str]]:
        with self._lock:
            return self._open_db().restore(text)

    def close(self) -> None:
        self.lock()
