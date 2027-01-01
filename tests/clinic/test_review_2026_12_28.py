"""What the second review of D-65 found: names brought over, the server's own computer, the set-up, a server that does not
answer. Invented people only."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.engine.clinic import connection as joined
from app.engine.clinic import network, tls
from app.engine.clinic.connection import Connection, Joined
from app.engine.late import LateEngine
from app.launcher import clinic_server, server_setup
from app.launcher.server_setup import COPYING, DONE, FAILED, STARTING, Answer, ServerSetup, read
from contracts import CONTRACT_VERSION
from deid.vault.clinic import open_clinic_vault
from deid.vault.keys import MemoryKeyStore
from tests.support.vaults import PASSWORD as VAULT_PASSWORD

from .conftest import Person
from .test_joined_app import _app, _join, running  # noqa: F401 - the server on a real port
from .test_names_brought_over import _saved
from .test_set_up_from_the_app import ABOUT, _installed, _until, temp  # noqa: F401 - a folder for each test's temporary files

NOW = datetime.now(timezone.utc)
SOON = (NOW + timedelta(days=1)).isoformat()                           # later than anything the clinic has: read as now
WHO = "u" + "1" * 12


def _entry(code: str, value: str, *written: str) -> dict:
    return {"code": code, "value": value, "used": SOON, "files": [[f"file-{i}", text, SOON] for i, text in enumerate(written)]}


# -- a code of the clinic is changed by nobody (R7.2, SEC-4) --------------------------------------------------------
@pytest.mark.parametrize("category, value, brought, written", [
    ("PHONE", "(419) 555-0182", "4195550182", "Rosa Delgado's husband Ivan Petrov, 419 555 0182"),
    ("FAX", "(419) 555-0183", "4195550183", "(419) 555-0183 Seropositive"),
    ("SSN", "912-34-5678", "912345678", "see Dr. Alan Turing 912345678"),
    ("PATIENT", "Maria Gonzalez", "Maria Gonzalez", "Maria X. Gonzalez, 14 July 1961 #4482913"),
    ("PATIENT", "Maria Gonzalez", "Maria Gonzalez", "Gonzalez, Maria"),
    ("IP", "12.3.4.5", "12345", "1.23.4.5"),
    ("MRN", "4482913", "4482913", "0004482913")])
def test_sec4_names_brought_over_never_change_what_a_code_of_the_clinic_gives_back(clinic, category, value, brought, written):
    here = clinic.server.vault
    code, other = here.token_for(category, value, "d1"), here.token_for("DOCTOR", "Dr. Omar Diaz", "d1")
    before = [here.restore(text)[0] for text in (code, f"{code} {other}")]
    assert here.take_codes([_entry(code, brought, written), _entry(other, "Dr. Omar Diaz", "Omar Q. Diaz 77")], WHO)["already"] == 2
    assert [here.restore(text)[0] for text in (code, f"{code} {other}")] == before


def test_r72_a_file_of_the_clinic_keeps_its_own_spelling_beside_one_brought_over(clinic):
    here = clinic.server.vault
    code, phone = here.token_for("PATIENT", "Gonzalez, Maria", "d1"), here.token_for("PHONE", "(419) 555-0182", "d1")
    here.token_for("PATIENT", "Maria Gonzalez", "d2")
    here.take_codes([_entry(code, "Maria Gonzalez", "MARIA GONZALEZ"), _entry(phone, "4195550182", "4195550182")], WHO)
    assert here.restore(f"{code} {phone}")[0] == "Gonzalez, Maria (419) 555-0182"


@pytest.mark.parametrize("code, value, written, back", [
    ("[PATIENT-7K3Q9F]", "Rosa Delgado", "Delgado, Rosa M., MD", "Delgado, Rosa M., MD"),      # the same person: as the file has it
    ("[PATIENT-7K3Q9F]", "Rosa Delgado", "ROSA\nDELGADO", "ROSA\nDELGADO"),
    ("[PATIENT-7K3Q9F]", "Rosa Delgado", "Rosa Delgado 4482913 / 419-555-0182", "Rosa Delgado"),
    ("[PATIENT-7K3Q9F]", "Rosa Delgado", "Rosa Delgado #", "Rosa Delgado"),
    ("[PATIENT-7K3Q9F]", "Rosa Delgado", "Ivan Petrov", "Rosa Delgado"),
    ("[PATIENT-7K3Q9F]", "R. D.", "I. P.", "R. D."),
    ("[PATIENT-7K3Q9F]", "José García", "Jose Garcia", "Jose Garcia"),
    ("[PHONE-7K3Q9F]", "4195550182", "(419) 555-0182", "(419) 555-0182"),
    ("[PHONE-7K3Q9F]", "4195550182", "Ivan Petrov 419 555 0182", "4195550182"),
    ("[SSN-7K3Q9F]", "912345678", "Seropositive 912-34-5678", "912345678"),
    ("[MRN-7K3Q9F]", "4482913", "04482913", "04482913"),
    ("[IP-7K3Q9F]", "12.3.4.5", "1.23.4.5", "12.3.4.5")])
def test_sec4_a_new_codes_files_write_its_value_and_nothing_else(clinic, code, value, written, back):
    here = clinic.server.vault
    assert here.take_codes([_entry(code, value, written)], WHO)["added"] == 1
    assert here.restore(code)[0] == back


# -- a deleted patient stays deleted (R7.4) ---------------------------------------------------------------------------
def test_r74_a_deleted_patient_does_not_come_back_with_names_brought_again(clinic, tmp_path):
    vault, (rosa, ivan) = _saved(tmp_path, "Rosa Delgado", "Ivan Petrov")
    phone, here = vault.token_for("PHONE", "(419) 555-0182", "doc-0"), clinic.server.vault
    here.take_codes(vault.codes(), WHO)
    clinic.server.delete_patient(rosa)
    assert here.take_codes(vault.codes(), "u" + "2" * 12) == {"added": 0, "already": 1, "left": 0, "deleted": 2, "clashes": []}
    assert here.restore(f"{rosa} {phone} {ivan}") == (f"{rosa} {phone} Ivan Petrov", 1, [rosa, phone])


def test_r74_the_list_of_deleted_codes_holds_no_name_and_ends_with_the_period(clinic, tmp_path):
    vault, (rosa,) = _saved(tmp_path, "Rosa Delgado")
    here = clinic.server.vault
    here.set_retention_days(365)                                        # a clinic with a period of its own (D-69)
    here.take_codes(vault.codes(), WHO)
    here.delete_patient(rosa)
    with here.batch() as db:
        ((code, day),) = db.execute("SELECT * FROM deleted_codes").fetchall()
    assert code == rosa and datetime.fromisoformat(day) <= datetime.now(timezone.utc)
    here.purge(now=NOW + timedelta(days=here.retention_days - 1))
    assert here.take_codes(vault.codes(), WHO)["deleted"] == 1
    here.purge(now=NOW + timedelta(days=here.retention_days + 1))
    with here.batch() as db:
        assert db.execute("SELECT count(*) FROM deleted_codes").fetchone()[0] == 0


def test_r74_a_clinics_vault_of_before_opens_and_a_desktop_vault_stays_as_it_is(tmp_path):
    from deid.vault.store import SCHEMA_VERSION, SqlCipherVault

    store, path = MemoryKeyStore(), tmp_path / "server" / "vault.db"
    vault = open_clinic_vault(path, store)
    code = vault.token_for("PATIENT", "Rosa Delgado", "d1")
    with vault.batch() as db:
        db.execute("DROP TABLE deleted_codes")
    vault.close()
    vault = open_clinic_vault(path, store)
    assert vault.restore(code)[0] == "Rosa Delgado" and vault.delete_patient(code)["tokens"] == 1
    vault.close()
    desktop = SqlCipherVault.create(tmp_path / "desktop.db", b"k" * 32, 30)
    with desktop.batch() as db:
        assert db.execute("SELECT count(*) FROM sqlite_master WHERE name = 'deleted_codes'").fetchone()[0] == 0
    assert SCHEMA_VERSION == 4


def test_r74_the_screen_is_told_how_many_were_deleted_at_the_clinic(running, tmp_path):                    # noqa: F811
    clinic, port, check = running
    desk, vault, _ = _app(tmp_path)
    vault.setup("246813", 365)
    code = vault.token_for("PATIENT", "Rosa Delgado", "doc-0")
    manager = clinic.set_up()
    _join(desk, port, check)
    sarah = Person(desk, "sarah.lee", manager.secret, manager.step)
    sarah.sign_in()
    sarah.call("POST", "/connection/names", json={"password": VAULT_PASSWORD})
    clinic.server.delete_patient(code)
    again = sarah.call("POST", "/connection/names", json={"password": VAULT_PASSWORD})
    assert again.json() == {"added": 0, "already": 0, "left": 0, "deleted": 1, "clashes": []}


# -- one bad entry (R7.2) ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    {"value": "Ro\ud800sa"}, {"files": [["x", "Ro\ud800sa", SOON]]}, {"files": [["\udfff", "Rosa", SOON]]}, {"code": "[PATIENT-7K3Q9\ud800]"}])
def test_r72_an_entry_that_no_vault_can_hold_does_not_undo_the_others(clinic, bad):
    here, good = clinic.server.vault, _entry("[PATIENT-7K3Q9F]", "Rosa Delgado", "Rosa Delgado")
    wrong = {**_entry("[PATIENT-7K3Q9G]", "Rosa Diaz"), **bad}
    assert here.take_codes([good, wrong], WHO) == {"added": 1, "already": 0, "left": 1, "deleted": 0, "clashes": []}
    assert here.restore("[PATIENT-7K3Q9F]")[0] == "Rosa Delgado"


# -- the server's own computer (R1.3, R1.1) -----------------------------------------------------------------------------
def _joined_to(*addresses: str, here: bool = False) -> Connection:
    """An app joined to a server under these addresses, with nothing behind them."""
    first, *others = map(network.parse_address, addresses)
    connection = Connection(None)
    connection._joined = Joined(first.host, first.port, tls.new_identity(["localhost"]).authority, "Hill Street Clinic",
                                tuple(a.text() for a in others), here)
    connection._link = connection._linked()
    return connection


def _says(monkeypatch, here: bool, down: tuple[str, ...] = (), **session) -> None:
    """What the server answers to a look at the session, at every address that is not `down`."""
    body = json.dumps({"mode": "clinic", "contract_version": CONTRACT_VERSION, "engine_version": joined.__version__, **session}).encode()

    def ask(address, *_, **__):
        if address.host in down:
            raise network.NotConnected("ConnectionRefusedError")
        return network.Answer(200, (), body, here)

    monkeypatch.setattr(network, "_ask", ask)


def test_d65_the_servers_own_computer_stays_joined_by_the_address_it_was_joined_by(monkeypatch):
    connection, told = _joined_to("localhost", "clinic-pc", "192.168.1.20", here=True), ["clinic-pc", "192.168.1.30"]
    _says(monkeypatch, True, ("localhost",), addresses=told, port=8443)     # the server was just coming up
    for _ in range(2):
        connection.pass_on("GET", "/v1/session", {}, b"")
    assert connection.json()["address"] == "localhost:8443" and connection.json()["here"] is True
    assert connection._joined.others == ("clinic-pc:8443", "192.168.1.30:8443")


@pytest.mark.parametrize("typed", ["localhost", "127.0.0.1", "my-own-name", "my-own-address"])
def test_d65_the_app_knows_that_the_server_is_on_its_own_computer_by_whatever_name(running, tmp_path, monkeypatch, typed):  # noqa: F811
    _, port, code = running
    real = network.socket.getaddrinfo
    monkeypatch.setattr(network.socket, "getaddrinfo", lambda host, *a, **k: real("127.0.0.1" if host.startswith("my-") else host, *a, **k))
    desk, _, _ = _app(tmp_path)
    assert desk.get("/v1/connection").json() == {"mode": "computer", "here": False, "names_here": False}
    assert desk.put("/v1/connection", json={"address": f"{typed}:{port}", "check_code": code}).json()["here"] is True
    assert desk.get("/v1/connection").json()["here"] is True
    assert Connection(tmp_path / "desk" / "clinic.json").json()["here"] is True           # also before the server answers again


@pytest.mark.parametrize("mine, other, here", [
    ("192.168.1.20", "192.168.1.20", True), ("127.0.0.1", "127.0.1.1", True), ("::1", "::1", True), ("fe80::1%5", "fe80::1%5", True),
    ("192.168.1.30", "192.168.1.20", False), ("fe80::2%5", "fe80::1%5", False)])
def test_d65_a_connection_from_this_computer_to_itself_is_told_by_its_two_ends(mine, other, here):
    ends = type("Socket", (), {"getsockname": lambda self: (mine, 50000), "getpeername": lambda self: (other, 8443)})()
    assert network.to_itself(ends) is here


def test_d65_a_file_of_before_says_by_its_address_whether_the_server_is_here(running, tmp_path):                  # noqa: F811
    _, port, code = running
    desk, _, _ = _app(tmp_path)
    _join(desk, port, code)
    path = tmp_path / "desk" / "clinic.json"
    kept = json.loads(path.read_text())
    del kept["here"]
    for host, here in (("localhost", True), ("clinic-pc", False)):
        path.write_text(json.dumps({**kept, "host": host}))
        assert Connection(path).json()["here"] is here


@pytest.mark.parametrize("here, app, refused", [
    (True, "99.0.0", True), (False, "99.0.0", False),            # an older server: on its own computer the app brings it up to date
    (True, "0.0.1", False), (False, "0.0.1", False)])            # a newer one: an older app would put it back
def test_r1_1_an_app_newer_than_the_server_on_its_own_computer_says_so(running, tmp_path, monkeypatch, here, app, refused):  # noqa: F811
    clinic, port, code = running
    clinic.set_up()
    desk, _, connection = _app(tmp_path)
    monkeypatch.setattr(network, "to_itself", lambda sock: here)
    _join(desk, port, code)
    monkeypatch.setattr(joined, "__version__", app)
    answer = desk.get("/v1/session")
    assert (answer.status_code, answer.json().get("code")) == ((409, "clinic_other_version") if refused else (200, None))
    assert desk.get("/v1/connection").json()["here"] is here
    desk.delete("/v1/connection")
    assert _join(desk, port, code).json().get("code") == ("clinic_other_version" if refused else None)


# -- a server that does not answer (R1.3) ------------------------------------------------------------------------------------
@pytest.fixture()
def lost_name(monkeypatch):
    """A computer whose name nobody can look up: the system goes on asking."""
    real, over = network.socket.getaddrinfo, threading.Event()

    def ask(host, *rest, **more):
        if host == "clinic-pc":
            over.wait(20)
            raise network.socket.gaierror("not known")
        return real(host, *rest, **more)

    monkeypatch.setattr(network.socket, "getaddrinfo", ask)
    monkeypatch.setattr(network, "CONNECT_SECONDS", 0.4)
    yield
    over.set()


def test_r1_3_a_name_that_nobody_can_look_up_does_not_hold_a_call(clinic, running, lost_name):                       # noqa: F811
    _, port, _ = running
    authority, begun = clinic.server.identity.authority, time.monotonic()
    link = network.Link([network.Address("clinic-pc", port), network.Address("localhost", port)], authority)
    assert link.call("GET", "/v1/session").status == 200
    with pytest.raises(network.NotConnected):
        network.Link(network.Address("clinic-pc", port), authority).call("GET", "/v1/session")
    assert time.monotonic() - begun < 5


@pytest.fixture()
def silent(clinic):
    """A server that takes every connection, proves who it is and never says a word: its port."""
    listening, kept = network.socket.create_server(("127.0.0.1", 0)), []
    with tls.files(clinic.server.identity) as certificate:
        context = network.ssl.SSLContext(network.ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate["ssl_certfile"], certificate["ssl_keyfile"], certificate["ssl_keyfile_password"])

    def take():
        try:
            while True:
                kept.append(context.wrap_socket(listening.accept()[0], server_side=True))
        except OSError:
            pass

    threading.Thread(target=take, daemon=True).start()
    yield listening.getsockname()[1]
    listening.close()


def test_r1_3_a_server_that_says_nothing_does_not_keep_an_app_waiting(clinic, silent, monkeypatch):
    monkeypatch.setattr(network, "QUICK_SECONDS", 0.5)
    connection = _joined_to(f"localhost:{silent}")
    connection._joined = joined.replace(connection._joined, authority=clinic.server.identity.authority)
    connection._link = connection._linked()
    begun = time.monotonic()
    for ask in (lambda: connection.pass_on("GET", "/v1/session", {}, b""),
                lambda: connection.join(f"localhost:{silent}", tls.check_code(clinic.server.identity.authority))):
        with pytest.raises(joined.Problem) as refused:
            ask()
        assert refused.value.code == "clinic_unreachable"
    assert time.monotonic() - begun < 5


def test_r1_3_leaving_a_server_waits_for_nothing_and_ends_the_sign_in_behind_it(clinic, silent, running, tmp_path):           # noqa: F811
    _, port, code = running
    manager = clinic.set_up()
    desk, _, connection = _app(tmp_path)
    _join(desk, port, code)
    sarah = Person(desk, "sarah.lee", manager.secret, manager.step)
    sarah.sign_in()
    before, begun = clinic.server.sessions.count(), time.monotonic()
    assert desk.delete("/v1/connection").json() == {"mode": "computer"}
    while clinic.server.sessions.count() == before:                  # signed out there too
        assert time.monotonic() - begun < 10
        time.sleep(0.02)
    _join(desk, port, code)
    connection._cookie, connection._link = "x", network.Link(network.Address("localhost", silent), clinic.server.identity.authority)
    begun = time.monotonic()
    desk.delete("/v1/connection")
    assert time.monotonic() - begun < 1 and not connection.active and not (tmp_path / "desk" / "clinic.json").exists()


# -- one set-up at a time (R1.3) --------------------------------------------------------------------------------------------
def test_r1_3_an_app_opened_again_goes_on_with_the_set_up_that_is_under_way(temp):                               # noqa: F811
    go, runs = threading.Event(), []

    def run(arguments):
        runs.append(arguments)
        answer = Answer(Path(arguments[-1]))
        answer.say(COPYING)
        go.wait(10)
        answer.say(DONE, address="localhost", check_code="AAAA-BBBB-CCCC-DDDD", setup_code="EEEE-FFFF-GGGG-HHHH")
        answer._busy.release()
        return 0

    first = ServerSetup(run, available=True)
    first.start()
    _until(first, COPYING)
    again = ServerSetup(run, available=True)                          # the app was closed meanwhile and is opened again
    assert _until(again, COPYING)["available"] and again.start()["state"] == COPYING and len(runs) == 1
    go.set()
    assert _until(first, DONE)["setup_code"] == "EEEE-FFFF-GGGG-HHHH"
    _until(again, DONE, FAILED)                                       # whoever is first reads it: here two apps look, else one
    assert [p for p in temp.iterdir() if p.name.startswith("clinicsafeai-server-")] == []


def test_r1_3_an_app_opened_again_hears_how_the_set_up_ended():
    folder = server_setup.own_folder()                                # of an app that is gone
    answer = Answer(folder / "answer.json")
    answer.say(STARTING)
    app = ServerSetup(lambda arguments: pytest.fail("a second set-up"), available=True)
    assert _until(app, STARTING) and app.start()["state"] == STARTING
    answer.say(DONE, address="localhost", check_code="AAAA-BBBB-CCCC-DDDD", setup_code="EEEE-FFFF-GGGG-HHHH")
    answer._busy.release()                                            # as when the program ends
    assert _until(app, DONE)["setup_code"] == "EEEE-FFFF-GGGG-HHHH" and not folder.exists()


@pytest.mark.parametrize("system", ["darwin", "win32"])
def test_r1_3_a_second_set_up_says_that_one_is_under_way(monkeypatch, tmp_path, system):
    _installed(monkeypatch, tmp_path, system)
    monkeypatch.setattr(clinic_server, "program_folder", lambda: tmp_path / "ClinicSafeAI Server")
    begin, begun, go, codes = getattr(clinic_server, name := "_install_mac" if system == "darwin" else "_install_windows"), threading.Event(), threading.Event(), []

    def slow(*given):
        begun.set()
        go.wait(10)
        begin(*given)

    monkeypatch.setattr(clinic_server, name, slow)
    lines = open(tmp_path / "r", "w")
    first = threading.Thread(target=lambda: codes.append(clinic_server.install(tmp_path, True, lines, Answer(tmp_path / "one.json"))))
    first.start()
    assert begun.wait(5)
    assert clinic_server.install(tmp_path, True, lines, Answer(tmp_path / "two.json")) == 14
    said = read(tmp_path / "two.json")
    assert said["state"] == FAILED and "already" in said["message"] and "try again" in said["message"]
    go.set()
    first.join(10)
    assert codes == [0] and read(tmp_path / "one.json")["check_code"] == ABOUT["check_code"]
    monkeypatch.setattr(clinic_server, name, begin)
    assert clinic_server.install(tmp_path, True, lines) == 0            # it ended: the next one may


# -- the answer of the set-up (R1.3) ------------------------------------------------------------------------------------------
def test_r1_3_an_answer_refused_while_the_app_reads_it_is_written_a_moment_later(monkeypatch, tmp_path):
    """Windows replaces no file that another program has open."""
    real, refused = server_setup.os.replace, []

    def replace(source, target):
        if len(refused) < 3:
            refused.append(target)
            raise PermissionError(13, "in use")
        real(source, target)

    monkeypatch.setattr(server_setup.os, "replace", replace)
    Answer(tmp_path / "answer.json").say(DONE, address="localhost")
    assert read(tmp_path / "answer.json") == {"state": DONE, "address": "localhost"} and len(refused) == 3


def test_r1_3_an_answer_nobody_waits_for_does_not_hold_the_set_up(monkeypatch, tmp_path):
    monkeypatch.setattr(server_setup, "PATIENCE_SECONDS", 0.2)
    monkeypatch.setattr(server_setup.os, "replace", lambda *_: (_ for _ in ()).throw(PermissionError(13, "in use")))
    begun = time.monotonic()
    Answer(tmp_path / "answer.json").say(DONE)
    Answer(tmp_path / "gone" / "answer.json").say(DONE)                 # the app deleted the folder: not waited for at all
    assert time.monotonic() - begun < 2


@pytest.mark.parametrize("wrong", [RuntimeError("x"), AttributeError("x"), OSError("x")])
def test_r1_3_a_set_up_that_breaks_in_any_way_is_told_as_failed(wrong):
    def run(arguments):
        raise wrong

    setup = ServerSetup(run, available=True)
    setup.start()
    assert "ask your IT support" in _until(setup, FAILED)["message"]


# -- the models of an app that is joined (R1.2, D-62) --------------------------------------------------------------------------
class _Engine:
    def __init__(self):
        self.lists = []

    def set_word_lists(self, always, never, asked=()):
        self.lists.append((always, never))


def _loads(slow: threading.Event | None = None):
    """An engine that counts its loads and what is let go of: (engine, loads, unloads)."""
    loads, unloads = [], []

    def load():
        loads.append(1)
        if slow is not None:
            slow.wait(10)
        return _Engine()

    return LateEngine(load, unload=lambda: unloads.append(1)), loads, unloads


def _soon(check, seconds: float = 5) -> None:
    until = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < until
        time.sleep(0.01)


def test_r1_2_the_models_are_let_go_of_and_loaded_again(running, tmp_path):                                       # noqa: F811
    """They take about 3 GB, and on the server's own computer the server has its own."""
    import gc
    import weakref

    _, port, code = running
    desk, _, _ = _app(tmp_path)
    engine, loads, unloads = _loads()
    desk.app.state.service.engine = engine
    kept = weakref.ref(engine.wait())
    _join(desk, port, code)
    _soon(lambda: unloads == [1])
    gc.collect()
    assert kept() is None and not engine.ready and not engine.started and loads == [1]
    desk.delete("/v1/connection")
    engine.wait()
    assert loads == [1, 1] and engine.ready and unloads == [1]


