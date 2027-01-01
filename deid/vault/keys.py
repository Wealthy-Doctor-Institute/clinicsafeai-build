"""The ways to the vault key: a password, an earlier version's PIN, the recovery passphrase (R7.3, R7.5, SEC-4, spec 9.4).

- The vault key is 256 random bits and never stored as it is (F-08). The operating system key store (macOS Keychain, Windows
  Credential Manager) holds it wrapped: by a key made from the password (Argon2id) together with 32 random bytes that only
  the key store holds. Whoever has the key store and the vault file still needs the password; whoever has the password still
  needs this computer. On macOS every entry is one login-Keychain item that the app reads without a confirmation window
  (D-42, `MacKeychainStore`).
- The PIN opens nothing on its own: its Argon2id hash is in the vault, and while the app runs it gives back a key that is in
  memory (`deid.vault.access`).
- Five wrong passwords start a wait of five minutes, and until a right one each further wrong one a longer wait; the count is
  kept in the key store, so restarting the app does not clear it.
- A new password counts from the moment the vault file names its entry (`keep`): one transaction, and the PIN's hash can
  change in the same one. Until then the entry holds the one from before as well, so a key store that fails at any call
  leaves the old way whole or the new one.
- Versions up to 1.7.1 kept the vault key itself and the PIN's hash in the key store. `old_key` reads them once more, and
  `tidy` removes them once a password is the way; what cannot be removed then is tried again at later sign-ins.
- The recovery passphrase is random, shown once at setup and never stored. It wraps a copy of the
  vault key (Argon2id, then AES key wrap, RFC 3394); only the wrapped copy is saved beside the vault.
- The clinic's server runs without a person, so its vault key is in the key store as it is, under names of its own.

Nothing in this module logs, prints or puts a secret into an exception message.
"""

from __future__ import annotations

import base64
import hmac
import json
import secrets
import subprocess
import sys
import threading
import time
import unicodedata
from collections.abc import Callable
from contextlib import contextmanager, suppress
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
MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH = 10, 128
MAX_FAILED = 5
LOCK_MINUTES = (5, 15, 60)                  # after five wrong tries, and after each further one until a right one (F-34)
# Argon2id settings for the recovery passphrase (RFC 9106, second recommended option).
_KDF = {"time_cost": 3, "memory_cost": 65536, "parallelism": 4}
_OS_KEY_STORES = {"keyring.backends.macOS.Keyring", "keyring.backends.Windows.WinVaultKeyring"}
_VAULT_KEY, _PIN_HASH, _PIN_STATE = "vault-key", "pin-hash", "pin-attempts"
_SIGN_IN, _PASSWORD_STATE, _BEFORE = "sign-in", "password-attempts", "before"
_RECOVERY_STATE = "recovery-attempts"       # wrong recovery passphrases, counted like wrong passwords (QA-028)


class KeyStoreUnavailable(Exception):
    """The operating system key store cannot be used; the vault must not open."""


class VaultLocked(Exception):
    """This computer holds no way to the vault key."""


class PinLocked(Exception):
    """Too many wrong tries. `until` is the time the next attempt is allowed."""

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


@contextmanager
def _answering():
    """Whatever the system answers in place of an entry has one name here, and nothing of it is passed on."""
    try:
        yield
    except Exception:
        raise KeyStoreUnavailable("the operating system key store is not available") from None


