"""An installed app joined to a running server, over a real encrypted connection on this computer (SEC-1, SEC-9, D-62)."""

import socket
import ssl
import threading

import pytest
import uvicorn
from starlette.testclient import TestClient

from app.engine.clinic import tls
from app.engine.clinic.connection import Connection
from app.engine.clinic.network import Address, Link, Unreachable, WrongServer, learn, own_hosts, parse_address
from app.engine.main import create_app, default_registry
from deid.engine import ClinicPrivacyEngine
from tests.support.vaults import PASSWORD as VAULT_PASSWORD
from tests.support.vaults import DesktopVault
from deid.vault.keys import MemoryKeyStore

from .conftest import NOTE, SEEDED, Person

TOKEN = "t" * 43


@pytest.fixture()
def running(clinic):
    """The clinic's server on a real port: (clinic, port, check code)."""
    with tls.files(clinic.server.identity) as certificate:
        config = uvicorn.Config(clinic.app, host="127.0.0.1", port=0, log_level="error", access_log=False, **certificate)
        config.load()
    web = uvicorn.Server(config)
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    while not web.started:
        assert thread.is_alive()
    yield clinic, web.servers[0].sockets[0].getsockname()[1], tls.check_code(clinic.server.identity.authority)
    web.should_exit = True
    thread.join(timeout=10)


def _app(tmp_path, name: str = "desk"):
    """An installed app of one computer: (client, its vault, its connection)."""
    vault = DesktopVault(tmp_path / name / "vault.db", MemoryKeyStore())
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    connection = Connection(tmp_path / name / "clinic.json")
    app = create_app(engine=engine, vault=vault, registry=default_registry(), token=TOKEN, vault_access=vault, connection=connection)
    return TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"}), vault, connection


def _join(client, port, code):
    return client.put("/v1/connection", json={"address": f"localhost:{port}", "check_code": code})


def test_d62_two_installed_apps_share_a_file_through_the_server(running, tmp_path):
    clinic, port, code = running
    manager = clinic.set_up()
    start = manager.call("POST", "/accounts", json={"login": "omar", "name": "Omar Diaz", "roles": ["check", "restore"]}).json()
    desk, _, _ = _app(tmp_path, "sarah")
    assert desk.get("/v1/session").json() == {"mode": "computer"}
    joined = _join(desk, port, f" {code.lower().replace('-', ' ')} ")
    assert joined.json() == {"mode": "clinic", "clinic": "Hill Street Clinic", "address": f"localhost:{port}", "here": True}
    sarah = Person(desk, "sarah.lee", manager.secret, manager.step)
    assert sarah.call("GET", "/session").json()["state"] == "signed_out"
    signed = sarah.sign_in()
    assert signed.status_code == 200 and "set-cookie" not in signed.headers          # it stays in the app's process
    _, coded = sarah.shares()

    other, _, _ = _app(tmp_path, "omar")
    _join(other, port, code)
    omar = Person(other, "omar")
    omar.finish(omar.begin(start["start_code"]).json())
    file = omar.search("gonzalez").json()["items"][0]
    back = omar.call("POST", f"/shared/{file['file_id']}/names")
    assert b"Maria Gonzalez" in back.content and back.headers["content-disposition"].startswith("attachment")
    assert int(back.headers["x-restored-count"]) >= 3 and back.headers["cache-control"] == "no-store"
    written = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file() and p.parent.name in ("sarah", "omar"))
    assert not any(value.encode() in written for value in (*SEEDED, "[PATIENT-", "omar.diaz", "argon"))   # nothing on these computers


def test_d62_a_wrong_check_code_joins_nothing(running, tmp_path):
    _, port, code = running
    desk, _, connection = _app(tmp_path)
    wrong = code[:-1] + ("0" if code[-1] != "0" else "1")
    assert _join(desk, port, wrong).json()["code"] == "wrong_server" and not connection.active
    assert _join(desk, port, "").json()["code"] == "wrong_server"
    assert desk.put("/v1/connection", json={"address": "a b", "check_code": code}).json()["code"] == "invalid_address"
    assert not (tmp_path / "desk" / "clinic.json").exists()


