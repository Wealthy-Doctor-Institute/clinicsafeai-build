"""The one place where ClinicSafeAI may open a connection (SEC-1, SEC-9, D-62).

It connects to the clinic's own server and to nothing else: the address a person typed on this computer, and only
after the server has shown that it holds the authority whose check code the person typed with it. From then
on every call is made over TLS that accepts that authority alone, never the public ones of the operating
system. `tests/integration/test_repo_guards.py` keeps network libraries out of every other file.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
import threading
import time
from dataclasses import dataclass
from typing import Sequence
from urllib.parse import urlsplit

from .tls import check_code, only_first

PORT = 8443
CONNECT_SECONDS = 6                      # to find an address, reach it and see who answers there
NEXT_SECONDS = 3                         # for each further address of the same server
ADDRESSES = 5                            # of one server, tried in turn
PORT_SECONDS = 90                        # for the connections of a server that just ended
ANSWER_SECONDS = 900                     # a long file is checked in one call only by old clients; downloads can be slow
QUICK_SECONDS = 30                       # for what a server answers at once: who it is, who is signed in
AUTHORITY_PATH = "/clinic-server.pem"
_DATES = (9, 10)                         # OpenSSL: a certificate that is not valid yet, or no longer
_HOST = re.compile(r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*")


class Unreachable(Exception):
    """The clinic's server gave no answer, or not one of its own."""


class NotConnected(Unreachable):
    """Nothing took the connection, so nothing was sent: another address of the same server may be tried."""


class NotBelieved(NotConnected):
    """Something answers there and cannot show that it is the clinic's server. `why`: "other_server", or "date" when the
    date of one of the two computers is wrong."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


class WrongServer(Exception):
    """A server answered whose check code is not the one typed."""


@dataclass(frozen=True)
class Address:
    host: str
    port: int = PORT

    def text(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"


@dataclass(frozen=True)
class Answer:
    status: int
    headers: tuple[tuple[str, str], ...]
    body: bytes
    here: bool = False                   # it came from this very computer


def parse_address(text) -> Address:
    """
    The address a person typed: "clinic-pc", "192.168.1.20", with or without https:// and a port.

    Raises:
        ValueError: When it is no address.
    """
    typed = text.strip() if isinstance(text, str) else ""
    parts = urlsplit(typed if "//" in typed else f"//{typed}")
    host, port = parts.hostname or "", parts.port or PORT               # an impossible port raises ValueError
    if parts.scheme not in ("", "https") or parts.username or parts.path.strip("/") or parts.query or len(host) > 253:
        raise ValueError("not an address")
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        if not _HOST.fullmatch(host):
            raise ValueError("not an address") from None
    return Address(host, port)


def parse_addresses(text) -> list[Address]:
    """
    One address, or several of the same server as an invitation lists them: "clinic-pc, 192.168.1.20".

    Raises:
        ValueError: When there is none, or one of them is no address.
    """
    parts = [p for p in map(str.strip, re.split(r"[,;\n]", text)) if p] if isinstance(text, str) else []
    if not 1 <= len(parts) <= ADDRESSES:
        raise ValueError("not an address")
    return list(dict.fromkeys(parse_address(p) for p in parts))


def own_address() -> str | None:
    """The address this computer uses on its network now; None without a network. Answers at once."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:      # nothing is sent: it asks which address
            probe.connect(("192.0.2.1", 9))                                   # this computer would use (RFC 5737)
            address = probe.getsockname()[0]
    except OSError:
        return None
    return None if address in ("0.0.0.0", "127.0.0.1") else address


