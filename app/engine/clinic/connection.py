"""An installed app that works on the clinic's server (R1.3, SEC-9, D-62).

The app keeps its own window and screen. Once it is joined to a server, every call of the screen is passed on
to that server over TLS and the answer handed back: files are checked there and names are kept there, and
nothing of them is written on this computer. What is kept here is where the server is and its public
certificate. The sign-in lives in this process's memory: closing the app ends it on this computer.
"""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import asdict, dataclass, replace
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from typing import Iterator

from contracts import CONTRACT_VERSION
from deid import __version__

from ..problems import Problem
from ..workspace import _write_atomic
from . import network
from .network import ADDRESSES, Address, Answer, Link, NotBelieved, Unreachable, WrongServer, learn, parse_address, parse_addresses
from .sessions import COOKIE

CHECK = "x-clinicsafeai-check"
WAYS_IN = ("/v1/session", "/v1/session/start")                            # where a password is sent
PASSED_ON = ("content-type", CHECK)                                       # of a call: nothing else leaves
BYTES_A_CALL = 4 * 1024 * 1024
CODES_A_CALL = 2000                                                       # of the names of this computer (D-65)
HANDED_BACK = ("content-type", "content-disposition", "x-restored-count", "x-unknown-count")


@dataclass(frozen=True)
class Joined:
    """The server this computer is joined to."""

    host: str
    port: int
    authority: str
    clinic: str = ""
    others: tuple[str, ...] = ()                 # further addresses of the same server, for when this one does not answer
    here: bool = False                           # it runs on this very computer, whatever name it was joined by


def _older(version) -> bool:
    """Whether the server is of an earlier version than this app: 1.7.0 before 1.7.1."""
    server, app = ([int(n) for n in re.findall(r"\d+", str(text))] for text in (version, __version__))
    return server < app


# Why a server that answers is not taken for the clinic's, by `NotBelieved.why`: what a person can do about it.
_NOT_BELIEVED = {
    "other_server": "This is not the server this computer was connected to. If the clinic's server was set up anew, choose "
                    "“Work on this computer only”, then connect again with a new invitation. If it was not, ask whoever "
                    "manages ClinicSafeAI.",
    "date": "The date of this computer or of the clinic's server is wrong, so they can't connect. Set the date and time on "
            "this computer, then on the server.",
}


def _no_answer(exc: Unreachable) -> Problem:
    """What the screen is told when the server gave no answer, or one that cannot be believed: `reasons` says which."""
    if isinstance(exc, NotBelieved):
        return Problem("clinic_unreachable", {exc.why: 1}, message=_NOT_BELIEVED[exc.why])
    return Problem("clinic_unreachable")


def _calls(codes: list[dict]) -> Iterator[bytes]:
    """The bodies that carry `codes` to the server, none too long for it: one, with nothing in it, for no codes."""
    waiting, size = [], 0
    for text in map(json.dumps, codes):
        if waiting and (len(waiting) == CODES_A_CALL or size + len(text) > BYTES_A_CALL):
            yield f'{{"codes": [{",".join(waiting)}]}}'.encode()
            waiting, size = [], 0
        waiting.append(text)
        size += len(text)
    yield f'{{"codes": [{",".join(waiting)}]}}'.encode()


