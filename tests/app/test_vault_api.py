"""Vault routes of contract 0.2.0 (R7.3, R7.4, R7.5; spec 9.4; SEC-3). Synthetic data only."""

import json

import pytest
from starlette.testclient import TestClient

from app.engine.main import create_app
from deid.engine import ClinicPrivacyEngine
from deid.vault.access import DesktopVault
from deid.vault.keys import MemoryKeyStore

from .conftest import NOTE, TOKEN, ReferenceTxtAdapter, ReferenceWriter, upload

PIN, NEW_PIN = "246813", "975310"


@pytest.fixture()
def access(tmp_path):
    v = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())
    yield v
    v.lock()


@pytest.fixture()
def api(access):
    from app.engine.registry import Registry
    registry = Registry()
    registry.register(ReferenceTxtAdapter())
    registry.writer = ReferenceWriter()
    engine = ClinicPrivacyEngine(vault=access, engines=("rules",), verify_engines=())
    app = create_app(engine=engine, vault=access, registry=registry, token=TOKEN, vault_access=access)
    return TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})


def setup(api, pin=PIN, days=30):
    return api.post("/v1/vault/setup", json={"pin": pin, "retention_days": days})


def test_r7_3_status_before_setup_and_jobs_need_a_vault(api):
    assert api.get("/v1/vault").json() == {"state": "not_set_up", "retention_days": None}
    r = upload(api)
    assert r.status_code == 423 and r.json()["code"] == "vault_not_set_up"


def test_r7_5_setup_returns_the_passphrase_once_and_unlocks(api):
    r = setup(api)
    assert r.status_code == 201
    body = r.json()
    assert body["vault"] == {"state": "unlocked", "retention_days": 30}
    assert len(body["recovery_passphrase"]) >= 24
    assert "recovery_passphrase" not in api.get("/v1/vault").json()
    again = setup(api)
    assert again.status_code == 409 and again.json()["code"] == "vault_exists"
    assert upload(api).status_code == 201


@pytest.mark.parametrize("body, code", [
    ({"pin": "123", "retention_days": 30}, "invalid_pin"),
    ({"pin": PIN, "retention_days": 0}, "invalid_retention"),
    ({"pin": PIN, "retention_days": "30"}, "invalid_retention"),
])
def test_setup_refusals(api, body, code):
    r = api.post("/v1/vault/setup", json=body)
    assert r.status_code == 422 and r.json()["code"] == code


def test_lock_unlock_and_jobs_while_locked(api):
    setup(api)
    assert api.post("/v1/vault/lock").json() == {"state": "locked", "retention_days": None}
    r = upload(api)
    assert r.status_code == 423 and r.json()["code"] == "vault_locked"
    wrong = api.post("/v1/vault/unlock", json={"pin": "000000"})
    assert wrong.status_code == 403 and wrong.json()["code"] == "wrong_pin"
    ok = api.post("/v1/vault/unlock", json={"pin": PIN})
    assert ok.status_code == 200 and ok.json() == {"state": "unlocked", "retention_days": 30}
    assert upload(api).status_code == 201


def test_unlock_before_setup(api):
    r = api.post("/v1/vault/unlock", json={"pin": PIN})
    assert r.status_code == 409 and r.json()["code"] == "vault_not_set_up"


def test_spec_9_4_five_wrong_pins_give_423_with_a_retry_time(api):
    setup(api)
    api.post("/v1/vault/lock")
    for _ in range(5):
        api.post("/v1/vault/unlock", json={"pin": "000000"})
    r = api.post("/v1/vault/unlock", json={"pin": PIN})
    assert r.status_code == 423 and r.json()["code"] == "pin_locked"
    assert 0 < r.json()["retry_after_seconds"] <= 300


def test_r7_3_restore_needs_the_pin_and_an_unlocked_vault(api):
    setup(api)
    job = upload(api, NOTE).json()
    view = api.get(f"/v1/jobs/{job['job_id']}/view").json()
    token = next(t for u in view["units"] for t in u["redacted"].split() if t.startswith("[PATIENT-")).rstrip(".,")
    wrong = api.post("/v1/restore", json={"text": token, "pin": "000000"})
    assert wrong.status_code == 403 and wrong.json()["code"] == "wrong_pin"
    ok = api.post("/v1/restore", json={"text": f"Plan for {token}.", "pin": PIN})
    assert ok.json()["text"] == "Plan for Maria Gonzalez." and ok.json()["restored"] == 1
    api.post("/v1/vault/lock")
    locked = api.post("/v1/restore", json={"text": token, "pin": PIN})
    assert locked.status_code == 423 and locked.json()["code"] == "vault_locked"


