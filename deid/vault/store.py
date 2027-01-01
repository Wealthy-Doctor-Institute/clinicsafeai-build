"""Encrypted vault on SQLCipher (R7.1, R7.2, R7.4, SEC-4, spec section 9).

Holds the token lookup table, the originals and the reviewer decisions. The file is encrypted
with the 256-bit vault key from the operating system key store (keys.py); without the key it
cannot be read. Temporary data stays in memory and deleted rows are overwritten.

Timestamps are UTC. The retention period has no default: the clinic sets it at setup (D-8).
"""

from __future__ import annotations

import errno
import hashlib
import hmac
import json
import os
import secrets
import threading
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import get_args

from sqlcipher3 import dbapi2 as sqlcipher

from contracts import TOKENIZED_CATEGORIES, FindingStatus, SourceType
from contracts.codes import restore_codes, tokens_in

from ..names import NAME_TYPES
from .keys import (
    KEY_BYTES, KeyStore, KeyStoreUnavailable, VaultKeys, check_password_format, hash_pin, new_recovery_passphrase, unwrap_key, wrap_key,
)
from .tokens import TOKEN_RE, earlier_key, list_key, new_token, normalize_value, person_key, stored_keys, values_meant

SCHEMA_VERSION = 4
# Version 2 (QA-021): `token_documents` also holds the value as each document writes it and when,
# so a note gets its own spelling back. A version 1 vault gains the two columns when it is opened.
# Version 3 (D-53): the clinic's word lists move from one JSON value in `meta` to the `remembered`
# table, which also holds decisions remembered from reviews, each with where it came from and when.
# Version 4 (D-54): one record per person. `persons` and `person_names` (each spelling's person key)
# join a name written two ways in two files to one person; `tokens.person_id` points at the person.
# A token issued before keeps restoring; new files use the person's oldest token for the role.
# A vault is brought up one version at a time when it is opened (`_upgrade`).
_MAX_ATTEMPTS = 100
_ACTIONS = ("replace", "keep")
_SCHEMA = """
CREATE TABLE documents (
  doc_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, source_type TEXT NOT NULL,
  original BLOB NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE TABLE tokens (
  token TEXT PRIMARY KEY, category TEXT NOT NULL, norm_key TEXT NOT NULL,
  value TEXT NOT NULL, created_at TEXT NOT NULL, last_used_at TEXT NOT NULL, person_id TEXT,
  UNIQUE (category, norm_key)
);
CREATE TABLE token_documents (
  token TEXT NOT NULL, doc_id TEXT NOT NULL, value TEXT, used_at TEXT, PRIMARY KEY (token, doc_id)
);
CREATE TABLE decisions (
  doc_id TEXT NOT NULL, finding_id TEXT NOT NULL, status TEXT NOT NULL,
  reviewer TEXT NOT NULL, decided_at TEXT NOT NULL
);
CREATE TABLE meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX token_documents_doc ON token_documents (doc_id);
CREATE INDEX decisions_doc ON decisions (doc_id);
"""
# Schema 3 (D-53): every list entry, made in Settings ("settings") or remembered from a review
# ("review"); `category` is empty for "keep". `doc_id` is the file a review entry came from.
_REMEMBERED = """CREATE TABLE IF NOT EXISTS remembered (
  norm_key TEXT NOT NULL, category TEXT NOT NULL, written TEXT NOT NULL,
  action TEXT NOT NULL, source TEXT NOT NULL, doc_id TEXT,
  created_at TEXT NOT NULL, last_used_at TEXT NOT NULL,
  PRIMARY KEY (norm_key, category, action)
)"""
_SCHEMA += _REMEMBERED + ";\n"
# Schema 4 (D-54): a person, and every name key that person was written with.
_PERSONS = ("CREATE TABLE IF NOT EXISTS persons (person_id TEXT PRIMARY KEY, created_at TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS person_names (person_id TEXT NOT NULL, name_key TEXT NOT NULL, "
            "written TEXT NOT NULL, PRIMARY KEY (person_id, name_key))",
            "CREATE INDEX IF NOT EXISTS person_names_key ON person_names (name_key)",
            "CREATE INDEX IF NOT EXISTS tokens_person ON tokens (person_id)")
_SCHEMA += ";\n".join(_PERSONS) + ";\n"
_SETTINGS = ("secure_delete", "temp_store", "foreign_keys")
_NONE = {"documents": 0, "tokens": 0, "decisions": 0}


class VaultKeyError(Exception):
    """The key does not open this vault file."""


class VaultVersionError(VaultKeyError):
    """The key opens the file, but another version of the app wrote it (D-52): neither the PIN nor
    the recovery passphrase is wrong, and the newest version of the app is what opens it."""


class VaultDamaged(VaultKeyError):
    """The file, or its recovery record, is damaged or cut off: neither the PIN nor the recovery passphrase is wrong (F-36).
    A copy put back is what opens it."""


class VaultOutOfReach(Exception):
    """The file cannot be read or written at this moment: the disk is full, or another program holds the file. That says
    nothing about the key (D-52). The database's own error is the cause."""

    @property
    def disk_full(self) -> bool:
        cause = self.__cause__
        return "disk is full" in str(cause) or (isinstance(cause, OSError) and cause.errno == errno.ENOSPC)


_PAGE, _SEAL = 4096, 64                    # SQLCipher 4: a page of the file, and the seal (HMAC-SHA512) each one ends with
_PAGES_LOOKED_AT = 256


