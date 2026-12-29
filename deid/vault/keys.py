"""Vault key, app PIN and recovery key (R7.3, R7.5, SEC-4, spec 9.4).

- The vault key is 256 random bits, kept only in the operating system key store (macOS Keychain,
  Windows Credential Manager). It is never written to disk in plaintext. On macOS every entry is one
  login-Keychain item that the app reads without a confirmation window (D-42, `MacKeychainStore`).
- The PIN is checked with Argon2id; only the Argon2id hash is kept, in the key store. Five wrong
  PINs lock the vault for five minutes; the count and the lock are kept in the key store, so
  restarting the app does not clear them.
- The recovery passphrase is random, shown once at setup and never stored. It wraps a copy of the
  vault key (Argon2id, then AES key wrap, RFC 3394); only the wrapped copy is saved beside the vault.

Nothing in this module logs, prints or puts a secret into an exception message.
"""

from __future__ import annotations

import base64
import json
import secrets
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

import keyring
from argon2 import PasswordHasher, Type
from argon2 import exceptions as argon2_errors
from argon2.low_level import hash_secret_raw
from cryptography.hazmat.primitives.keywrap import aes_key_unwrap, aes_key_wrap

from .tokens import ALPHABET

SERVICE = "ClinicSafeAI"
KEY_BYTES = 32
MIN_PIN_LENGTH, MAX_PIN_LENGTH = 6, 128
MAX_FAILED_PINS = 5
LOCK_MINUTES = 5
# Argon2id settings for the recovery passphrase (RFC 9106, second recommended option).
_KDF = {"time_cost": 3, "memory_cost": 65536, "parallelism": 4}
_OS_KEY_STORES = {"keyring.backends.macOS.Keyring", "keyring.backends.Windows.WinVaultKeyring"}
_VAULT_KEY, _PIN_HASH, _PIN_STATE = "vault-key", "pin-hash", "pin-attempts"
_RECOVERY_STATE = "recovery-attempts"       # wrong recovery passphrases, counted like wrong PINs (QA-028)


class KeyStoreUnavailable(Exception):
    """The operating system key store cannot be used; the vault must not open."""


class VaultLocked(Exception):
    """No vault key or no PIN is set up on this computer."""


class PinLocked(Exception):
    """Too many wrong PINs. `until` is the time the next attempt is allowed."""

    def __init__(self, until: datetime) -> None:
        super().__init__("too many wrong attempts")
        self.until = until


class RecoveryFailed(Exception):
    """The recovery passphrase does not open the saved copy of the vault key."""


class KeyStore(Protocol):
    """A key store may also have `refresh(older=False)`: read the entries again, because another
    running copy of the app may have changed them; `older=True` also looks once more for entries an
    earlier version kept (`MacKeychainStore`). Stores that read the system each time have none."""

    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class KeyringKeyStore:
    """The operating system key store, through the keyring library. File-based, plaintext or
    missing back ends are refused (invariant 4)."""

    def __init__(self) -> None:
        backend = type(keyring.get_keyring())
        if f"{backend.__module__}.{backend.__qualname__}" not in _OS_KEY_STORES:
            raise KeyStoreUnavailable("the operating system key store is not available")

    def get(self, name: str) -> str | None:
        return keyring.get_password(SERVICE, name)

    def set(self, name: str, value: str) -> None:
        keyring.set_password(SERVICE, name, value)

    def delete(self, name: str) -> None:
        try:
            keyring.delete_password(SERVICE, name)
        except keyring.errors.PasswordDeleteError:
            pass


SECURITY_TOOL = ["/usr/bin/security"]
_LEGACY_NAMES = ("vault-key", "pin-hash", "pin-attempts")
_FROM_KEYRING = object()


