"""F-31: a program without the token cannot push real events out of the audit log, and every file of the log
is its owner's alone."""

import json
import os
import stat

import pytest
from deid import audit

from .conftest import upload


@pytest.fixture()
def log(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "FILE_MAX_BYTES", 4000)
    monkeypatch.setattr(audit, "FILE_BACKUPS", 3)
    before = list(audit._logger.handlers)
    old = os.umask(0o022)
    path = audit.keep_in_file(tmp_path / "audit.jsonl")
    yield path
    os.umask(old)
    for handler in [h for h in audit._logger.handlers if h not in before]:
        audit._logger.removeHandler(handler)
        handler.close()


def lines(path):
    return [json.loads(line) for file in sorted(path.parent.glob("audit.jsonl*")) for line in file.read_text().splitlines()]


def test_f31_many_calls_without_the_token_leave_the_real_events(make_client, log):
    client = make_client()
    jid = upload(client).json()["job_id"]
    for n in range(2000):
        client.get(f"/v1/jobs/{n}", headers={"Authorization": "Bearer wrong", "Host": "127.0.0.1" if n % 2 else "evil"})
    client.app.state.refusals.settle(closing=True)
    events = lines(log)
    assert jid and any(e["event"] == "deidentify" for e in events), "the real event was pushed out"
    refused = [e for e in events if e["outcome"] in ("denied", "refused")]
    assert len(refused) == 11 and sum(e.get("refused", 1) for e in refused) == 2000


def test_f31_each_minute_has_its_share(monkeypatch):
    seen, now = [], [100.0]
    monkeypatch.setattr(audit, "event", lambda name, **fields: seen.append(fields.get("refused")))
    refusals = audit.Refusals(per_minute=2, clock=lambda: now[0])
    for _ in range(5):
        refusals.event("access_denied")
    refusals.settle()
    assert seen == [None, None]
    now[0] += 61
    refusals.event("access_denied")
    assert seen == [None, None, 3, None]
    refusals.settle(closing=True)
    assert seen == [None, None, 3, None]


def test_f31_the_count_is_a_number():
    with pytest.raises(ValueError):
        audit.event("access_denied", refused="Maria Gonzalez")


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_f31_every_file_of_the_log_is_the_owners_alone(log):
    for _ in range(300):
        audit.event("health", outcome="ok", user_id="local")
        for file in log.parent.glob("audit.jsonl*"):
            assert stat.S_IMODE(file.stat().st_mode) == 0o600, file.name
    assert len(list(log.parent.glob("audit.jsonl*"))) == 4