def own_hosts() -> list[str]:
    """The names and addresses this computer has on the clinic's network, for the server's certificate. A Mac is not
    asked for its other names: it looks for them on the network, for half a minute when nobody answers."""
    name, asks = socket.gethostname().split(".")[0], sys.platform != "darwin"
    hosts = [h.lower() for h in (name, f"{name}.local", socket.getfqdn() if asks else name) if _HOST.fullmatch(h) and h != "localhost"]
    now = own_address()                                       # first: the one the other computers reach it by
    found = {now}
    if asks:
        try:
            found.update(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
        except OSError:
            pass
    found -= {None, "0.0.0.0"}
    others = sorted(found - {"127.0.0.1"}, key=lambda address: (address != now, address))
    return list(dict.fromkeys(hosts + others + ["localhost", "127.0.0.1"]))


def take_port(host: str, port: int, seconds: float = PORT_SECONDS) -> socket.socket:
    """
    Takes the server's port before anything else is done, so that a second copy of the server ends before it touches
    the first one's files.

    Args:
        host (str): On which address.
        port (int): The port.
        seconds (float): How long to wait for a port that is not free though nobody answers there. Windows keeps one that was
            taken for one program alone until the last connection to it has ended, after an update a while longer than the
            program itself.

    Returns:
        socket.socket: Listening. Raises OSError when another program has the port.
    """
    until = time.monotonic() + seconds
    while True:
        # A Mac gives a port out twice when one program has it for this computer only and the other for every address.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as asking:
            asking.settimeout(1)
            if asking.connect_ex(("127.0.0.1", port)) == 0:
                raise OSError("somebody answers there")
        try:
            return _listening(host, port)
        except OSError:
            if time.monotonic() >= until:
                raise
        time.sleep(0.5)


def _listening(host: str, port: int) -> socket.socket:
    taken = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # Windows: nobody may share the port. Elsewhere: a port just let go of can be had again at once.
        taken.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
        taken.bind((host, port))
        taken.listen(100)
    except OSError:
        taken.close()
        raise
    return taken


def _numbers(address: Address, seconds: float) -> list[str]:
    """What an address stands for, IPv4 first: there the server listens (`take_port`). The system is asked on a thread of its
    own: for a name nobody knows it can take half a minute, and it takes no limit."""
    found: list[tuple] = []

    def ask() -> None:
        with contextlib.suppress(OSError, UnicodeError):
            found.extend(socket.getaddrinfo(address.host, address.port, type=socket.SOCK_STREAM))

    asking = threading.Thread(target=ask, name="clinicsafeai-name", daemon=True)
    asking.start()
    asking.join(seconds)
    return list(dict.fromkeys(info[4][0] for info in sorted(found, key=lambda info: info[0] != socket.AF_INET)))


def _connect(address: Address, context: ssl.SSLContext, seconds: float) -> ssl.SSLSocket:
    """A connection to a server that `context` accepts. Raises NotConnected after `seconds`, whatever took so long, and
    NotBelieved when only a server answered that it does not accept."""
    until, why, doubt = time.monotonic() + seconds, "gaierror", None
    for number in _numbers(address, seconds):
        if (left := until - time.monotonic()) <= 0:
            break
        try:
            raw = socket.create_connection((number, address.port), left)
        except OSError as exc:
            why = type(exc).__name__
            continue
        try:
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            raw.settimeout(max(0.1, until - time.monotonic()))
            return context.wrap_socket(raw, server_hostname=address.host)
        except OSError as exc:                                     # ssl.SSLError is one
            why = type(exc).__name__
            if isinstance(exc, ssl.SSLCertVerificationError):
                doubt = NotBelieved("date" if exc.verify_code in _DATES else "other_server")
            raw.close()
    raise doubt or NotConnected(why)


def to_itself(connected: socket.socket) -> bool:
    """Whether a connection ends on the computer it began on, by whatever name it was made: a computer that calls one of its
    own addresses calls from that same address."""
    mine, other = connected.getsockname()[0], connected.getpeername()[0]
    return mine == other or ipaddress.ip_address(other.split("%")[0]).is_loopback


def _ask(address: Address, context: ssl.SSLContext, method: str, path: str, headers: dict[str, str],
         body: bytes | None, wait: float = CONNECT_SECONDS, seconds: float = ANSWER_SECONDS) -> Answer:
    connection = http.client.HTTPSConnection(address.host, address.port, context=context)
    connection.sock = _connect(address, context, wait)
    try:
        here = to_itself(connection.sock)
        connection.sock.settimeout(seconds)
        connection.request(method, path, body=body, headers=headers)
        answer = connection.getresponse()
        return Answer(answer.status, tuple(answer.getheaders()), answer.read(), here)
    except (OSError, http.client.HTTPException) as exc:
        raise Unreachable(type(exc).__name__) from None
    finally:
        connection.close()


def learn(address: Address, typed_code: str) -> str:
    """
    Meets a server for the first time.

    Args:
        address (Address): Where it is.
        typed_code (str): The check code from the server's screen, however it was typed.

    Returns:
        str: The server's authority, PEM, to be kept on this computer.

    Raises:
        Unreachable: No ClinicSafeAI server there.
        WrongServer: Its check code is another.
    """
    stranger = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    stranger.check_hostname, stranger.verify_mode = False, ssl.CERT_NONE   # for this one public file: judged by the code
    # asked as "localhost", like every call of a Link: a server may not know yet by which address it was reached
    answer = _ask(address, stranger, "GET", AUTHORITY_PATH, {"Host": f"localhost:{address.port}"}, None, CONNECT_SECONDS, QUICK_SECONDS)
    try:
        authority = only_first(answer.body.decode("ascii"))                # what the code stands for, and nothing sent along
        code = check_code(authority)
    except (ValueError, UnicodeDecodeError):
        raise Unreachable("no ClinicSafeAI server") from None
    typed = "".join(ch for ch in typed_code.upper().translate(str.maketrans("OIL", "011")) if ch.isalnum())
    if answer.status != 200 or code.replace("-", "") != typed:
        raise WrongServer()
    Link(address, authority).call("GET", "/v1/session", seconds=QUICK_SECONDS)   # and it holds the key that goes with it
    return authority


class Link:
    """Calls to one server, known by its authority.

    The name in the certificate is not compared with the address typed. This authority signs for one server
    only and is the only one accepted, so whoever answers with its certificate is that server, also after it got
    another name or address on the clinic's network. The call is addressed to "localhost", a name every
    server has for itself."""

    def __init__(self, addresses: Address | Sequence[Address], authority: str) -> None:
        """
        Args:
            addresses (Address | Sequence[Address]): Of the one server, the best first. When nothing answers at one, the
                next is tried, and the one that answered is asked first from then on.
            authority (str): The server's authority, PEM.
        """
        self.addresses, self.authority = (addresses,) if isinstance(addresses, Address) else tuple(addresses), authority
        self.here = False                                                  # the last answer came from this very computer
        self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)            # asks for a certificate and checks it
        self._context.check_hostname = False
        self._context.minimum_version = ssl.TLSVersion.TLSv1_2
        self._context.load_verify_locations(cadata=only_first(authority))  # this authority, and no other

    def call(self, method: str, path: str, headers: dict[str, str] | None = None, body: bytes | None = None,
             seconds: float = ANSWER_SECONDS) -> Answer:
        """One call. Raises Unreachable when there is no answer from this very server: CONNECT_SECONDS and NEXT_SECONDS for each
        further address after it began, or `seconds` after the server was reached and fell silent."""
        addresses, wait, doubt = self.addresses, CONNECT_SECONDS, None
        for address in addresses:
            try:
                answer = _ask(address, self._context, method, path, {"Host": f"localhost:{address.port}", **(headers or {})}, body, wait,
                              seconds)
            except NotConnected as exc:
                wait, doubt = NEXT_SECONDS, exc if isinstance(exc, NotBelieved) else doubt
                continue                                                   # nothing was sent: no call is ever made twice
            if address != addresses[0]:
                self.addresses = (address, *(a for a in addresses if a != address))
            self.here = answer.here
            return answer
        raise doubt or NotConnected("no address answers")

    def json(self, method: str, path: str) -> dict:
        try:
            value = json.loads(self.call(method, path, seconds=QUICK_SECONDS).body)
        except ValueError:
            raise Unreachable("no ClinicSafeAI server") from None
        return value if isinstance(value, dict) else {}
