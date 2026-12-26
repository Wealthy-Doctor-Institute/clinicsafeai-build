"""Encrypted vault on SQLCipher (R7.1, R7.2, R7.4, SEC-4, spec section 9).

Holds the token lookup table, the originals and the reviewer decisions. The file is encrypted
with the 256-bit vault key from the operating system key store (keys.py); without the key it
cannot be read. Temporary data stays in memory and deleted rows are overwritten.

Timestamps are UTC. The retention period has no default: the clinic sets it at setup (D-8).
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import get_args

from sqlcipher3 import dbapi2 as sqlcipher

from contracts import TOKENIZED_CATEGORIES, FindingStatus, SourceType

from ..names import NAME_TYPES
from .keys import (
    KEY_BYTES, KeyStore, VaultKeys, VaultLocked, check_pin_format, new_recovery_passphrase, unwrap_key, wrap_key,
)
from .tokens import TOKEN_RE, list_key, new_token, normalize_value, person_key, restore_codes, tokens_in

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


def _stamp(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


MAX_RETENTION_DAYS = 3650          # ten years: a mistyped 99999 is refused, not stored (QA-033)


def _check_retention(days) -> int:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_RETENTION_DAYS:
        raise ValueError(f"the retention period must be a whole number of days, from 1 to {MAX_RETENTION_DAYS}")
    return days


class SqlCipherVault:
    """Implements contracts.TokenVault, and stores originals and decisions."""

    def __init__(self, path: Path, key: bytes, create: bool) -> None:
        if not isinstance(key, bytes) or len(key) != KEY_BYTES:
            raise ValueError("the vault key must be 32 bytes")
        self._lock = threading.RLock()
        self._depth = 0
        self._db = sqlcipher.connect(str(path), check_same_thread=False, isolation_level=None)
        try:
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
                with self.batch():
                    self._upgrade(int(version))
                version = self._meta("schema_version")
        except sqlcipher.DatabaseError:
            self._db.close()
            self._db = None
            raise VaultKeyError("this key does not open the vault") from None
        if version != str(SCHEMA_VERSION):
            self.close()
            raise VaultVersionError("this vault was made by a different version of the app")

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
        days = _check_retention(retention_days)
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
            except BaseException:
                self._depth -= 1
                if self._depth == 0:
                    self._db.execute("ROLLBACK")
                raise
            else:
                self._depth -= 1
                if self._depth == 0:
                    self._db.execute("COMMIT")

    def _meta(self, name: str) -> str | None:
        row = self._db.execute("SELECT value FROM meta WHERE name = ?", (name,)).fetchone()
        return row[0] if row else None

    def _set_meta(self, name: str, value: str) -> None:
        self._db.execute("INSERT INTO meta (name, value) VALUES (?, ?) "
                         "ON CONFLICT (name) DO UPDATE SET value = excluded.value", (name, value))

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
            self._put_settings(lists.get("always", []), lists.get("never", []), _stamp(None))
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
        stamp, key = _stamp(now), list_key(text)
        with self.batch() as db:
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
        stamp = _stamp(now)
        with self.batch() as db:
            for key, action in entries:
                db.execute("UPDATE remembered SET last_used_at = max(last_used_at, ?) WHERE norm_key = ? AND action = ?",
                           (stamp, list_key(key), action))

    # -- retention setting --------------------------------------------------------------------
    @property
    def retention_days(self) -> int:
        with self.batch():
            return int(self._meta("retention_days"))

    def set_retention_days(self, days: int) -> None:
        days = _check_retention(days)
        with self.batch() as db:
            self._set_meta("retention_days", str(days))
            for doc_id, created in db.execute("SELECT doc_id, created_at FROM documents").fetchall():
                expires = datetime.fromisoformat(created) + timedelta(days=days)
                db.execute("UPDATE documents SET expires_at = ? WHERE doc_id = ?", (_stamp(expires), doc_id))

    def last_purge(self) -> datetime | None:
        with self.batch():
            value = self._meta("last_purge")
        return datetime.fromisoformat(value) if value else None

    # -- persons (D-54) -----------------------------------------------------------------------
    def _person_of(self, key: str | None) -> str | None:
        if key is None:
            return None
        row = self._db.execute("SELECT person_id FROM person_names WHERE name_key = ? ORDER BY rowid LIMIT 1",
                               (key,)).fetchone()
        return row[0] if row else None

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
        stamp = _stamp(now)
        name = category in NAME_TYPES
        with self.batch() as db:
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

    def restore(self, text: str, now: datetime | None = None) -> tuple[str, int, list[str]]:
        stamp = _stamp(now)
        with self.batch() as db:
            # The document these codes come from: the one that holds most of them, the latest on a
            # tie. Its spelling of each value is the one given back (QA-021).
            found = tokens_in(text)
            rows: list[tuple] = []
            for start in range(0, len(found), 500):
                part = found[start:start + 500]
                rows += db.execute("SELECT token, doc_id, value, used_at, rowid FROM token_documents WHERE token IN "
                                   f"({','.join('?' * len(part))})", part).fetchall()
            seen: dict[str, list] = {}
            for _, doc_id, _, used_at, rowid in rows:
                entry = seen.setdefault(doc_id, [0, "", 0])
                entry[0] += 1
                entry[1], entry[2] = max(entry[1], used_at or ""), max(entry[2], rowid)
            source = max(seen, key=lambda d: tuple(seen[d])) if seen else None
            written: dict[str, tuple] = {}
            for token, doc_id, value, used_at, rowid in rows:
                if value is None:
                    continue
                rank = (doc_id == source, used_at or "", rowid)
                if token not in written or rank > written[token][0]:
                    written[token] = (rank, value)

            def value_of(token: str) -> str | None:
                row = db.execute("SELECT value FROM tokens WHERE token = ?", (token,)).fetchone()
                if row is None:
                    return None
                db.execute("UPDATE tokens SET last_used_at = max(last_used_at, ?) WHERE token = ?", (stamp, token))
                return written[token][1] if token in written else row[0]

            return restore_codes(text, value_of)

    # -- originals and decisions --------------------------------------------------------------
    def store_document(self, doc_id: str, sha256: str, source_type: str, original: bytes,
                       now: datetime | None = None) -> None:
        if source_type not in get_args(SourceType):
            raise ValueError("unknown file type")
        if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        if not isinstance(original, bytes) or not doc_id:
            raise ValueError("the original must be bytes and the document id must not be empty")
        created = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        with self.batch() as db:
            expires = created + timedelta(days=int(self._meta("retention_days")))
            try:
                db.execute("INSERT INTO documents (doc_id, sha256, source_type, original, created_at, expires_at) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           (doc_id, sha256, source_type, original, _stamp(created), _stamp(expires)))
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
                       (doc_id, finding_id, status, reviewer, _stamp(now)))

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
            cutoff = _stamp(moment - timedelta(days=int(self._meta("retention_days"))))
            expired = [r[0] for r in db.execute("SELECT doc_id FROM documents WHERE created_at <= ?", (cutoff,))]
            removed = self._delete_documents(db, expired)
            removed["decisions"] += db.execute("DELETE FROM decisions WHERE decided_at <= ?", (cutoff,)).rowcount
            removed["tokens"] = db.execute("DELETE FROM tokens WHERE last_used_at <= ?", (cutoff,)).rowcount
            db.execute("DELETE FROM remembered WHERE source = 'review' AND last_used_at <= ?", (cutoff,))
            self._drop_orphan_persons(db)
            db.execute("DELETE FROM token_documents WHERE token NOT IN (SELECT token FROM tokens)")
            self._set_meta("last_purge", _stamp(moment))
            return removed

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
            doc_ids = [r[0] for r in db.execute("SELECT doc_id FROM token_documents WHERE token = ?", (token,))]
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
            for code in going:
                db.execute("DELETE FROM token_documents WHERE token = ?", (code,))
                removed["tokens"] += db.execute("DELETE FROM tokens WHERE token = ?", (code,)).rowcount
            self._drop_orphan_persons(db)
            return removed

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


def create_vault(path, key_store: KeyStore, pin: str, retention_days: int) -> tuple[SqlCipherVault, str]:
    """First-run setup. Returns the open vault and the recovery passphrase, which is shown once
    and stored nowhere (R7.5)."""
    path = Path(path)
    _check_retention(retention_days)
    check_pin_format(pin)
    if path.exists() or _recovery_path(path).exists():
        raise FileExistsError("a vault already exists at this location")
    keys = VaultKeys(key_store)
    key = keys.create_vault_key()
    vault = None
    try:
        vault = SqlCipherVault.create(path, key, retention_days)
        passphrase = new_recovery_passphrase()
        recovery = _recovery_path(path)
        recovery.write_text(json.dumps(wrap_key(key, passphrase)), encoding="utf-8")
        try:
            os.chmod(recovery, 0o600)
        except OSError:
            pass
        keys.set_pin(pin)
    except BaseException:                       # leave nothing half set up
        if vault is not None:
            vault.close()
        for leftover in (path, _recovery_path(path)):
            leftover.unlink(missing_ok=True)
        keys.forget()
        raise
    return vault, passphrase


def open_vault(path, key_store: KeyStore, pin: str, now: datetime | None = None) -> SqlCipherVault | None:
    """Open the vault after checking the PIN (R7.3). Returns None for a wrong PIN; raises
    PinLocked during a lock and VaultLocked when this computer holds no key or PIN."""
    keys = VaultKeys(key_store)
    key = keys.vault_key()
    if key is None:
        raise VaultLocked("no vault key is set up on this computer")
    if not keys.check_pin(pin, now=now):
        return None
    return SqlCipherVault.open(path, key)


def recover_vault(path, key_store: KeyStore, passphrase: str, new_pin: str) -> SqlCipherVault:
    """Regain access with the recovery passphrase: puts the vault key back into the key store
    and sets a new PIN. Nothing is changed unless the passphrase opens the vault."""
    path = Path(path)
    check_pin_format(new_pin)
    try:
        record = json.loads(_recovery_path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    key = unwrap_key(record, passphrase)                  # raises RecoveryFailed
    vault = SqlCipherVault.open(path, key)                # raises VaultKeyError if the copy is for another vault
    keys = VaultKeys(key_store)
    keys.install_vault_key(key)
    keys.set_pin(new_pin)
    return vault
