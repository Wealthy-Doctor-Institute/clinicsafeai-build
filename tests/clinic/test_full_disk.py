"""A full disk on the server (R1.3, SEC-3, SEC-4, D-65): said as such, nothing half done, and no name given to somebody the
activity log cannot record. The disk itself is filled in tests/production/disk_full.py."""

import errno

import pytest
from sqlcipher3 import dbapi2 as sqlcipher

from app.engine.problems import Problem, is_disk_full, unexpected
from deid import audit

from .conftest import NOTE


def _full(*_, **__):
    raise sqlcipher.OperationalError("database or disk is full")


def test_d65_a_full_disk_is_known_by_its_error():
    nested = ValueError("x")
    nested.__cause__ = OSError(errno.ENOSPC, "No space left on device")
    assert is_disk_full(nested) and is_disk_full(sqlcipher.OperationalError("database or disk is full"))
    assert not is_disk_full(OSError(errno.EACCES, "denied")) and not is_disk_full(ValueError("the disk is full of joy"))
    assert unexpected(ValueError("secret")).code == "internal_error"


def test_d65_a_file_added_to_a_full_disk_is_not_blamed(clinic, monkeypatch):
    who = clinic.set_up()
    monkeypatch.setattr(clinic.server.vault, "token_for", _full)
    answer = who.call("POST", "/jobs", files={"file": ("note.txt", NOTE.encode(), "text/plain")})
    assert (answer.status_code, answer.json()["code"]) == (507, "disk_full") and "room" in answer.json()["message"]
    monkeypatch.undo()
    assert who.shares()[1]                                                  # the same file, once there is room


def test_d65_a_sign_in_on_a_full_disk_says_why(clinic, monkeypatch):
    who = clinic.set_up()
    monkeypatch.setattr(clinic.server.vault, "save_account", _full)
    assert who.sign_in().json()["code"] == "disk_full"


@pytest.mark.parametrize("path", ["names", "original"])
def test_sec3_no_name_goes_out_that_the_log_cannot_record(clinic, monkeypatch, tmp_path, path):
    who = clinic.set_up()
    who.shares()
    file_id = who.search().json()["items"][0]["file_id"]
    audit.keep_in_file(tmp_path / "audit.jsonl")
    handler = audit._logger.handlers[-1]
    try:
        assert who.call("POST", f"/shared/{file_id}/{path}").status_code == 200
        monkeypatch.setattr(handler, "flush", lambda: (_ for _ in ()).throw(OSError(errno.ENOSPC, "full")))
        refused = who.call("POST", f"/shared/{file_id}/{path}")
        assert refused.json()["code"] == "disk_full" and b"Gonzalez" not in refused.content
        assert who.call("GET", "/health").status_code == 200                 # the rest goes on
        monkeypatch.undo()
        assert who.call("POST", f"/shared/{file_id}/{path}").status_code == 200
    finally:
        audit._logger.removeHandler(handler)
        handler.close()


def test_problem_is_still_a_problem():
    assert Problem("disk_full").status == 507
