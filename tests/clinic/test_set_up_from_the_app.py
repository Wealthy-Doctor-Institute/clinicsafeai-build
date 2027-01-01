"""The clinic's server set up from the app's own screen, and what it needs of its computer (R1.3, D-65)."""

import json
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from app.engine.clinic import this_computer
from app.launcher import clinic_server
from app.launcher.core import _arguments
from app.launcher.server_setup import COPYING, DECLINED, DONE, FAILED, STARTING, Answer, ServerSetup, read

ABOUT = {"addresses": ["clinic-pc", "192.168.1.20"], "port": 8443, "check_code": "AAAA-BBBB-CCCC-DDDD"}


@pytest.fixture(autouse=True)
def temp(monkeypatch, tmp_path_factory) -> Path:
    """A folder for temporary files of each test alone: a set-up that another test left at work there would be followed."""
    folder = tmp_path_factory.mktemp("temp")
    monkeypatch.setattr("tempfile.tempdir", str(folder))
    return folder


def _until(setup: ServerSetup, *states, seconds: float = 5) -> dict:
    until = time.monotonic() + seconds
    while (now := setup.json())["state"] not in states:
        assert time.monotonic() < until, now
        time.sleep(0.01)
    return now


def test_d65_the_screen_follows_each_step_and_gets_the_codes_at_the_end():
    steps, go = [], threading.Event()

    def run(arguments):
        given = _arguments(arguments)                                  # the command line the app itself understands
        assert (given.clinic_server, given.yes) == ("install", True)
        answer, steps[:] = Answer(Path(given.answer)), [given.answer]
        for state in (COPYING, STARTING):
            answer.say(state)
            go.wait(5)
            go.clear()
        answer.say(DONE, address="localhost", check_code="AAAA-BBBB-CCCC-DDDD", setup_code="EEEE-FFFF-GGGG-HHHH")
        answer._busy.release()                                         # as when the program ends
        return 0

    setup = ServerSetup(run, available=True)
    assert setup.json() == {"available": True, "state": "none"}
    setup.start()
    _until(setup, COPYING)
    go.set()
    _until(setup, STARTING)
    assert setup.start()["state"] == STARTING                          # a second press starts no second one
    go.set()
    assert _until(setup, DONE) == {"available": True, "state": DONE, "address": "localhost", "check_code": "AAAA-BBBB-CCCC-DDDD",
                                   "setup_code": "EEEE-FFFF-GGGG-HHHH"}
    assert not Path(steps[0]).parent.exists()                          # the codes stay in no file


@pytest.mark.parametrize("code,said,state,message", [
    (None, None, DECLINED, None), (11, None, DECLINED, None),
    (12, {"state": FAILED, "message": "netsh answered 1"}, FAILED, "netsh answered 1"),
    (1, None, FAILED, "The server could not be set up"), (13, {"state": STARTING}, FAILED, "The server could not be set up"),
])
def test_d65_a_no_and_a_failure_are_told_apart(code, said, state, message):
    def run(arguments):
        if said:
            Answer(Path(arguments[-1])).say(**said)
        return code

    setup = ServerSetup(run, available=True)
    setup.start()
    end = _until(setup, state)
    assert message is None or message in end["message"]
    assert setup.start()["state"] in ("asking", STARTING, state)       # it can be tried again


def test_d65_windows_that_cannot_start_it_is_a_failure():
    def run(arguments):
        raise OSError("Windows answered 5")

    setup = ServerSetup(run, available=True)
    setup.start()
    assert "ask your IT support" in _until(setup, FAILED)["message"]


@pytest.mark.skipif(sys.platform == "win32", reason="rights, not modes: .github/scripts/clinic_server_check.py looks at them")
def test_sec4_the_answer_is_for_this_user_alone(tmp_path):
    seen = []
    setup = ServerSetup(lambda arguments: seen.append(Path(arguments[-1]).parent.stat().st_mode & 0o777) or 11, available=True)
    setup.start()
    _until(setup, DECLINED)
    assert seen == [0o700]


def test_d65_only_an_installed_app_offers_it():
    assert ServerSetup().available is False and ServerSetup().start() == {"available": False, "state": "none"}


def _installed(monkeypatch, tmp_path, system="darwin"):
    from app.engine.clinic import start

    monkeypatch.setattr(clinic_server.sys, "platform", system)
    monkeypatch.setattr(start, "server_home", lambda: tmp_path / "server")
    monkeypatch.setattr(clinic_server, "_administrator", lambda: True, raising=False)
    (tmp_path / "server").mkdir()

    def begins(*_):
        (tmp_path / "server" / "connect.json").write_text(json.dumps(ABOUT))
        (tmp_path / "server" / "setup-code.txt").write_text("EEEE-FFFF-GGGG-HHHH\n")

    monkeypatch.setattr(clinic_server, "_install_mac", begins)
    monkeypatch.setattr(clinic_server, "_install_windows", begins)


