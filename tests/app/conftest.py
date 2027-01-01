"""Fixtures for the engine service tests. Synthetic data only.

Most tests use a small reference adapter and writer so they can inject faults; the tests in
test_real_documents.py use the real documents/ registry. The privacy engine and the token vault
are the real ones, running the rules detector so no model files are needed.
"""

import hashlib

import pytest
from starlette.testclient import TestClient

from app.engine.main import create_app
from app.engine.registry import Registry
from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from tests.support import contract

TOKEN = "test-token-" + "x" * 32
PIN = "2468"
NOTE = (
    "Patient: Maria Gonzalez  MRN: 4482913\n"
    "DOB: 03/14/1961  Phone: (419) 555-0182\n"
    "Assessment: seropositive RA; methotrexate 15 mg weekly.\n"
)
REVIEW_NOTE = NOTE + "Spoke with her daughter alicia who manages meds.\n"
SEEDED = ["Maria", "Gonzalez", "4482913", "03/14/1961", "555-0182"]
FILE_NAME = "gonzalez_maria_4482913.txt"


class ReferenceTxtAdapter:
    """Stand-in for documents.TxtAdapter: one unit per line."""

    source_type = "txt"

    def __init__(self, unsupported=()):
        self.unsupported = list(unsupported)

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        text = data.decode("utf-8")
        units = [ContentUnit(f"u{i:04d}", line, Locator("text", paragraph=i))
                 for i, line in enumerate(text.splitlines())]
        return CanonicalDocument(job_id, "txt", hashlib.sha256(data).hexdigest(), units, list(self.unsupported))


class ReferenceWriter:
    """Stand-in for documents.export writers: redacted units, one per line."""

    def __init__(self, leak: str = "", leak_after: int = 0):
        self.leak = leak
        self.leak_after = leak_after          # number of clean writes before the leak starts
        self.writes = 0

    def write(self, doc, result, fmt: str, header: str | None = None, source: bytes | None = None) -> bytes:
        if header is not None and fmt == "csv":
            raise ValueError("no header on csv")
        self.writes += 1
        leak = self.leak if self.writes > self.leak_after else ""
        body = "\n".join(result.redacted_units[u.unit_id] for u in doc.units) + "\n" + leak
        return ((header + "\n") if header else "").encode("utf-8") + body.encode("utf-8")

    def read_back(self, data: bytes, fmt: str) -> list[tuple[int | None, bytes]]:
        return [(None, data)]


@pytest.fixture()
def vault():
    return InMemoryTokenVault()


@pytest.fixture()
def make_client(vault):
    def build(adapter=None, writer=None, pin_check=lambda pin: pin == PIN, registry=None, **kw):
        if registry is None:
            registry = Registry()
            registry.register(adapter or ReferenceTxtAdapter())
            registry.writer = writer or ReferenceWriter()
        engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
        app = create_app(engine=engine, vault=vault, registry=registry, token=TOKEN, pin_check=pin_check, **kw)
        client = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})
        client.event_hooks = {"response": [contract.check]}          # every answer is the contract's (F-43)
        return client
    return build


@pytest.fixture()
def client(make_client):
    return make_client()


def upload(client, text=NOTE, name=FILE_NAME):
    return client.post("/v1/jobs", files={"file": (name, text.encode("utf-8"), "text/plain")})
