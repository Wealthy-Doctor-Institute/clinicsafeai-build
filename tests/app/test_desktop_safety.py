"""Desktop safety rules that only show in the packaged app: the audit trail without a console,
the automatic lock (SEC-7) and the development switches. Synthetic data only."""
import hashlib
import io
import json
import logging
import sys
import types

import pytest
from starlette.testclient import TestClient

from app.engine import desktop, disk
from app.engine.main import create_app
from app.launcher import core
from deid import audit, models
from deid.engine import ClinicPrivacyEngine
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore

from .conftest import SEEDED, TOKEN, ReferenceTxtAdapter, ReferenceWriter, upload

PIN = "246813"


@pytest.fixture()
def access(tmp_path):
    v = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    yield v
    v.lock()


def _client(access, **kw):
    from app.engine.registry import Registry

    registry = Registry()
    registry.register(ReferenceTxtAdapter())
    registry.writer = ReferenceWriter()
    engine = ClinicPrivacyEngine(vault=access, engines=("rules",), verify_engines=())
    app = create_app(engine=engine, vault=access, registry=registry, token=TOKEN, vault_access=access, **kw)
    return TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})


@pytest.fixture()
def audit_file(tmp_path):
    path = audit.keep_in_file(tmp_path / "audit" / "audit.jsonl")
    yield path
    for handler in list(logging.getLogger("deid.audit").handlers):
        if isinstance(handler, logging.handlers.RotatingFileHandler):
            logging.getLogger("deid.audit").removeHandler(handler)
            handler.close()


def test_every_call_is_kept_in_the_audit_file_when_the_app_has_no_console(access, audit_file, monkeypatch):
    # A windowed build has no console: sys.stdout is None and the launcher points it at os.devnull.
    monkeypatch.setattr(sys, "stdout", None)
    core.quiet_streams()
    api = _client(access)
    assert api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 30}).status_code == 201
    job_id = upload(api).json()["job_id"]
    api.get(f"/v1/jobs/{job_id}")
    api.post(f"/v1/jobs/{job_id}/approve", json={"attestation": True})
    api.post("/v1/vault/lock")
    text = audit_file.read_text(encoding="utf-8")
    events = [json.loads(line)["event"] for line in text.splitlines()]
    assert {"vault_setup", "job_status", "approve", "vault_lock"} <= set(events)
    assert all(value not in text for value in SEEDED)          # PHI-free, as on stdout


def test_the_desktop_keeps_its_audit_next_to_the_vault(monkeypatch, tmp_path):
    monkeypatch.setenv("CLINICSAFEAI_HOME", str(tmp_path / "home"))
    assert desktop.audit_path() == tmp_path / "home" / "audit" / "audit.jsonl"


def test_the_engine_locks_and_closes_open_files_after_the_idle_time(access):
    api = _client(access, idle_lock_seconds=60)
    service = api.app.state.service
    api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 30})
    job_id = upload(api).json()["job_id"]
    now = service._last_activity
    assert service.lock_if_idle(now + 59) is None                 # still in use
    fields = service.lock_if_idle(now + 61)
    assert fields == {"documents": 1}
    r = api.get(f"/v1/jobs/{job_id}/view")
    assert r.status_code == 423 and r.json()["code"] == "vault_locked"
    api.post("/v1/vault/unlock", json={"pin": PIN})
    assert api.get(f"/v1/jobs/{job_id}/view").status_code == 404   # the open file was discarded


def test_any_authenticated_call_keeps_the_engine_unlocked(access):
    api = _client(access, idle_lock_seconds=60)
    service = api.app.state.service
    api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 30})
    before = service._last_activity
    api.get("/v1/vault")                                          # the screen's once-a-minute status call
    assert service._last_activity > before
    assert service.lock_if_idle(service._last_activity + 30) is None


@pytest.mark.parametrize("switch", ["DEID_DEV_ALLOW_UNENCRYPTED_DISK", "DEID_DEV_MEMORY_KEYSTORE",
                                    "DEID_DEV_UNVERIFIED_MODELS"])
def test_a_packaged_app_ignores_development_switches_outside_the_build_workflow(monkeypatch, switch):
    monkeypatch.setenv(switch, "1")
    monkeypatch.delenv("CI", raising=False)
    assert models.dev_switch(switch) is True                      # development checkout
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert models.dev_switch(switch) is False                     # a physician's computer
    monkeypatch.setenv("CI", "true")
    assert models.dev_switch(switch) is False                     # CI=true alone is not enough (F-29)
    lock = types.SimpleNamespace(DEV_KEY_SHA256=hashlib.sha256(b"this build").hexdigest())
    monkeypatch.setitem(sys.modules, models.BUILD_LOCK, lock)
    monkeypatch.setenv("DEID_BUILD_KEY", "this build")
    assert models.dev_switch(switch) is True                      # the build workflow's self-test


def test_a_packaged_app_refuses_an_unencrypted_disk_despite_the_switch(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv(disk.DEV_OVERRIDE, "1")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(disk, "check", lambda path: disk.DiskCheck("off", "win32"))
    with pytest.raises(desktop.StartError):
        desktop.check_disk(tmp_path / "vault.db")
    assert "Development only" not in capsys.readouterr().err


def test_audit_file_is_set_up_once_per_path(tmp_path, audit_file):
    again = audit.keep_in_file(audit_file)
    handlers = [h for h in logging.getLogger("deid.audit").handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
    assert again == audit_file and len(handlers) == 1
    audit.event("health", outcome="ok")
    assert io.StringIO(audit_file.read_text()).read().count('"event":"health"') == 1