class KeyringKeyStore:
    """The operating system key store, through the keyring library. File-based, plaintext or
    missing back ends are refused (invariant 4)."""

    def __init__(self) -> None:
        backend = type(keyring.get_keyring())
        if f"{backend.__module__}.{backend.__qualname__}" not in _OS_KEY_STORES:
            raise KeyStoreUnavailable("the operating system key store is not available")

    def get(self, name: str) -> str | None:
        with _answering():
            return keyring.get_password(SERVICE, name)

    def set(self, name: str, value: str) -> None:
        with _answering():
            keyring.set_password(SERVICE, name, value)

    def delete(self, name: str) -> None:
        with _answering(), suppress(keyring.errors.PasswordDeleteError):         # it is not there
            keyring.delete_password(SERVICE, name)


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
    once, while the slots hold no way to the vault key (D-52: not only while no slot exists, since a
    wrong recovery passphrase writes its count into a slot); reading them may show the old window one
    last time. Once a password is chosen they are deleted (`forget_older`), for which the Mac may ask
    once more; if that is refused, it is tried again once at each later start of the app. If they
    cannot be read, the store has no vault key: the recovery passphrase opens the vault, or
    `refresh(older=True)` looks once more when the person tries the PIN again (`deid.vault.access`).
    They are looked for once at the first read and once after each such call, never during a write,
    so a key that was forgotten stays forgotten and no window opens at each status call.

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
        self._older_asked = False                 # their deletion was tried since the app started
        self.older_left = False                   # whether the older vault key was still there when last looked for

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
            if look and not {_VAULT_KEY, _SIGN_IN} & items.keys():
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

    def _there(self, name: str) -> bool:
        """Whether an entry exists. Without `-w` the tool tells its name and dates only, for which the Mac never asks."""
        out = self._run(["find-generic-password", "-s", SERVICE, "-a", name])
        if out.returncode not in (0, 44):
            raise KeyStoreUnavailable("the operating system key store is not available")
        return out.returncode == 0

    def forget_older(self) -> None:
        """Deletes the entries of earlier versions, which hold the vault key as it is, and notes whether that key is still
        there. The Mac may ask the person, so this is tried once after each start of the app, and only for entries that are
        there; one who does not answer, or refuses, is not asked for the next one.

        Raises:
            KeyStoreUnavailable: An entry may still be there.
        """
        with self._lock:
            there = [name for name in _LEGACY_NAMES if self._there(name)]
            self.older_left = _VAULT_KEY in there
            if not there or self._older_asked:
                return
            self._older_asked = True
            for name in there:
                self._delete(name)
                if name == _VAULT_KEY:
                    self.older_left = False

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


def _wait(number: int) -> timedelta:
    """How long the wait of this number lasts: the last of them comes again and again."""
    return timedelta(minutes=LOCK_MINUTES[min(max(number, 1), len(LOCK_MINUTES)) - 1])


def _steady() -> float:
    """Seconds on a clock that nobody sets, and that goes on while the computer sleeps."""
    for name in ("CLOCK_BOOTTIME", "CLOCK_MONOTONIC_RAW"):         # Linux, macOS: `time.monotonic` stands still in sleep
        if hasattr(time, name):
            return time.clock_gettime(getattr(time, name))
    return time.monotonic()


def too_easy(text: str) -> bool:
    """Whether a PIN or a password is one character repeated ("000000") or a plain run, up or down ("123456", "210987",
    "abcdef"): what anybody tries first (F-34)."""
    digits = text.isdecimal()
    steps = {(int(b) - int(a)) % 10 if digits else ord(b) - ord(a) for a, b in zip(text, text[1:])}
    return len(steps) == 1 and steps <= {0, 1, 9 if digits else -1}


def check_new(text, shortest: int, longest: int) -> None:
    """The rule for a new PIN or password. One chosen before the rule goes on working.

    Raises:
        ValueError: It is too short, too long or too easy; the message does not hold it.
    """
    if not isinstance(text, str) or not shortest <= len(text) <= longest or too_easy(text):
        raise ValueError(f"choose {shortest} to {longest} characters, not one of them repeated and not a plain run")


def check_pin_format(pin) -> None:
    check_new(pin, MIN_PIN_LENGTH, MAX_PIN_LENGTH)


def check_password_format(password) -> None:
    check_new(password, MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH)


def hash_pin(pin: str) -> str:
    """The hash of a new PIN, for the vault."""
    check_pin_format(pin)
    return PasswordHasher(type=Type.ID).hash(pin)


