"""The server as a program: started, stopped, started again (R1.3, R1.6, SEC-2, SEC-4, D-62)."""

import json

import pytest

from app.engine import desktop
from app.engine.clinic import start, tls
from app.engine.clinic.network import Address, Link
from app.engine.desktop import StartError
from deid.vault.keys import MemoryKeyStore


@pytest.fixture()
def computer(tmp_path, monkeypatch):
    """A computer with an encrypted disk and a key store, and a screen to serve."""
    store = MemoryKeyStore()
    monkeypatch.setattr(start, "key_store", lambda: store)
    monkeypatch.setenv("DEID_DEV_ALLOW_UNENCRYPTED_DISK", "1")
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<div id=root></div>")
    monkeypatch.setattr("app.engine.main.UI_DIST", ui)
    return tmp_path / "server"


def _free_port() -> int:
    import socket
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _build(home, port=None, **kw):
    return start.build_server(home=home, port=port or _free_port(), host="127.0.0.1", rules_only=True,
                              hosts=["clinic-pc", "localhost", "127.0.0.1"], **kw)


def test_r1_3_it_serves_the_screen_and_the_same_clinic_after_a_restart(computer):
    first = _build(computer).start()
    link = Link(Address("localhost", first.server.port), first.server.identity.authority)
    assert b"id=root" in link.call("GET", "/").body and json.loads(link.call("GET", "/v1/session").body)["state"] == "not_set_up"
    code = tls.check_code(first.server.identity.authority)
    set_up_code = first.server.files.setup_code.read_text()
    first.server.vault.token_for("PATIENT", "Maria Gonzalez", "d1")
    first.stop()
    second = _build(computer).start()
    assert tls.check_code(second.server.identity.authority) == code
    assert second.server.files.setup_code.read_text() == set_up_code                      # the one that was shown
    assert second.server.vault.counts()["tokens"] == 1
    second.stop()


def test_r1_6_it_refuses_a_disk_that_is_not_encrypted(computer, monkeypatch):
    monkeypatch.setattr(start.disk, "allowed", lambda result: False)
    with pytest.raises(StartError):
        _build(computer)
    assert not computer.exists()                                                          # before anything is written


def test_r1_3_a_port_in_use_is_told(computer, monkeypatch, capsys):
    one = _build(computer).start()
    monkeypatch.setattr(start, "key_store", MemoryKeyStore)
    try:
        with pytest.raises(StartError) as told:
            _build(computer.with_name("other"), port=one.server.port)
        assert str(one.server.port) in told.value.message and not computer.with_name("other").exists()
        monkeypatch.setattr(start, "server_home", lambda: computer.with_name("third"))
        assert start.run(one.server.port, rules_only=True) == 9                       # as a program: said, and an exit code
        assert str(one.server.port) in capsys.readouterr().err
    finally:
        one.stop()


def test_sec4_a_missing_vault_or_key_stops_the_start_with_what_to_do(computer, monkeypatch):
    _build(computer).server.close()
    vault = computer / "vault.db"
    vault.rename(computer / "gone.db")
    with pytest.raises(StartError) as told:
        _build(computer)
    assert "backup" in told.value.message and not vault.exists()
    (computer / "gone.db").rename(vault)
    monkeypatch.setattr(start, "key_store", MemoryKeyStore)
    with pytest.raises(StartError) as told:
        _build(computer)
    assert "recovery passphrase" in told.value.message


def test_r7_5_a_copy_is_put_back_on_a_new_computer_in_one_step(computer, monkeypatch, tmp_path):
    """The person chooses the copy and types the passphrase; the server, under another account of the system,
    finds both in its closed folder, takes the key from them and leaves no passphrase behind."""
    from app.launcher import clinic_server
    from deid.vault.clinic import new_recovery

    first = _build(computer)
    first.server.vault.token_for("PATIENT", "Maria Gonzalez", "d1")
    passphrase = new_recovery(computer / "vault.db", first.server.key_store)
    copy, code = first.server.back_up(), tls.check_code(first.server.identity.authority)
    first.server.close()

    new_home, store = tmp_path / "new" / "server", MemoryKeyStore()
    monkeypatch.setattr(start, "key_store", lambda: store)
    _build(new_home).server.close()                                       # the new computer was made a server before
    clinic_server.put_copy(new_home, copy, "0000-" * 7 + "0000")
    with pytest.raises(StartError) as told:
        _build(new_home)
    assert "passphrase" in told.value.message and not (new_home / "recovery.txt").exists()
    clinic_server.put_copy(new_home, copy, passphrase)
    moved = _build(new_home)
    assert moved.server.vault.counts()["tokens"] == 1 and tls.check_code(moved.server.identity.authority) == code
    assert not (new_home / "recovery.txt").exists() and len(list(new_home.glob("vault-before-*.db"))) == 2     # nothing thrown away
    moved.server.close()
    _build(new_home).server.close()                                        # and it opens by itself from now on


def test_r7_5_a_copy_without_its_recovery_file_is_not_taken(tmp_path):
    from app.launcher import clinic_server

    (tmp_path / "vault-2026-12-23.db").write_bytes(b"x")
    with pytest.raises(FileNotFoundError):
        clinic_server.put_copy(tmp_path / "home", tmp_path / "vault-2026-12-23.db", "x")
    assert not (tmp_path / "home" / "vault.db").exists()


def test_sec2_no_file_is_checked_when_the_models_cannot_be_trusted(computer, monkeypatch):
    from starlette.testclient import TestClient

    from .conftest import BASE, Clinic

    monkeypatch.setattr("deid.engine.ClinicPrivacyEngine.warm_up", lambda self: 1 / 0)
    running = _build(computer)
    clinic = Clinic(running.server, running.web.config.app, running.server.files.setup_code.read_text().strip())
    who = clinic.set_up()
    answer = who.call("POST", "/jobs", files={"file": ("n.txt", b"Patient: Maria Gonzalez", "text/plain")})
    assert (answer.status_code, answer.json()["code"]) == (503, "models_not_loaded") and "Gonzalez" not in answer.text
    assert who.call("GET", "/clinic").json()["models_failed"] is True
    assert who.call("GET", "/health").json()["status"] == "degraded"
    assert TestClient(clinic.app, base_url=BASE).get("/v1/session").status_code == 200     # names can still be restored
    running.server.close()


def test_d62_an_app_joined_to_a_server_does_not_load_its_own_models():
    from app.engine.late import LateEngine

    loads = []
    engine = LateEngine(lambda: loads.append(1) or object(), start=False)
    assert desktop.Desktop(app=None, access=None, engine=engine, token="").wait_ready() is None and loads == []
    engine.start()
    engine.start()
    engine.wait()
    assert loads == [1]