def test_sec9_a_server_with_another_authority_is_not_believed(running):
    clinic, port, _ = running
    stranger = tls.new_identity(["localhost"])
    with pytest.raises(Unreachable):
        Link(Address("localhost", port), stranger.authority).call("GET", "/v1/session")
    with pytest.raises(WrongServer):
        learn(Address("localhost", port), tls.check_code(stranger.authority))


def test_sec9_knowing_the_public_certificate_is_not_enough_to_pass_for_the_server(clinic, tmp_path):
    """Someone on the network hands out the clinic's own public certificate and answers with a key of its own."""
    real, theirs = clinic.server.identity, tls.new_identity(["localhost"])

    async def app(scope, receive, send):
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": real.authority.encode()})

    with tls.files(theirs) as certificate:
        config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", lifespan="off", **certificate)
        config.load()
    web = uvicorn.Server(config)
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    while not web.started:
        assert thread.is_alive()
    try:
        with pytest.raises(Unreachable):
            learn(Address("localhost", web.servers[0].sockets[0].getsockname()[1]), tls.check_code(real.authority))
    finally:
        web.should_exit = True
        thread.join(timeout=10)


def test_sec9_old_encryption_is_refused(running):
    _, port, _ = running
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    context.maximum_version = ssl.TLSVersion.TLSv1_1
    context.minimum_version = ssl.TLSVersion.TLSv1
    context.set_ciphers("ALL:@SECLEVEL=0")
    with pytest.raises((ssl.SSLError, OSError)), socket.create_connection(("127.0.0.1", port), 5) as raw:
        context.wrap_socket(raw)


def test_d62_the_server_stays_known_after_the_app_or_the_server_starts_again(running, tmp_path):
    clinic, port, code = running
    clinic.set_up()
    desk, _, _ = _app(tmp_path)
    _join(desk, port, code)
    again, _, connection = _app(tmp_path)
    assert connection.active and again.get("/v1/session").json()["state"] == "signed_out"     # signed in anew


def test_d62_a_server_that_does_not_answer_says_so_and_the_app_can_leave_it(running, tmp_path):
    clinic, port, code = running
    clinic.set_up()
    desk, vault, connection = _app(tmp_path)
    _join(desk, port, code)
    connection._link = Link(Address("localhost", 9), clinic.server.identity.authority)         # nobody there
    answer = desk.get("/v1/session")
    assert (answer.status_code, answer.json()["code"]) == (503, "clinic_unreachable")
    assert desk.delete("/v1/connection").json() == {"mode": "computer"}
    assert desk.get("/v1/vault").json()["state"] == "not_set_up" and not (tmp_path / "desk" / "clinic.json").exists()


def test_sec6_joining_locks_what_was_open_on_this_computer(running, tmp_path):
    clinic, port, code = running
    clinic.set_up()
    desk, vault, _ = _app(tmp_path)
    desk.post("/v1/vault/setup", json={"password": VAULT_PASSWORD, "pin": "246813", "retention_days": 30})
    job = desk.post("/v1/jobs", files={"file": ("n.txt", NOTE.encode(), "text/plain")}).json()["job_id"]
    assert _join(desk, port, code).status_code == 200
    assert desk.get(f"/v1/jobs/{job}").json()["code"] == "signed_out"
    desk.delete("/v1/connection")
    assert desk.get("/v1/vault").json()["state"] == "locked"
    desk.post("/v1/vault/unlock", json={"pin": "246813"})
    assert desk.get(f"/v1/jobs/{job}").json()["code"] == "job_not_found"


def test_sec1_the_app_still_needs_its_own_token_when_joined(running, tmp_path):
    clinic, port, code = running
    clinic.set_up()
    desk, _, _ = _app(tmp_path)
    _join(desk, port, code)
    assert desk.get("/v1/session", headers={"Authorization": "Bearer x"}).json()["code"] == "unauthorized"
    assert desk.delete("/v1/connection", headers={"Authorization": ""}).status_code == 401