@pytest.mark.parametrize("system", ["darwin", "win32"])
def test_d65_the_installing_program_says_how_to_reach_the_server(monkeypatch, tmp_path, system, capsys):
    _installed(monkeypatch, tmp_path, system)
    lines = open(tmp_path / "report.txt", "w")
    assert clinic_server.install(tmp_path, True, lines, Answer(tmp_path / "answer.json")) == 0
    assert read(tmp_path / "answer.json") == {"state": DONE, "address": "localhost", "check_code": ABOUT["check_code"],
                                              "setup_code": "EEEE-FFFF-GGGG-HHHH"}


def test_r1_3_what_the_server_wrote_in_the_same_moment_counts_as_new(tmp_path):
    """Windows counts a file's time and the clock in steps, and the two are rounded differently: a file of this moment can look a
    hair older than the moment (the build machine of 2026-12-29 waited four minutes for a server that had answered)."""
    path, now = tmp_path / "connect.json", 1_798_573_084.9034217
    path.write_text(json.dumps(ABOUT))
    for older, seen in ((0, True), (0.000001, True), (0.02, True), (2, False)):
        os.utime(path, (now - older, now - older))
        assert (clinic_server.read_about(tmp_path, now) is not None) == seen, older


def test_d65_without_an_administrator_windows_is_not_asked_twice(monkeypatch, tmp_path):
    _installed(monkeypatch, tmp_path, "win32")
    monkeypatch.setattr(clinic_server, "_administrator", lambda: False)
    monkeypatch.setattr(clinic_server, "_again_as_administrator", lambda *_: pytest.fail("asked again"))
    assert clinic_server.install(tmp_path, True, open(tmp_path / "r", "w"), Answer(tmp_path / "answer.json")) == 12
    assert "administrator" in read(tmp_path / "answer.json")["message"]


@pytest.mark.parametrize("program,later", [
    ("/Volumes/ClinicSafeAI/ClinicSafeAI.app/Contents/MacOS/ClinicSafeAI", True),
    ("/private/var/folders/x1/T/AppTranslocation/9A/d/ClinicSafeAI.app/Contents/MacOS/ClinicSafeAI", True),
    ("/Applications/ClinicSafeAI.app/Contents/MacOS/ClinicSafeAI", False)])
def test_r1_3_a_mac_app_that_is_not_in_its_place_is_told_so(monkeypatch, tmp_path, program, later):
    assert clinic_server.moved_later(program) is later
    _installed(monkeypatch, tmp_path)
    monkeypatch.setattr(clinic_server.sys, "executable", program)
    code = clinic_server.install(tmp_path, True, open(tmp_path / "r", "w"), Answer(tmp_path / "answer.json"))
    assert (code, "Applications" in read(tmp_path / "answer.json").get("message", "")) == ((12, True) if later else (0, False))


def test_d65_the_apps_routes(tmp_path):
    from .test_joined_app import _app

    desk, _, _ = _app(tmp_path)
    assert desk.get("/v1/connection/server").json() == {"available": False, "state": "none"}
    refused = desk.post("/v1/connection/server", json={})
    assert (refused.status_code, refused.json()["code"]) == (501, "server_not_available")
    desk.app.state.server_setup = ServerSetup(lambda arguments: 11, available=True)
    assert desk.post("/v1/connection/server", json={"what": "reboot"}).status_code == 422
    assert desk.post("/v1/connection/server", json={"what": "code"}).status_code == 202
    assert TestClient(desk.app, base_url="http://127.0.0.1").post("/v1/connection/server", json={}).status_code == 401     # no launch token
    _until(desk.app.state.server_setup, DECLINED)
    assert desk.get("/v1/connection/server").json() == {"available": True, "state": DECLINED}


@pytest.mark.parametrize("answer,public", [("0\r\n", True), ("0\n0\n", True), ("0\n1\n", False), ("2\n", False), ("", False)])
def test_d65_a_network_windows_calls_public_keeps_the_others_out(answer, public):
    assert this_computer.is_public(answer, None) is public


def test_d65_a_manager_is_told_about_a_public_network(clinic, monkeypatch):
    monkeypatch.setattr(this_computer, "on_a_public_network", lambda address: True)
    assert clinic.set_up().call("GET", "/clinic").json()["public_network"] is True


def test_r1_3_a_mac_does_not_fall_asleep_under_its_server():
    assert this_computer.awake_command(412) == ["/usr/bin/caffeinate", "-i", "-w", "412"]


