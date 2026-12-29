"""Who may sign in to the clinic's server, and how (R1.3, SEC-8, D-2, D-62).

A manager adds a person and gets a first sign-in code, which the person uses once to choose a password and
to set up an authenticator app. After that a sign-in takes the login, the password and a six-digit code.
No manager ever knows a password, and a forgotten one is replaced the same way: a new first sign-in code.

A refused sign-in says only that it was refused: whether the login exists, or which part was wrong, is not
told. Five wrong tries in a row start a five-minute wait, for a login that belongs to nobody too.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from argon2 import PasswordHasher, Type
from argon2 import exceptions as argon2_errors

from contracts import LOGIN, ROLES
from deid.vault.clinic import Account, ClinicVault
from deid.vault.tokens import ALPHABET

from ..problems import Problem

SETUP, RECOVERY = "*setup", "*recovery"          # what else is counted beside logins; no login starts with a star


@dataclass(frozen=True)
class SignInRules:
    """The limits of sign-in."""

    password_min: int = 10
    password_max: int = 128
    wrong_max: int = 5
    wait_minutes: int = 5
    start_code_hours: int = 72               # a first sign-in code not used by then has to be made again
    enrolment_minutes: int = 15              # from choosing a password to the first code of the authenticator
    code_seconds: int = 30                   # RFC 6238
    code_window: int = 1                     # steps before and after, for a clock that is a little off


def _now() -> datetime:
    return datetime.now(timezone.utc)


# -- codes that are read aloud or typed once -------------------------------------------------------------
def new_code(groups: int = 4) -> str:
    """A random code of groups of four, without the letters O, I and L: 20 bits a group."""
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(groups))


def _plain(code) -> str:
    """A typed code as it was made: case, dashes and look-alike letters do not matter."""
    text = code if isinstance(code, str) else ""
    return "".join(ch for ch in text.upper().translate(str.maketrans("OIL", "011")) if ch.isalnum())


def digest(code: str) -> str:
    """What is kept of a random code: enough to know it again. The code has 80 bits, so it cannot be guessed back."""
    return hashlib.sha256(_plain(code).encode("ascii", "replace")).hexdigest()


def proof(account: Account) -> str:
    """Stands for the password and the authenticator an account has now: a sign-in made with others does not hold.
    Empty for an account that waits for its first sign-in."""
    if not account.password_hash or not account.totp_secret:
        return ""
    return hashlib.sha256(f"{account.password_hash} {account.totp_secret}".encode()).hexdigest()


# -- authenticator codes (RFC 6238) ----------------------------------------------------------------------
def authenticator_code(secret: str, step: int) -> str:
    """The six digits an authenticator app shows in time step `step` for a base32 `secret`."""
    mac = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    at = mac[-1] & 0x0F
    return f"{(struct.unpack('>I', mac[at:at + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def matching_step(secret: str, code, after: int, rules: SignInRules, now: float) -> int | None:
    """
    The time step a typed code belongs to.

    Args:
        secret (str): The account's.
        code (str): As typed; spaces do not matter.
        after (int): The last step used: a code works once.
        rules (SignInRules): The limits.
        now (float): Seconds since 1970.

    Returns:
        int | None: None when the code is not one of the steps around now, or was used before.
    """
    typed = "".join(ch for ch in code if not ch.isspace()) if isinstance(code, str) else ""
    current, found = int(now // rules.code_seconds), None
    for step in range(current - rules.code_window, current + rules.code_window + 1):
        same = hmac.compare_digest(authenticator_code(secret, step).encode(), typed.encode("utf-8"))
        if same and step > after:
            found = step
    return found


def authenticator_address(clinic: str, login: str, secret: str) -> str:
    """What the QR code holds: authenticator apps read it and show "ClinicSafeAI (clinic)"."""
    issuer = quote(f"ClinicSafeAI {clinic}".strip(), safe="")
    return f"otpauth://totp/{issuer}:{quote(login, safe='')}?secret={secret}&issuer={issuer}"


@dataclass
class _Enrolment:
    """A password chosen and an authenticator not yet proved: nothing of it is saved until its first code is right."""

    account_id: str
    password_hash: str
    secret: str
    until: datetime


class Accounts:
    """The people of the clinic. Every refusal is a `Problem`."""

    def __init__(self, vault: ClinicVault, rules: SignInRules = SignInRules()) -> None:
        self._vault, self._rules = vault, rules
        self._hasher = PasswordHasher(type=Type.ID)
        self.one_at_a_time = self._lock = threading.RLock()        # one password check at a time: each takes 64 MB
        self._pending: dict[str, _Enrolment] = {}
        self._nobody = self._hasher.hash(secrets.token_urlsafe(24))     # checked for a login that does not exist

    # -- wrong tries ----------------------------------------------------------------------------------
    def allowed(self, who: str) -> None:
        """Raises sign_in_wait while `who` must wait."""
        _, until = self._vault.attempts(who)
        # A wait that has much more left than it ever lasts was written while the server's clock was ahead.
        if until is not None and _now() < until <= _now() + 2 * timedelta(minutes=self._rules.wait_minutes):
            raise Problem("sign_in_wait", retry_after_seconds=max(1, int((until - _now()).total_seconds()) + 1))

    def wrong(self, who: str, code: str) -> Problem:
        """Counts a wrong try. Returns the refusal: `code`, or the wait when this try started it."""
        failed, until = self._vault.attempts(who)
        failed = 1 if until is not None else failed + 1          # a wait that is over starts a new count
        if failed < self._rules.wrong_max:
            self._vault.set_attempts(who, failed, None)
            return Problem(code)
        self._vault.set_attempts(who, 0, _now() + timedelta(minutes=self._rules.wait_minutes))
        return Problem("sign_in_wait", retry_after_seconds=self._rules.wait_minutes * 60)

    def right(self, who: str) -> None:
        self._vault.set_attempts(who, 0, None)

    # -- checks of what is typed --------------------------------------------------------------------------
    @staticmethod
    def _login(login) -> str:
        return " ".join(login.split()).lower() if isinstance(login, str) else ""

    def _new_password(self, password) -> str:
        if not isinstance(password, str) or not self._rules.password_min <= len(password) <= self._rules.password_max:
            raise Problem("invalid_password")
        return self._hasher.hash(password)

    def _password_right(self, hashed: str | None, password) -> bool:
        try:
            return self._hasher.verify(hashed or self._nobody, password if isinstance(password, str) else "") and bool(hashed)
        except (argon2_errors.VerificationError, argon2_errors.InvalidHashError):
            return False

    # -- signing in ------------------------------------------------------------------------------------------
    def sign_in(self, login, password, code, now: float | None = None) -> Account:
        """
        Checks a sign-in.

        Args:
            login (str): The person's login.
            password (str): The password.
            code (str): The six digits of the authenticator app.
            now (float | None): Seconds since 1970, for tests.

        Returns:
            Account: Whose it is.

        Raises:
            Problem: sign_in_refused whatever was wrong; sign_in_wait after five in a row.
        """
        who = self._login(login)[:40]
        with self._lock:
            self.allowed(who)
            account = self._vault.account_by_login(who)
            usable = account is not None and account.active and account.totp_secret is not None
            password_right = self._password_right(account.password_hash if usable else None, password)
            step = matching_step(account.totp_secret, code, account.totp_step, self._rules,
                                 time.time() if now is None else now) if usable else None
            if not (usable and password_right and step is not None):
                raise self.wrong(who, "sign_in_refused")
            self.right(who)
            account = replace(account, totp_step=step, last_sign_in=_now().isoformat(timespec="seconds"))
            self._vault.save_account(account)
            return account

    def confirm_password(self, account_id: str, password) -> None:
        """Asks for the password again before something that cannot be taken back. Counts like a sign-in."""
        with self._lock:
            account = self._require(account_id)
            self.allowed(account.login)
            if not self._password_right(account.password_hash, password):
                raise self.wrong(account.login, "wrong_password")
            self.right(account.login)

    def change_password(self, account_id: str, current, new) -> Account:
        with self._lock:
            hashed = self._new_password(new)
            self.confirm_password(account_id, current)
            account = replace(self._require(account_id), password_hash=hashed)
            self._vault.save_account(account)
            return account

    # -- the first sign-in --------------------------------------------------------------------------------------
    def begin(self, login, start_code, password) -> tuple[str, str]:
        """
        A person's first sign-in: the code from the manager and a password of one's own.

        Args:
            login (str): The person's login.
            start_code (str): The first sign-in code.
            password (str): The new password.

        Returns:
            tuple[str, str]: The enrolment, and the secret for the authenticator app.

        Raises:
            Problem: invalid_password; start_refused; sign_in_wait.
        """
        who = self._login(login)[:40]
        with self._lock:
            self.allowed(who)
            hashed = self._new_password(password)
            account = self._vault.account_by_login(who)
            until = datetime.fromisoformat(account.start_until) if account and account.start_until else None
            right = (account is not None and account.active and account.start_hash is not None and until is not None
                     and until > _now() and hmac.compare_digest(account.start_hash, digest(start_code)))
            if not right:
                raise self.wrong(who, "start_refused")
            self.right(who)
            return self._enrol(account, hashed)

    def _end_enrolments(self, account_id: str) -> None:
        """Whoever began a first sign-in with an earlier code cannot finish it."""
        self._pending = {k: e for k, e in self._pending.items() if e.until > _now() and e.account_id != account_id}

    def _enrol(self, account: Account, password_hash: str) -> tuple[str, str]:
        self._end_enrolments(account.account_id)
        enrolment, secret = secrets.token_urlsafe(32), base64.b32encode(secrets.token_bytes(20)).decode("ascii")
        self._pending[enrolment] = _Enrolment(account.account_id, password_hash, secret,
                                              _now() + timedelta(minutes=self._rules.enrolment_minutes))
        return enrolment, secret

    def finish(self, enrolment, code, now: float | None = None) -> Account:
        """
        The first code of the authenticator app ends the first sign-in.

        Raises:
            Problem: enrolment_over, when it took too long; code_refused; sign_in_wait.
        """
        with self._lock:
            pending = self._pending.get(enrolment) if isinstance(enrolment, str) else None
            account = self._vault.account(pending.account_id) if pending is not None and pending.until > _now() else None
            if account is None:
                raise Problem("enrolment_over")
            self.allowed(account.login)
            step = matching_step(pending.secret, code, 0, self._rules, time.time() if now is None else now)
            if step is None:
                raise self.wrong(account.login, "code_refused")
            self.right(account.login)
            del self._pending[enrolment]
            account = replace(account, password_hash=pending.password_hash, totp_secret=pending.secret, totp_step=step,
                              start_hash=None, start_until=None, last_sign_in=_now().isoformat(timespec="seconds"))
            self._vault.save_account(account)
            return account

    # -- managing ---------------------------------------------------------------------------------------------------
    def _require(self, account_id: str) -> Account:
        account = self._vault.account(account_id)
        if account is None:
            raise Problem("account_not_found")
        return account

    def all(self) -> list[Account]:
        return self._vault.accounts()

    def get(self, account_id: str) -> Account | None:
        return self._vault.account(account_id)

    def add(self, login, name, roles) -> tuple[Account, str]:
        """
        Adds a person.

        Args:
            login (str): Three to forty letters, digits, dots, dashes or underscores.
            name (str): The person's name, as the shared files show it.
            roles (list[str]): Of contracts.ROLES; at least one.

        Returns:
            tuple[Account, str]: The account, and the first sign-in code to hand over: shown once.

        Raises:
            Problem: invalid_account; login_taken.
        """
        login, name = self._login(login), " ".join(name.split()) if isinstance(name, str) else ""
        chosen = self._roles(roles)
        if not LOGIN.fullmatch(login) or not 1 <= len(name) <= 80:
            raise Problem("invalid_account")
        with self._lock:
            if self._vault.account_by_login(login) is not None:
                raise Problem("login_taken")
            code = new_code()
            account = Account("u" + secrets.token_hex(6), login, name, chosen, created_at=_now().isoformat(timespec="seconds"),
                              start_hash=digest(code), start_until=self._start_until())
            self._vault.save_account(account)
            return account, code

    def _start_until(self) -> str:
        return (_now() + timedelta(hours=self._rules.start_code_hours)).isoformat(timespec="seconds")

    @staticmethod
    def _roles(roles) -> tuple[str, ...]:
        if not isinstance(roles, (list, tuple)) or not roles or not set(map(str, roles)) <= set(ROLES):
            raise Problem("invalid_account")
        return tuple(r for r in ROLES if r in roles)

    def reset(self, account_id: str) -> tuple[Account, str]:
        """A new first sign-in code, for a forgotten password or a lost phone. The old password and
        authenticator stop working at once."""
        with self._lock:
            account, code = self._require(account_id), new_code()
            self._end_enrolments(account_id)
            account = replace(account, password_hash=None, totp_secret=None, totp_step=0, start_hash=digest(code),
                              start_until=self._start_until())
            self._vault.save_account(account)
            self.right(account.login)                # a wait after wrong tries does not outlast the reset
            return account, code

    def change(self, account_id: str, roles=None, active: bool | None = None) -> Account:
        """
        Gives a person other roles, or stops or allows the sign-in.

        Raises:
            Problem: last_manager, when nobody who can sign in would manage the server.
        """
        with self._lock:
            account = self._require(account_id)
            changed = replace(account, roles=account.roles if roles is None else self._roles(roles),
                              active=account.active if active is None else active)
            self._keep_a_manager(account_id, changed)
            if not changed.active:
                self._end_enrolments(account_id)
            self._vault.save_account(changed)
            return changed

    def remove(self, account_id: str) -> Account:
        with self._lock:
            account = self._require(account_id)
            self._keep_a_manager(account_id, None)
            self._end_enrolments(account_id)
            self._vault.remove_account(account_id, remember=True)
            return account

    def _keep_a_manager(self, account_id: str, changed: Account | None) -> None:
        after = [changed if a.account_id == account_id else a for a in self._vault.accounts()]
        if not any(a is not None and a.active and "manage" in a.roles and a.totp_secret for a in after):
            raise Problem("last_manager")
