"""The clinic server's vault: one set of codes and names for everyone, with the accounts and the shared
files beside them (R1.3, R7, SEC-4, SEC-8, D-62).

It is the desktop vault (store.py) with five more tables, made when the file is opened here, so a desktop
vault keeps its schema. Everything in it is encrypted with the vault key: the accounts' authenticator
secrets, the server's own certificate key and the coded downloads people find under Shared files.

A shared file is the approved download exactly as it was saved: codes in place of names. The names it
stands for are the vault's, so whoever may restore names can have it with the real ones, and the file it was
made from is kept beside it (the desktop vault's `documents`), for the same people and just as long.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from sqlcipher3 import dbapi2 as sqlcipher

from contracts import ROLES, TOKENIZED_CATEGORIES

from ..names import NAME_TYPES
from .keys import (
    KEY_BYTES, KeyStore, RecoveryFailed, VaultKeys, VaultLocked, new_recovery_passphrase, unwrap_key, wrap_key,
)
from .store import SqlCipherVault, VaultOutOfReach, _stamp, write_recovery
from .tokens import TOKEN_RE, normalize_value, person_key, stored_keys

_TABLES = (
    "CREATE TABLE IF NOT EXISTS accounts (account_id TEXT PRIMARY KEY, login TEXT NOT NULL UNIQUE, name TEXT NOT NULL, "
    "roles TEXT NOT NULL, active INTEGER NOT NULL, password_hash TEXT, totp_secret TEXT, totp_step INTEGER NOT NULL, "
    "start_hash TEXT, start_until TEXT, created_at TEXT NOT NULL, last_sign_in TEXT)",
    "CREATE TABLE IF NOT EXISTS attempts (who TEXT PRIMARY KEY, failed INTEGER NOT NULL, wait_until TEXT, "
    "at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS shared_files (file_id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, name TEXT NOT NULL, "
    "kind TEXT NOT NULL, source_type TEXT NOT NULL, data BLOB NOT NULL, codes INTEGER NOT NULL, made_by TEXT NOT NULL, "
    "made_at TEXT NOT NULL, original_kind TEXT NOT NULL, UNIQUE (doc_id, kind))",
    "CREATE INDEX IF NOT EXISTS shared_files_made ON shared_files (made_at)",
    # people who were removed: the activity log goes on naming them (SEC-3)
    "CREATE TABLE IF NOT EXISTS former_accounts (account_id TEXT PRIMARY KEY, name TEXT NOT NULL, removed_at TEXT NOT NULL)",
    # codes of deleted patients, without what they stood for: names brought over (`take_codes`) do not bring them back (R7.4)
    "CREATE TABLE IF NOT EXISTS deleted_codes (token TEXT PRIMARY KEY, deleted_at TEXT NOT NULL)",
)
UNTIL_REMOVED = 0                  # days: a clinic keeps its files until somebody removes them, unless a manager sets a period (D-69)
_LONGEST_VALUE = 1000              # of a name or number another vault holds: an address is the longest there is
_NAME = re.compile(r"[^\W\d_](?:[^\W\d_]|[\s.,'’()-])*")          # what a name is written with: no digit and no other sign
_MAX_ATTEMPT_ROWS = 2000          # names tried at sign-in that belong to nobody must not fill the vault
_ACCOUNT_COLUMNS = ("account_id, login, name, roles, active, password_hash, totp_secret, totp_step, start_hash, "
                    "start_until, created_at, last_sign_in")


@dataclass(frozen=True)
class Account:
    """One person who may sign in. The hashes and the secret never leave the server."""

    account_id: str
    login: str
    name: str
    roles: tuple[str, ...]
    active: bool = True
    password_hash: str | None = None
    totp_secret: str | None = None
    totp_step: int = 0                   # the last authenticator code's time step: a code is used once
    start_hash: str | None = None        # of the first sign-in code, while it waits to be used
    start_until: str | None = None
    created_at: str = ""
    last_sign_in: str | None = None

    def __repr__(self) -> str:
        return f"Account({self.account_id})"          # never a hash or a secret in a traceback


@dataclass(frozen=True)
class SharedFile:
    """An approved download the clinic can find. `patients` holds real names and is filled only for a
    person who may restore them."""

    file_id: str
    name: str
    kind: str
    source_type: str
    size: int
    codes: int
    made_by: str
    made_at: str
    original: bool = False               # the file it was made from is still here, for a person who may see names
    patients: tuple[str, ...] = ()

    def json(self) -> dict:
        return {**asdict(self), "patients": list(self.patients)}


@dataclass(frozen=True)
class SavedCode:
    """A code of another vault, read and checked."""

    code: str
    category: str
    value: str
    used: datetime
    files: tuple[tuple[str, str, datetime], ...]

    def __repr__(self) -> str:
        return "SavedCode()"


def _same_or(value: str, category: str, written: str) -> str:
    """How a file is said to write a value, when that says no more and nothing else than the value: the same person in another
    order or with a title or an initial, the same number with other signs. Otherwise the value itself: what stands here is put
    into every file that is restored."""
    same = normalize_value(category, written) == normalize_value(category, value)
    if category in NAME_TYPES:
        keys = person_key(written), person_key(value)
        # Compared as 1.7.0 did: it gave "John A. Smith" and "John B. Smith" one code, and what each file wrote is the right name (D-70).
        older = [stored_keys(key)[1] for key in keys] if all(keys) else ["", ""]
        same = _NAME.fullmatch(written) and (same or " " in older[0] and older[0] == older[1])
    elif category == "IP":                                  # its dots are part of it: 1.23.4.5 is not 12.3.4.5
        same = re.findall(r"\w+", written.casefold()) == re.findall(r"\w+", value.casefold())
    else:
        same = same and _letters(written) == _letters(value)
    return written if same else value


def _letters(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalpha())


def _saved_code(entry, now: datetime) -> SavedCode | None:
    """One entry of `SqlCipherVault.codes`, or None for anything else."""
    def text(value, longest: int) -> str:
        if not isinstance(value, str) or not 0 < len(value.strip()) <= longest:
            raise ValueError
        value.encode()                           # half a character can be sent and not be kept: a ValueError too
        return value.strip()

    def day(value) -> datetime:
        return min(datetime.fromisoformat(text(value, 40)).astimezone(timezone.utc), now)

    try:
        code = text(entry["code"], 40)
        match = TOKEN_RE.fullmatch(code)
        if match is None or match.group(1) not in TOKENIZED_CATEGORIES or not isinstance(entry["files"], list):
            return None
        value, used = text(entry["value"], _LONGEST_VALUE), day(entry["used"])
        files = tuple((text(doc_id, 80), _same_or(value, match.group(1), text(written or value, _LONGEST_VALUE)), day(at) if at else used)
                      for doc_id, written, at in entry["files"])
    except (ValueError, TypeError, KeyError, OverflowError):
        return None
    return SavedCode(code, match.group(1), value, used, files)


class ClinicVault(SqlCipherVault):
    """The vault of a clinic server."""

    LEAST_DAYS = UNTIL_REMOVED

    def __init__(self, path, key: bytes, create: bool) -> None:
        super().__init__(path, key, create)
        try:
            with self.batch() as db:
                for statement in _TABLES:
                    db.execute(statement)
        except sqlcipher.OperationalError as exc:
            self.close()
            raise VaultOutOfReach("the vault cannot be read or written now") from exc

    def __repr__(self) -> str:
        return "ClinicVault()"

    # -- the server's own settings --------------------------------------------------------------
    def setting_text(self, name: str) -> str | None:
        """A setting of the server, such as its name or its certificate; None when it was never set."""
        with self.batch():
            return self._meta(f"clinic.{name}")

    def set_setting_text(self, name: str, value: str | None) -> None:
        with self.batch() as db:
            if value is None:
                db.execute("DELETE FROM meta WHERE name = ?", (f"clinic.{name}",))
            else:
                self._set_meta(f"clinic.{name}", value)

    # -- accounts -------------------------------------------------------------------------------
    @staticmethod
    def _account(row) -> Account | None:
        if row is None:
            return None
        values = list(row)
        values[3], values[4] = tuple(r for r in ROLES if r in json.loads(values[3])), bool(values[4])
        return Account(*values)

    def accounts(self) -> list[Account]:
        with self.batch() as db:
            rows = db.execute(f"SELECT {_ACCOUNT_COLUMNS} FROM accounts ORDER BY created_at, rowid").fetchall()
        return [self._account(row) for row in rows]

    def account(self, account_id: str) -> Account | None:
        with self.batch() as db:
            return self._account(db.execute(f"SELECT {_ACCOUNT_COLUMNS} FROM accounts WHERE account_id = ?",
                                            (account_id,)).fetchone())

    def account_by_login(self, login: str) -> Account | None:
        with self.batch() as db:
            return self._account(db.execute(f"SELECT {_ACCOUNT_COLUMNS} FROM accounts WHERE login = ?",
                                            (login,)).fetchone())

    def save_account(self, account: Account) -> None:
        """
        Adds an account, or replaces everything kept of it.

        Args:
            account (Account): With a known set of roles.

        Raises:
            ValueError: For an unknown role.
        """
        if not set(account.roles) <= set(ROLES):
            raise ValueError("unknown role")
        values = (account.account_id, account.login, account.name, json.dumps(sorted(account.roles)), int(account.active),
                  account.password_hash, account.totp_secret, account.totp_step, account.start_hash, account.start_until,
                  account.created_at or _stamp(None), account.last_sign_in)
        with self.batch() as db:
            db.execute(f"INSERT INTO accounts ({_ACCOUNT_COLUMNS}) VALUES ({','.join('?' * len(values))}) "
                       "ON CONFLICT (account_id) DO UPDATE SET login = excluded.login, name = excluded.name, "
                       "roles = excluded.roles, active = excluded.active, password_hash = excluded.password_hash, "
                       "totp_secret = excluded.totp_secret, totp_step = excluded.totp_step, start_hash = excluded.start_hash, "
                       "start_until = excluded.start_until, last_sign_in = excluded.last_sign_in", values)

    def remove_account(self, account_id: str, remember: bool = False) -> bool:
        """Removes an account. With `remember` its name stays for the activity log, without login or secrets."""
        with self.batch() as db:
            if remember:
                db.execute("INSERT OR REPLACE INTO former_accounts (account_id, name, removed_at) "
                           "SELECT account_id, name, ? FROM accounts WHERE account_id = ?", (_stamp(None), account_id))
            return bool(db.execute("DELETE FROM accounts WHERE account_id = ?", (account_id,)).rowcount)

    def former_accounts(self) -> dict[str, str]:
        """The names of people who were removed, by account id, the latest first."""
        with self.batch() as db:
            return dict(db.execute("SELECT account_id, name FROM former_accounts ORDER BY removed_at DESC, rowid DESC").fetchall())

    # -- wrong tries ----------------------------------------------------------------------------
    def attempts(self, who: str) -> tuple[int, datetime | None]:
        """How many wrong tries `who` has in a row, and until when it must wait."""
        with self.batch() as db:
            row = db.execute("SELECT failed, wait_until FROM attempts WHERE who = ?", (who,)).fetchone()
        return (row[0], datetime.fromisoformat(row[1]) if row[1] else None) if row else (0, None)

    def set_attempts(self, who: str, failed: int, wait_until: datetime | None) -> None:
        with self.batch() as db:
            if failed == 0 and wait_until is None:
                db.execute("DELETE FROM attempts WHERE who = ?", (who,))
                return
            db.execute("INSERT INTO attempts (who, failed, wait_until, at) VALUES (?, ?, ?, ?) ON CONFLICT (who) DO UPDATE "
                       "SET failed = excluded.failed, wait_until = excluded.wait_until, at = excluded.at",
                       (who, failed, _stamp(wait_until) if wait_until else None, _stamp(None)))
            db.execute("DELETE FROM attempts WHERE who NOT IN (SELECT who FROM attempts ORDER BY at DESC, rowid DESC "
                       "LIMIT ?)", (_MAX_ATTEMPT_ROWS,))

    # -- shared files ---------------------------------------------------------------------------
    def share(self, doc_id: str, name: str, kind: str, source_type: str, data: bytes, codes: int, made_by: str,
              now: datetime | None = None, original: tuple[str, bytes] | None = None) -> str:
        """
        Keeps an approved download for the clinic. The same file downloaded again in the same type takes
        the place of the earlier one.

        Args:
            doc_id (str): The document, which links the file to its codes and its patient.
            name (str): The neutral name it was saved under.
            kind (str): The type of file: "docx", "pdf", ...
            source_type (str): The type of the file it was made from.
            data (bytes): The download as saved: codes only.
            codes (int): How many places hold a code or were taken out.
            made_by (str): The account.
            now (datetime | None): For tests.
            original (tuple[str, bytes] | None): The type and the bytes of the file it was made from. Kept once for a
                document, however many types of it are downloaded.

        Returns:
            str: Its id.
        """
        with self.batch() as db:
            row = db.execute("SELECT file_id FROM shared_files WHERE doc_id = ? AND kind = ?", (doc_id, kind)).fetchone()
            file_id = row[0] if row else "f" + secrets.token_hex(6)
            db.execute("INSERT INTO shared_files (file_id, doc_id, name, kind, source_type, data, codes, made_by, made_at, "
                       "original_kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (file_id) DO UPDATE SET name = excluded.name, "
                       "data = excluded.data, codes = excluded.codes, made_by = excluded.made_by, made_at = excluded.made_at",
                       (file_id, doc_id, name, kind, source_type, data, codes, made_by, _stamp(self._when(now)), original[0] if original else ""))
            if original and self.get_document(doc_id) is None:
                self.store_document(doc_id, hashlib.sha256(original[1]).hexdigest(), source_type, original[1], now)
            return file_id

    def shared_files(self, names: bool, query: str = "", limit: int = 500) -> tuple[list[SharedFile], int]:
        """
        The shared files, newest first.

        Args:
            names (bool): Whether the person may see real names: fills `patients` and lets `query` find
                a file by its patient.
            query (str): Words of the file name, a code, the maker's account id or, with `names`, a patient.
            limit (int): At most so many.

        Returns:
            tuple[list[SharedFile], int]: The files without their bytes, and how many there are in all.
        """
        wanted = " ".join(query.lower().split())
        with self.batch() as db:
            rows = db.execute("SELECT file_id, name, kind, source_type, length(data), codes, made_by, made_at, ? AND EXISTS "
                              "(SELECT 1 FROM documents d WHERE d.doc_id = shared_files.doc_id), doc_id "
                              "FROM shared_files ORDER BY made_at DESC, rowid DESC", (names,)).fetchall()
            found, total = [], 0 if wanted else len(rows)
            for *facts, doc_id in rows if wanted else rows[:limit]:
                patients = self._patients_of(db, doc_id) if names else ()
                if wanted and not self._matches(db, doc_id, wanted, facts[1], facts[6], patients):
                    continue
                total += bool(wanted)
                if len(found) < limit:
                    found.append(SharedFile(*facts[:8], original=bool(facts[8]), patients=patients))
        return found, total

    @staticmethod
    def _patients_of(db, doc_id: str) -> tuple[str, ...]:
        """The document's patients, each as the document wrote the name, in the order they came."""
        rows = db.execute("SELECT coalesce(d.value, t.value) FROM token_documents d JOIN tokens t ON t.token = d.token "
                          "WHERE d.doc_id = ? AND t.category = 'PATIENT' ORDER BY d.rowid", (doc_id,)).fetchall()
        return tuple(dict.fromkeys(row[0] for row in rows))

    @staticmethod
    def _matches(db, doc_id: str, wanted: str, name: str, made_by: str, patients: tuple[str, ...]) -> bool:
        if wanted in name.lower() or wanted == made_by:
            return True
        code = wanted.strip("[]").upper()
        if "-" in code and db.execute("SELECT 1 FROM token_documents WHERE doc_id = ? AND token = ?",
                                      (doc_id, f"[{code}]")).fetchone():
            return True
        key = person_key(wanted)                       # "Lee, Sarah" finds "Dr. Sarah Lee"
        words = wanted.replace(",", " ").split()
        for patient in patients:
            written = normalize_value("PATIENT", patient)
            if (key is not None and person_key(patient) == key) or all(word in written for word in words):
                return True
        return False

    def shared_file(self, file_id: str) -> tuple[SharedFile, bytes] | None:
        with self.batch() as db:
            row = db.execute("SELECT file_id, name, kind, source_type, length(data), codes, made_by, made_at, data "
                             "FROM shared_files WHERE file_id = ?", (file_id,)).fetchone()
        return (SharedFile(*row[:8]), bytes(row[8])) if row else None

    def shared_original(self, file_id: str) -> tuple[str, str, bytes] | None:
        """The file a shared one was made from: (name of the shared file, type of the original, its bytes)."""
        with self.batch() as db:
            row = db.execute("SELECT s.name, s.original_kind, d.original FROM shared_files s JOIN documents d ON d.doc_id = s.doc_id "
                             "WHERE s.file_id = ?", (file_id,)).fetchone()
        return (row[0], row[1], bytes(row[2])) if row else None

    def shared_names_on(self, day: str) -> int:
        """The highest number of the neutral download names of `day` ("2026-12-23"), 0 when there is none."""
        with self.batch() as db:
            rows = db.execute("SELECT name FROM shared_files WHERE name LIKE ?", (f"deidentified_{day}_%",)).fetchall()
        numbers = [part for (name,) in rows if (part := name.rsplit("_", 1)[-1].split(".")[0]).isdigit()]
        return max(map(int, numbers), default=0)

    def unshare(self, file_id: str) -> bool:
        with self.batch() as db:
            gone = db.execute("DELETE FROM shared_files WHERE file_id = ?", (file_id,)).rowcount
            self._drop_originals(db)
            return bool(gone)

    @staticmethod
    def _drop_originals(db) -> None:
        """An original stays only as long as a file that was made from it is shared."""
        db.execute("DELETE FROM documents WHERE doc_id NOT IN (SELECT doc_id FROM shared_files)")

    def unshare_document(self, doc_id: str) -> int:
        """Every shared copy of a document, when its approval is taken back."""
        with self.batch() as db:
            gone = db.execute("DELETE FROM shared_files WHERE doc_id = ?", (doc_id,)).rowcount
            self._drop_originals(db)
            return gone

    # -- names saved on one computer ----------------------------------------------------------------
    def take_codes(self, codes: Sequence, account_id: str, now: datetime | None = None) -> dict[str, int]:
        """
        Takes over codes that a computer gave before it worked with the clinic's server, so that its files and the
        answers to them are restored here too (D-65). No code of the clinic is changed: later files go on with the
        clinic's own code for a person or number it knows, and the one brought over restores beside it.

        Args:
            codes (Sequence): As `SqlCipherVault.codes` lists them. Nothing in them is trusted.
            account_id (str): Who brings them. Their documents are kept apart under this id: they can never pass
                for a document of the clinic.
            now (datetime | None): For tests.

        Returns:
            dict: added; already (the same code is here); left (no code of a vault, or past the period the clinic keeps
            names); deleted (of a patient who was deleted here); clashes: the codes that stand for something else here.
            Only their own computer restores those.
        """
        counts: dict = {"added": 0, "already": 0, "left": 0, "deleted": 0, "clashes": []}
        with self.batch() as db:
            moment = self._when(now).astimezone(timezone.utc)
            oldest = self._cutoff(moment)
            for entry in codes:
                read = _saved_code(entry, moment)
                outcome = "left" if read is None or _stamp(read.used) <= oldest else self._take(db, read, account_id, _stamp(moment))
                if outcome == "clash":
                    counts["clashes"].append(read.code)
                else:
                    counts[outcome] += 1
        return counts

    def _take(self, db, new: SavedCode, account_id: str, stamp: str) -> str:
        category, norm = new.category, normalize_value(new.category, new.value)
        row = db.execute("SELECT value FROM tokens WHERE token = ?", (new.code,)).fetchone()
        if not norm:
            return "left"
        if row and normalize_value(category, row[0]) != norm:
            return "clash"
        if row is None and db.execute("SELECT 1 FROM deleted_codes WHERE token = ?", (new.code,)).fetchone():
            return "deleted"
        if row is None:
            known = db.execute("SELECT 1 FROM tokens WHERE category = ? AND norm_key = ?", (category, norm)).fetchone()
            # A second code for a value the clinic has: under a key that no lookup makes, so the clinic's stays the one
            # given to later files. Dated today, so that of a person's codes the clinic's is the older one.
            db.execute("INSERT INTO tokens (token, category, norm_key, value, created_at, last_used_at) VALUES (?, ?, ?, ?, ?, ?)",
                       (new.code, category, f"{norm}\n{new.code}" if known else norm, new.value, stamp, _stamp(new.used)))
            if category in NAME_TYPES:
                self._attach(new.code, new.value, stamp)
        for doc_id, value, used in new.files:              # a code that is here gives back what it gave: no other spelling of it
            db.execute("INSERT OR IGNORE INTO token_documents (token, doc_id, value, used_at) VALUES (?, ?, ?, ?)",
                       (new.code, f"{account_id}/{doc_id}", value if row is None else None, _stamp(used)))
        return "added" if row is None else "already"

    # -- deletion and retention -------------------------------------------------------------------
    def documents_of(self, token: str) -> set[str]:
        """The documents that hold a patient, under this code or another one of the same person."""
        with self.batch() as db:
            return {row[0] for row in db.execute(
                "SELECT DISTINCT d.doc_id FROM token_documents d JOIN tokens t ON t.token = d.token WHERE t.token = ? OR "
                "t.person_id = (SELECT person_id FROM tokens WHERE token = ?)", (token, token)).fetchall()}

    @staticmethod
    def _delete_documents(db, doc_ids: list[str]) -> dict[str, int]:
        """Counts files as a person does: one, with its original and every type it was downloaded in."""
        shared = [d for d in doc_ids if db.execute("DELETE FROM shared_files WHERE doc_id = ?", (d,)).rowcount]
        removed = SqlCipherVault._delete_documents(db, doc_ids)
        removed["documents"] = max(removed["documents"], len(shared))
        return removed

    def _delete_codes(self, db, codes: set[str]) -> int:
        """The codes of a patient, remembered as deleted: they are random and say nothing of whom they stood for."""
        stamp = _stamp(self._when(None))
        db.executemany("INSERT OR REPLACE INTO deleted_codes (token, deleted_at) VALUES (?, ?)", [(c, stamp) for c in codes])
        return SqlCipherVault._delete_codes(db, codes)

    def purge(self, now: datetime | None = None) -> dict[str, int]:
        """As the desktop vault, and the shared files and deleted codes older than the period (R7.4)."""
        moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        with self.batch() as db:
            cutoff = self._cutoff(moment)
            shared = db.execute("DELETE FROM shared_files WHERE made_at <= ?", (cutoff,)).rowcount
            self._drop_originals(db)
            db.execute("DELETE FROM deleted_codes WHERE deleted_at <= ?", (cutoff,))
            removed = super().purge(now=now)
            removed["documents"] += shared
            return removed

    # -- backup -----------------------------------------------------------------------------------
    def copy_to(self, path) -> None:
        """
        Writes a copy of the whole vault, encrypted with the same key.

        Args:
            path (Path): Where; must not exist yet.
        """
        with self._lock:
            self._db.execute("VACUUM INTO ?", (str(path),))


