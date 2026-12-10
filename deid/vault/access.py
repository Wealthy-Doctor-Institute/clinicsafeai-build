"""Desktop vault access: contract 0.2.0 `VaultAccess` and `TokenVault` in one object (R7.3-R7.5, spec 9.4).

One encrypted vault per user. It starts locked; the PIN opens it for issuing tokens, and is asked
again before Restore names or per-patient deletion. Every refusal is a `contracts.VaultError` with
a stable code. Nothing here returns, logs or raises with a PIN, a passphrase or a stored value;
`setup()` returns the recovery passphrase once, and nothing keeps it.
"""

from __future__ import annotations

import math
import threading
from datetime import datetime, timezone
from pathlib import Path

from contracts import VaultError, VaultState

from . import retention
from .keys import KeyStore, PinLocked, RecoveryFailed, VaultKeys, VaultLocked
from .store import MAX_RETENTION_DAYS, SqlCipherVault, VaultKeyError, create_vault, open_vault, recover_vault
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

    # -- VaultAccess ---------------------------------------------------------------------------
    def state(self) -> VaultState:
        if self._db is not None:
            return VaultState.UNLOCKED
        return VaultState.LOCKED if self._exists() else VaultState.NOT_SET_UP

    def setup(self, pin: str, retention_days: int) -> str:
        with self._lock:
            if self._exists() or self._recovery.exists():
                raise VaultError("vault_exists")
            _check_new_pin(pin)
            _check_days(retention_days)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            if self._keys.vault_key() is not None:
                # A key without a vault file belongs to a vault that was deleted: nothing it
                # opens is left, so it is cleared rather than blocking a fresh setup.
                self._keys.forget()
            self._db, passphrase = create_vault(self._path, self._store, pin, retention_days)
            return passphrase

    def unlock(self, pin: str) -> None:
        with self._lock:
            if not self._exists():
                raise VaultError("vault_not_set_up")
            try:
                db = open_vault(self._path, self._store, pin if isinstance(pin, str) else "")
            except PinLocked as exc:
                raise _locked(exc) from None
            except VaultLocked:                  # this computer profile holds no key: recovery first
                raise VaultError("vault_not_set_up") from None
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
        with self._lock:
            if not self._exists():
                raise VaultError("vault_not_set_up")
            try:
                ok = self._keys.check_pin(pin if isinstance(pin, str) else "")
            except PinLocked as exc:
                raise _locked(exc) from None
            except VaultLocked:
                raise VaultError("vault_not_set_up") from None
            if not ok:
                raise VaultError("wrong_pin")

    def change_pin(self, current_pin: str, new_pin: str) -> None:
        with self._lock:
            _check_new_pin(new_pin)
            self.check_pin(current_pin)
            self._keys.set_pin(new_pin)

    def pin_wait_seconds(self) -> int | None:
        """How long until a PIN can be tried again, while the wait after five wrong PINs runs
        (contract 0.6.0); None otherwise. Lets the lock screen show the wait before a PIN is typed."""
        with self._lock:
            until = self._keys.pin_locked_until() if self._exists() else None
            return _wait(until) if until is not None else None

    def recover(self, recovery_passphrase: str, new_pin: str) -> None:
        with self._lock:
            _check_new_pin(new_pin)
            if not self._exists() or not isinstance(recovery_passphrase, str):
                raise VaultError("recovery_failed")
            try:
                self._keys.recovery_allowed()
            except PinLocked as exc:
                raise _locked(exc, "recovery_locked") from None
            try:
                db = recover_vault(self._path, self._store, recovery_passphrase, new_pin)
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
    def token_for(self, category: str, value: str, doc_id: str) -> str:
        with self._lock:
            return self._open_db().token_for(category, value, doc_id)

    def restore(self, text: str) -> tuple[str, int, list[str]]:
        with self._lock:
            return self._open_db().restore(text)

    def close(self) -> None:
        self.lock()
