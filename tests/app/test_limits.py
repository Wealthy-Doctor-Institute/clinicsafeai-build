"""F-41: how much can be open, waiting and sent is bounded."""

import pytest
from app.engine import jobs
from starlette.requests import Request

from .conftest import NOTE, upload


def test_f41_one_file_too_many_is_refused(client, monkeypatch):
    monkeypatch.setattr(jobs, "MAX_OPEN_FILES", 5)
    for _ in range(jobs.MAX_OPEN_FILES):
        assert upload(client, "Labs reviewed.\n").status_code == 201
    answer = upload(client)
    assert answer.status_code == 409 and answer.json()["code"] == "too_many_files"
    first = next(iter(client.app.state.service.jobs.all())).job_id
    assert client.delete(f"/v1/jobs/{first}").status_code == 204
    assert upload(client).status_code == 201


def test_f41_a_second_batch_goes_in_while_the_first_is_open():
    assert jobs.MAX_OPEN_FILES >= 2 * jobs.MAX_WAITING_FILES


def test_f41_the_files_open_together_have_a_size(client, monkeypatch):
    monkeypatch.setattr(jobs, "MAX_OPEN_BYTES", 2 * len(NOTE.encode()))
    assert [upload(client).status_code for _ in range(3)] == [201, 201, 409]


def test_f41_one_file_too_many_cannot_wait(client):
    service = client.app.state.service
    for _ in range(jobs.MAX_WAITING_FILES):
        service.jobs.create("txt")
    answer = client.post("/v1/jobs?wait=false", files={"file": ("a.txt", NOTE.encode(), "text/plain")})
    assert answer.status_code == 409 and answer.json()["code"] == "too_many_files"


@pytest.mark.parametrize("method,path", [("post", "/v1/testlab/sample"), ("put", "/v1/preferences"),
                                         ("post", "/v1/restore"), ("put", "/v1/wordlists")])
def test_f41_every_body_has_a_size_limit(client, method, path):
    body = b'{"corpus": "holdout", "x": "' + b"a" * 9_000_000 + b'"}'
    answer = getattr(client, method)(path, content=body, headers={"Content-Type": "application/json"})
    assert answer.status_code == 413


def test_f41_an_upload_whose_caller_left_leaves_no_file(client, monkeypatch):
    async def gone(self):
        return True

    monkeypatch.setattr(Request, "is_disconnected", gone)
    upload(client)
    assert not client.app.state.service.jobs.all()
    assert not client.app.state.service.vault._values