def _key_fits(path: Path, key: bytes) -> bool:
    """
    Whether a page of the file carries the seal of this key. Each page has its own, so the key can be told apart from a wrong
    one when the first page, which SQLCipher asks for, is the damaged one.

    Args:
        path (Path): The vault file.
        key (bytes): The vault key.
    """
    with open(path, "rb") as stream:
        data = stream.read(_PAGE * _PAGES_LOOKED_AT)
    salt = data[:16]
    seal_key = hashlib.pbkdf2_hmac("sha512", key, bytes(b ^ 0x3A for b in salt), 2, KEY_BYTES)
    for number in range(1, len(data) // _PAGE + 1):
        page = data[(number - 1) * _PAGE:number * _PAGE]
        sealed = page[len(salt) if number == 1 else 0:-_SEAL] + number.to_bytes(4, "little")
        if hmac.compare_digest(hmac.new(seal_key, sealed, hashlib.sha512).digest(), page[-_SEAL:]):
            return True
    return False


def not_opened(path: Path, key: bytes, error: Exception) -> Exception:
    """
    What a database error says of a vault file that did not open. Every opening asks here, so a damaged or a busy file is
    never taken for a wrong key (D-52, F-36).

    Args:
        path (Path): The vault file.
        key (bytes): The key it was opened with.
        error (Exception): The database's error.

    Returns:
        Exception: VaultOutOfReach, VaultDamaged, or VaultKeyError when nothing shows that the key is this file's.
    """
    out_of_reach = VaultOutOfReach("the vault cannot be read or written now")
    try:
        size = path.stat().st_size
        whole = size > 0 and size % _PAGE == 0
        plain_error = getattr(error, "sqlite_errorcode", None) == 1       # such as "no such table", from a file cut to nothing
        if isinstance(error, sqlcipher.OperationalError) and (whole or not plain_error):
            return out_of_reach
        if not whole or _key_fits(path, key):
            return VaultDamaged("the vault file is damaged")
    except OSError:
        return out_of_reach
    return VaultKeyError("this key does not open the vault")


def _stamp(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


MAX_RETENTION_DAYS = 3650          # ten years: a mistyped 99999 is refused, not stored (QA-033)
NEVER = "9999-12-31T23:59:59+00:00"


def _check_retention(days, least: int = 1) -> int:
    if isinstance(days, bool) or not isinstance(days, int) or not least <= days <= MAX_RETENTION_DAYS:
        raise ValueError(f"the retention period must be a whole number of days, from {least} to {MAX_RETENTION_DAYS}")
    return days


class SqlCipherVault:
    """Implements contracts.TokenVault, and stores originals and decisions."""

    LEAST_DAYS = 1                # the clinic's vault takes 0 as well: nothing goes by its age (D-69)

    def __init__(self, path: Path, key: bytes, create: bool) -> None:
        if not isinstance(key, bytes) or len(key) != KEY_BYTES:
            raise ValueError("the vault key must be 32 bytes")
        self._lock = threading.RLock()
        self._depth = 0
        self._db = None
        self._path = Path(path)
        self._keeps_copy = False                 # this opening brought the file up to date: its copy outlives the first purge
        try:
            self._db = sqlcipher.connect(str(path), check_same_thread=False, isolation_level=None)
            self._db.execute(f"PRAGMA key = \"x'{key.hex()}'\"")       # raw key: no passphrase derivation
            self._db.execute("PRAGMA cipher_memory_security = ON")
            self._db.execute("PRAGMA temp_store = MEMORY")              # no temporary files (invariant 4)
            self._db.execute("PRAGMA secure_delete = ON")               # deleted rows are overwritten
            self._db.execute("PRAGMA foreign_keys = ON")
            if create:
                self._db.executescript(_SCHEMA)
                self._set_meta("schema_version", str(SCHEMA_VERSION))
            version = self._meta("schema_version")
            if not create and version is not None and version.isdigit() and int(version) < SCHEMA_VERSION:
                self._copy_before_update()
                with self.batch():
                    self._upgrade(int(version))
                self._keeps_copy = True
                version = self._meta("schema_version")
        except BaseException as exc:
            self.close()
            if isinstance(exc, sqlcipher.OperationalError) or type(exc) is sqlcipher.DatabaseError:
                raise not_opened(self._path, key, exc) from exc
            raise
        if version != str(SCHEMA_VERSION):
            self.close()
            raise VaultVersionError("this vault was made by a different version of the app")
        if not create and not self._keeps_copy:
            self._drop_copy()                    # the file brought up to date has opened once more

    # -- the copy kept while a file is brought up to date (F-36) --------------------------------
    def copy_to(self, path) -> None:
        """
        Writes a copy of the whole vault, encrypted with the same key.

        Args:
            path (Path): Where; must not exist yet.
        """
        with self._lock:
            self._db.execute("VACUUM INTO ?", (str(path),))

    def _copy_path(self) -> Path:
        return self._path.with_name(self._path.name + ".before-update")

    def _copy_before_update(self) -> None:
        """Keeps the file as the earlier version wrote it, whole or not at all: an older copy goes only once this one is
        on the disk."""
        copy = self._copy_path()
        waiting = copy.with_name(copy.name + ".new")
        try:
            waiting.unlink(missing_ok=True)
            self.copy_to(waiting)
            with suppress(OSError):
                os.chmod(waiting, 0o600)
            with open(waiting, "rb+") as stream:
                os.fsync(stream.fileno())
            os.replace(waiting, copy)
        except BaseException as exc:
            with suppress(OSError):
                waiting.unlink(missing_ok=True)
            if isinstance(exc, OSError):
                raise VaultOutOfReach("the vault cannot be copied now") from exc
            raise

    def _drop_copy(self) -> None:
        with suppress(OSError):                  # held by another program: the next opening or purge takes it away
            self._copy_path().unlink(missing_ok=True)

    def _upgrade(self, version: int) -> None:
        """
        Brings a vault written by an earlier version up to this one, one version at a time, inside
        the caller's transaction. An older app cannot read the vault afterwards.

        Args:
            version (int): The schema version the file holds.
        """
        db = self._db
        if version < 2:
            columns = {row[1] for row in db.execute("PRAGMA table_info(token_documents)")}
            for name in ("value", "used_at"):
                if name not in columns:
                    db.execute(f"ALTER TABLE token_documents ADD COLUMN {name} TEXT")
        if version < 3:
            db.execute(_REMEMBERED)
            raw = self._meta("word_lists")
            lists = json.loads(raw) if raw else {}
            self._put_settings(lists.get("always", []), lists.get("never", []), _stamp(None))
            db.execute("DELETE FROM meta WHERE name = 'word_lists'")
        if version < 4:
            if "person_id" not in {row[1] for row in db.execute("PRAGMA table_info(tokens)")}:
                db.execute("ALTER TABLE tokens ADD COLUMN person_id TEXT")
            for statement in _PERSONS:
                db.execute(statement)
            rows = db.execute("SELECT token, value, created_at FROM tokens WHERE person_id IS NULL AND category IN "
                              f"({','.join('?' * len(NAME_TYPES))}) ORDER BY created_at, rowid", NAME_TYPES).fetchall()
            for token, value, created in rows:
                self._attach(token, value, created)
        self._set_meta("schema_version", str(SCHEMA_VERSION))

    # -- opening ------------------------------------------------------------------------------
    @classmethod
    def create(cls, path, key: bytes, retention_days: int) -> "SqlCipherVault":
        path = Path(path)
        days = _check_retention(retention_days, cls.LEAST_DAYS)
        if not isinstance(key, bytes) or len(key) != KEY_BYTES:
            raise ValueError("the vault key must be 32 bytes")
        if path.exists():
            raise FileExistsError("a vault already exists at this location")
        vault = cls(path, key, create=True)
        vault._set_meta("retention_days", str(days))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return vault

    @classmethod
    def open(cls, path, key: bytes) -> "SqlCipherVault":
        path = Path(path)
        if not isinstance(key, bytes) or len(key) != KEY_BYTES:
            raise ValueError("the vault key must be 32 bytes")
        if not path.is_file():
            raise FileNotFoundError("there is no vault at this location")
        return cls(path, key, create=False)

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def __enter__(self) -> "SqlCipherVault":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def __repr__(self) -> str:
        return "SqlCipherVault()"

    # -- plumbing -----------------------------------------------------------------------------
    @contextmanager
    def batch(self):
        """One transaction for everything inside the block; all of it is saved, or none."""
        with self._lock:
            if self._db is None:
                raise RuntimeError("the vault is closed")
            if self._depth == 0:
                self._db.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self._db
                if self._depth == 1:
                    self._db.execute("COMMIT")
            except BaseException:
                if self._depth == 1 and self._db.in_transaction:      # a full disk can have ended it already
                    self._db.execute("ROLLBACK")
                raise
            finally:
                self._depth -= 1

    def _meta(self, name: str) -> str | None:
        row = self._db.execute("SELECT value FROM meta WHERE name = ?", (name,)).fetchone()
        return row[0] if row else None

    def _set_meta(self, name: str, value: str) -> None:
        self._db.execute("INSERT INTO meta (name, value) VALUES (?, ?) "
                         "ON CONFLICT (name) DO UPDATE SET value = excluded.value", (name, value))

    def _when(self, now: datetime | None) -> datetime:
        """
        The time an entry is dated with: now, and never before the last purge. A computer whose clock fell back (an empty
        battery on its mainboard) would date codes years ago, and the first purge with the clock put right would delete them.

        Args:
            now (datetime | None): For tests: taken as it is.
        """
        if now is not None:
            return now
        now, last = datetime.now(timezone.utc), self._meta("last_purge")
        return max(now, datetime.fromisoformat(last)) if last else now

    def setting(self, name: str) -> int:
        if name not in _SETTINGS:
            raise ValueError("unknown setting")
        with self.batch() as db:
            return db.execute(f"PRAGMA {name}").fetchone()[0]

    def counts(self) -> dict[str, int]:
        with self.batch() as db:
            return {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                    for table in ("documents", "tokens", "decisions")}

    # -- the clinic's word lists (contract 0.9.0, D-47) and remembered decisions (0.12.0, D-53) --
    def word_lists(self) -> dict:
        """
        The lists, stored encrypted with the vault.

        Returns:
            dict: {"always": [{"text", "category"}], "never": [text], "remembered": [{"text",
            "category", "action", "on"}]}. "always" and "never" were made in Settings;
            "remembered" came from reviews.
        """
        with self.batch() as db:
            rows = db.execute("SELECT written, category, action, source, created_at FROM remembered "
                              "ORDER BY created_at, rowid").fetchall()
        out = {"always": [], "never": [], "remembered": []}
        for written, category, action, source, created in rows:
            if source == "review":
                out["remembered"].append({"text": written, "category": category or None, "action": action,
                                          "on": created[:10]})
            elif action == "replace":
                out["always"].append({"text": written, "category": category})
            else:
                out["never"].append(written)
        return out

    def set_word_lists(self, lists: dict) -> None:
        """
        Replaces the lists made in Settings. With "remembered", every remembered entry it leaves
        out is removed; without it, nothing remembered changes.

        Args:
            lists (dict): As `word_lists()` returns them.
        """
        with self.batch() as db:
            db.execute("DELETE FROM remembered WHERE source = 'settings'")
            self._put_settings(lists.get("always", []), lists.get("never", []), _stamp(self._when(None)))
            if "remembered" in lists:
                keep = {(list_key(e["text"]), e.get("category") or "", e["action"]) for e in lists["remembered"]}
                for key in db.execute("SELECT norm_key, category, action FROM remembered "
                                      "WHERE source = 'review'").fetchall():
                    if tuple(key) not in keep:
                        db.execute("DELETE FROM remembered WHERE norm_key = ? AND category = ? AND action = ?", key)

    def _put_settings(self, always: list[dict], never: list[str], stamp: str) -> None:
        rows = [(e["text"], e["category"], "replace") for e in always] + [(t, "", "keep") for t in never]
        for written, category, action in rows:
            self._db.execute("INSERT INTO remembered (norm_key, category, written, action, source, doc_id, created_at, "
                             "last_used_at) VALUES (?, ?, ?, ?, 'settings', NULL, ?, ?) ON CONFLICT DO UPDATE SET "
                             "source = 'settings', written = excluded.written",
                             (list_key(written), category, " ".join(written.split()), action, stamp, stamp))

    def remember(self, text: str, category: str | None, action: str, doc_id: str,
                 now: datetime | None = None) -> None:
        """
        Remembers a review decision for later files. The latest decision about a word wins: an
        entry of the other action for the same words is removed.

        Args:
            text (str): The value as the file wrote it.
            category (str | None): The type, with "replace"; None with "keep".
            action (str): "replace" or "keep".
            doc_id (str): The file it came from, so deleting its patient removes it.
            now (datetime | None): For tests.

        Raises:
            ValueError: For an unknown action, or "replace" without a type.
        """
        if action not in _ACTIONS or (action == "replace") != bool(category):
            raise ValueError("an entry is replace with a type, or keep without one")
        key = list_key(text)
        with self.batch() as db:
            stamp = _stamp(self._when(now))
            db.execute("DELETE FROM remembered WHERE norm_key = ? AND action != ?", (key, action))
            db.execute("INSERT INTO remembered (norm_key, category, written, action, source, doc_id, created_at, "
                       "last_used_at) VALUES (?, ?, ?, ?, 'review', ?, ?, ?) ON CONFLICT DO UPDATE SET "
                       "last_used_at = max(last_used_at, excluded.last_used_at)",
                       (key, category or "", " ".join(text.split()), action, doc_id, stamp, stamp))

    def forget_remembered(self, text: str, action: str, doc_id: str) -> None:
        """
        Takes back a review decision remembered for later files, when the reviewer takes the
        decision itself back (D-56). What another file taught, and the lists made in Settings, stay.

        Args:
            text (str): The item's text, as it was remembered.
            action (str): "replace" or "keep".
            doc_id (str): The file the decision was made in.
        """
        with self.batch() as db:
            db.execute("DELETE FROM remembered WHERE norm_key = ? AND action = ? AND source = 'review' AND doc_id = ?",
                       (list_key(text), action, doc_id))

    def touch_remembered(self, entries, now: datetime | None = None) -> None:
        """
        Marks entries as used, so retention keeps them.

        Args:
            entries (Iterable[tuple[str, str]]): (lower-case text, action) of each entry a file used.
            now (datetime | None): For tests.
        """
        with self.batch() as db:
            stamp = _stamp(self._when(now))
            for key, action in entries:
                db.execute("UPDATE remembered SET last_used_at = max(last_used_at, ?) WHERE norm_key = ? AND action = ?",
                           (stamp, list_key(key), action))

    # -- the PIN (F-08) -----------------------------------------------------------------------
    def pin_hash(self) -> str | None:
        """The hash of the PIN that opens the app again after a lock; None in a vault an earlier version wrote."""
        with self.batch():
            return self._meta("pin_hash")

    def set_pin_hash(self, pin_hash: str) -> None:
        with self.batch():
            self._set_meta("pin_hash", pin_hash)

    def password_entry(self) -> str | None:
        """Which entry of the key store holds the password that counts (`VaultKeys.keep`); None before the first change."""
        with self.batch():
            return self._meta("password_entry")

    def name_password(self, entry: str, pin_hash: str | None = None) -> None:
        """The moment a new password takes the place of the one before, and a new PIN with it: both, or neither."""
        with self.batch():
            self._set_meta("password_entry", entry)
            if pin_hash is not None:
                self._set_meta("pin_hash", pin_hash)

    # -- retention setting --------------------------------------------------------------------
    @property
    def retention_days(self) -> int:
        with self.batch():
            return int(self._meta("retention_days"))

    def set_retention_days(self, days: int) -> None:
        days = _check_retention(days, self.LEAST_DAYS)
        with self.batch() as db:
            self._set_meta("retention_days", str(days))
            for doc_id, created in db.execute("SELECT doc_id, created_at FROM documents").fetchall():
                db.execute("UPDATE documents SET expires_at = ? WHERE doc_id = ?", (self._expiry(datetime.fromisoformat(created)), doc_id))

    def _expiry(self, created: datetime) -> str:
        days = int(self._meta("retention_days"))
        return _stamp(created + timedelta(days=days)) if days else NEVER

    def _cutoff(self, moment: datetime) -> str:
        """The stamp up to which entries have passed the period; "" is before every one: nothing goes by its age."""
        days = int(self._meta("retention_days"))
        return _stamp(moment - timedelta(days=days)) if days else ""

    def last_purge(self) -> datetime | None:
        with self.batch():
            value = self._meta("last_purge")
        return datetime.fromisoformat(value) if value else None

    # -- persons (D-54) -----------------------------------------------------------------------
    def _person_of(self, key: str | None) -> str | None:
        if key is None:
            return None
        rows = self._db.execute("SELECT person_id, written FROM person_names WHERE name_key IN (?, ?) ORDER BY rowid",
                                stored_keys(key))
        return next((person for person, written in rows if person_key(written) == key), None)      # D-70: an older key names others too

    def _attach(self, token: str, value: str, stamp: str) -> str | None:
        """
        Gives a name token its person: the one this spelling's key names, or a new one.

        Args:
            token (str): A token of a name type.
            value (str): The name as the token was issued for it.
            stamp (str): When.

        Returns:
            str | None: The person, or None for a name too weak to join (one word, initials).
        """
        key = person_key(value)
        if key is None:
            return None
        person = self._person_of(key)
        if person is None:
            for _ in range(_MAX_ATTEMPTS):
                person = "p" + secrets.token_hex(8)              # random; never derived from the name
                if not self._db.execute("SELECT 1 FROM persons WHERE person_id = ?", (person,)).fetchone():
                    break
            self._db.execute("INSERT INTO persons (person_id, created_at) VALUES (?, ?)", (person, stamp))
        self._db.execute("INSERT OR IGNORE INTO person_names (person_id, name_key, written) VALUES (?, ?, ?)",
                         (person, key, " ".join(value.split())))
        self._db.execute("UPDATE tokens SET person_id = ? WHERE token = ?", (person, token))
        return person

    def _person_token(self, category: str, value: str) -> str | None:
        """The oldest token of this role of the person a full name names, or None."""
        person = self._person_of(person_key(value))
        if person is None:
            return None
        row = self._db.execute("SELECT token FROM tokens WHERE person_id = ? AND category = ? "
                               "ORDER BY created_at, rowid LIMIT 1", (person, category)).fetchone()
        return row[0] if row else None

    def joined_in(self, doc_id: str) -> int:
        """
        Name tokens of a document that were matched to a person an earlier document named (D-54).

        Two people with the same name are one person to the vault (D-17), so the report says when
        a name was matched across files, however it was written.

        Args:
            doc_id (str): The document.

        Returns:
            int: How many; 0 when every name in it is new.
        """
        with self.batch() as db:
            return db.execute(
                "SELECT count(DISTINCT d.token) FROM token_documents d JOIN tokens t ON t.token = d.token "
                "WHERE d.doc_id = ? AND t.person_id IS NOT NULL AND EXISTS (SELECT 1 FROM token_documents o "
                "WHERE o.token = d.token AND o.doc_id != d.doc_id AND o.rowid < d.rowid)",
                (doc_id,)).fetchone()[0]

    # -- TokenVault ---------------------------------------------------------------------------
    def _rekey(self, category: str, key: str) -> None:
        """Moves a code that an earlier version stored under `key` to the key of its own value (F-19): "0012345" was kept
        under "12345". It goes on with its own value, and another value gets a code of its own."""
        row = self._db.execute("SELECT token, value FROM tokens WHERE category = ? AND norm_key = ?", (category, key)).fetchone()
        own = normalize_value(category, row[1]) if row else key
        if own == key:
            return
        taken = self._db.execute("SELECT 1 FROM tokens WHERE category = ? AND norm_key = ?", (category, own)).fetchone()
        self._db.execute("UPDATE tokens SET norm_key = ? WHERE token = ?", (f"{own}\n{row[0]}" if taken else own, row[0]))

    def token_for(self, category: str, value: str, doc_id: str, now: datetime | None = None) -> str:
        """
        The token of a value, the same in every file (spec 9.1, D-54).

        A value written as before gets its token; a person's name written another way gets that
        person's oldest token for the role; anything else gets a new random token.

        Args:
            category (str): A tokenized type.
            value (str): The value as written, or the full name the linker gave it.
            doc_id (str): The document it is in, which keeps its own spelling for Restore names.
            now (datetime | None): For tests.

        Returns:
            str: "[CATEGORY-XXXXXX]".

        Raises:
            ValueError: For a type that is not tokenized, or an empty value.
        """
        if category not in TOKENIZED_CATEGORIES:
            raise ValueError(f"category {category!r} is not tokenized")
        norm = normalize_value(category, value)
        if not norm:
            raise ValueError("cannot issue a token for an empty value")
        name = category in NAME_TYPES
        with self.batch() as db:
            stamp = _stamp(self._when(now))
            self._rekey(category, earlier_key(category, value))
            row = db.execute("SELECT token, person_id FROM tokens WHERE category = ? AND norm_key = ?",
                             (category, norm)).fetchone()
            # A person's oldest token for the role, whatever the spelling: a vault from before 1.5.0
            # can hold one per spelling, and new files use one of them (D-54, D-56).
            joined = self._person_token(category, value) if name else None
            if row or joined:
                token = joined or row[0]
                db.execute("UPDATE tokens SET last_used_at = max(last_used_at, ?) WHERE token = ?", (stamp, token))
                if name and (row is None or row[1] is None):
                    self._attach(token, value, stamp)      # one more spelling, or a token from before persons were kept
            else:
                for _ in range(_MAX_ATTEMPTS):
                    token = new_token(category)                  # random; never derived from the value
                    if not db.execute("SELECT 1 FROM tokens WHERE token = ?", (token,)).fetchone():
                        break                                    # collision check before issue (spec 9.1)
                else:
                    raise RuntimeError("could not issue a unique token")
                db.execute("INSERT INTO tokens (token, category, norm_key, value, created_at, last_used_at) "
                           "VALUES (?, ?, ?, ?, ?, ?)", (token, category, norm, value.strip(), stamp, stamp))
                if name:
                    self._attach(token, value, stamp)
            db.execute("INSERT OR IGNORE INTO token_documents (token, doc_id, value, used_at) VALUES (?, ?, ?, ?)",
                       (token, doc_id, value.strip(), stamp))
            return token

    def forget_document(self, doc_id: str) -> None:
        """
        Takes back what a file saved that was never opened (its check was cancelled): its uses of codes, and the
        codes it was the first to get and no other file has.

        Args:
            doc_id (str): The document.
        """
        with self.batch() as db:
            made = [row[0] for row in db.execute(
                "SELECT d.token FROM token_documents d JOIN tokens t ON t.token = d.token "
                "WHERE d.doc_id = ? AND d.used_at = t.created_at", (doc_id,))]
            db.execute("DELETE FROM token_documents WHERE doc_id = ?", (doc_id,))
            for token in made:
                db.execute("DELETE FROM tokens WHERE token = ? AND NOT EXISTS "
                           "(SELECT 1 FROM token_documents WHERE token = ?)", (token, token))
            self._drop_orphan_persons(db)

    def restore(self, text: str, now: datetime | None = None) -> tuple[str, int, list[str]]:
        with self.batch() as db:
            stamp = _stamp(self._when(now))
            found = tokens_in(text)
            issued: dict[str, str] = {}
            files: list[tuple] = []
            for start in range(0, len(found), 500):
                part = found[start:start + 500]
                these = f"({','.join('?' * len(part))})"
                issued.update(db.execute(f"SELECT token, value FROM tokens WHERE token IN {these}", part))
                files += [(token, doc_id, value, (used_at or "", rowid)) for token, doc_id, value, used_at, rowid in db.execute(
                    f"SELECT token, doc_id, value, used_at, rowid FROM token_documents WHERE token IN {these}", part)]
            db.executemany("UPDATE tokens SET last_used_at = max(last_used_at, ?) WHERE token = ?", [(stamp, t) for t in issued])
            return restore_codes(text, values_meant(issued, files).get)

    def codes(self) -> list[dict]:
        """
        Every code with what it stands for, for the clinic's server to take over (D-65). Real names: this list only
        ever goes from one vault into another one.

        Returns:
            list[dict]: code, value, used (when last), files ([[document, how the value is written there, when]]).
        """
        with self.batch() as db:
            files: dict[str, list] = {}
            for token, doc_id, value, used_at in db.execute(
                    "SELECT token, doc_id, value, used_at FROM token_documents ORDER BY rowid"):
                files.setdefault(token, []).append([doc_id, value, used_at])
            return [{"code": token, "value": value, "used": used, "files": files.get(token, [])} for token, value, used
                    in db.execute("SELECT token, value, last_used_at FROM tokens ORDER BY created_at, rowid")]

    # -- originals and decisions --------------------------------------------------------------
    def store_document(self, doc_id: str, sha256: str, source_type: str, original: bytes,
                       now: datetime | None = None) -> None:
        if source_type not in get_args(SourceType):
            raise ValueError("unknown file type")
        if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        if not isinstance(original, bytes) or not doc_id:
            raise ValueError("the original must be bytes and the document id must not be empty")
        with self.batch() as db:
            created = self._when(now).astimezone(timezone.utc)
            try:
                db.execute("INSERT INTO documents (doc_id, sha256, source_type, original, created_at, expires_at) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           (doc_id, sha256, source_type, original, _stamp(created), self._expiry(created)))
            except sqlcipher.IntegrityError:
                raise ValueError("this document id is already in the vault") from None

    def get_document(self, doc_id: str) -> bytes | None:
        with self.batch() as db:
            row = db.execute("SELECT original FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
        return bytes(row[0]) if row else None

    def record_decision(self, doc_id: str, finding_id: str, status: str, reviewer: str,
                        now: datetime | None = None) -> None:
        if status not in get_args(FindingStatus):
            raise ValueError("unknown decision status")
        with self.batch() as db:
            db.execute("INSERT INTO decisions (doc_id, finding_id, status, reviewer, decided_at) VALUES (?, ?, ?, ?, ?)",
                       (doc_id, finding_id, status, reviewer, _stamp(self._when(now))))

    # -- deletion -----------------------------------------------------------------------------
    @staticmethod
    def _delete_documents(db, doc_ids: list[str]) -> dict[str, int]:
        removed = dict(_NONE)
        for doc_id in doc_ids:
            db.execute("DELETE FROM remembered WHERE source = 'review' AND doc_id = ?", (doc_id,))
            removed["decisions"] += db.execute("DELETE FROM decisions WHERE doc_id = ?", (doc_id,)).rowcount
            removed["documents"] += db.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,)).rowcount
            db.execute("DELETE FROM token_documents WHERE doc_id = ?", (doc_id,))
        return removed

    def purge(self, now: datetime | None = None) -> dict[str, int]:
        """Delete originals older than the retention period and tokens not used within it
        (R7.4). Returns counts only."""
        moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        with self.batch() as db:
            cutoff = self._cutoff(moment)
            expired = [r[0] for r in db.execute("SELECT doc_id FROM documents WHERE created_at <= ?", (cutoff,))]
            removed = self._delete_documents(db, expired)
            removed["decisions"] += db.execute("DELETE FROM decisions WHERE decided_at <= ?", (cutoff,)).rowcount
            removed["tokens"] = db.execute("DELETE FROM tokens WHERE last_used_at <= ?", (cutoff,)).rowcount
            db.execute("DELETE FROM remembered WHERE source = 'review' AND last_used_at <= ?", (cutoff,))
            self._drop_orphan_persons(db)
            db.execute("DELETE FROM token_documents WHERE token NOT IN (SELECT token FROM tokens)")
            self._set_meta("last_purge", _stamp(moment))
            db.execute("DELETE FROM meta WHERE name = 'clock_since'")
        # Names past their time are in the copy made before an update too: in an app or a server that stays open, it goes
        # with the second purge, a day after the update.
        if self._keeps_copy:
            self._keeps_copy = False
        else:
            self._drop_copy()
        return removed

    def clock_holds(self, moment: datetime) -> bool:
        """
        Whether a clock that says a long time has passed has said so for a day. A computer that starts once with a wrong
        year would otherwise delete every name for good (R7.4).

        Args:
            moment (datetime): What the clock says now.
        """
        with self.batch():
            since = self._meta("clock_since")
            if since and moment - datetime.fromisoformat(since) >= timedelta(days=1):
                return True
            if since is None or moment < datetime.fromisoformat(since):
                self._set_meta("clock_since", _stamp(moment))
            return False

    def delete_patient(self, token: str) -> dict[str, int]:
        """Delete one patient: the documents their token appears in, and every token that is then
        used by no other document (R7.4). Returns counts only."""
        match = TOKEN_RE.fullmatch(token or "")
        if not match or match.group(1) != "PATIENT":
            raise ValueError("a patient token is required")
        with self.batch() as db:
            row = db.execute("SELECT person_id FROM tokens WHERE token = ?", (token,)).fetchone()
            if row is None:
                return dict(_NONE)
            person = row[0]
            # Their files, under every patient code they have: a vault can hold more than one for a person (D-54, D-65).
            doc_ids = [r[0] for r in db.execute(
                "SELECT DISTINCT d.doc_id FROM token_documents d JOIN tokens t ON t.token = d.token WHERE t.token = ? OR "
                "(t.person_id = ? AND t.category = 'PATIENT')", (token, person))]
            # every code of the person (D-54), and the codes of their files that no other file uses
            going = {token}
            if person is not None:
                going.update(r[0] for r in db.execute("SELECT token FROM tokens WHERE person_id = ?", (person,)))
            linked = set()
            for doc_id in doc_ids:
                linked.update(r[0] for r in db.execute("SELECT token FROM token_documents WHERE doc_id = ?", (doc_id,)))
            removed = self._delete_documents(db, doc_ids)
            going.update(t for t in linked
                         if not db.execute("SELECT 1 FROM token_documents WHERE token = ?", (t,)).fetchone())
            self._forget_values(db, going)
            removed["tokens"] = self._delete_codes(db, going)
            self._drop_orphan_persons(db)
        self._drop_copy()                        # the patient is in the copy made before an update as well
        return removed

    @staticmethod
    def _delete_codes(db, codes: set[str]) -> int:
        """Deletes these codes from every file. Returns how many there were."""
        for code in codes:
            db.execute("DELETE FROM token_documents WHERE token = ?", (code,))
        return sum(db.execute("DELETE FROM tokens WHERE token = ?", (code,)).rowcount for code in codes)

    @staticmethod
    def _forget_values(db, codes: set[str]) -> None:
        """
        Removes the word-list entries that hold a value of codes about to be deleted, whichever file
        put them there: after "delete one patient's records" the name may stay on no list (R7.4,
        D-56). In what reviews taught, that is every value of those codes and each part of the
        patient's name; in the lists made in Settings, only the patient's own name: a clinician or a
        ward typed there by hand is the clinic's, also when its code stood in this patient's files only.

        Args:
            db: The open transaction.
            codes (set[str]): The codes, still in the vault.
        """
        values, names = set(), set()
        for code in codes:
            row = db.execute("SELECT value, category, person_id FROM tokens WHERE token = ?", (code,)).fetchone()
            if row is None:
                continue
            value, category, person = row
            spellings = [value, *(r[0] for r in db.execute("SELECT value FROM token_documents WHERE token = ?", (code,)))]
            if person is not None:
                spellings += [r[0] for r in db.execute("SELECT written FROM person_names WHERE person_id = ?", (person,))]
            keys = {list_key(s) for s in spellings if s}
            values |= keys
            if category == "PATIENT":
                names |= keys
        parts = {part.strip(".,") for name in names for part in name.split()}
        for norm_key, category, action, source in db.execute(
                "SELECT norm_key, category, action, source FROM remembered").fetchall():
            taught = source == "review" and (norm_key in values or (category in NAME_TYPES and norm_key in parts))
            if taught or norm_key in names:
                db.execute("DELETE FROM remembered WHERE norm_key = ? AND category = ? AND action = ?",
                           (norm_key, category, action))

    @staticmethod
    def _drop_orphan_persons(db) -> None:
        """A person with no token left is forgotten with every spelling."""
        db.execute("DELETE FROM person_names WHERE person_id NOT IN (SELECT person_id FROM tokens "
                   "WHERE person_id IS NOT NULL)")
        db.execute("DELETE FROM persons WHERE person_id NOT IN (SELECT person_id FROM person_names)")


# -- setup, opening with the PIN, recovery ----------------------------------------------------------
def _recovery_path(path: Path) -> Path:
    return path.with_name(path.name + ".recovery")


def _read_recovery(path: Path) -> dict:
    """
    The recovery record of a vault.

    Raises:
        VaultDamaged: It is missing or holds no record: no passphrase could open it, so none is called wrong.
        VaultOutOfReach: It cannot be read now.
    """
    try:
        record = json.loads(_recovery_path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        record = None
    except OSError as exc:
        raise VaultOutOfReach("the recovery record cannot be read now") from exc
    if not isinstance(record, dict) or not record.get("wrapped"):
        raise VaultDamaged("the vault has no usable recovery record")
    return record


def open_with_passphrase(kind: type[SqlCipherVault], path, passphrase: str) -> tuple[SqlCipherVault, bytes]:
    """
    Opens a vault with its recovery passphrase. Changes nothing when it does not open.

    Args:
        kind (type[SqlCipherVault]): The kind of vault: a desktop's or the clinic's.
        path (Path): The vault file.
        passphrase (str): As the person typed it.

    Returns:
        tuple[SqlCipherVault, bytes]: The open vault and its key.

    Raises:
        RecoveryFailed: The passphrase is wrong.
        VaultDamaged: The passphrase is right, and the key it gives does not open the file.
        VaultVersionError, VaultOutOfReach: As `SqlCipherVault.open`.
    """
    path = Path(path)
    key = unwrap_key(_read_recovery(path), passphrase)
    try:
        return kind.open(path, key), key
    except VaultVersionError:
        raise
    except VaultKeyError as exc:
        raise VaultDamaged("the vault file is damaged") from exc


def never_used(path, key: bytes) -> bool:
    """
    Whether a vault file holds nothing and no PIN has opened it: what a set-up leaves that was cut off before the PIN was
    kept (versions up to 1.7.1). The first time a PIN opens a vault, its first purge is noted in it.

    Args:
        path (Path): The vault file.
        key (bytes): The key this computer holds.

    Returns:
        bool: False whenever it is not certain: another vault's key, a file that cannot be read.
    """
    db = None
    try:
        db = sqlcipher.connect(f"{Path(path).resolve().as_uri()}?mode=rw", uri=True)
        db.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        noted = {row[0] for row in db.execute("SELECT name FROM meta")} if "meta" in tables else set()
        return noted <= {"schema_version", "retention_days"} and not any(
            db.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone() for table in tables - {"meta"})
    except (sqlcipher.Error, OSError):
        return False
    finally:
        if db is not None:
            db.close()


def _begun_path(path: Path) -> Path:
    return path.with_name(path.name + ".new")


def clear_leftovers(path) -> None:
    """
    Removes what a set-up that was cut off, or a vault that was deleted, left beside the place of a vault. Only for a place
    that holds no vault anybody used.

    Args:
        path (Path): Where the vault is to be.
    """
    path = Path(path)
    for file in (path, _begun_path(path)):
        file.unlink(missing_ok=True)
        for suffix in ("-journal", "-wal", "-shm"):          # never played into a new file
            file.with_name(file.name + suffix).unlink(missing_ok=True)
    _recovery_path(path).unlink(missing_ok=True)


def write_recovery(path: Path, record: dict) -> None:
    """
    Writes the recovery file of a vault, whole or not at all, and on the disk before it has its name: after a power cut an
    empty one would open nothing, and nobody would know until it is needed (R7.5).

    Args:
        path (Path): The vault.
        record (dict): As `wrap_key` makes it.
    """
    target = _recovery_path(path)
    waiting = target.with_name(target.name + ".new")
    try:
        with open(os.open(waiting, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as stream:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(waiting, target)
    except BaseException:
        waiting.unlink(missing_ok=True)
        raise


def create_vault(path, key_store: KeyStore, password: str, pin: str,
                 retention_days: int) -> tuple[SqlCipherVault, bytes, str]:
    """First-run setup. Returns the open vault, its key and the recovery passphrase, which is shown
    once and stored nowhere (R7.5).

    All or nothing (F-38): the file is made under another name with the PIN's hash in it, its recovery record and the way to
    its key are put in place, and only then does it get its own name. Cut off anywhere before that, there is no vault, and
    the next set-up starts afresh."""
    path = Path(path)
    _check_retention(retention_days)
    check_password_format(password)
    pin_hash = hash_pin(pin)
    if path.exists() or _recovery_path(path).exists():
        raise FileExistsError("a vault already exists at this location")
    clear_leftovers(path)
    keys, key = VaultKeys(key_store), secrets.token_bytes(KEY_BYTES)
    try:
        with SqlCipherVault.create(_begun_path(path), key, retention_days) as begun:
            begun.set_pin_hash(pin_hash)
        passphrase = new_recovery_passphrase()
        write_recovery(path, wrap_key(key, passphrase))
        keys.keep(key, password)
        os.replace(_begun_path(path), path)
        return SqlCipherVault.open(path, key), key, passphrase
    except BaseException:                       # leave nothing half set up
        with suppress(OSError):
            clear_leftovers(path)
        with suppress(KeyStoreUnavailable):     # an entry without a vault opens nothing; the next set-up clears it
            keys.forget()
        raise


def recover_vault(path, key_store: KeyStore, passphrase: str, password: str, pin: str) -> tuple[SqlCipherVault, bytes]:
    """Regain access with the recovery passphrase, and set a new password and PIN: both, or neither when
    the passphrase does not open the vault or anything fails. Returns the open vault and its key."""
    check_password_format(password)
    pin_hash = hash_pin(pin)
    vault, key = open_with_passphrase(SqlCipherVault, path, passphrase)
    try:
        keys = VaultKeys(key_store, lambda _: vault.password_entry())
        keys.keep(key, password, lambda entry: vault.name_password(entry, pin_hash))
    except BaseException:
        vault.close()
        raise
    return vault, key
