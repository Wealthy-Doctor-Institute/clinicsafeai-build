"""What the independent review of the clinic's server found (2026-12-23, D-62): each failed before its fix."""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

import pytest
import uvicorn

from app.engine.clinic import start, tls
from app.engine.clinic.accounts import digest
from app.engine.clinic.connection import Connection
from app.engine.clinic.network import Address, Link, Unreachable, own_address
from app.engine.problems import Problem
from contracts import CONTRACT_VERSION
from deid.vault.clinic import open_clinic_vault, recover_clinic_vault
from deid.vault.keys import MemoryKeyStore, RecoveryFailed

from .conftest import PASSWORD, Person


class Serving:
    """An application on a port of this computer, behind a certificate."""

    def __init__(self, app, identity, host: str = "127.0.0.1") -> None:
        with tls.files(identity) as certificate:
            config = uvicorn.Config(app, host=host, port=0, log_level="error", access_log=False, lifespan="off", **certificate)
            config.load()
        self.config, self.web = config, uvicorn.Server(config)
        self.thread = threading.Thread(target=self.web.run, daemon=True)

    def __enter__(self) -> "Serving":
        self.thread.start()
        while not self.web.started:
            assert self.thread.is_alive()
            time.sleep(0.01)
        self.port = self.web.servers[0].sockets[0].getsockname()[1]
        return self

    def __exit__(self, *_) -> None:
        self.web.should_exit = True
        self.thread.join(10)


def _impostor(real: tls.Identity, theirs: tls.Identity, heard: list):
    async def app(scope, receive, send):
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        heard.append((scope["method"], scope["path"], body))
        answer = (real.authority + theirs.authority).encode() if scope["path"] == "/clinic-server.pem" else json.dumps(
            {"mode": "clinic", "state": "signed_out", "clinic": "Hill Street Clinic", "contract_version": CONTRACT_VERSION}).encode()
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": answer})

    return app


# -- 1: the check code stands for one certificate, not for whatever comes with it ----------------------------
def test_sec9_a_second_authority_sent_along_is_not_trusted(clinic, tmp_path):
    real, theirs, heard = clinic.server.identity, tls.new_identity(["localhost"]), []
    with Serving(_impostor(real, theirs, heard), theirs) as impostor:
        joined = Connection(tmp_path / "clinic.json")
        with pytest.raises(Problem) as refused:
            joined.join(f"localhost:{impostor.port}", tls.check_code(real.authority))
        assert refused.value.code == "clinic_unreachable" and not joined.active
        assert [path for _, path, _ in heard] == ["/clinic-server.pem"]          # nothing else was asked of it
        with pytest.raises(Unreachable):                                         # nor through a file saved before the fix
            Link(Address("localhost", impostor.port), real.authority + theirs.authority).call("GET", "/v1/session")


# -- 2: a new first sign-in code ends what was begun with the old one ------------------------------------------
@pytest.mark.parametrize("change", ["reset", "stop", "remove"])
def test_r13_a_first_sign_in_under_way_ends_with_a_change_of_the_account(clinic, change):
    sarah = clinic.set_up()
    made = sarah.call("POST", "/accounts", json={"login": "omar", "name": "Omar Diaz", "roles": ["check", "restore"]}).json()
    path = f"/accounts/{made['account']['account_id']}"
    thief = clinic.person("omar")
    begun = thief.begin(made["start_code"], "another password").json()
    again = {"reset": lambda: sarah.call("POST", f"{path}/reset"), "stop": lambda: sarah.call("PUT", path, json={"active": False}),
             "remove": lambda: sarah.call("DELETE", path)}[change]()
    assert again.status_code < 300
    done = thief.finish(begun)
    assert (done.status_code, done.json()["code"]) == (409, "enrolment_over")
    if change == "reset":
        omar = clinic.person("omar")
        assert omar.finish(omar.begin(again.json()["start_code"]).json()).status_code == 200


# -- 3 and 4: word lists that several people change ----------------------------------------------------------------
def _always(who: Person) -> list[str]:
    return [e["text"] for e in who.call("GET", "/wordlists").json()["always"]]