def test_d62_another_version_on_the_server_is_told(running, tmp_path, monkeypatch):
    clinic, port, code = running
    clinic.set_up()
    desk, _, _ = _app(tmp_path)
    monkeypatch.setattr("app.engine.clinic.app.CONTRACT_VERSION", "0.99.0")
    assert _join(desk, port, code).json()["code"] == "clinic_other_version"
    monkeypatch.undo()
    _join(desk, port, code)
    monkeypatch.setattr("app.engine.clinic.app.CONTRACT_VERSION", "0.99.0")
    assert desk.get("/v1/session").json()["code"] == "clinic_other_version"


@pytest.mark.parametrize("typed, host, port", [
    ("clinic-pc", "clinic-pc", 8443), (" https://Clinic-PC:9000/ ", "clinic-pc", 9000), ("192.168.1.20", "192.168.1.20", 8443),
    ("[fe80::1]:8443", "fe80::1", 8443), ("server.hill.local", "server.hill.local", 8443)])
def test_d62_an_address_is_read_as_people_type_it(typed, host, port):
    assert parse_address(typed) == Address(host, port)


@pytest.mark.parametrize("typed", ["", "a b", "http://clinic-pc", "clinic-pc/path", "user@clinic-pc", "clinic-pc:99999", "-x", "a..b", None,
                                   "clinic-pc?x=1", "file:///etc/passwd"])
def test_d62_what_is_no_address_is_refused(typed):
    with pytest.raises(ValueError):
        parse_address(typed)


def test_d62_the_server_knows_its_own_names():
    hosts = own_hosts()
    assert hosts[-2:] == ["localhost", "127.0.0.1"] and len(hosts) == len(set(hosts)) and "0.0.0.0" not in hosts


# -- one server under several addresses (D-65) ----------------------------------------------------------
def test_d65_the_address_that_answers_is_used(running, tmp_path):
    _, port, code = running
    desk, _, connection = _app(tmp_path)
    joined = desk.put("/v1/connection", json={"address": f"localhost:1, no-such-pc.invalid; 127.0.0.1:{port}", "check_code": code})
    assert joined.json()["address"] == f"127.0.0.1:{port}"
    assert Connection(tmp_path / "desk" / "clinic.json").json() == connection.json()


def test_d65_an_app_finds_the_server_again_after_its_address_changed(running, tmp_path, monkeypatch):
    clinic, port, code = running
    monkeypatch.setattr("app.engine.clinic.network.to_itself", lambda connected: False)          # an app of another computer
    manager = clinic.set_up()
    desk, _, connection = _app(tmp_path)
    _join(desk, port, code)
    sarah = Person(desk, "sarah.lee", manager.secret, manager.step)
    clinic.server.hosts, clinic.server.port = ["127.0.0.1x", "clinic-pc", "192.0.2.7"], port      # what it tells of itself
    sarah.sign_in()
    sarah.call("GET", "/session")
    kept = connection._joined
    assert kept.host == "localhost" and kept.others == (f"127.0.0.1x:{port}", f"clinic-pc:{port}", f"192.0.2.7:{port}")
    # the first address is gone, a later one answers: the call goes through, and that one comes first from then on
    connection._link = Link([Address("localhost", 1), Address("127.0.0.1", port)], kept.authority)
    assert sarah.call("GET", "/session").json()["state"] == "signed_in"
    assert connection.json()["address"] == f"127.0.0.1:{port}"
    assert Connection(tmp_path / "desk" / "clinic.json").json()["address"] == f"127.0.0.1:{port}"


def test_d65_a_call_the_server_may_have_heard_is_never_made_twice(monkeypatch):
    from app.engine.clinic import network

    made = []

    def ask(address, *rest):
        made.append(address.host)
        raise network.Unreachable("cut off")

    monkeypatch.setattr(network, "_ask", ask)
    link = Link.__new__(Link)
    link.addresses, link._context = (Address("a"), Address("b")), None
    with pytest.raises(Unreachable):
        link.call("POST", "/v1/jobs")
    assert made == ["a"]


def test_d65_a_connection_file_of_the_version_before_still_opens(running, tmp_path):
    import json

    _, port, code = running
    desk, _, connection = _app(tmp_path)
    _join(desk, port, code)
    path = tmp_path / "desk" / "clinic.json"
    kept = json.loads(path.read_text())
    del kept["others"]
    path.write_text(json.dumps(kept))
    assert Connection(path).json() == connection.json()
