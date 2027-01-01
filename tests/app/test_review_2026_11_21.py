"""Regressions for the 2026-11-21 production safety review (desktop engine). Synthetic data only."""
import threading

import pytest
from starlette.testclient import TestClient

from app.engine.main import create_app
from app.engine.registry import Registry
from deid.engine import ClinicPrivacyEngine
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore

from .conftest import TOKEN, ReferenceTxtAdapter, ReferenceWriter, upload

PIN = "246813"


@pytest.fixture()
def access(tmp_path):
    v = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    yield v
    v.lock()


def _client(access, adapter):
    registry = Registry()
    registry.register(adapter)
    registry.writer = ReferenceWriter()
    engine = ClinicPrivacyEngine(vault=access, engines=("rules",), verify_engines=())
    app = create_app(engine=engine, vault=access, registry=registry, token=TOKEN, vault_access=access)
    api = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})
    api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 30})
    return api


def _open_files(api) -> int:
    service = api.app.state.service
    return len(service.jobs._jobs) + len(service.engine._jobs)


class LockWhileReading(ReferenceTxtAdapter):
    """The reviewer locks the screen while the upload is still being read."""

    service = None

    def read(self, data, job_id):
        self.service.vault_lock({})
        return super().read(data, job_id)


def test_a_file_still_being_read_when_the_vault_locks_is_gone_after_unlock(access):
    adapter = LockWhileReading()
    api = _client(access, adapter)
    adapter.service = api.app.state.service
    r = upload(api)
    assert r.status_code == 423 and r.json()["code"] == "vault_locked"
    api.post("/v1/vault/unlock", json={"pin": PIN})
    assert _open_files(api) == 0


def test_a_file_still_being_checked_when_the_vault_locks_is_gone_after_unlock(access, monkeypatch):
    api = _client(access, ReferenceTxtAdapter())
    service = api.app.state.service
    real = service.engine.process_document

    def lock_during_check(doc):
        result = real(doc)
        service.vault_lock({})
        return result

    monkeypatch.setattr(service.engine, "process_document", lock_during_check)
    r = upload(api)
    assert r.status_code == 423 and r.json()["code"] == "vault_locked"
    api.post("/v1/vault/unlock", json={"pin": PIN})
    assert _open_files(api) == 0


def test_a_lock_that_arrives_right_after_the_unlock_check_leaves_no_file(access, monkeypatch):
    api = _client(access, ReferenceTxtAdapter())
    service = api.app.state.service
    real = service._require_unlocked
    locker: list[threading.Thread] = []

    def check_then_lock(*a, **k):
        real(*a, **k)
        if not locker:  # the idle timer locks between the check and the new job
            t = threading.Thread(target=service.vault_lock, args=({},))
            t.start()
            locker.append(t)
            t.join(0.5)

    monkeypatch.setattr(service, "_require_unlocked", check_then_lock)
    upload(api)
    locker[0].join(10)
    monkeypatch.setattr(service, "_require_unlocked", real)
    api.post("/v1/vault/unlock", json={"pin": PIN})
    assert _open_files(api) == 0