def test_r1_2_a_server_that_is_not_joined_lets_go_of_nothing(running, tmp_path):                                     # noqa: F811
    _, port, _ = running
    desk, _, _ = _app(tmp_path)
    engine, _, unloads = _loads()
    desk.app.state.service.engine = engine
    engine.wait()
    assert _join(desk, port, "AAAA-AAAA-AAAA-AAAA").status_code == 403
    assert engine.ready and unloads == []


def test_r1_2_models_on_their_way_when_the_app_joins_are_not_kept_and_the_window_is_not_kept_waiting():
    from app.engine.desktop import Desktop

    slow = threading.Event()
    engine, loads, unloads = _loads(slow)
    waiting = threading.Thread(target=Desktop(app=None, access=None, engine=engine, token="").wait_ready)
    waiting.start()
    _soon(lambda: loads == [1])
    engine.stop()
    waiting.join(5)
    assert not waiting.is_alive()                                       # else the window gives up after ten minutes
    slow.set()
    _soon(lambda: unloads == [1])
    assert not engine.ready and engine._engine is None
    engine.start()
    assert isinstance(engine.wait(), _Engine) and loads == [1, 1]


def test_r1_2_back_on_this_computer_at_once_the_models_are_there(monkeypatch):
    slow = threading.Event()
    engine, loads, _ = _loads(slow)
    engine.stop()
    engine.start()
    slow.set()
    assert isinstance(engine.wait(), _Engine) and engine.ready


