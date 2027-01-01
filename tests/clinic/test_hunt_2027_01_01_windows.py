"""What a real Windows PC does that no build machine did (hunt of 2027-01-01): several networks at once, a Windows in another
language, a port that an update lets go of slowly."""

import socket
import subprocess
import sys
import threading
import time

import pytest

from app.engine import disk, problems
from app.engine.clinic import this_computer
from app.engine.clinic.network import take_port
from app.launcher import clinic_server

WIFI, WSL = "192.168.1.20", "172.28.0.1"


# -- the network the other computers come by --------------------------------------------------------------
@pytest.mark.parametrize("answer,address,public", [
    (f"0 {WIFI}\r\n1 {WSL}\r\n", WIFI, True),                  # Wi-Fi public, a virtual adapter private: nobody reaches the server
    (f"1 {WIFI}\r\n0 {WSL}\r\n", WIFI, False),
    (f"0 169.254.3.4 {WIFI}\n2 10.0.0.5\n", WIFI, True),       # an adapter with two addresses
    (f"0 {WIFI}0\n1 {WSL}\n", WIFI, False),                    # another address that begins the same
    (f"0\n1 {WSL}\n", WIFI, False), ("0 \n0\n", None, True), ("1\n", None, False), ("", WIFI, False)])      # not known which: all of them
def test_d65_the_network_whose_address_the_server_hands_out_decides(answer, address, public):
    assert this_computer.is_public(answer, address) is public


def test_d65_a_manager_is_told_about_the_network_of_the_invitations(clinic, monkeypatch):
    clinic.server.hosts = ["clinic-pc", "clinic-pc.local", WIFI, WSL, "localhost", "127.0.0.1"]
    monkeypatch.setattr(this_computer.sys, "platform", "win32")
    monkeypatch.setattr(this_computer, "_looked", (0.0, ""))
    monkeypatch.setattr(this_computer, "_look", lambda: f"1 {WSL}\n0 {WIFI}\n")
    assert clinic.set_up().call("GET", "/clinic").json()["public_network"] is True


def test_sec9_the_first_address_is_the_one_in_use_now(clinic, monkeypatch):
    """A VPN that was on when the server started, or a cable pulled out: an invitation carries the first number only."""
    now = [WSL]
    clinic.server.find_hosts = lambda: ["clinic-pc", *sorted([WIFI, WSL], key=lambda a: a != now[0]), "localhost", "127.0.0.1"]
    clinic.server.look_at_hosts()
    monkeypatch.setattr("app.engine.clinic.server.own_address", lambda: now[0])
    assert clinic.server.number() == WSL
    now[0] = WIFI
    clinic.server.look_at_hosts(quick=True)
    assert clinic.server.number() == WIFI and clinic.server.status()["addresses"] == ["clinic-pc", WIFI, WSL]


def test_d65_a_computer_that_does_not_reach_the_server_is_told_where_to_look():
    message = problems.Problem("clinic_unreachable").message
    assert message.startswith("The clinic's server does not answer.") and "On the server" in message and "Private network" in message


# -- a Windows in another language ------------------------------------------------------------------------
@pytest.mark.parametrize("ask", [lambda home: disk._run(["powershell"], 30).stdout, lambda home: this_computer._look(), clinic_server._sddl])
def test_r1_6_words_python_cannot_read_do_not_stop_the_app(tmp_path, monkeypatch, ask):
    """Windows PowerShell writes its errors in the letters of the console (an umlaut is 0x81 in cp850) and Python reads them in
    those of the system (cp1252, which has no 0x81): the app ended with "unexpected problem" in place of the reason."""
    told = "import sys; sys.stdout.write('1'); sys.stderr.buffer.write(bytes([0x81, 0xff]))"
    run = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda command, **how: run([sys.executable, "-c", told], **how))      # in place of PowerShell
    assert ask(tmp_path) == "1"


# -- the port after an update --------------------------------------------------------------------------------
def test_r1_3_a_port_that_is_still_being_let_go_of_is_waited_for():
    """Windows keeps a port that was taken for one program alone until the last connection to it has ended, a while after the
    program has: an update said that another program uses the port."""
    held = socket.socket()
    held.bind(("127.0.0.1", 0))                               # taken, and nobody answers there
    port = held.getsockname()[1]
    with pytest.raises(OSError):
        take_port("127.0.0.1", port, 0)
    threading.Timer(0.7, held.close).start()
    take_port("127.0.0.1", port, 10).close()


def test_r1_3_a_port_where_somebody_answers_is_refused_at_once():
    with socket.create_server(("127.0.0.1", 0)) as other:
        began = time.monotonic()
        with pytest.raises(OSError):
            take_port("127.0.0.1", other.getsockname()[1], 10)
        assert time.monotonic() - began < 2
