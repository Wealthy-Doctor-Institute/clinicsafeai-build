"""A clinic server on the rules engine, called in-process. Synthetic people and notes only."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from app.engine.clinic import accounts
from app.engine.clinic.accounts import authenticator_code
from app.engine.clinic.app import CHECK_HEADER, create_clinic_app
from app.engine.clinic.server import ClinicServer, ServerFiles
from app.engine.main import default_registry
from app.launcher.native import NEUTRAL_NAME
from deid import __version__
from deid.engine import ClinicPrivacyEngine
from deid.vault.clinic import open_clinic_vault
from deid.vault.keys import MemoryKeyStore

BASE = "https://clinic-pc:8443"
PASSWORD = "correct horse 42"
NOTE = ("Patient: Maria Gonzalez  MRN: 4482913\n"
        "DOB: 03/14/1961  Phone: (419) 555-0182\n"
        "Assessment: seropositive RA; methotrexate 15 mg weekly.\n")
SEEDED = ("Maria", "Gonzalez", "4482913", "03/14/1961", "555-0182")


@dataclass
class Person:
    """Someone with a browser of their own at the clinic."""

    client: TestClient
    login: str
    secret: str = ""
    step: int = 0
    check: str = "none"
    account_id: str = ""

    def code(self) -> str:
        """The next code of the authenticator: a code works once, so each sign-in takes a later step."""
        self.step = max(self.step + 1, int(accounts.time.time() // 30) - 1)
        return authenticator_code(self.secret, self.step)

    def call(self, method: str, path: str, **kw):
        headers = {CHECK_HEADER: self.check, **kw.pop("headers", {})}
        answer = self.client.request(method, f"/v1{path}", headers=headers, **kw)
        # Whatever the server gives to be saved, the app's window has to save: it takes no name it does not know (native.py).
        name = re.search(r'filename="([^"]*)"', answer.headers.get("content-disposition", ""))
        assert name is None or NEUTRAL_NAME.fullmatch(name[1]), f"the app's window refuses to save {name[1]}"
        return answer

    def begin(self, start_code: str, password: str = PASSWORD):
        return self.call("POST", "/session/start", json={"login": self.login, "start_code": start_code, "password": password})

    def finish(self, begun: dict):
        self.secret, self.step = begun["secret"], 0
        return self._took(self.call("POST", "/session/start/finish", json={"enrolment": begun["enrolment"], "code": self.code()}))

    def sign_in(self, password: str = PASSWORD, code: str | None = None):
        body = {"login": self.login, "password": password, "code": self.code() if code is None else code}
        return self._took(self.call("POST", "/session", json=body))

    def _took(self, answer):
        if answer.status_code == 200:
            self.check, self.account_id = answer.json()["check"], answer.json()["user"]["account_id"]
        else:
            self.step -= 1                                   # a refused code was not used up
        return answer

    def upload(self, text: str = NOTE, name: str = "note.txt") -> dict:
        answer = self.call("POST", "/jobs", files={"file": (name, text.encode(), "text/plain")})
        assert answer.status_code == 201, answer.text
        return answer.json()

    def search(self, query: str = ""):
        return self.call("POST", "/shared/search", json={"query": query})

    def shares(self, text: str = NOTE, fmt: str = "txt") -> tuple[str, bytes]:
        """Checks a note, hides what is asked about, approves and downloads it: (job id, bytes)."""
        job = self.upload(text)
        for unit in self.call("GET", f"/jobs/{job['job_id']}/view").json()["units"]:
            for item in unit["highlights_original"]:
                if item["status"] == "review":
                    self.call("POST", f"/jobs/{job['job_id']}/findings/{item['finding_id']}", json={"action": "remove"})
        assert self.call("POST", f"/jobs/{job['job_id']}/approve", json={"attestation": True}).status_code == 200
        answer = self.call("POST", f"/jobs/{job['job_id']}/export", json={"format": fmt})
        assert answer.status_code == 200, answer.text
        return job["job_id"], answer.content


@dataclass
class Clinic:
    server: ClinicServer
    app: object
    setup_code: str
    recovery: str = ""

    def person(self, login: str) -> Person:
        return Person(TestClient(self.app, base_url=BASE), login)

    def set_up(self, login: str = "sarah.lee", **changed) -> Person:
        who = self.person(login)
        body = {"setup_code": self.setup_code, "clinic": "Hill Street Clinic", "name": "Sarah Lee", "login": login,
                "password": PASSWORD, "retention_days": 365, **changed}
        begun = who.call("POST", "/clinic/setup", json=body)
        assert begun.status_code == 201, begun.text
        done = who.finish(begun.json())
        assert done.status_code == 200, done.text
        self.recovery = done.json()["recovery_passphrase"]
        return who

    def add(self, manager: Person, login: str, roles=("check", "restore"), name: str = "Omar Diaz") -> Person:
        answer = manager.call("POST", "/accounts", json={"login": login, "name": name, "roles": list(roles)})
        assert answer.status_code == 201, answer.text
        who = self.person(login)
        assert who.finish(who.begin(answer.json()["start_code"]).json()).status_code == 200
        return who


@pytest.fixture()
def clinic(tmp_path, monkeypatch) -> Clinic:
    moment = time.time()                     # for the six digits the clock stands still: a code never runs out on a busy computer
    monkeypatch.setattr(accounts, "time", SimpleNamespace(time=lambda: moment))
    files = ServerFiles(tmp_path / "server", tmp_path / "server" / "vault.db")
    store = MemoryKeyStore()
    vault = open_clinic_vault(files.vault, store)
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    server = ClinicServer(vault, store, engine, default_registry(), files, 8443, __version__,
                          ["clinic-pc", "localhost", "127.0.0.1"])
    made = Clinic(server, create_clinic_app(server, None), files.setup_code.read_text(encoding="utf-8").strip())
    yield made
    server.close()