def pin_matches(pin_hash: str, pin) -> bool:
    try:
        return isinstance(pin, str) and PasswordHasher(type=Type.ID).verify(pin_hash, pin)
    except (argon2_errors.VerificationError, argon2_errors.InvalidHashError):
        return False


class VaultKeys:
    """The ways to one vault's key, held in a key store."""

    def __init__(self, store: KeyStore, named: Callable[[bytes], str | None] = lambda key: None) -> None:
        """
        Args:
            store (KeyStore): Where the ways are kept.
            named (Callable[[bytes], str | None]): Asks the vault, opened with this key, which password entry counts.
        """
        self._store, self._named = store, named
        self._lock = threading.Lock()
        self._ends: dict[str, tuple[datetime, float]] = {}         # a wait this process has seen, and its end on `_steady`

    def __repr__(self) -> str:
        return "VaultKeys()"

    def way_in(self) -> str | None:
        """What opens the vault with this computer: "password", or "earlier_pin" for the entries of 1.7.1 and earlier. None on a new
        computer or profile, and when the entries are missing or could not be read: the recovery passphrase is then the way."""
        entry = self._entry()
        if entry is not None and (entry.get(_BEFORE) != {} or not self._earlier()):
            return "password"
        if not self._earlier():
            return None
        return "earlier_pin" if entry is None or not self._counts(entry, self.vault_key()) else "password"

    def _earlier(self) -> bool:
        return bool(self._store.get(_VAULT_KEY) and self._store.get(_PIN_HASH))

    def _counts(self, entry: dict, key: bytes) -> bool:
        """Whether the vault names this entry; False when it cannot be asked now."""
        try:
            return self._named(key) == entry["salt"]
        except Exception:                                        # opening it is refused next, with its own reason
            return False

    def forget(self) -> None:
        for name in (_SIGN_IN, _VAULT_KEY, _PIN_HASH, _PIN_STATE, _PASSWORD_STATE, _RECOVERY_STATE):
            self._store.delete(name)

    # -- the password (F-08) ------------------------------------------------------------------
    def _refresh(self) -> None:
        """What the key store holds, not what this process remembers: another running copy of the app may have changed it."""
        refresh = getattr(self._store, "refresh", None)
        if callable(refresh):
            refresh()

    def _entry(self) -> dict | None:
        """The wrapped key with the random bytes of this computer, or None when there is no whole entry. With `before`, a change
        of the password is not finished: the vault says whether this entry counts or the one from before ({}: there was none)."""
        try:
            entry = json.loads(self._store.get(_SIGN_IN) or "")
            whole = all(len(bytes.fromhex(r["device"])) == KEY_BYTES and r["wrapped"] and r["salt"]
                        for r in (entry, entry.get(_BEFORE)) if r)
            return entry if entry and whole else None
        except (ValueError, KeyError, TypeError, AttributeError):
            return None

    def _standing(self, key: bytes) -> dict | None:
        """The entry that counts now, for itself; None when there is none."""
        entry = self._entry()
        if entry is None or _BEFORE not in entry:
            return entry
        before = entry.pop(_BEFORE)
        return entry if self._named(key) == entry["salt"] else before or None

    def _put(self, entry: dict | None) -> None:
        self._store.set(_SIGN_IN, json.dumps(entry)) if entry else self._store.delete(_SIGN_IN)

    def keep(self, key: bytes, password: str, name: Callable[[str], None] | None = None) -> None:
        """
        Makes `password` the way to the vault key from now on. The new entry is read back and has to give the same key; then
        the vault names it, and from that moment it counts. Cut off or refused anywhere before, the way in is the one from
        before; what fails after it is tidied up at the next sign-in and is no failure of the change.

        Args:
            key (bytes): The vault key.
            password (str): The new password.
            name (Callable[[str], None] | None): Writes into the vault which entry counts, in one transaction. None for a
                vault that is not there yet: no other way leads to it.

        Raises:
            ValueError: The password is too short or too easy.
            KeyStoreUnavailable: The key store did not keep the entry; the way in is the one from before.
        """
        check_password_format(password)
        before, device = self._standing(key), secrets.token_bytes(KEY_BYTES)
        entry = {**_wrap(key, _password_bytes(password), device), "device": device.hex()}
        try:
            with suppress(KeyStoreUnavailable):                  # it can have been kept all the same: reading it back tells
                self._put({**entry, _BEFORE: before or {}} if name else entry)
            if not self._gives(key, password):
                raise KeyStoreUnavailable("the key store did not keep the entry")
            if name:
                name(entry["salt"])
        except BaseException:
            with suppress(KeyStoreUnavailable):                  # where this fails too, the vault still names the one before
                self._put(before)
            raise
        if name:
            with suppress(KeyStoreUnavailable):
                self._put(entry)                                 # without the one from before
        self.tidy()

    def _gives(self, key: bytes, password: str) -> bool:
        self._refresh()
        try:
            return hmac.compare_digest(self._unwrapped(self._entry() or {}, password), key)
        except RecoveryFailed:
            return False

    @staticmethod
    def _unwrapped(record: dict, password: str) -> bytes:
        return _unwrap(record, _password_bytes(password), bytes.fromhex(record.get("device", "")))

    def tidy(self) -> None:
        """Removes what is of no use once a password has opened the vault: counts of wrong tries, and the vault key and the
        PIN's hash as versions up to 1.7.1 kept them, the key first. Never raises: what stays is tried again at the next
        sign-in, and the person is asked for it at most once after each start of the app (macOS)."""
        for name in (_VAULT_KEY, _PIN_HASH, _PIN_STATE, _PASSWORD_STATE, _RECOVERY_STATE):
            with suppress(KeyStoreUnavailable):
                if self._store.get(name) is not None:
                    self._store.delete(name)
        older = getattr(self._store, "forget_older", None)
        if callable(older):
            with suppress(KeyStoreUnavailable):                  # the person did not allow it: the password works all the same
                older()

    def old_key_left(self) -> bool:
        """Whether the vault key as an earlier version kept it is still on this computer, as far as it was seen at the last
        sign-in. Asks nobody and never raises."""
        try:
            return bool(self._store.get(_VAULT_KEY)) or bool(getattr(self._store, "older_left", False))
        except KeyStoreUnavailable:
            return False

    def key_for(self, password, now: datetime | None = None) -> bytes | None:
        """
        The vault key for the right password, None for a wrong one. Wrong ones are counted in the key store.

        Args:
            password (str): As the person typed it.
            now (datetime | None): For tests: taken as it is.

        Raises:
            PinLocked: During a wait, and for the wrong password that starts one, so the person is told at once.
            VaultLocked: No password was chosen on this computer.
        """
        with self._lock:
            self._refresh()
            entry = self._entry()
            if entry is None:
                raise VaultLocked("no password is set up on this computer")
            failed = self._failed(_PASSWORD_STATE, now)
            key, standing = self._opened(entry, password if isinstance(password, str) else "")
            if key is None:
                self._count(_PASSWORD_STATE, failed, now)
                return None
            with suppress(KeyStoreUnavailable):                  # the password is right, whatever can be tidied up now
                # Only a change the vault has named is finished here: one that is not can be under way in another running copy.
                if _BEFORE in entry and standing["salt"] == entry["salt"]:
                    self._put(standing)
                self._store.delete(_PASSWORD_STATE)
            return key

    def _opened(self, entry: dict, password: str) -> tuple[bytes | None, dict | None]:
        """The key this password gives through the entry that counts, and that entry; None and None for a wrong password."""
        for record in filter(None, (entry, entry.get(_BEFORE))):
            try:
                key = self._unwrapped(record, password)
            except RecoveryFailed:
                continue
            standing = self._standing(key)
            if standing and standing["salt"] == record["salt"]:
                return key, standing
        return None, None

    def locked_until(self, now: datetime | None = None) -> datetime | None:
        """When the next password, or an earlier version's PIN, may be tried, while a wait runs; None otherwise. Counts nothing."""
        return self._until(_PASSWORD_STATE if self.way_in() == "password" else _PIN_STATE, now)

    # -- versions up to 1.7.1 -----------------------------------------------------------------
    def old_key(self, pin, now: datetime | None = None) -> bytes | None:
        """The vault key as an earlier version kept it, for the right PIN; None for a wrong one, which is counted as it was
        then. Raises PinLocked as `key_for` does, and VaultLocked when the key or the PIN is not here."""
        with self._lock:
            self._refresh()
            pin_hash, key = self._store.get(_PIN_HASH), self.vault_key()
            if not pin_hash or key is None:
                raise VaultLocked("no PIN is set up on this computer")
            failed = self._failed(_PIN_STATE, now)
            if not pin_matches(pin_hash, pin):
                self._count(_PIN_STATE, failed, now)
                return None
            self._store.delete(_PIN_STATE)
            return key

    def old_pin_hash(self) -> str | None:
        return self._store.get(_PIN_HASH)

    # -- a vault key as it is: the clinic's server, and versions up to 1.7.1 --------------------
    def vault_key(self) -> bytes | None:
        value = self._store.get(_VAULT_KEY)
        return bytes.fromhex(value) if value else None

    def install_vault_key(self, key: bytes) -> None:
        """Put a key into the key store, replacing whatever is there."""
        if not isinstance(key, bytes) or len(key) != KEY_BYTES:
            raise ValueError("the vault key must be 32 bytes")
        self._store.set(_VAULT_KEY, key.hex())

    # -- wrong attempts: five in a row start a wait, kept in the key store ----------------------
    def _state(self, name: str) -> tuple[int, int, datetime | None]:
        """Wrong attempts since the last wait, waits so far, and the end of the last one."""
        state = json.loads(self._store.get(name) or "{}")
        if "of" in state and state["of"] != self._counted_for(name):
            state = {}                                           # tries at a password that is no longer the one
        until = datetime.fromisoformat(state["locked_until"]) if state.get("locked_until") else None
        return int(state.get("failed", 0)), int(state.get("waits", 1 if until else 0)), until    # 1: kept by 1.7.1 or before

    def _counted_for(self, name: str) -> str | None:
        """The password entry wrong tries belong to; None for a PIN or a passphrase."""
        return (self._entry() or {}).get("salt") if name == _PASSWORD_STATE else None

    def _until(self, name: str, now: datetime | None) -> datetime | None:
        """The end of a wait that is running, None otherwise. Once this process has seen a wait, it lasts as long as it
        lasts, whatever the computer's clock is set to meanwhile (F-34)."""
        _, waits, until = self._state(name)
        if until is None:
            return None
        moment = _utc(now)
        left = until - moment
        seen = self._ends.get(name) if now is None else None
        if seen is not None and seen[0] == until:
            left = timedelta(seconds=seen[1] - _steady())
        # A wait that has much more left than it ever lasts was written while the computer's clock was ahead.
        elif left > 2 * _wait(waits):
            return None
        elif now is None:
            self._ends[name] = (until, _steady() + left.total_seconds())
        return moment + left if left > timedelta() else None

    def _failed(self, name: str, now: datetime | None) -> int:
        """Wrong attempts so far. Raises PinLocked while the wait is running."""
        until = self._until(name, now)
        if until is not None:
            raise PinLocked(until)
        return self._state(name)[0]

    def _count(self, name: str, failed: int, now: datetime | None) -> None:
        """One more wrong attempt; the one that reaches the limit starts the wait and raises PinLocked. After a wait each
        further wrong password starts the next one. A recovery passphrase, which nobody guesses, has five tries each time."""
        failed, waits = failed + 1, self._state(name)[1] if name != _RECOVERY_STATE else 0
        entry = self._counted_for(name)
        of = {"of": entry} if entry else {}
        if failed < MAX_FAILED and not waits:
            self._store.set(name, json.dumps({"failed": failed, **of}))
            return
        until = _utc(now) + _wait(waits + 1)
        self._store.set(name, json.dumps({"failed": 0, "locked_until": until.isoformat(), "waits": waits + 1, **of}))
        if now is None:
            self._ends[name] = (until, _steady() + _wait(waits + 1).total_seconds())
        raise PinLocked(until)

    # -- recovery passphrase attempts (QA-028) ---------------------------------------------------
    def recovery_allowed(self, now: datetime | None = None) -> None:
        """Raises PinLocked while recovery attempts are on hold after five wrong passphrases."""
        with self._lock:
            self._refresh()
            self._failed(_RECOVERY_STATE, now)

    def recovery_failed(self, now: datetime | None = None) -> None:
        """Count a wrong recovery passphrase. Raises PinLocked when it is the fifth in a row."""
        with self._lock:
            self._count(_RECOVERY_STATE, self._failed(_RECOVERY_STATE, now), now)