def test_change_pin(api):
    setup(api)
    r = api.post("/v1/vault/pin", json={"current_pin": "000000", "new_pin": NEW_PIN})
    assert r.status_code == 403 and r.json()["code"] == "wrong_pin"
    r = api.post("/v1/vault/pin", json={"current_pin": PIN, "new_pin": "12"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_pin"
    assert api.post("/v1/vault/pin", json={"current_pin": PIN, "new_pin": NEW_PIN}).status_code == 200
    api.post("/v1/vault/lock")
    assert api.post("/v1/vault/unlock", json={"pin": NEW_PIN}).status_code == 200


def test_r7_5_recover(api):
    passphrase = setup(api).json()["recovery_passphrase"]
    api.post("/v1/vault/lock")
    bad = api.post("/v1/vault/recover", json={"recovery_passphrase": "not it", "new_pin": NEW_PIN})
    assert bad.status_code == 403 and bad.json()["code"] == "recovery_failed"
    ok = api.post("/v1/vault/recover", json={"recovery_passphrase": passphrase, "new_pin": NEW_PIN})
    assert ok.status_code == 200 and ok.json()["state"] == "unlocked"


def test_r7_4_retention(api):
    setup(api)
    assert api.put("/v1/vault/retention", json={"retention_days": 90}).json()["retention_days"] == 90
    r = api.put("/v1/vault/retention", json={"retention_days": 0})
    assert r.status_code == 422 and r.json()["code"] == "invalid_retention"
    api.post("/v1/vault/lock")
    r = api.put("/v1/vault/retention", json={"retention_days": 30})
    assert r.status_code == 423 and r.json()["code"] == "vault_locked"


def test_r7_4_delete_one_patient(api):
    setup(api)
    job = upload(api, NOTE).json()
    view = api.get(f"/v1/jobs/{job['job_id']}/view").json()
    token = next(t for u in view["units"] for t in u["redacted"].split() if t.startswith("[PATIENT-")).rstrip(".,")
    bad = api.post("/v1/vault/patients/delete", json={"token": "Maria Gonzalez", "pin": PIN})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_token"
    wrong = api.post("/v1/vault/patients/delete", json={"token": token, "pin": "000000"})
    assert wrong.status_code == 403
    r = api.post("/v1/vault/patients/delete", json={"token": token, "pin": PIN})
    assert r.status_code == 200 and set(r.json()) == {"documents", "tokens", "decisions"}
    assert r.json()["tokens"] >= 1
    gone = api.post("/v1/restore", json={"text": token, "pin": PIN}).json()
    assert gone["restored"] == 0 and gone["unknown_tokens"] == [token]


def test_sec_3_vault_calls_are_audited_without_any_secret(api, capsys):
    capsys.readouterr()
    passphrase = setup(api).json()["recovery_passphrase"]
    api.post("/v1/vault/lock")
    api.post("/v1/vault/unlock", json={"pin": "000000"})
    api.post("/v1/vault/unlock", json={"pin": PIN})
    api.post("/v1/vault/pin", json={"current_pin": PIN, "new_pin": NEW_PIN})
    api.get("/v1/vault")
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    events = [e["event"] for e in lines]
    assert events == ["vault_setup", "vault_lock", "vault_unlock", "vault_unlock", "vault_pin", "vault_status"]
    assert lines[2]["outcome"] == "denied" and lines[2]["reason"] == "wrong_pin"
    text = json.dumps(lines)
    for secret in (PIN, NEW_PIN, "000000", passphrase):
        assert secret not in text


def test_secrets_are_never_echoed_in_errors(api):
    setup(api)
    r = api.post("/v1/vault/unlock", json={"pin": "my-secret-guess"})
    assert "my-secret-guess" not in r.text
    r = api.post("/v1/vault/patients/delete", json={"token": "Maria Gonzalez", "pin": PIN})
    assert "Maria" not in r.text and PIN not in r.text


def test_invalid_bodies_are_refused_without_echo(api):
    r = api.post("/v1/vault/unlock", content=b'{"pin": 246813}')
    assert r.status_code == 422 and "246813" not in r.text


def test_lock_closes_open_files_and_blocks_every_patient_data_route(api):
    # SEC-6: after Lock, a client that still holds the launch token cannot read an open document.
    setup(api)
    job_id = upload(api).json()["job_id"]
    assert api.get(f"/v1/jobs/{job_id}/view").status_code == 200
    assert api.post("/v1/vault/lock").status_code == 200
    for method, path in [("get", f"/v1/jobs/{job_id}"), ("get", f"/v1/jobs/{job_id}/view"),
                         ("get", f"/v1/jobs/{job_id}/report?variant=detailed"),
                         ("get", f"/v1/jobs/{job_id}/report?variant=summary"),
                         ("get", f"/v1/jobs/{job_id}/report.pdf")]:
        r = getattr(api, method)(path)
        assert r.status_code == 423 and r.json()["code"] == "vault_locked", (path, r.status_code)
        assert all(raw not in r.text for raw in ("Maria", "Gonzalez", "4482913"))
    assert api.post("/v1/vault/unlock", json={"pin": PIN}).status_code == 200
    # The job was discarded on lock: unlocking does not bring the original text back.
    r = api.get(f"/v1/jobs/{job_id}/view")
    assert r.status_code == 404 and r.json()["code"] == "job_not_found"


# -- D-52, contract 0.11.0: a vault that is here while the way into it is not --------------------------
def _client(access):
    from app.engine.registry import Registry
    registry = Registry()
    registry.register(ReferenceTxtAdapter())
    registry.writer = ReferenceWriter()
    engine = ClinicPrivacyEngine(vault=access, engines=("rules",), verify_engines=())
    app = create_app(engine=engine, vault=access, registry=registry, token=TOKEN, vault_access=access)
    return TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})


