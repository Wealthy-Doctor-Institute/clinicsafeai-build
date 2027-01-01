"""A clinic for the production tests: its server as a process of its own, and people who work in joined apps
over real TLS connections (D-65). Synthetic people and files only.

The server is the shipped one (app/engine/clinic/start.py) with one difference: its key store is a file in the test's
folder, because a Linux bench has no Keychain or DPAPI and the key has to outlive a process that is killed.
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import random
import re
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.engine.clinic.accounts import authenticator_code  # noqa: E402
from app.engine.clinic.connection import Connection  # noqa: E402
from app.engine.problems import Problem  # noqa: E402

CHECK = "x-clinicsafeai-check"
PASSWORD = "correct horse 42"
CODE = re.compile(rb"\[[A-Z_]+-[0-9A-Z]{6}\]")
FIRST = ("Maria Omar Rosa Ivan Ann Priya Tomas Hana Ernest Grace Walter Lucia Kwame Ingrid Pedro Yuki Farah Dmitri Celeste Arjun "
         "Bridget Nikolai Amara Stefan Leila Hugo Noemi Tariq Sofia Magnus").split()
LAST = ("Gonzalez Delgado Petrov Nair Herrera Sato Hartmann Okafor Lindqvist Moreau Kowalski Haddad Ferreira Novak Castellanos "
        "Whitfield Abernathy Thackeray Villanueva Rasmussen Oyelaran Fitzgerald Marchetti Yamamoto Bergstrom Dubois Rahimi").split()


class FileKeyStore:
    """Test stand-in for the system's key store."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _all(self) -> dict:
        return json.loads(self._path.read_text()) if self._path.exists() else {}

    def get(self, name: str) -> str | None:
        return self._all().get(name)

    def set(self, name: str, value: str) -> None:
        waiting = self._path.with_suffix(".tmp")
        waiting.write_text(json.dumps({**self._all(), name: value}))
        waiting.replace(self._path)

    def delete(self, name: str) -> None:
        waiting = self._path.with_suffix(".tmp")
        waiting.write_text(json.dumps({k: v for k, v in self._all().items() if k != name}))
        waiting.replace(self._path)


@dataclass
class Server:
    """The server's process. `home` holds its vault, copies and log; `keys` its key store."""

    home: Path
    keys: Path
    port: int = 0                                           # 0: a free one
    models: bool = False
    before: tuple[str, ...] = ()                            # what runs it, such as "ip netns exec clinic"
    proc: subprocess.Popen | None = None

    def __post_init__(self) -> None:
        if not self.port:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                self.port = probe.getsockname()[1]

    def start(self, seconds: float = 120) -> "Server":
        env = {**os.environ, "DEID_DEV_ALLOW_UNENCRYPTED_DISK": "1"}
        env |= {"DEID_MODELS_DIR": os.environ.get("DEID_MODELS_DIR", "/home/claude/models")} if self.models else {"DEID_DEV_UNVERIFIED_MODELS": "1"}
        (self.home / "connect.json").unlink(missing_ok=True)
        self.log = open(self.keys.with_name("server.log"), "a")
        command = [*self.before, sys.executable, __file__, "--home", str(self.home), "--keys", str(self.keys), "--port", str(self.port)]
        self.proc = subprocess.Popen(command + (["--models"] if self.models else []), env=env, stdout=subprocess.DEVNULL, stderr=self.log, cwd=ROOT)
        atexit.register(self._end, self.proc)                # a test that fails leaves no server behind
        until = time.monotonic() + seconds
        while not (self.home / "connect.json").exists() or not self.answers():
            if self.proc.poll() is not None or time.monotonic() > until:
                raise RuntimeError(f"the server did not start: {self.keys.with_name('server.log').read_text()[-400:]}")
            time.sleep(0.1)
        return self

    def _end(self, proc: subprocess.Popen) -> None:
        if proc.poll() is None:
            self.kill()

    def answers(self) -> bool:
        if self.before:                                    # in a network of its own: asked from there by the test
            return True
        with socket.socket() as s:
            s.settimeout(1)
            return s.connect_ex(("127.0.0.1", self.port)) == 0

    @property
    def about(self) -> dict:
        return json.loads((self.home / "connect.json").read_text())

    @property
    def setup_code(self) -> str:
        return (self.home / "setup-code.txt").read_text().strip()

    def pid(self) -> int:
        """Of the server itself, not of what started it."""
        if not self.before:
            return self.proc.pid
        return int(subprocess.run(["pgrep", "-n", "-f", f"{__file__} --home {self.home}"], capture_output=True, text=True).stdout.split()[0])

    def kill(self) -> None:
        """As when the power goes: nothing is tidied up."""
        os.kill(self.pid(), signal.SIGKILL)
        self.proc.wait()

    def stop(self) -> None:
        if self.proc.poll() is None:
            os.kill(self.pid(), signal.SIGTERM)
            self.proc.wait(30)

    def memory(self) -> int:
        """Megabytes."""
        for line in Path(f"/proc/{self.pid()}/status").read_text().splitlines():
            if line.startswith("VmRSS"):
                return int(line.split()[1]) // 1024
        return 0