@pytest.mark.parametrize("wait", [False, True])
def test_r1_2_the_app_as_it_is_built_loads_no_model_while_it_is_joined(running, tmp_path, monkeypatch, wait):       # noqa: F811
    from app.engine import desktop, launch
    from deid import models, pipeline
    from deid.engine import ClinicPrivacyEngine

    _, port, code = running
    monkeypatch.setenv("DEID_DEV_MEMORY_KEYSTORE", "1")
    monkeypatch.setenv("DEID_DEV_ALLOW_UNENCRYPTED_DISK", "1")
    monkeypatch.setattr(launch, "vault_path", lambda: tmp_path / "home" / "vault.db")
    warmed = []
    monkeypatch.setattr(ClinicPrivacyEngine, "warm_up", lambda self: warmed.append(1))
    monkeypatch.setattr("deid.audit.keep_in_file", lambda path: None)
    Connection(tmp_path / "home" / "clinic.json").join(f"localhost:{port}", code)
    desk = desktop.build(ui=False, rules_only=True, wait=wait)
    desk.wait_ready()
    assert warmed == [] and desk.app.state.connection.active
    desk.app.state.connection.leave()
    desk.engine.start()
    desk.engine.wait()
    assert warmed == [1] and pipeline._analyzer.cache_info().currsize > 0 and models.records()
    desk.engine.stop()
    _soon(lambda: pipeline._analyzer.cache_info().currsize == 0 and not models.records())      # checked again before the next load