# -- recovery key -----------------------------------------------------------------------------------
def new_recovery_passphrase() -> str:
    """32 random characters (160 bits) in groups of four, to be written down by the clinic."""
    body = "".join(secrets.choice(ALPHABET) for _ in range(32))
    return "-".join(body[i:i + 4] for i in range(0, 32, 4))


def _passphrase_bytes(passphrase: str) -> bytes:
    """Upper case, without spaces or dashes; letters that look like digits are read as digits."""
    text = "".join(ch for ch in str(passphrase).upper() if ch.isalnum())
    return text.translate(str.maketrans("ILO", "110")).encode("ascii", "ignore")


def _password_bytes(password: str) -> bytes:
    """The same bytes for the same password, however a keyboard puts its accents together."""
    return unicodedata.normalize("NFKC", password).encode("utf-8")


def _kek(secret: bytes, salt: bytes, settings: dict, device: bytes) -> bytes:
    """The key that wraps the vault key: from what a person knows and, for the password, what only this computer holds."""
    made = hash_secret_raw(secret, salt, hash_len=KEY_BYTES, type=Type.ID, time_cost=int(settings["time_cost"]),
                           memory_cost=int(settings["memory_cost"]), parallelism=int(settings["parallelism"]))
    return hmac.digest(device, made, "sha256") if device else made