# -- the key: held by the server's own account, so the server opens its vault after a restart ---------
class VaultMissing(Exception):
    """This computer holds the key of a clinic vault and the vault file is gone. A new, empty vault is never
    made in its place: the newest copy (`ClinicVault.copy_to`) is to be put back."""


class _ServerEntries:
    """The server's entries in the operating system key store, apart from those of a desktop vault of the
    same user."""

    def __init__(self, store: KeyStore) -> None:
        self._store = store

    def get(self, name: str) -> str | None:
        return self._store.get(f"clinic-{name}")

    def set(self, name: str, value: str) -> None:
        self._store.set(f"clinic-{name}", value)

    def delete(self, name: str) -> None:
        self._store.delete(f"clinic-{name}")


def _record(path: Path) -> Path:
    return path.with_name(path.name + ".recovery")


def open_clinic_vault(path, key_store: KeyStore) -> ClinicVault:
    """
    Opens the server's vault, or makes an empty one at the first start.

    Args:
        path (Path): The vault file.
        key_store (KeyStore): Of the account the server runs under.

    Returns:
        ClinicVault: Open.

    Raises:
        VaultLocked: The file is here and its key is not (another computer or account): `recover_clinic_vault`.
        VaultMissing: The key is here and its file is not.
        VaultKeyError: The key opens another vault.
    """
    path, keys = Path(path), VaultKeys(_ServerEntries(key_store))
    key, begun = keys.vault_key(), path.with_name(path.name + ".new")
    if not path.is_file():
        # The vault is made under another name, its key is kept, and only then does it get its own name: a first
        # start that is cut off anywhere between is finished or begun again by the next one.
        if key is None:
            path.parent.mkdir(parents=True, exist_ok=True)
            begun.unlink(missing_ok=True)
            key = secrets.token_bytes(KEY_BYTES)
            ClinicVault.create(begun, key, UNTIL_REMOVED).close()
            keys.install_vault_key(key)
        elif not begun.is_file():
            raise VaultMissing("the clinic's vault is not where it was")
        begun.replace(path)
    if key is None:
        raise VaultLocked("this computer holds no key for the clinic's vault")
    return ClinicVault.open(path, key)


