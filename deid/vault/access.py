"""Desktop vault access: contract 0.2.0 `VaultAccess` and `TokenVault` in one object (R7.3-R7.5, spec 9.4).

One encrypted vault per user. It starts locked. The password opens it when the app starts (F-08);
after Lock, while the app goes on running, the PIN is enough, because the key is still in memory. Five
wrong PINs, twelve hours or the end of the app take the key out of memory, and the password is asked
for again. The PIN is also asked for before Restore names and per-patient deletion. Every refusal is a
`contracts.VaultError` with a stable code. Nothing here returns, logs or raises with a password, a PIN,
a passphrase or a stored value; `setup()` returns the recovery passphrase once, and nothing keeps it.

A vault of 1.7.1 or earlier has no password: its PIN is asked for once, and it stays locked until a
password is chosen (`choose_password`).

A vault file can be on this computer while the way into it is not (D-52, contract 0.11.0): a new
computer or profile, key-store entries that are missing or could not be read, a key that belongs
to another vault, a file written by another version of the app, a damaged file (F-36), a key store
that does not answer. Each has its own code, and none is answered as "not set up": `recovery_needed`,
`vault_other_version`, `vault_damaged`, `key_store_unavailable`.
"""

from __future__ import annotations

import math
import threading
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from contracts import VaultError, VaultState

from . import retention
from . import keys as ways
from .keys import KeyStore, KeyStoreUnavailable, PinLocked, RecoveryFailed, VaultKeys, VaultLocked
from .store import (
    MAX_RETENTION_DAYS, SqlCipherVault, VaultDamaged, VaultKeyError, VaultOutOfReach, VaultVersionError, clear_leftovers,
    create_vault, never_used, recover_vault,
)
from .tokens import TOKEN_RE

PIN_MIN, PIN_MAX = 6, 64          # contract 0.2.0 Pin (openapi.yaml)
PASSWORD_MIN, PASSWORD_MAX = ways.MIN_PASSWORD_LENGTH, ways.MAX_PASSWORD_LENGTH
WRONG_PINS = 5                    # then the key leaves the memory
PIN_ENOUGH_SECONDS = 12 * 3600    # after the password was typed
CHOOSING_SECONDS = 15 * 60        # an earlier version's PIN was accepted and no password is chosen yet


def _check(text, shortest: int, longest: int, code: str) -> None:
    try:
        ways.check_new(text, shortest, longest)
    except ValueError:
        raise VaultError(code) from None


def _check_new_pin(pin) -> None:
    _check(pin, PIN_MIN, PIN_MAX, "invalid_pin")


def _check_new_password(password) -> None:
    _check(password, PASSWORD_MIN, PASSWORD_MAX, "invalid_password")


def _check_days(days) -> None:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_RETENTION_DAYS:
        raise VaultError("invalid_retention")


def _wait(until: datetime) -> int:
    return max(1, math.ceil((until - datetime.now(timezone.utc)).total_seconds()))


def _locked(exc: PinLocked, code: str = "pin_locked") -> VaultError:
    return VaultError(code, retry_after_seconds=_wait(exc.until))


@dataclass
class _Held:
    """What is in memory from a sign-in until the app ends or the PIN is no longer enough."""

    key: bytearray
    pin_hash: str | None                  # None: a vault put back from an earlier version's copy has none yet
    until: float                          # on `keys._steady`: no change of the clock makes it longer
    choosing: bool = False                # an earlier version's PIN was accepted: nothing opens until a password is chosen
    wrong_pins: int = 0

    def wipe(self) -> None:
        self.key[:] = bytes(len(self.key))

    def __repr__(self) -> str:
        return "_Held()"


# Why a vault that is here does not open, the special before the general (D-52, F-36).
_NOT_OPENED = (
    (VaultVersionError, "vault_other_version"),          # the key is right; the file is another version's
    (VaultDamaged, "vault_damaged"),                     # the key is right; the file is damaged or cut off
    (VaultKeyError, "recovery_needed"),                  # the key here is another vault's: recovery puts this one's back
    (VaultLocked, "recovery_needed"),                    # this computer profile holds no key or no PIN: recovery first
)


