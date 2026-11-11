"""Vault key, app PIN and recovery key (R7.3, R7.5, SEC-4, spec 9.4).

- The vault key is 256 random bits, kept only in the operating system key store (macOS Keychain,
  Windows Credential Manager). It is never written to disk in plaintext.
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
import threading
from datetime import datetime, timedelta, timezone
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

    def install_vault_key(self, key: bytes) -> None:
        """Put a recovered key into the key store, replacing whatever is there."""
        if not isinstance(key, bytes) or len(key) != KEY_BYTES:
            raise ValueError("the vault key must be 32 bytes")
        self._store.set(_VAULT_KEY, key.hex())

    def forget(self) -> None:
        for name in (_VAULT_KEY, _PIN_HASH, _PIN_STATE):
            self._store.delete(name)

    # -- PIN ----------------------------------------------------------------------------------
    def set_pin(self, pin: str) -> None:
        check_pin_format(pin)
        self._store.set(_PIN_HASH, self._hasher.hash(pin))
        self._store.delete(_PIN_STATE)

    def check_pin(self, pin: str, now: datetime | None = None) -> bool:
        """True when the PIN is right. Raises PinLocked during a lock and VaultLocked when no PIN
        is set. Wrong attempts are counted in the key store."""
        now = _utc(now)
        with self._lock:
            stored = self._store.get(_PIN_HASH)
            if not stored:
                raise VaultLocked("no PIN is set up")
            state = json.loads(self._store.get(_PIN_STATE) or "{}")
            failed = int(state.get("failed", 0))
            if state.get("locked_until"):
                until = datetime.fromisoformat(state["locked_until"])
                if now < until:
                    raise PinLocked(until)
                failed = 0
            try:
                correct = isinstance(pin, str) and self._hasher.verify(stored, pin)
            except (argon2_errors.VerificationError, argon2_errors.InvalidHashError):
                correct = False
            if correct:
                self._store.delete(_PIN_STATE)
                return True
            failed += 1
            if failed >= MAX_FAILED_PINS:
                until = now + timedelta(minutes=LOCK_MINUTES)
                self._store.set(_PIN_STATE, json.dumps({"failed": 0, "locked_until": until.isoformat()}))
            else:
                self._store.set(_PIN_STATE, json.dumps({"failed": failed}))
            return False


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