def forget_clinic_key(key_store: KeyStore) -> None:
    """Starting again with an empty vault: the one before opens only with its recovery passphrase from now on."""
    VaultKeys(_ServerEntries(key_store)).forget()


def _opens(path: Path, key: bytes) -> bool:
    """Whether a key is that of a vault file. Changes nothing in it."""
    db = sqlcipher.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        db.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return True
    except sqlcipher.DatabaseError:
        return False
    finally:
        db.close()


def new_recovery(path, key_store: KeyStore, copies: Sequence[Path] = ()) -> str:
    """
    Makes a new recovery passphrase (R7.5). An earlier one opens neither the vault nor these copies any more.

    Args:
        path (Path): The vault.
        key_store (KeyStore): Of the account the server runs under.
        copies (Sequence[Path]): Copies of the vault (`copy_to`) that shall open with the new passphrase too.

    Returns:
        str: The passphrase, shown once and kept nowhere.
    """
    key = VaultKeys(_ServerEntries(key_store)).vault_key()
    if key is None:
        raise VaultLocked("this computer holds no key for the clinic's vault")
    passphrase = new_recovery_passphrase()
    wrapped = wrap_key(key, passphrase)
    write_recovery(Path(path), wrapped)
    for copy in copies:                                # one that is being read by another program keeps the old passphrase
        with contextlib.suppress(OSError):              # until the next copy: this passphrase has to reach the person
            if _opens(copy, key):
                write_recovery(copy, wrapped)
    return passphrase


