"""Encrypted vault on SQLCipher (R7.1, R7.2, R7.4, SEC-4, spec section 9).

Holds the token lookup table, the originals and the reviewer decisions. The file is encrypted
with the 256-bit vault key from the operating system key store (keys.py); without the key it
cannot be read. Temporary data stays in memory and deleted rows are overwritten.

Timestamps are UTC. The retention period has no default: the clinic sets it at setup (D-8).
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import get_args

from sqlcipher3 import dbapi2 as sqlcipher

from contracts import TOKENIZED_CATEGORIES, FindingStatus, SourceType

from .keys import (
    KEY_BYTES, KeyStore, VaultKeys, VaultLocked, check_pin_format, new_recovery_passphrase, unwrap_key, wrap_key,
)
from .tokens import TOKEN_RE, new_token, normalize_value, restore_codes, tokens_in

SCHEMA_VERSION = 2
# Version 2 (QA-021): `token_documents` also holds the value as each document writes it and when,
# so a note gets its own spelling back. A version 1 vault gains the two columns when it is opened.
_UPGRADES = {"1": ("ALTER TABLE token_documents ADD COLUMN value TEXT",
                   "ALTER TABLE token_documents ADD COLUMN used_at TEXT")}
_MAX_ATTEMPTS = 100
_SCHEMA = """
CREATE TABLE documents (
  doc_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, source_type TEXT NOT NULL,
  original BLOB NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE TABLE tokens (
  token TEXT PRIMARY KEY, category TEXT NOT NULL, norm_key TEXT NOT NULL,
  value TEXT NOT NULL, created_at TEXT NOT NULL, last_used_at TEXT NOT NULL,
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
_SETTINGS = ("secure_delete", "temp_store", "foreign_keys")
_NONE = {"documents": 0, "tokens": 0, "decisions": 0}


class VaultKeyError(Exception):
    """The key does not open this vault file."""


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
            if not create and version in _UPGRADES:
                with self.batch() as db:
                    for statement in _UPGRADES[version]:
                        db.execute(statement)
                    self._set_meta("schema_version", str(SCHEMA_VERSION))
                version = self._meta("schema_version")
        except sqlcipher.DatabaseError:
            self._db.close()
            self._db = None
            raise VaultKeyError("this key does not open the vault") from None
        if version != str(SCHEMA_VERSION):
            self.close()
            raise VaultKeyError("this vault was made by a different version of the app")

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

    # -- the clinic's word lists (contract 0.9.0, D-47) ----------------------------------------
    def word_lists(self) -> dict:
        """{"always": [{"text", "category"}], "never": [text]}, stored encrypted with the vault."""
        with self.batch():
            raw = self._meta("word_lists")
        lists = json.loads(raw) if raw else {}
        return {"always": list(lists.get("always", [])), "never": list(lists.get("never", []))}

    def set_word_lists(self, lists: dict) -> None:
        value = json.dumps({"always": lists.get("always", []), "never": lists.get("never", [])}, ensure_ascii=False)
        with self.batch():
            self._set_meta("word_lists", value)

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

    # -- TokenVault ---------------------------------------------------------------------------
    def token_for(self, category: str, value: str, doc_id: str, now: datetime | None = None) -> str:
        if category not in TOKENIZED_CATEGORIES:
            raise ValueError(f"category {category!r} is not tokenized")
        norm = normalize_value(category, value)
        if not norm:
            raise ValueError("cannot issue a token for an empty value")
        stamp = _stamp(now)
        with self.batch() as db:
            row = db.execute("SELECT token FROM tokens WHERE category = ? AND norm_key = ?", (category, norm)).fetchone()
            if row:
                token = row[0]
                db.execute("UPDATE tokens SET last_used_at = max(last_used_at, ?) WHERE token = ?", (stamp, token))
            else:
                for _ in range(_MAX_ATTEMPTS):
                    token = new_token(category)                  # random; never derived from the value
                    if not db.execute("SELECT 1 FROM tokens WHERE token = ?", (token,)).fetchone():
                        break                                    # collision check before issue (spec 9.1)
                else:
                    raise RuntimeError("could not issue a unique token")
                db.execute("INSERT INTO tokens (token, category, norm_key, value, created_at, last_used_at) "
                           "VALUES (?, ?, ?, ?, ?, ?)", (token, category, norm, value.strip(), stamp, stamp))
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
            if not db.execute("SELECT 1 FROM tokens WHERE token = ?", (token,)).fetchone():
                return dict(_NONE)
            doc_ids = [r[0] for r in db.execute("SELECT doc_id FROM token_documents WHERE token = ?", (token,))]
            linked = set()
            for doc_id in doc_ids:
                linked.update(r[0] for r in db.execute("SELECT token FROM token_documents WHERE doc_id = ?", (doc_id,)))
            removed = self._delete_documents(db, doc_ids)
            for candidate in linked | {token}:
                still_used = db.execute("SELECT 1 FROM token_documents WHERE token = ?", (candidate,)).fetchone()
                if candidate == token or not still_used:
                    removed["tokens"] += db.execute("DELETE FROM tokens WHERE token = ?", (candidate,)).rowcount
            db.execute("DELETE FROM token_documents WHERE token NOT IN (SELECT token FROM tokens)")
            return removed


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