@contextmanager
def _refusals():
    """Each trouble with the key store or the vault file as the refusal with its own code (D-52). A file another program
    holds (a backup, a scan for viruses) is answered like a key store that does not answer: nothing was changed, try once
    more. A full disk goes on as it is: the service says so."""
    try:
        yield
    except (VaultLocked, VaultKeyError) as exc:
        raise VaultError(next(code for kind, code in _NOT_OPENED if isinstance(exc, kind))) from None
    except (KeyStoreUnavailable, PermissionError):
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
        self._keys = VaultKeys(key_store, self._named)
        self._db: SqlCipherVault | None = None
        self._held: _Held | None = None
        self._lock = threading.RLock()

    def __repr__(self) -> str:
        return f"DesktopVault(state={self.state().value})"

    def _exists(self) -> bool:
        return self._path.exists()

    def _open_db(self) -> SqlCipherVault:
        if self._db is not None:
            return self._db
        raise VaultError("vault_locked" if self._exists() else "vault_not_set_up")

    def _named(self, key: bytes) -> str | None:
        """Which password entry the vault says counts (`VaultKeys.keep`)."""
        if self._db is not None:
            return self._db.password_entry()
        with SqlCipherVault.open(self._path, key) as db:
            return db.password_entry()

    def _sync(self, older: bool = False) -> None:
        """Read the key store again before acting on it: another running copy of the app may have
        changed the PIN or the key (the macOS store keeps its entries in memory). With `older`, it
        also looks once more for the entries an earlier version kept (`MacKeychainStore.refresh`)."""
        refresh = getattr(self._store, "refresh", None)
        if callable(refresh):
            refresh(older=older)

    # -- VaultAccess ---------------------------------------------------------------------------
    def state(self) -> VaultState:
        with self._lock:
            if self._db is not None:
                return VaultState.UNLOCKED
            self._in_memory()                    # asked for every few seconds: a key whose time is over goes then
        return VaultState.LOCKED if self._exists() and not self._unfinished() else VaultState.NOT_SET_UP

    def _unfinished(self) -> bool:
        """Whether the vault file is what versions up to 1.7.1 left when a set-up was cut off: its key is here, no way to it is,
        no PIN ever opened it and it holds nothing (F-38). Nobody can open such a file and nothing in it can be lost; any
        other file is a vault, whatever else is missing."""
        with self._lock:
            try:
                key = None if self._keys.way_in() else self._keys.vault_key()
            except KeyStoreUnavailable:
                return False
            return key is not None and never_used(self._path, key)

    # -- the key in memory -----------------------------------------------------------------------
    def _in_memory(self) -> _Held | None:
        """What is held from the last sign-in, unless its time is over while the vault is locked."""
        if self._held is not None and self._db is None and ways._steady() >= self._held.until:
            self._forget_key()
        return self._held

    def _forget_key(self) -> None:
        if self._held is not None:
            self._held.wipe()
            self._held = None

    def _signed_in(self, db: SqlCipherVault, key: bytes) -> None:
        """The vault is open with the key of a password or a passphrase: from now on the PIN is enough for a while."""
        if self._db is not None:
            self._db.close()
        self._forget_key()
        self._db = db
        self._held = _Held(bytearray(key), db.pin_hash(), ways._steady() + PIN_ENOUGH_SECONDS)
        self._clean_up()

    def _clean_up(self) -> None:
        with suppress(Exception):                # the names are open: the day's clean-up is tried again by the service,
            retention.purge_if_due(self._db)     # which writes down that it failed (F-39)

    def _must_exist(self) -> None:
        if not self._exists():
            raise VaultError("vault_not_set_up")

    def _check_held_pin(self, held: _Held, pin) -> None:
        if held.pin_hash is None:
            raise VaultError("no_pin")
        if ways.pin_matches(held.pin_hash, pin):
            held.wrong_pins = 0
            return
        held.wrong_pins += 1
        if held.wrong_pins < WRONG_PINS:
            raise VaultError("wrong_pin")
        self.close()
        raise VaultError("password_needed")

    # -- the ways in -----------------------------------------------------------------------------
    def setup(self, password: str, pin: str, retention_days: int) -> str:
        with self._lock, _refusals():
            if self._db is None:
                self._sync()
            if self.state() is not VaultState.NOT_SET_UP:
                raise VaultError("vault_exists")
            _check_new_password(password)
            _check_new_pin(pin)
            _check_days(retention_days)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._keys.way_in()                  # a key store that does not answer stops here, with nothing removed
            # A way to a key, counts of wrong tries or a recovery record without a vault file belong to
            # a vault that was deleted: nothing they open is left, so they are cleared rather than
            # blocking a fresh setup or carrying over to it. (D-52 for the record and the counts: the
            # set-up screen showed and set-up answered "already set up".) So is what a set-up left that
            # was cut off.
            clear_leftovers(self._path)
            self._keys.forget()
            db, key, passphrase = create_vault(self._path, self._store, password, pin, retention_days)
            self._signed_in(db, key)
            return passphrase

    def _key_of(self, password: str) -> bytes:
        """The key for the right password; a refusal for a wrong one."""
        try:
            key = self._keys.key_for(password)
        except PinLocked as exc:
            raise _locked(exc, "password_locked") from None
        if key is None:
            raise VaultError("wrong_password")
        return key

    def sign_in(self, password: str) -> None:
        """Opens the vault with the password (F-08)."""
        with self._lock, _refusals():
            self._must_exist()
            key = self._key_of(password)
            self._signed_in(SqlCipherVault.open(self._path, key), key)
            self._keys.tidy()

    def unlock(self, pin: str) -> None:
        """Opens the vault again after a lock with the PIN. With a vault of 1.7.1 or earlier, the PIN is the first step and a
        password the second (`choose_password`)."""
        with self._lock, _refusals():
            self._must_exist()
            held = self._in_memory()
            if held is not None and not held.choosing:
                self._check_held_pin(held, pin)
                if self._db is None:
                    self._db = SqlCipherVault.open(self._path, bytes(held.key))
                    self._clean_up()
                return
            # Read the key store again; if it holds no way in, an earlier version's entries are looked
            # for once more (macOS): the Mac's window comes back and can be answered this time.
            self._sync(older=True)
            if self._keys.way_in() == "password":
                raise VaultError("password_needed")
            key = self._old_key_of(pin)
            SqlCipherVault.open(self._path, key).close()         # refused here, when the key is not this vault's
            self._forget_key()
            self._held = _Held(bytearray(key), self._keys.old_pin_hash(), ways._steady() + CHOOSING_SECONDS, choosing=True)

    def _old_key_of(self, pin: str) -> bytes:
        try:
            key = self._keys.old_key(pin)
        except PinLocked as exc:
            raise _locked(exc) from None
        if key is None:
            raise VaultError("wrong_pin")
        return key

    def choose_password(self, password: str) -> None:
        """The second step with a vault of 1.7.1 or earlier: from now on this password opens it, and the PIN goes into it."""
        with self._lock, _refusals():
            held = self._in_memory()
            if held is None or not held.choosing:
                raise VaultError("vault_locked" if self._exists() else "vault_not_set_up")
            _check_new_password(password)
            key = bytes(held.key)
            db = SqlCipherVault.open(self._path, key)
            try:
                self._keys.keep(key, password, lambda entry: db.name_password(entry, held.pin_hash))
            except BaseException:
                db.close()
                raise
            self._signed_in(db, key)

    @contextmanager
    def opened_once(self, secret: str):
        """The vault for one reading, with nothing left open or in memory afterwards: for the clinic's server, which takes
        over the names of this computer (D-65). `secret` is the password, or the PIN of a vault that has no password yet."""
        with self._lock, _refusals():
            self._must_exist()
            self._sync(older=True)
            key = self._old_key_of(secret) if self._keys.way_in() == "earlier_pin" else self._key_of(secret)
            with SqlCipherVault.open(self._path, key) as db:
                yield db

    def lock(self) -> None:
        """Closes the vault; the PIN opens it again while the key is in memory."""
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
            if self._held is not None and self._held.pin_hash is None:
                self._forget_key()               # there is no PIN that could give it back
            self._in_memory()

    def close(self) -> None:
        """Closes the vault and takes its key out of memory: the password is asked for next."""
        with self._lock:
            self.lock()
            self._forget_key()

    def check_pin(self, pin: str) -> None:
        with self._lock, _refusals():
            self._must_exist()
            held = self._in_memory()
            if held is not None and not held.choosing:
                return self._check_held_pin(held, pin)
            self._sync()
            raise VaultError("password_needed" if self._keys.way_in() else "recovery_needed")

    def change_pin(self, password: str, new_pin: str) -> None:
        """A new PIN. The password is asked for, so a PIN that was forgotten can be replaced."""
        with self._lock, _refusals():
            _check_new_pin(new_pin)
            db = self._open_db()
            self._key_of(password)
            pin_hash = ways.hash_pin(new_pin)
            db.set_pin_hash(pin_hash)
            self._held.pin_hash, self._held.wrong_pins = pin_hash, 0

    def change_password(self, password: str, new_password: str) -> None:
        with self._lock, _refusals():
            _check_new_password(new_password)
            db = self._open_db()
            self._keys.keep(self._key_of(password), new_password, db.name_password)

    # -- what the lock screen shows; part of the status, so none of these raises ------------------
    def unlock_with(self) -> str | None:
        """What opens the vault now, while it is locked: "pin" after a lock, "password", or "earlier_pin" for
        a vault of 1.7.1 or earlier (contract 0.19.0). None when it is open, when there is none, and when this computer holds
        no way in."""
        with self._lock:
            if self.state() is not VaultState.LOCKED or self.choose_password_next():
                return None
            try:
                return "pin" if self._held is not None else self._keys.way_in()
            except KeyStoreUnavailable:
                return "password"

    def choose_password_next(self) -> bool:
        """True once an earlier version's PIN was accepted, until a password is chosen (contract 0.19.0)."""
        with self._lock:
            held = self._in_memory()
            return held is not None and held.choosing

    def wait_seconds(self) -> int | None:
        """How long until the next password, or an earlier version's PIN, can be tried, while a wait runs; None otherwise. Lets
        the screen show the wait before anything is typed."""
        with self._lock:
            try:
                until = self._keys.locked_until() if self.state() is VaultState.LOCKED and self._held is None else None
            except KeyStoreUnavailable:
                return None
            return _wait(until) if until is not None else None

    def recovery_needed(self) -> bool:
        """True while the vault is locked and this computer holds no way to its key (contract
        0.11.0, D-52): a new computer or profile, or key-store entries that are missing or could not
        be read. The lock screen then offers the recovery passphrase first, because nothing else can
        open the vault. Part of the status: it never raises, and never looks again for an earlier
        version's entries (Unlock does), so no system window opens because the status was read."""
        with self._lock:
            if self.state() is not VaultState.LOCKED or self._held is not None:
                return False
            try:
                return self._keys.way_in() is None
            except KeyStoreUnavailable:
                return False

    def old_key_left(self) -> bool:
        """True while the vault is open and the key an earlier version kept as it is could not be removed from this computer
        yet (contract 0.19.0): on a Mac the person may have refused it. It is tried again after the next start of the app.
        Part of the status: it never raises and asks nobody."""
        with self._lock:
            return self._db is not None and self._keys.old_key_left()

    def recover(self, recovery_passphrase: str, new_password: str, new_pin: str) -> None:
        with self._lock, _refusals():
            _check_new_password(new_password)
            _check_new_pin(new_pin)
            if not self._exists() or not isinstance(recovery_passphrase, str):
                raise VaultError("recovery_failed")
            try:
                self._keys.recovery_allowed()
            except PinLocked as exc:
                raise _locked(exc, "recovery_locked") from None
            try:
                db, key = recover_vault(self._path, self._store, recovery_passphrase, new_password, new_pin)
            except RecoveryFailed:               # nothing else is a wrong passphrase: another version's file, a damaged one
                # Wrong passphrases are counted like wrong passwords: the fifth in a row starts the wait.
                try:
                    self._keys.recovery_failed()
                except PinLocked as exc:
                    raise _locked(exc, "recovery_locked") from None
                raise VaultError("recovery_failed") from None
            self._signed_in(db, key)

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

    def forget_document(self, doc_id: str) -> None:
        """As `SqlCipherVault.forget_document()`."""
        with self._lock:
            self._open_db().forget_document(doc_id)

    def codes(self) -> list[dict]:
        with self._lock:
            return self._open_db().codes()

    def restore(self, text: str) -> tuple[str, int, list[str]]:
        with self._lock:
            return self._open_db().restore(text)