@dataclass
class Person:
    """Somebody in the app of a computer of their own, joined to the server."""

    login: str
    link: Connection
    secret: str = ""
    step: int = 0
    check: str = "none"
    times: dict[str, list[float]] = field(default_factory=dict)

    def call(self, method: str, path: str, body=None, kind: str = "application/json", name: str | None = None):
        """(status, headers, bytes) of one call; how long it took is kept under `name`."""
        data = b"" if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
        began = time.perf_counter()
        answer = self.link.pass_on(method, f"/v1{path}", {"content-type": kind, CHECK: self.check}, data)
        if name:
            self.times.setdefault(name, []).append(time.perf_counter() - began)
        return answer.status, dict(answer.headers), answer.body

    def json(self, method: str, path: str, body=None, name: str | None = None) -> dict:
        status, _, data = self.call(method, path, body, name=name)
        if status >= 400:
            raise Refused(status, data)
        return json.loads(data) if data else {}

    def code(self) -> str:
        """The next code of the authenticator; waits when the ones of this moment are used up."""
        now = int(time.time() // 30)
        self.step = max(self.step + 1, now)                 # not the one of before: it may end while the call is made
        if self.step > now + 1:
            time.sleep((self.step - now - 1) * 30 - time.time() % 30 + 0.5)
        return authenticator_code(self.secret, self.step)

    def first_sign_in(self, begun: dict) -> dict:
        self.secret, self.step = begun["secret"], 0
        return self._in(self.json("POST", "/session/start/finish", {"enrolment": begun["enrolment"], "code": self.code()}))

    def sign_in(self) -> dict:
        return self._in(self.json("POST", "/session", {"login": self.login, "password": PASSWORD, "code": self.code()}, name="sign in"))

    def _in(self, session: dict) -> dict:
        self.check = session["check"]
        return session

    def add_file(self, name: str, data: bytes) -> dict:
        edge = "lab-" + os.urandom(8).hex()
        body = (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/octet-stream'
                "\r\n\r\n").encode() + data + f"\r\n--{edge}--\r\n".encode()
        status, _, answer = self.call("POST", "/jobs", body, f"multipart/form-data; boundary={edge}", name="check a file")
        if status != 201:
            raise Refused(status, answer)
        return json.loads(answer)

    def share(self, name: str, data: bytes, fmt: str) -> tuple[str, bytes]:
        """Checks a file, hides what is asked about, approves and downloads it: (name, bytes)."""
        job = self.add_file(name, data)["job_id"]
        for unit in self.json("GET", f"/jobs/{job}/view", name="open the review")["units"]:
            for item in unit["highlights_original"]:
                if item["status"] == "review":
                    status, _, answer = self.call("POST", f"/jobs/{job}/findings/{item['finding_id']}", {"action": "remove", "scope": "same"}, name="a decision")
                    if status not in (200, 404, 409):            # decided already, with the others of its value
                        raise Refused(status, answer)
        self.json("POST", f"/jobs/{job}/approve", {"attestation": True}, name="approve")
        status, headers, out = self.call("POST", f"/jobs/{job}/export", {"format": fmt}, name="download")
        if status != 200:
            raise Refused(status, out)
        self.call("DELETE", f"/jobs/{job}")
        return re.search(r'filename="([^"]+)"', headers["content-disposition"]).group(1), out


class Refused(Exception):
    def __init__(self, status: int, body: bytes) -> None:
        try:
            self.code = json.loads(body).get("code", "?")
        except ValueError:
            self.code = "?"
        self.status = status
        super().__init__(f"{status} {self.code}")


def joined(server_address: str, check_code: str, login: str) -> Person:
    link = Connection(None)
    link.join(server_address, check_code)
    return Person(login, link)


def open_clinic(server: Server, address: str, people: int, roles=("check", "restore")) -> tuple[Person, list[Person], str]:
    """Sets the server up and adds people: (the manager, the people, the recovery passphrase)."""
    code = server.about["check_code"]
    boss = joined(address, code, "sarah.lee")
    begun = boss.json("POST", "/clinic/setup", {"setup_code": server.setup_code, "clinic": "Hill Street Clinic", "name": "Dr. Sarah Lee",
                                                "login": "sarah.lee", "password": PASSWORD, "retention_days": 365})
    passphrase = boss.first_sign_in(begun)["recovery_passphrase"]
    return boss, [add_person(boss, address, code, f"person{n:02d}", roles) for n in range(people)], passphrase


def add_person(boss: Person, address: str, check_code: str, login: str, roles=("check", "restore")) -> Person:
    start = boss.json("POST", "/accounts", {"login": login, "name": f"Person {login}", "roles": list(roles)})["start_code"]
    who = joined(address, check_code, login)
    who.first_sign_in(who.json("POST", "/session/start", {"login": login, "start_code": start, "password": PASSWORD}))
    return who


def invite(boss: Person, address: str, check_code: str, login: str, roles=("check", "restore")) -> str:
    """What the screen of `boss` gives a new person, as it writes it (app/ui/src/invitation.ts)."""
    start = boss.json("POST", "/accounts", {"login": login, "name": f"Person {login}", "roles": list(roles)})["start_code"]
    return (f"Invitation for Person {login}\nServer address: {address}\nCheck code: {check_code}\nLogin: {login}\n"
            f"First sign-in code: {start}\n")


def note(draw: random.Random) -> tuple[bytes, tuple[str, ...]]:
    """An invented note and the details in it that no download may hold."""
    first, last, other = draw.choice(FIRST), draw.choice(LAST), draw.choice(LAST)
    record, phone = f"{draw.randrange(4_000_000, 9_999_999)}", f"({draw.randrange(201, 989)}) 555-{draw.randrange(100, 9999):04d}"
    born = f"{draw.randrange(1, 13):02d}/{draw.randrange(1, 29):02d}/{draw.randrange(1938, 2004)}"
    text = (f"Patient: {first} {last}  MRN: {record}\nDOB: {born}  Phone: {phone}\nSeen by Dr. {draw.choice(FIRST)} {other} today.\n"
            f"Assessment: {draw.choice(['seropositive RA', 'gout', 'knee osteoarthritis', 'plaque psoriasis'])}; "
            f"{draw.choice(['methotrexate 15 mg weekly', 'allopurinol 100 mg daily', 'physical therapy twice a week'])}.\n"
            f"Plan: labs in {draw.randrange(4, 13)} weeks, call {first} with the results.\n")
    return text.encode(), (f"{first} {last}", record, phone, born)


def restarted(server: Server) -> None:
    server.start()


def summary(people: list[Person]) -> dict:
    """The times of everybody together, in seconds: how often, the middle, and the slowest of twenty."""
    out: dict[str, list[float]] = {}
    for who in people:
        for name, times in who.times.items():
            out.setdefault(name, []).extend(times)
    return {name: {"n": len(t), "middle": round(sorted(t)[len(t) // 2], 2), "of 20": round(sorted(t)[int(len(t) * 0.95)], 2), "slowest": round(max(t), 2)}
            for name, t in sorted(out.items())}


def main() -> int:
    """The server's process."""
    parser = argparse.ArgumentParser()
    for name in ("--home", "--keys", "--port"):
        parser.add_argument(name, required=True)
    parser.add_argument("--models", action="store_true")
    args = parser.parse_args()

    from app.engine.clinic import start

    start.key_store = lambda: FileKeyStore(Path(args.keys))
    running = start.build_server(home=Path(args.home), port=int(args.port), rules_only=not args.models,
                                 status=lambda m: print(m, file=sys.stderr, flush=True))
    running.run()
    return 0


__all__ = ["CODE", "Person", "Problem", "Refused", "Server", "add_person", "invite", "joined", "note", "open_clinic", "summary"]

if __name__ == "__main__":
    sys.exit(main())