def copy_opens(copy, passphrase: str) -> bool:
    """Whether a recovery passphrase opens a copy of the vault, with the record beside it. Changes nothing."""
    try:
        return _opens(Path(copy), unwrap_key(json.loads(_record(Path(copy)).read_text(encoding="utf-8")), passphrase))
    except (OSError, ValueError, RecoveryFailed):
        return False


def recovery_opens(path, key_store: KeyStore, passphrase: str) -> bool:
    """Whether the passphrase is this vault's: proof of who is asking when no manager can sign in."""
    try:
        record = json.loads(_record(Path(path)).read_text(encoding="utf-8"))
        key = unwrap_key(record, passphrase)
    except (OSError, ValueError, RecoveryFailed):
        return False
    return key == VaultKeys(_ServerEntries(key_store)).vault_key()


def recover_clinic_vault(path, key_store: KeyStore, passphrase: str) -> ClinicVault:
    """
    Opens a clinic vault copied to another computer, and keeps its key here.

    Raises:
        RecoveryFailed: The passphrase does not open it; nothing is changed.
        VaultKeyError: The copy of the key is another vault's.
    """
    path = Path(path)
    try:
        record = json.loads(_record(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    key = unwrap_key(record, passphrase)
    vault = ClinicVault.open(path, key)
    VaultKeys(_ServerEntries(key_store)).install_vault_key(key)
    return vault