class Connection:
    """Whether this app works on this computer or on the clinic's server."""

    def __init__(self, path: Path | None) -> None:
        """
        Args:
            path (Path | None): The file that remembers the server; None keeps it in memory (tests).
        """
        self._path, self._lock = path, threading.Lock()
        self._cookie: str | None = None
        self._joined, self._link, self._lost = None, None, False
        if path is not None and path.exists():
            try:
                kept = json.loads(path.read_text(encoding="utf-8"))
                known = {"here": kept.get("host") in ("localhost", "127.0.0.1")}          # until 1.7.0 it was not written down
                self._joined = Joined(**{**known, **kept, "others": tuple(kept.get("others", ()))})
                self._link = self._linked()
            except (OSError, ValueError, TypeError, AttributeError):     # said, not passed over: names saved on this
                self._joined, self._link, self._lost = None, None, True   # computer are not the clinic's

    def _linked(self) -> Link | None:
        joined = self._joined
        if joined is None:
            return None
        return Link([Address(joined.host, joined.port), *map(parse_address, joined.others)], joined.authority)

    @property
    def active(self) -> bool:
        return self._link is not None

    def json(self) -> dict:
        joined = self._joined
        if joined is None:
            return {"mode": "computer", **({"lost": True} if self._lost else {})}
        return {"mode": "clinic", "clinic": joined.clinic, "address": Address(joined.host, joined.port).text(), "here": joined.here}

    def join(self, address, code) -> None:
        """
        Joins this app to a server.

        Args:
            address (str): As the server shows it; several, with commas between, are tried in turn.
            code (str): The server's check code.

        Raises:
            Problem: invalid_address, clinic_unreachable, wrong_server, clinic_other_version.
        """
        try:
            addresses = parse_addresses(address)
        except ValueError:
            raise Problem("invalid_address") from None
        link, session = self._meet(addresses, code if isinstance(code, str) else "")
        self._same_version(session, link.here)
        (where,), clinic = link.addresses, str(session.get("clinic", ""))
        others = tuple(a.text() for a in addresses if a != where)
        with self._lock:
            self._joined, self._cookie = Joined(where.host, where.port, link.authority, clinic, others, link.here), None
            self._link, self._lost = self._linked(), False
            self._write()

    @staticmethod
    def _meet(addresses: list[Address], code: str) -> tuple[Link, dict]:
        """The first of the addresses where the server with this check code is: a link to it there, and its session."""
        seen = Problem("clinic_unreachable")
        for where in addresses:
            try:
                link = Link(where, learn(where, code))
                return link, link.json("GET", "/v1/session")
            except WrongServer:
                seen = Problem("wrong_server")
            except NotBelieved as exc:                                    # its check code is right: only the date is left
                seen = _no_answer(exc)
            except Unreachable:
                pass
        raise seen

    def _write(self) -> None:
        if self._path is not None:
            _write_atomic(self._path, asdict(self._joined))

    def _remember(self, link: Link, **found) -> None:
        """Writes down what was found out about the server. `link` made the call: an answer that comes after another server was
        joined says nothing of that one."""
        with self._lock:
            joined = self._joined
            if joined is None or joined.authority != link.authority or (now := replace(joined, **found)) == joined:
                return
            self._joined = now
            if (now.host, now.port, now.others) != (joined.host, joined.port, joined.others):
                self._link = self._linked()
            self._write()

    def _remember_addresses(self, session: dict, link: Link) -> None:
        """What the server says of its addresses to somebody signed in: this app finds it again after one of them changed. On
        the server's own computer the address it was joined by stays the first: it is always there, and the server does not
        list "localhost"."""
        joined, told = self._joined, session.get("addresses")
        if joined is None or not isinstance(told, list):
            return
        try:
            first, port = Address(joined.host, joined.port) if joined.here else link.addresses[0], int(session["port"])
            texts = [a.text() for a in dict.fromkeys(Address(parse_address(h).host, port) for h in told if isinstance(h, str)) if a != first]
        except (ValueError, KeyError, TypeError):
            return
        self._remember(link, host=first.host, port=first.port, others=tuple(texts[:ADDRESSES - 1]))

    def leave(self) -> None:
        """Back to the names saved on this computer, at once. The sign-in on the server is ended behind it, if it still answers."""
        with self._lock:
            link, cookie = self._link, self._cookie
            self._joined, self._link, self._cookie, self._lost = None, None, None, False
            if self._path is not None and self._path.exists():
                os.unlink(self._path)
        if link is not None and cookie is not None:
            threading.Thread(target=self._sign_out, args=(link, cookie), name="clinicsafeai-goodbye", daemon=True).start()

    @staticmethod
    def _sign_out(link: Link, cookie: str) -> None:
        headers = {"Cookie": f"{COOKIE}={cookie}"}
        try:
            check = json.loads(link.call("GET", "/v1/session", headers, seconds=network.QUICK_SECONDS).body).get("check", "")
            link.call("DELETE", "/v1/session", {**headers, CHECK: check}, seconds=network.QUICK_SECONDS)
        except (Unreachable, ValueError, AttributeError):
            pass                                                            # the server ends it by itself when unused

    def pass_on(self, method: str, target: str, headers: dict[str, str], body: bytes) -> Answer:
        """
        One call of the screen, made on the server.

        Args:
            method (str): GET, POST, ...
            target (str): Path and query.
            headers (dict[str, str]): Of the call, names in lower case; those in PASSED_ON go along.
            body (bytes): Of the call.

        Returns:
            Answer: With the headers of HANDED_BACK only.

        Raises:
            Problem: clinic_unreachable, clinic_other_version.
        """
        link = self._link
        if link is None:
            raise Problem("clinic_unreachable")
        sent = {name: headers[name] for name in PASSED_ON if name in headers}
        if self._cookie is not None:
            sent["Cookie"] = f"{COOKIE}={self._cookie}"
        if target == "/v1/session" and method == "DELETE":
            self._cookie = None                  # signed out on this computer, whether the server hears it or not
        looks = target == "/v1/session" and method == "GET"
        if method == "POST" and target in WAYS_IN:
            self._ask_version(link)
        try:
            answer = link.call(method, target, sent, body if body or method != "GET" else None,
                               network.QUICK_SECONDS if looks else network.ANSWER_SECONDS)
        except Unreachable as exc:
            raise _no_answer(exc) from None
        if (joined := self._joined) is not None and joined.authority == link.authority:      # still the server that was asked
            self._keep_cookie(answer)
        if looks and answer.status == 200:
            self._remember(link, here=answer.here)                          # first: of an older server the screen asks it
            self._remember_addresses(self._checked(answer), link)
        kept = tuple((name.lower(), value) for name, value in answer.headers if name.lower() in HANDED_BACK)
        return Answer(answer.status, kept, answer.body)

    def bring_names(self, codes: list[dict], check: str) -> dict | Answer:
        """
        Sends the codes this computer gave to the clinic's server, which takes them into its vault (D-65).

        Args:
            codes (list[dict]): As the vault of this computer lists them (deid/vault/store.py `codes`).
            check (str): The check value of the sign-in, as the screen sends it.

        Returns:
            dict | Answer: What the server answered, all calls together, or its answer when it refused.
        """
        counts: dict = {"added": 0, "already": 0, "left": 0, "deleted": 0, "clashes": []}
        for body in _calls(codes):
            answer = self.pass_on("POST", "/v1/clinic/names", {"content-type": "application/json", CHECK: check}, body)
            if answer.status != 200:
                return answer
            for name, count in json.loads(answer.body).items():
                counts[name] += count
        return counts

    def _keep_cookie(self, answer: Answer) -> None:
        """The session's cookie stays in this process: the screen never sees it."""
        for name, value in answer.headers:
            if name.lower() != "set-cookie":
                continue
            jar = SimpleCookie()
            try:
                jar.load(value)
            except CookieError:
                continue
            if COOKIE in jar:
                self._cookie = jar[COOKIE].value or None

    def _ask_version(self, link: Link) -> None:
        """Before a password goes out: the server may have been brought to another version while this app stayed open. Its new
        start signed everyone out, and only whoever opens the app would hear of it (R1.1)."""
        try:
            answer = link.call("GET", "/v1/session", seconds=network.QUICK_SECONDS)
        except Unreachable as exc:
            raise _no_answer(exc) from None
        if answer.status == 200:
            self._checked(answer)

    def _checked(self, answer: Answer) -> dict:
        """The server's session, once its version is this app's."""
        try:
            session = json.loads(answer.body)
            session.get("contract_version")
        except (ValueError, AttributeError):
            raise Problem("clinic_unreachable") from None
        self._same_version(session, answer.here)
        return session

    @staticmethod
    def _same_version(session: dict, here: bool) -> None:
        """Another contract is another language. On the server's own computer an app that is newer says so too, because there
        the person can bring the server up to date (R1.1); an older app there would only put it back."""
        if session.get("contract_version") != CONTRACT_VERSION or here and _older(session.get("engine_version")):
            raise Problem("clinic_other_version")