# -- what the review of D-65 found ----------------------------------------------------------------------
def test_d65_on_windows_the_answer_can_be_read_by_the_person_at_the_screen(monkeypatch, tmp_path):
    """`tempfile.mkdtemp` closes its folder to all but the owner of what is in it, and what an administrator's program writes
    belongs to the administrators: the app could never read the answer."""
    from app.launcher import server_setup

    monkeypatch.setattr(server_setup.sys, "platform", "win32")
    monkeypatch.setattr(server_setup.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(server_setup.tempfile, "mkdtemp", lambda **_: pytest.fail("mkdtemp"))
    made, ran = [], []

    def windows(command, **_):
        ran.append(command)
        return SimpleNamespace(returncode=0, stdout='"clinic-pc\\zoë, md","S-1-5-21-11-22-33-1001"\n')

    monkeypatch.setattr(server_setup.subprocess, "run", windows)
    monkeypatch.setattr(Path, "mkdir", lambda self, *a, **k: made.append((self.parent, a, k)))
    folder = server_setup.own_folder()
    assert made == [(tmp_path, (), {})]                                # no mode: that would be for the owner of what is in it
    # The user's own right is given by name: Temp passes nothing on where it was made anew (a build machine of 2026-12-29).
    assert ran[-1] == ["icacls", str(folder), "/inheritance:r", "/grant:r", "*S-1-5-21-11-22-33-1001:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F",
                       "*S-1-5-32-544:(OI)(CI)F"]


@pytest.mark.parametrize("answer", ["", "no such command"])
def test_d65_a_windows_that_does_not_say_who_the_user_is_leaves_the_folder_as_temp_made_it(monkeypatch, tmp_path, answer):
    from app.launcher import server_setup

    monkeypatch.setattr(server_setup.sys, "platform", "win32")
    monkeypatch.setattr(server_setup.tempfile, "gettempdir", lambda: str(tmp_path))
    ran = []
    monkeypatch.setattr(server_setup.subprocess, "run", lambda command, **_: ran.append(command) or SimpleNamespace(returncode=1, stdout=answer))
    assert server_setup.own_folder().is_dir() and [command[0] for command in ran] == ["whoami"]


def test_sec4_an_answer_nobody_read_is_deleted_when_the_app_opens_again(monkeypatch, tmp_path):
    from app.launcher import server_setup

    monkeypatch.setattr(server_setup.tempfile, "gettempdir", lambda: str(tmp_path))
    left, other = tmp_path / "clinicsafeai-server-12ab", tmp_path / "somebody-elses"
    for folder in (left, other):
        folder.mkdir()
        (folder / "answer.json").write_text("{}")
    ServerSetup(available=True)
    assert not left.exists() and other.exists()


def test_d65_a_long_copy_does_not_use_up_the_time_to_start(monkeypatch, tmp_path):
    _installed(monkeypatch, tmp_path)
    clock = [1_000_000.0]
    monkeypatch.setattr(clinic_server.time, "time", lambda: clock[0])
    monkeypatch.setattr(clinic_server.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(clinic_server, "_install_mac", lambda *_: clock.__setitem__(0, clock[0] + 900))       # a slow disk
    looks = []

    def about(home, since=0.0):
        looks.append(1)
        return clinic_server.About(("clinic-pc",), 8443, "AAAA-BBBB-CCCC-DDDD") if len(looks) > 20 else None

    monkeypatch.setattr(clinic_server, "read_about", about)
    assert clinic_server.install(tmp_path, True, open(tmp_path / "r", "w"), Answer(tmp_path / "answer.json")) == 0


def test_d65_the_set_up_code_can_be_asked_for_again_without_setting_up_again(monkeypatch, tmp_path):
    _installed(monkeypatch, tmp_path)
    monkeypatch.setattr(clinic_server, "_install_mac", lambda *_: pytest.fail("installed again"))
    lines = open(tmp_path / "r", "w")
    assert clinic_server.show_code(lines, Answer(tmp_path / "answer.json")) == 13
    assert "no clinic's server" in read(tmp_path / "answer.json")["message"]
    (tmp_path / "server" / "connect.json").write_text(json.dumps(ABOUT))
    (tmp_path / "server" / "setup-code.txt").write_text("EEEE-FFFF-GGGG-HHHH\n")
    assert clinic_server.show_code(lines, Answer(tmp_path / "answer.json")) == 0
    assert read(tmp_path / "answer.json")["setup_code"] == "EEEE-FFFF-GGGG-HHHH"
    asked = []
    setup = ServerSetup(lambda arguments: asked.append(_arguments(arguments).clinic_server) or 11, available=True)
    setup.start("code")
    _until(setup, DECLINED)
    assert asked == ["code"]