def test_r26_a_colleagues_word_is_not_lost_when_lists_read_earlier_are_saved(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    old = sarah.call("GET", "/wordlists").json()
    new = omar.call("GET", "/wordlists").json()
    new["always"].append({"text": "Bluebird House", "category": "ORGANIZATION"})
    assert omar.call("PUT", "/wordlists", json=new).status_code == 200
    refused = sarah.call("PUT", "/wordlists", json={**old, "never": ["Triage"]})
    assert (refused.status_code, refused.json()["code"]) == (409, "word_lists_changed")
    assert _always(omar) == ["Bluebird House"]
    fresh = sarah.call("GET", "/wordlists").json()
    saved = sarah.call("PUT", "/wordlists", json={**fresh, "never": ["Triage"]})
    assert saved.status_code == 200 and saved.json()["version"] != fresh["version"]
    bare = sarah.call("PUT", "/wordlists", json={"always": [], "never": []})      # without a version nothing is replaced
    assert bare.json()["code"] == "word_lists_changed" and _always(omar) == ["Bluebird House"]


def test_r26_lists_saved_while_a_file_waits_for_its_turn_are_the_ones_used(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    lists = sarah.call("GET", "/wordlists").json()
    turn = clinic.server.shared.turn
    turn.acquire()                                                                # a colleague's long check
    save = threading.Thread(target=sarah.call, args=("PUT", "/wordlists"),
                            kwargs={"json": {**lists, "always": [{"text": "Quillmere", "category": "ORGANIZATION"}]}})
    save.start()
    time.sleep(0.4)
    first = threading.Thread(target=omar.upload, args=("Called Quillmere today.\n",))
    first.start()
    time.sleep(0.4)
    turn.release()
    save.join(20)
    first.join(20)
    job = omar.upload("Called Quillmere today.\n")
    assert "Quillmere" not in omar.call("GET", f"/jobs/{job['job_id']}/view").json()["units"][0]["redacted"]


# -- 5 and 6: copies that open --------------------------------------------------------------------------------------
def _opens(copy, passphrase: str, folder) -> bool:
    folder.mkdir(exist_ok=True)
    target = folder / "vault.db"
    target.write_bytes(copy.read_bytes())
    record = copy.with_name(copy.name + ".recovery")
    if record.is_file():
        (folder / "vault.db.recovery").write_bytes(record.read_bytes())
    try:
        recover_clinic_vault(target, MemoryKeyStore(), passphrase).close()
        return True
    except RecoveryFailed:
        return False


def test_r75_no_copy_before_set_up_and_one_at_its_end(clinic, tmp_path):
    clinic.server.keep_up()
    assert clinic.server.last_backup() is None                                    # it could never have been opened
    clinic.set_up()
    copies = clinic.server._backup_files()
    assert len(copies) == 1 and _opens(copies[0], clinic.recovery, tmp_path / "elsewhere")


def test_r75_a_new_recovery_passphrase_opens_the_copies_that_are_there(clinic, tmp_path):
    sarah = clinic.set_up()
    copy = clinic.server._backup_files()[0]
    new = sarah.call("POST", "/clinic/recovery", json={"password": PASSWORD}).json()["recovery_passphrase"]
    assert _opens(copy, new, tmp_path / "new")
    assert not _opens(copy, clinic.recovery, tmp_path / "old")


def test_r74_copies_older_than_two_weeks_go_even_when_there_are_few(clinic):
    clinic.set_up()
    folder = clinic.server.files.backups
    for days in (200, 20, 3):
        (folder / f"vault-{date.today() - timedelta(days=days)}.db").write_bytes(b"old")
        (folder / f"vault-{date.today() - timedelta(days=days)}.db.recovery").write_text("{}")
    clinic.server.back_up(again=False)
    for copy in folder.glob(f"vault-{date.today()}*"):
        copy.unlink()
    clinic.server.back_up()
    assert [p.name for p in clinic.server._backup_files()] == [f"vault-{date.today() - timedelta(days=3)}.db", f"vault-{date.today()}.db"]
    assert len(list(folder.glob("*.recovery"))) == 2


# -- 7: a deleted patient stays deleted ----------------------------------------------------------------------------------
def test_r74_a_file_a_colleague_has_open_cannot_bring_a_deleted_patient_back(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    job, coded = omar.shares()
    other = omar.upload("Patient: Tom Reed\nHeadache since May.\n")["job_id"]
    code = re.search(rb"\[PATIENT-\w+\]", coded).group().decode()
    assert sarah.call("POST", "/clinic/patients/delete", json={"token": code, "password": PASSWORD}).status_code == 200
    assert omar.call("POST", f"/jobs/{job}/export", json={"format": "txt"}).json()["code"] == "job_not_found"
    assert omar.search().json()["items"] == []
    with clinic.server.vault.batch() as db:
        assert "Gonzalez" not in str(db.execute("SELECT value FROM tokens").fetchall())
    assert omar.call("GET", f"/jobs/{other}").status_code == 200                  # another patient's file stays open


def test_r74_a_deleted_patients_name_leaves_the_engines_lists_too(clinic):
    sarah = clinic.set_up()
    lists = sarah.call("GET", "/wordlists").json()
    sarah.call("PUT", "/wordlists", json={**lists, "always": [{"text": "Maria Gonzalez", "category": "PATIENT"}]})
    _, coded = sarah.shares()
    code = re.search(rb"\[PATIENT-\w+\]", coded).group().decode()
    sarah.call("POST", "/clinic/patients/delete", json={"token": code, "password": PASSWORD})
    assert "maria gonzalez" not in clinic.server.engine._always.keys


# -- 8 and 9: the end of a sign-in ------------------------------------------------------------------------------------------
def test_sec7_signing_out_holds_on_this_computer_when_the_server_does_not_answer(clinic, tmp_path):
    sarah = clinic.set_up()
    with Serving(clinic.app, clinic.server.identity) as serving:
        joined = Connection(tmp_path / "clinic.json")
        joined.join(f"localhost:{serving.port}", tls.check_code(clinic.server.identity.authority))
        body = json.dumps({"login": "sarah.lee", "password": PASSWORD, "code": sarah.code()}).encode()
        headers = {"content-type": "application/json", "x-clinicsafeai-check": "none"}
        assert joined.pass_on("POST", "/v1/session", headers, body).status == 200
        link = joined._link
        joined._link = Link(Address("localhost", 1), clinic.server.identity.authority)      # the network goes away
        with pytest.raises(Problem):
            joined.pass_on("DELETE", "/v1/session", headers, b"")
        joined._link = link                                                                   # and comes back
        assert json.loads(joined.pass_on("GET", "/v1/session", {}, b"").body)["state"] == "signed_out"


def test_sec8_a_session_opened_with_a_password_that_was_just_replaced_does_not_hold(clinic, monkeypatch):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    opened = clinic.server.sessions.open

    def slow(account_id, *more):                                                  # the reset falls between check and session
        clinic.server.sessions.close_account(account_id)
        clinic.server.accounts.reset(account_id)
        return opened(account_id, *more)

    monkeypatch.setattr(clinic.server.sessions, "open", slow)
    omar.sign_in()
    monkeypatch.undo()
    assert omar.call("POST", "/restore", json={"text": "x"}).json()["code"] == "signed_out"
    assert omar.call("GET", "/session").json()["state"] == "signed_out"


def test_sec8_ones_own_sign_in_outlasts_a_change_of_password(clinic):
    sarah = clinic.set_up()
    assert sarah.call("PUT", "/session/password", json={"current": PASSWORD, "new": "another horse 43"}).status_code == 204
    assert sarah.search().status_code == 200


# -- 10: names in the word lists -------------------------------------------------------------------------------------------------
def test_sec8_who_may_not_see_names_does_not_see_them_in_the_word_lists(clinic):
    sarah = clinic.set_up()
    ann = clinic.add(sarah, "ann", roles=("check",), name="Ann Wu")
    lists = sarah.call("GET", "/wordlists").json()
    sarah.call("PUT", "/wordlists", json={**lists, "always": [
        {"text": "Maria Gonzalez", "category": "PATIENT"}, {"text": "Dr. Ana Ruiz", "category": "DOCTOR"}]})
    clinic.server.vault.remember("Tom Reed", "PATIENT", "replace", "d" * 12)
    seen = ann.call("GET", "/wordlists")
    assert "Gonzalez" not in seen.text and "Reed" not in seen.text
    assert [e["text"] for e in seen.json()["always"]] == ["Dr. Ana Ruiz"] and seen.json()["hidden"] == 2
    saved = ann.call("PUT", "/wordlists", json={**seen.json(), "always": [], "never": ["Triage"]})
    assert saved.status_code == 200 and "Gonzalez" not in saved.text
    now = sarah.call("GET", "/wordlists").json()                                  # and her save took none of them away
    assert [e["text"] for e in now["always"]] == ["Maria Gonzalez"] and now["never"] == ["Triage"]
    assert [e["text"] for e in now["remembered"]] == ["Tom Reed"] and now["hidden"] == 0


# -- 11: the log keeps who it was ---------------------------------------------------------------------------------------------------
def test_sec3_the_activity_log_names_people_who_were_removed(clinic, caplog):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    sarah.shares()
    assert omar.call("POST", f"/shared/{omar.search().json()['items'][0]['file_id']}/names").status_code == 200
    clinic.server.files.audit.parent.mkdir(parents=True, exist_ok=True)
    sarah.call("DELETE", f"/accounts/{omar.account_id}")
    lines = [r.message[r.message.index("{"):] for r in caplog.records if "{" in r.message and '"event"' in r.message]
    clinic.server.files.audit.write_text("\n".join(lines) + "\n", encoding="utf-8")
    answer = sarah.call("GET", "/clinic/activity").json()
    said = {(i["event"], i["name"], i["about"]) for i in answer["items"]}
    assert ("shared_restore", "Omar Diaz", None) in said and ("account_removed", "Sarah Lee", "Omar Diaz") in said
    assert {"account_id": omar.account_id, "name": "Omar Diaz", "removed": True} in answer["people"]
    assert omar.account_id not in str(sarah.call("GET", "/accounts").json())
    assert clinic.add(sarah, "omar", name="Omar Haddad").account_id != omar.account_id      # the login is free again


# -- 12 and 13: the certificate of a server that runs for months ------------------------------------------------------------------------
def test_sec9_a_certificate_that_runs_out_is_renewed_while_the_server_runs(clinic):
    server, old = clinic.server, clinic.server.identity
    ago = datetime.now(timezone.utc) - timedelta(days=tls.CERTIFICATE_DAYS + 1)
    server.identity = tls.renewed(old, list(old.hosts), ago)
    with Serving(clinic.app, server.identity) as serving:
        server.new_certificate = lambda identity: tls.put_in(serving.config.ssl, identity)
        link = Link(Address("localhost", serving.port), old.authority)
        with pytest.raises(Unreachable):
            link.call("GET", "/v1/session")
        server.keep_up()
        assert link.call("GET", "/v1/session").status == 200                      # the same authority: nobody is asked again
    assert tls.check_code(server.identity.authority) == tls.check_code(old.authority)


def test_sec9_an_address_the_server_gets_later_is_answered(clinic, tmp_path):
    with Serving(clinic.app, clinic.server.identity, "0.0.0.0") as serving:       # knows clinic-pc and localhost only
        joined = Connection(tmp_path / "clinic.json")
        joined.join(f"{own_address() or '127.0.0.2'}:{serving.port}", tls.check_code(clinic.server.identity.authority))
        assert joined.active
    clinic.server.find_hosts = lambda: ["clinic-pc", "192.168.7.20", "localhost", "127.0.0.1"]
    clinic.server.look_at_hosts()
    assert "192.168.7.20" in clinic.server.identity.hosts and clinic.server.status()["addresses"] == ["clinic-pc", "192.168.7.20"]
    assert "192.168.7.20" in json.loads((clinic.server.files.home / "connect.json").read_text())["addresses"]


# -- 14: a first start that was cut off, and starting over ----------------------------------------------------------------------------------
def test_r13_a_first_start_cut_off_at_any_moment_is_finished_by_the_next(tmp_path, monkeypatch):
    from pathlib import Path

    path = tmp_path / "server" / "vault.db"
    for stop_at in ("set", "replace"):
        store = MemoryKeyStore()
        with monkeypatch.context() as cut:
            if stop_at == "set":
                cut.setattr(MemoryKeyStore, "set", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
            else:
                cut.setattr(Path, "replace", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
            with pytest.raises(KeyboardInterrupt):
                open_clinic_vault(path, store)
        open_clinic_vault(path, store).close()                                    # never "the saved names are missing"
        assert path.is_file() and [p.name for p in path.parent.iterdir()] == ["vault.db"]
        path.unlink()


def _start(tmp_path, monkeypatch, store, **more):
    ui = tmp_path / "ui"                                                          # stands in for the built screen
    ui.mkdir(exist_ok=True)
    (ui / "index.html").write_text("<div id=root></div>")
    monkeypatch.setattr("app.engine.main.UI_DIST", ui)
    monkeypatch.setattr(start, "key_store", lambda: store)
    monkeypatch.setattr(start.disk, "allowed", lambda result: True)
    monkeypatch.setattr(start, "_late_engine", lambda *a: type("E", (), {"ready": False, "loading": True, "failure": None})())
    return start.build_server(home=tmp_path / "server", port=more.pop("port", _free_port()), host="127.0.0.1", rules_only=True,
                              hosts=more.pop("hosts", ["localhost", "127.0.0.1"]), **more)


def _free_port() -> int:
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_r13_starting_again_sets_everything_aside_and_forgets_the_key(tmp_path, monkeypatch):
    store, home = MemoryKeyStore(), tmp_path / "server"
    running = _start(tmp_path, monkeypatch, store)
    first = running.server.status()["check_code"]
    running.close()
    (home / "vault.db").unlink()                                                  # somebody deleted it after a trial
    with pytest.raises(start.StartError) as refused:
        _start(tmp_path, monkeypatch, store)
    assert "Start again" in refused.value.message
    (home / start.AGAIN_FILE).write_text("yes")
    (home / "backup").mkdir(exist_ok=True)
    (home / "backup" / "vault-2026-01-01.db").write_bytes(b"old")
    running = _start(tmp_path, monkeypatch, store)
    assert running.server.status()["check_code"] != first and not running.server.is_set_up
    assert not (home / start.AGAIN_FILE).exists() and not (home / "backup").exists()
    assert [p.name for p in home.glob("before-*/backup/*")] == ["vault-2026-01-01.db"]
    running.close()


# -- 15: failures are said -------------------------------------------------------------------------------------------------------------------
def test_r12_models_that_cannot_be_loaded_are_said_at_once(tmp_path, monkeypatch, clinic):
    said: list[str] = []
    monkeypatch.setattr("deid.models.verify_ahead", lambda engines: (_ for _ in ()).throw(ZeroDivisionError()))
    engine = start._late_engine(clinic.server.vault, False, said.append)
    with pytest.raises(Exception):
        engine.wait()
    assert "could not be loaded" in said[-1] and "Zero" not in said[-1]
    sarah = clinic.set_up()
    assert sarah.call("GET", "/clinic").json()["models_failed"] is False
    clinic.server.engine.failure = ZeroDivisionError()
    assert sarah.call("GET", "/clinic").json()["models_failed"] is True


def test_r13_an_unexpected_error_of_the_server_is_in_its_log(tmp_path, monkeypatch, capsys):
    from app.launcher import clinic_server

    monkeypatch.setenv("CLINICSAFEAI_SERVER_HOME", str(tmp_path / "server"))
    monkeypatch.setattr(start, "run", lambda *a: (_ for _ in ()).throw(ZeroDivisionError("Maria Gonzalez")))
    assert clinic_server.serve(True) != 0
    log = (tmp_path / "server" / "server.log").read_text(encoding="utf-8")
    assert "ZeroDivisionError" in log and "Gonzalez" not in log and (tmp_path / "server" / "stopped").is_file()


# -- 16: a second start -------------------------------------------------------------------------------------------------------------------------
def test_r13_a_start_before_set_up_keeps_the_code_that_was_shown(tmp_path, monkeypatch):
    store, home = MemoryKeyStore(), tmp_path / "server"
    running = _start(tmp_path, monkeypatch, store)
    code = (home / "setup-code.txt").read_text()
    with pytest.raises(start.StartError) as refused:                              # a second copy while it runs
        _start(tmp_path, monkeypatch, store, port=running.server.port)
    assert refused.value.code == 9 and (home / "setup-code.txt").read_text() == code
    running.close()
    running = _start(tmp_path, monkeypatch, store)                                # the computer was started again
    assert (home / "setup-code.txt").read_text() == code and running.server._setup_digest == digest(code)
    running.close()
    (home / "setup-code.txt").write_text("AAAA-AAAA-AAAA-AAAA")                   # not the server's own: not taken
    running = _start(tmp_path, monkeypatch, store)
    assert running.server._setup_digest != digest("AAAA-AAAA-AAAA-AAAA")
    running.close()


# -- 17: the small ones ----------------------------------------------------------------------------------------------------------------------------
def test_sec8_wrong_recovery_passphrases_are_checked_one_at_a_time(clinic, monkeypatch):
    clinic.set_up()
    now, most, tried = [0], [0], []

    def slow(*a):
        now[0] += 1
        most[0] = max(most[0], now[0])
        tried.append(1)
        time.sleep(0.05)
        now[0] -= 1
        return False

    monkeypatch.setattr("app.engine.clinic.server.recovery_opens", slow)

    def ask():
        with pytest.raises(Problem):
            clinic.server.recover("wrong", "sarah.lee")

    threads = [threading.Thread(target=ask) for _ in range(12)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert most[0] == 1 and len(tried) == 5                                       # and the wait starts at the fifth


def test_r71_a_list_that_stops_says_how_many_there_are(clinic):
    sarah = clinic.set_up()
    for n in range(520):
        clinic.server.vault.share(f"{n:012x}", f"deidentified_2026-12-23_{n:04d}.txt", "txt", "txt", b"x", 0, sarah.account_id)
    answer = sarah.search().json()
    assert len(answer["items"]) == 500 and answer["total"] == 520
    assert sarah.search("_0007").json()["total"] == 1


def test_r13_a_role_given_does_not_sign_a_person_out_and_one_taken_away_does(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar", roles=("check",))
    job, path = omar.upload()["job_id"], f"/accounts/{omar.account_id}"
    assert omar.call("POST", "/restore", json={"text": "x"}).json()["code"] == "not_allowed"
    sarah.call("PUT", path, json={"roles": ["check", "restore"]})
    assert omar.call("GET", f"/jobs/{job}").status_code == 200 and omar.call("POST", "/restore", json={"text": "x"}).status_code == 200
    sarah.call("PUT", path, json={"roles": ["restore"]})
    assert omar.call("GET", f"/jobs/{job}").json()["code"] == "signed_out"


def test_r13_a_damaged_connection_file_is_said_and_not_passed_over(tmp_path):
    path = tmp_path / "clinic.json"
    assert Connection(path).json() == {"mode": "computer"}
    for text in ("{", json.dumps({"host": "clinic-pc", "port": 8443, "authority": "-----BEGIN CERTIFICATE-----\n-----END CERTIFICATE-----"})):
        path.write_text(text)
        assert Connection(path).json() == {"mode": "computer", "lost": True}
    Connection(path).leave()
    assert Connection(path).json() == {"mode": "computer"}