class MacKeychainStore:
    """macOS (D-42): every entry in one login-Keychain item, created so that any application may read
    it without a confirmation window, as Windows Credential Manager does for programs of the same
    user. No window means nothing to approve at each unlock or after each update of an app that is
    not signed with a Developer ID.

    `/usr/bin/security` does the work. Secrets go to it on standard input, never on its command line,
    and never into an exception message. An item is never changed in place: on macOS that asks for
    permission even for such an item, and with no one to answer, the call and every later write wait
    for ever (found on a build machine, 2026-12-04). Each write therefore adds a new copy, with a
    higher generation number, in the other of two slots, reads it back, then deletes the older copy;
    a start after a crash at any step finds one complete copy and takes the newest. A write the
    Keychain did not keep stops the app (fail closed).

    Entries kept by earlier versions as three items with the default access (`legacy`) are copied
    once, while the slots hold no vault key (D-52: not only while no slot exists, since a wrong
    recovery passphrase writes its count into a slot); reading them may show the old window one last
    time. They are not deleted, because deleting them asks again. If they cannot be read, the store
    has no vault key: the recovery passphrase opens the vault, or `refresh(older=True)` looks once
    more when the person tries the PIN again (`deid.vault.access`). They are looked for once at the
    first read and once after each such call, never during a write, so a key that was forgotten
    stays forgotten and no window opens at each status call.

    The entries are kept in memory between calls. Another running copy of the app may write in
    between (D-52), so every write starts from what the Keychain holds at that moment, with the
    next generation number after it, and `refresh()` drops the copy in memory."""

    SLOTS = ("vault-store-1", "vault-store-2")

    def __init__(self, command: list[str] | None = None, legacy=_FROM_KEYRING) -> None:
        self._command = list(command or SECURITY_TOOL)
        if not Path(self._command[0]).is_file():
            raise KeyStoreUnavailable("the operating system key store is not available")
        self._legacy = legacy
        self._lock = threading.RLock()
        self._items: dict[str, str] | None = None
        self._generation = 0
        self._slot: str | None = None             # the slot that holds the newest copy
        self._older_read = False                  # the older entries were looked for since the last ask

    def __repr__(self) -> str:
        return "MacKeychainStore()"

    def _run(self, args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
        try:
            return subprocess.run([*self._command, *args], input=stdin, capture_output=True, text=True,
                                  timeout=60, check=False)
        except (OSError, subprocess.SubprocessError):
            raise KeyStoreUnavailable("the operating system key store is not available") from None

    def _find(self, slot: str) -> str | None:
        out = self._run(["find-generic-password", "-s", SERVICE, "-a", slot, "-w"])
        if out.returncode == 44:                     # errSecItemNotFound
            return None
        if out.returncode != 0:
            raise KeyStoreUnavailable("the operating system key store is not available")
        return out.stdout.strip()

    def _delete(self, slot: str) -> None:
        out = self._run(["delete-generic-password", "-s", SERVICE, "-a", slot])
        if out.returncode not in (0, 44):
            raise KeyStoreUnavailable("the operating system key store did not remove the entry")

    @staticmethod
    def _parse(text: str) -> tuple[int, dict[str, str]]:
        try:
            data = json.loads(text)
            generation, items = data["generation"], data["items"]
        except (ValueError, KeyError, TypeError):
            raise KeyStoreUnavailable("the key store entry cannot be read") from None
        if (not isinstance(generation, int) or not isinstance(items, dict)
                or not all(isinstance(v, str) for v in items.values())):
            raise KeyStoreUnavailable("the key store entry cannot be read")
        return generation, items

    def _read_slots(self) -> dict[str, str]:
        """The newest copy in the Keychain now; notes its slot and generation for the next write."""
        copies = []
        for slot in self.SLOTS:
            text = self._find(slot)
            if text is not None:
                copies.append((*self._parse(text), slot))
        self._generation, items, self._slot = max(copies, key=lambda c: c[0]) if copies else (0, {}, None)
        return dict(items)

    def _load(self) -> dict[str, str]:
        if self._items is None:
            items = self._read_slots()
            look, self._older_read = not self._older_read, True
            if look and _VAULT_KEY not in items:
                older = self._older_entries()
                if _VAULT_KEY in older:              # the key an earlier version kept: copy it, keep the rest
                    items = {**items, **older}
                    self._write(items)
            self._items = items
        return self._items

    def _older_entries(self) -> dict[str, str]:
        legacy = self._legacy
        if legacy is _FROM_KEYRING:
            try:
                legacy = KeyringKeyStore()
            except KeyStoreUnavailable:
                legacy = None
        if legacy is None:
            return {}
        found: dict[str, str] = {}
        try:
            for name in _LEGACY_NAMES:
                value = legacy.get(name)
                if value is not None:
                    found[name] = value
        except Exception:                             # declined or unreadable: no key from them, see above
            return {}
        return found

    def _now(self) -> dict[str, str]:
        """What the Keychain holds at this moment, as the start of a write."""
        self._load()                                  # the first read of this run, older entries included
        return self._read_slots()

    def refresh(self, older: bool = False) -> None:
        """Forget the copy in memory, so the next call reads the Keychain again. With `older`, the
        entries of earlier versions are looked for once more if the slots hold no vault key: the
        Mac's window, refused or failed before, is shown again."""
        with self._lock:
            self._items = None
            if older:
                self._older_read = False

    def _write(self, items: dict[str, str]) -> None:
        old = self._slot
        target = self.SLOTS[1] if old == self.SLOTS[0] else self.SLOTS[0]
        if not items:
            for slot in self.SLOTS:
                self._delete(slot)
            self._generation, self._slot = 0, None
            return
        generation = self._generation + 1
        data = json.dumps({"generation": generation, "items": items}, separators=(",", ":"), sort_keys=True)
        self._delete(target)                          # a stale copy from before a crash, if any
        self._run(["-i"], stdin=f"add-generic-password -A -s {SERVICE} -a {target} -l {SERVICE} "
                                f"-X {data.encode('ascii').hex()}\n")
        # Interactive mode does not report a failed command in its exit status: read the copy back.
        if self._find(target) != data:
            raise KeyStoreUnavailable("the operating system key store did not keep the entry")
        self._generation, self._slot = generation, target
        if old is not None:
            self._delete(old)

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._load().get(name)

    def set(self, name: str, value: str) -> None:
        with self._lock:
            items = {**self._now(), name: value}
            self._write(items)
            self._items = items

    def delete(self, name: str) -> None:
        with self._lock:
            items = self._now()
            if name in items:
                items = {k: v for k, v in items.items() if k != name}
                self._write(items)
            self._items = items


def os_key_store() -> KeyStore:
    """The operating system key store for this computer: one Keychain item on macOS (D-42), Credential
    Manager on Windows through keyring. Anything else is refused (invariant 4)."""
    if sys.platform == "darwin":
        return MacKeychainStore()
    return KeyringKeyStore()


class MemoryKeyStore:
    """Key store for tests. Not for product use: the key is lost when the process ends."""

    def __init__(self) -> None:
        self._items: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self._items.get(name)

    def set(self, name: str, value: str) -> None:
        self._items[name] = value

    def delete(self, name: str) -> None:
        self._items.pop(name, None)

    def dump(self) -> dict[str, str]:
        return dict(self._items)

    def __repr__(self) -> str:
        return f"MemoryKeyStore({len(self._items)} entries)"


def _utc(now: datetime | None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


def check_pin_format(pin) -> None:
    if not isinstance(pin, str) or not MIN_PIN_LENGTH <= len(pin) <= MAX_PIN_LENGTH:
        raise ValueError(f"the PIN must have {MIN_PIN_LENGTH} to {MAX_PIN_LENGTH} characters")


class VaultKeys:
    """The vault key and the PIN, held in a key store."""

    def __init__(self, store: KeyStore) -> None:
        self._store = store
        self._hasher = PasswordHasher(type=Type.ID)
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        return "VaultKeys()"

    # -- vault key ----------------------------------------------------------------------------
    def vault_key(self) -> bytes | None:
        value = self._store.get(_VAULT_KEY)
        return bytes.fromhex(value) if value else None

    def create_vault_key(self) -> bytes:
        if self._store.get(_VAULT_KEY):
            raise RuntimeError("a vault key already exists on this computer")
        key = secrets.token_bytes(KEY_BYTES)
        self._store.set(_VAULT_KEY, key.hex())
        return key

    def complete(self) -> bool:
        """True when this computer holds both the vault key and a PIN for it. False on a new computer
        or profile, and when the key-store entries are missing or could not be read: the recovery
        passphrase is then the way in."""
        return bool(self._store.get(_VAULT_KEY)) and bool(self._store.get(_PIN_HASH))

    def install_vault_key(self, key: bytes) -> None:
        """Put a recovered key into the key store, replacing whatever is there."""
        if not isinstance(key, bytes) or len(key) != KEY_BYTES:
            raise ValueError("the vault key must be 32 bytes")
        self._store.set(_VAULT_KEY, key.hex())

    def forget(self) -> None:
        for name in (_VAULT_KEY, _PIN_HASH, _PIN_STATE, _RECOVERY_STATE):
            self._store.delete(name)

    # -- PIN ----------------------------------------------------------------------------------
    def set_pin(self, pin: str) -> None:
        check_pin_format(pin)
        self._store.set(_PIN_HASH, self._hasher.hash(pin))
        self._store.delete(_PIN_STATE)

    def check_pin(self, pin: str, now: datetime | None = None) -> bool:
        """True when the PIN is right, False when it is wrong. Raises PinLocked during a lock, and
        for the wrong PIN that starts one (the fifth in a row), so the person is told at once;
        VaultLocked when no PIN is set. Wrong attempts are counted in the key store."""
        now = _utc(now)
        with self._lock:
            stored = self._store.get(_PIN_HASH)
            if not stored:
                raise VaultLocked("no PIN is set up")
            failed = self._failed(_PIN_STATE, now)
            try:
                correct = isinstance(pin, str) and self._hasher.verify(stored, pin)
            except (argon2_errors.VerificationError, argon2_errors.InvalidHashError):
                correct = False
            if correct:
                self._store.delete(_PIN_STATE)
                return True
            self._count(_PIN_STATE, failed, now)
            return False

    def pin_locked_until(self, now: datetime | None = None) -> datetime | None:
        """When the next PIN may be tried, while a lock is running; None otherwise. Counts nothing."""
        return self._until(_PIN_STATE, _utc(now))

    # -- wrong attempts: five in a row start a five-minute wait, kept in the key store -----------
    def _until(self, name: str, now: datetime) -> datetime | None:
        state = json.loads(self._store.get(name) or "{}")
        if state.get("locked_until"):
            until = datetime.fromisoformat(state["locked_until"])
            # A wait that has much more left than it ever lasts was written while the computer's clock was ahead.
            if now < until <= now + 2 * timedelta(minutes=LOCK_MINUTES):
                return until
        return None

    def _failed(self, name: str, now: datetime) -> int:
        """Wrong attempts so far. Raises PinLocked while the wait is running."""
        until = self._until(name, now)
        if until is not None:
            raise PinLocked(until)
        state = json.loads(self._store.get(name) or "{}")
        return 0 if state.get("locked_until") else int(state.get("failed", 0))

    def _count(self, name: str, failed: int, now: datetime) -> None:
        """One more wrong attempt; the one that reaches the limit starts the wait and raises PinLocked."""
        failed += 1
        if failed >= MAX_FAILED_PINS:
            until = now + timedelta(minutes=LOCK_MINUTES)
            self._store.set(name, json.dumps({"failed": 0, "locked_until": until.isoformat()}))
            raise PinLocked(until)
        self._store.set(name, json.dumps({"failed": failed}))

    # -- recovery passphrase attempts (QA-028) ---------------------------------------------------
    def recovery_allowed(self, now: datetime | None = None) -> None:
        """Raises PinLocked while recovery attempts are on hold after five wrong passphrases."""
        with self._lock:
            self._failed(_RECOVERY_STATE, _utc(now))

    def recovery_failed(self, now: datetime | None = None) -> None:
        """Count a wrong recovery passphrase. Raises PinLocked when it is the fifth in a row."""
        now = _utc(now)
        with self._lock:
            self._count(_RECOVERY_STATE, self._failed(_RECOVERY_STATE, now), now)

    def recovery_succeeded(self) -> None:
        with self._lock:
            self._store.delete(_RECOVERY_STATE)


# -- recovery key -----------------------------------------------------------------------------------
def new_recovery_passphrase() -> str:
    """32 random characters (160 bits) in groups of four, to be written down by the clinic."""
    body = "".join(secrets.choice(ALPHABET) for _ in range(32))
    return "-".join(body[i:i + 4] for i in range(0, 32, 4))


def _passphrase_bytes(passphrase: str) -> bytes:
    """Upper case, without spaces or dashes; letters that look like digits are read as digits."""
    text = "".join(ch for ch in str(passphrase).upper() if ch.isalnum())
    return text.translate(str.maketrans("ILO", "110")).encode("ascii", "ignore")


def _kek(passphrase: str, salt: bytes, settings: dict) -> bytes:
    return hash_secret_raw(_passphrase_bytes(passphrase), salt, hash_len=KEY_BYTES, type=Type.ID,
                           time_cost=int(settings["time_cost"]), memory_cost=int(settings["memory_cost"]),
                           parallelism=int(settings["parallelism"]))


def wrap_key(key: bytes, passphrase: str) -> dict:
    """The record saved beside the vault: the vault key wrapped by the recovery passphrase."""
    salt = secrets.token_bytes(16)
    wrapped = aes_key_wrap(_kek(passphrase, salt, _KDF), key)
    return {"version": 1, "kdf": "argon2id", **_KDF, "salt": base64.b64encode(salt).decode(),
            "wrapped": base64.b64encode(wrapped).decode()}


def unwrap_key(record: dict, passphrase: str) -> bytes:
    try:
        if record["version"] != 1 or record["kdf"] != "argon2id" or len(_passphrase_bytes(passphrase)) < 32:
            raise ValueError
        if int(record["memory_cost"]) > 1_048_576 or int(record["time_cost"]) > 16 or int(record["parallelism"]) > 16:
            raise ValueError                     # a damaged record must not exhaust memory or time
        salt = base64.b64decode(record["salt"], validate=True)
        wrapped = base64.b64decode(record["wrapped"], validate=True)
        key = aes_key_unwrap(_kek(passphrase, salt, record), wrapped)
    except Exception:
        raise RecoveryFailed("the recovery passphrase was not accepted") from None
    if len(key) != KEY_BYTES:
        raise RecoveryFailed("the recovery passphrase was not accepted")
    return key