def _wrap(key: bytes, secret: bytes, device: bytes = b"") -> dict:
    salt = secrets.token_bytes(16)
    wrapped = aes_key_wrap(_kek(secret, salt, _KDF, device), key)
    return {"version": 1, "kdf": "argon2id", **_KDF, "salt": base64.b64encode(salt).decode(),
            "wrapped": base64.b64encode(wrapped).decode()}


def _unwrap(record: dict, secret: bytes, device: bytes = b"") -> bytes:
    try:
        if record["version"] != 1 or record["kdf"] != "argon2id":
            raise ValueError
        if int(record["memory_cost"]) > 1_048_576 or int(record["time_cost"]) > 16 or int(record["parallelism"]) > 16:
            raise ValueError                     # a damaged record must not exhaust memory or time
        salt = base64.b64decode(record["salt"], validate=True)
        wrapped = base64.b64decode(record["wrapped"], validate=True)
        key = aes_key_unwrap(_kek(secret, salt, record, device), wrapped)
    except Exception:
        raise RecoveryFailed("the vault key was not given") from None
    if len(key) != KEY_BYTES:
        raise RecoveryFailed("the vault key was not given")
    return key


def wrap_key(key: bytes, passphrase: str) -> dict:
    """The record saved beside the vault: the vault key wrapped by the recovery passphrase."""
    return _wrap(key, _passphrase_bytes(passphrase))


def unwrap_key(record: dict, passphrase: str) -> bytes:
    """The vault key from that record. Raises RecoveryFailed for a passphrase or a record that does not give it."""
    secret = _passphrase_bytes(passphrase)
    if len(secret) < 32:
        raise RecoveryFailed("the recovery passphrase was not accepted")
    return _unwrap(record, secret)
