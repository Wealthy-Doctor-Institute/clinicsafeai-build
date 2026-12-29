"""Sign-ins that are open now (R1.3, SEC-7, SEC-8, D-62).

A session is a random number in a cookie the screen's own code cannot read. The server keeps only its
fingerprint, in memory: a restart signs everyone out. Each session has a file space of its own
(`ClinicService`), so what one person has open does not exist for another.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

COOKIE = "__Host-clinicsafeai"               # "__Host-": this server only, encrypted connections only


@dataclass(frozen=True)
class SessionLimits:
    idle_seconds: float = 15 * 60                # SEC-7, as the desktop app's lock
    longest_seconds: float = 12 * 60 * 60        # then the person signs in again, in use or not
    most_per_account: int = 4                    # the oldest is signed out by a fifth


@dataclass
class Session:
    """One open sign-in. `check` is sent back with every change (it proves the call comes from the screen); `proof`
    is that of the password and authenticator it was opened with (accounts.proof)."""

    account_id: str
    service: object                              # ClinicService
    proof: str = field(default="", repr=False)
    check: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    opened: float = field(default_factory=time.monotonic)
    used: float = field(default_factory=time.monotonic)
    used_at: float = field(default_factory=time.time)     # a monotonic clock may stand still while a computer sleeps

    def over(self, limits: SessionLimits) -> bool:
        idle = max(time.monotonic() - self.used, time.time() - self.used_at)
        return idle >= limits.idle_seconds or time.monotonic() - self.opened >= limits.longest_seconds

    def touch(self) -> None:
        self.used, self.used_at = time.monotonic(), time.time()


class Sessions:
    """Every open sign-in, by the fingerprint of its cookie."""

    def __init__(self, new_service: Callable[[str], object], limits: SessionLimits = SessionLimits()) -> None:
        self._new_service, self.limits = new_service, limits
        self._open: dict[str, Session] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _print(cookie: str) -> str:
        return hashlib.sha256(cookie.encode("utf-8", "replace")).hexdigest()

    def open(self, account_id: str, proof: str = "") -> tuple[str, Session]:
        """Signs a person in. Returns the cookie's value and the session."""
        cookie, session = secrets.token_urlsafe(32), Session(account_id, self._new_service(account_id), proof)
        with self._lock:
            mine = [k for k, s in self._open.items() if s.account_id == account_id]
            ended = [self._open.pop(k) for k in mine[:max(0, len(mine) - self.limits.most_per_account + 1)]]
            self._open[self._print(cookie)] = session
        self._end(ended)
        return cookie, session

    def get(self, cookie: str | None) -> Session | None:
        """The session of a cookie, marked as used; None for one that is unknown or over."""
        if not cookie:
            return None
        key = self._print(cookie)
        with self._lock:
            session = self._open.get(key)
            if session is not None and session.over(self.limits):
                del self._open[key]
            elif session is not None:
                session.touch()
                return session
        self._end([session] if session is not None else [])
        return None

    def close(self, cookie: str | None) -> bool:
        with self._lock:
            session = self._open.pop(self._print(cookie or ""), None)
        self._end([session] if session is not None else [])
        return session is not None

    def close_account(self, account_id: str, keep: Session | None = None) -> int:
        """Signs a person out everywhere, except in `keep`: other roles, another password, no account any more."""
        with self._lock:
            keys = [k for k, s in self._open.items() if s.account_id == account_id and s is not keep]
            ended = [self._open.pop(k) for k in keys]
        self._end(ended)
        return len(ended)

    def close_idle(self) -> list[str]:
        """Ends the sign-ins that are over. Returns the accounts, for the audit log."""
        with self._lock:
            keys = [k for k, s in self._open.items() if s.over(self.limits)]
            ended = [self._open.pop(k) for k in keys]
        self._end(ended)
        return [s.account_id for s in ended]

    def close_all(self) -> None:
        with self._lock:
            ended = list(self._open.values())
            self._open.clear()
        self._end(ended)

    def close_documents(self, doc_ids: set[str]) -> None:
        """Discards these files wherever they are open: their patient was deleted (R7.4)."""
        with self._lock:
            services = [s.service for s in self._open.values()]
        for service in services:
            service.close_documents(doc_ids)

    def count(self) -> int:
        with self._lock:
            return len(self._open)

    @staticmethod
    def _end(sessions: list[Session]) -> None:
        for session in sessions:
            session.service.close()                      # every file that was open is discarded (SEC-6)
