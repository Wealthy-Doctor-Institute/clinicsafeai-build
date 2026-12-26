"""A download belongs to one moment of the review (R5.4, D-58; found by the review of 2026-12-22). Writing a file
takes seconds, and decisions go on meanwhile: a PDF written from one state was kept under another, so a name the
screen showed as hidden stood in the saved file. Synthetic data only."""

import io
import threading

import pytest
from pdfminer.high_level import extract_text

from tests.app.test_speed_2026_12_22 import NOTE, add, client_of, decide_all, rules_engine
from tests.fixtures.synthetic import generate


def _pdf() -> bytes:
    built = generate.PdfBuilder()
    built.page(generate.text_stream(NOTE.decode().splitlines()))
    return built.build()


FILES = {"txt": ("note.txt", NOTE), "pdf": ("note.pdf", _pdf())}
NAME = "alicia"


class Held:
    """A writer that stops before or after it has written, until it is told to go on."""

    def __init__(self, monkeypatch, target, name: str, before: bool) -> None:
        self.started, self.go, self.on = threading.Event(), threading.Event(), True
        real = getattr(target, name)

        def held(*a, **k):
            wait = self.on
            data = None if before and wait else real(*a, **k)
            if wait:
                self.on = False
                self.started.set()
                assert self.go.wait(20)
            return real(*a, **k) if data is None else data
        monkeypatch.setattr(target, name, held)


@pytest.fixture()
def client():
    return client_of(rules_engine())


def saved_text(answer, fmt: str) -> str:
    return extract_text(io.BytesIO(answer.content)) if fmt == "pdf" else answer.content.decode()


def meanwhile(held: Held, call):
    """Runs a call in another thread up to the point where its file is being written."""
    out = {}
    thread = threading.Thread(target=lambda: out.setdefault("answer", call()))
    thread.start()
    assert held.started.wait(20)

    def finish():
        held.go.set()
        thread.join(20)
        return out["answer"]
    return finish


def opened(client, fmt: str) -> tuple[str, str]:
    url = "/v1/jobs/" + add(client, *FILES[fmt])["job_id"]
    decide_all(client, url)
    units = client.get(url + "/view").json()["units"]
    item = next(h["finding_id"] for u in units for h in u["highlights_original"] if u["original"][h["start"]:h["end"]] == NAME)
    return url, item


@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("fmt", FILES)
def test_r5_4_a_decision_made_while_the_file_is_checked_is_in_the_saved_file(client, monkeypatch, fmt, before):
    registry = client.app.state.service.registry
    held = Held(monkeypatch, registry.page_writer if fmt == "pdf" else registry.writer, "write", before)
    url, item = opened(client, fmt)
    finish = meanwhile(held, lambda: client.post(url + "/approve", json={"attestation": True}))
    assert client.post(f"{url}/findings/{item}", json={"action": "keep"}).status_code == 200
    answer = finish()
    assert answer.status_code == 409 and answer.json()["code"] == "changed_meanwhile"       # not what was approved
    assert client.get(url).json()["state"] == "NEEDS_REVIEW"
    assert client.post(f"{url}/findings/{item}", json={"action": "reopen"}).status_code == 200      # hidden again
    decide_all(client, url)
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    saved = client.post(url + "/export", json={"format": fmt})
    assert saved.status_code == 200 and NAME not in saved_text(saved, fmt)


@pytest.mark.parametrize("fmt", FILES)
def test_r5_4_no_file_is_saved_when_its_approval_is_taken_back_meanwhile(client, monkeypatch, fmt):
    registry = client.app.state.service.registry
    url, item = opened(client, fmt)
    client.post(url + "/approve", json={"attestation": True})
    client.app.state.service._downloads.clear()                  # written again at the download, as another format is
    held = Held(monkeypatch, registry.page_writer if fmt == "pdf" else registry.writer, "write", True)
    finish = meanwhile(held, lambda: client.post(url + "/export", json={"format": fmt}))
    client.delete(url + "/approve")
    client.post(f"{url}/findings/{item}", json={"action": "reopen"})
    answer = finish()
    assert answer.status_code == 409 and answer.json()["code"] == "changed_meanwhile"
    assert client.get(url).json()["state"] == "NEEDS_REVIEW"


def test_sec_6_a_file_closed_while_it_is_written_leaves_nothing_in_memory(client, monkeypatch):
    service = client.app.state.service
    held = Held(monkeypatch, service.registry.page_writer, "write", False)
    url, _ = opened(client, "pdf")
    finish = meanwhile(held, lambda: client.post(url + "/approve", json={"attestation": True}))
    client.delete(url)
    assert finish().status_code in (404, 409)
    assert service._downloads == {}