def test_d52_a_vault_without_its_key_is_marked_on_the_status_and_answers_recovery_needed(api, tmp_path, capsys):
    passphrase = setup(api).json()["recovery_passphrase"]
    api.post("/v1/vault/lock")
    assert api.get("/v1/vault").json() == {"state": "locked", "retention_days": None}     # key and PIN here: no mark

    moved = DesktopVault(tmp_path / "vault.db", MemoryKeyStore())      # the same vault file, no key on this computer
    other = _client(moved)
    capsys.readouterr()
    assert other.get("/v1/vault").json() == {"state": "locked", "retention_days": None, "recovery_needed": True}
    r = other.post("/v1/vault/unlock", json={"pin": PIN})
    assert r.status_code == 409 and r.json()["code"] == "recovery_needed"
    message = r.json()["message"]
    assert "recovery passphrase" in message and "not set up" not in message and "choose your PIN" not in message
    event = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")][-1]
    assert event["event"] == "vault_unlock" and event["outcome"] == "refused" and event["reason"] == "recovery_needed"

    ok = other.post("/v1/vault/recover", json={"recovery_passphrase": passphrase, "new_pin": NEW_PIN})
    assert ok.status_code == 200 and ok.json() == {"state": "unlocked", "retention_days": 30}
    other.post("/v1/vault/lock")
    assert other.get("/v1/vault").json() == {"state": "locked", "retention_days": None}
    moved.lock()


def test_d52_a_vault_from_another_version_is_named(api, access, tmp_path):
    from deid.vault import SqlCipherVault
    from deid.vault.store import SCHEMA_VERSION
    passphrase = setup(api).json()["recovery_passphrase"]
    api.post("/v1/vault/lock")
    key = bytes.fromhex(access._store.get("vault-key"))
    with SqlCipherVault.open(tmp_path / "vault.db", key) as db:
        db._set_meta("schema_version", str(SCHEMA_VERSION + 1))
    r = api.post("/v1/vault/unlock", json={"pin": PIN})
    assert r.status_code == 409 and r.json()["code"] == "vault_other_version"
    assert "version" in r.json()["message"] and "checking this file" not in r.json()["message"]
    r = api.post("/v1/vault/recover", json={"recovery_passphrase": passphrase, "new_pin": NEW_PIN})
    assert r.status_code == 409 and r.json()["code"] == "vault_other_version" and passphrase not in r.text


def test_d52_a_key_store_that_does_not_answer_is_not_an_internal_error(tmp_path):
    from deid.vault import KeyStoreUnavailable

    class Silent(MemoryKeyStore):
        down = False

        def get(self, name):
            if self.down:
                raise KeyStoreUnavailable("the operating system key store is not available")
            return super().get(name)

    store = Silent()
    access = DesktopVault(tmp_path / "vault.db", store)
    api = _client(access)
    setup(api)
    api.post("/v1/vault/lock")
    store.down = True
    assert api.get("/v1/vault").json() == {"state": "locked", "retention_days": None}     # the status still answers
    r = api.post("/v1/vault/unlock", json={"pin": PIN})
    assert r.status_code == 503 and r.json()["code"] == "key_store_unavailable"
    assert "checking this file" not in r.json()["message"]
    store.down = False
    assert api.post("/v1/vault/unlock", json={"pin": PIN}).status_code == 200
    access.lock()


def test_d52_every_vault_code_has_its_own_plain_message():
    from app.engine.problems import PROBLEMS
    from contracts import VAULT_ERROR_STATUS
    for name, status in VAULT_ERROR_STATUS.items():
        assert name in PROBLEMS and PROBLEMS[name][0] == status, name
    texts = [PROBLEMS[name][1] for name in VAULT_ERROR_STATUS]
    assert len(set(texts)) == len(texts)
    for word in ("Keychain", "key store", "SQLCipher", "schema", "database"):      # spec 7: no technical terms
        assert not any(word.lower() in text.lower() for text in texts), word
