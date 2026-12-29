"""Making a computer the clinic's server: what the systems are told, checked without telling them (R1.3, R1.4, D-62)."""

import json
import os
import plistlib
import subprocess
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest

from app.engine import disk
from app.engine.clinic import this_computer
from app.launcher import clinic_server, core

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def test_r1_3_the_task_starts_with_windows_and_never_ends_by_itself():
    program = r"C:\Program Files\ClinicSafeAI Server\ClinicSafeAI & co.exe"
    task = ElementTree.fromstring(clinic_server.task_xml(program).split("?>", 1)[1])
    one = lambda path: task.find(path, NS).text                                       # noqa: E731
    assert task.find("t:Triggers/t:BootTrigger", NS) is not None
    assert one("t:Principals/t:Principal/t:UserId") == "S-1-5-18" and one("t:Settings/t:ExecutionTimeLimit") == "PT0S"
    assert one("t:Settings/t:DisallowStartIfOnBatteries") == "false" and one("t:Settings/t:RestartOnFailure/t:Interval") == "PT1M"
    assert int(one("t:Settings/t:RestartOnFailure/t:Count")) <= 255                              # its type in the schema is a byte
    assert one("t:Actions/t:Exec/t:Command") == program and one("t:Actions/t:Exec/t:Arguments") == "--clinic-server run"


def test_r1_3_a_server_that_ended_is_started_again_within_a_minute_whatever_its_exit_code():
    """Windows starts a task again only when its program could not be started: one that ended with an error, after a crash or
    because the drive was not ready yet as the computer started, counts as done and stayed off until the next restart."""
    task = ElementTree.fromstring(clinic_server.task_xml(r"C:\p.exe").split("?>", 1)[1])
    again = task.find("t:Triggers/t:TimeTrigger", NS)
    assert again.find("t:Repetition/t:Interval", NS).text == "PT1M" and again.find("t:Repetition/t:Duration", NS) is None
    assert again.find("t:StartBoundary", NS).text < "2026-12"                                    # begun already, so it counts at once
    assert task.find("t:Settings/t:MultipleInstancesPolicy", NS).text == "IgnoreNew"             # never a second one beside it


def _windows(monkeypatch, tmp_path, fails: str = "") -> list[str]:
    """The commands a set-up on Windows gives, with none of them run; the one that holds `fails` does not work."""
    told = []

    def quiet(command, ok=(0,)):
        told.append(" ".join(command))
        if fails and fails in told[-1] and ok is not None:
            raise OSError(f"{command[0]} answered 1")
        return 0

    monkeypatch.setattr(clinic_server, "_quiet", quiet)
    monkeypatch.setattr(clinic_server, "own_folder", lambda home: told.append("folder"))
    monkeypatch.setattr(clinic_server, "program_folder", lambda: tmp_path / "Program Files" / "ClinicSafeAI Server")
    monkeypatch.setattr(clinic_server.time, "sleep", lambda seconds: None)
    return told


def _at(told: list[str], part: str) -> int:
    return next(n for n, command in enumerate(told) if part in command)


def test_r1_1_windows_does_not_start_the_old_server_while_the_new_one_is_copied(monkeypatch, tmp_path):
    told = _windows(monkeypatch, tmp_path)
    clinic_server._install_windows(tmp_path / "home", tmp_path / "app")
    assert [c.split()[1] for c in told[:3]] == ["/end", "/change", "/end"] and "/disable" in told[1]   # also one begun in between
    assert 2 < _at(told, "robocopy") < _at(told, "/create") < _at(told, "schtasks /run")
    assert not any("/enable" in command for command in told)                                     # /create did it


def test_r1_1_a_set_up_that_fails_leaves_the_server_that_was_there_to_windows(monkeypatch, tmp_path):
    told = _windows(monkeypatch, tmp_path, fails="robocopy")
    with pytest.raises(OSError):
        clinic_server._install_windows(tmp_path / "home", tmp_path / "app")
    assert "/enable" in told[-1]


def test_r1_3_a_removed_server_is_not_started_again(monkeypatch, tmp_path):
    told = _windows(monkeypatch, tmp_path)
    clinic_server._remove_windows()
    assert "/disable" in told[1] and "/end" in told[2] and _at(told, "schtasks /delete") > 2


def test_sec4_windows_powershell_is_not_handed_the_modules_of_another_one(monkeypatch, tmp_path):
    """Started from PowerShell 7, as a script of IT support or the build machine does, the list of its modules came along, and
    Windows PowerShell could then not load the one that tells whose a folder is."""
    seen = []
    monkeypatch.setenv("PSModulePath", r"C:\Program Files\PowerShell\7\Modules")
    monkeypatch.setattr(clinic_server.subprocess, "run", lambda command, **more: seen.append(more["env"]) or subprocess.CompletedProcess(command, 0, "", ""))
    clinic_server._sddl(tmp_path)
    disk.check(tmp_path, platform="win32")
    this_computer._look()
    assert len(seen) == 4 and not any("PSModulePath" in env for env in seen) and all("PATH" in env for env in seen)


def test_sec4_the_vaults_folder_is_closed_to_everyone_else():
    owner, command = clinic_server.close_folder(Path("/v"))
    assert owner[-2:] == ["/setowner", "*S-1-5-32-544"] and "/inheritance:r" in command and [c for c in command if c.startswith("*S-")] == [
        "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"]


def test_sec4_a_folder_somebody_else_made_is_not_the_servers():
    closed = "O:BAG:S-1-5-21-1-2-3-513D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"
    assert clinic_server.is_closed(closed + "\r\n") and clinic_server.is_closed(closed.replace("O:BA", "O:SY"))
    assert not clinic_server.is_closed(closed.replace("O:BA", "O:S-1-5-21-1-2-3-1001"))         # its owner can open it again
    assert not clinic_server.is_closed(closed.replace("D:PAI", "D:AI"))                        # takes rights from above
    assert not clinic_server.is_closed(closed + "(A;OICI;0x1200a9;;;BU)") and not clinic_server.is_closed("")


def test_sec4_a_folder_as_python_makes_it_on_windows_is_closed():
    """`mkdir(mode=0o700)` also names whoever owns the folder (OW, Python 3.12.4 and later), and icacls leaves that entry: the
    owner is the administrators, so it opens the folder to nobody else. Every first set-up on Windows stopped here."""
    made = "O:BAG:S-1-5-21-1-2-3-513D:PAI(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"
    assert clinic_server.is_closed(made)
    assert not clinic_server.is_closed(made.replace("O:BA", "O:S-1-5-21-1-2-3-1001"))           # there the owner is a user


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="Windows folder rights")
def test_sec4_a_folder_that_was_there_before_is_set_aside_on_windows(tmp_path):
    home = tmp_path / "ClinicSafeAI Server"
    home.mkdir()
    subprocess.run(["icacls", str(home), "/setowner", os.environ["USERNAME"]], check=True)     # what an administrator makes is theirs
    (home / "recovery.txt").write_text("planted")
    clinic_server.own_folder(home)
    assert list(home.iterdir()) == [] and clinic_server.is_closed(clinic_server._sddl(home))
    assert (tmp_path / "ClinicSafeAI Server (found 1)" / "recovery.txt").read_text() == "planted"
    (home / "vault.db").write_text("ours")
    clinic_server.own_folder(home)                                                              # an update: it stays
    assert (home / "vault.db").read_text() == "ours"


def test_sec9_the_port_is_opened_for_this_program_and_not_on_public_networks():
    _, rule = clinic_server.open_port(r"C:\p.exe")
    assert "profile=private,domain" in rule and r"program=C:\p.exe" in rule and "localport=8443" in rule and "dir=in" in rule


def test_r1_3_a_mac_starts_it_again_when_it_stops():
    agent = plistlib.loads(clinic_server.agent_plist("/Applications/ClinicSafeAI.app/Contents/MacOS/ClinicSafeAI"))
    assert agent["KeepAlive"] and agent["RunAtLoad"] and agent["ProgramArguments"][1:] == ["--clinic-server", "run"]


def test_d62_what_the_person_at_the_server_is_told(tmp_path):
    assert clinic_server.read_about(tmp_path) is None
    (tmp_path / "connect.json").write_text(json.dumps({"addresses": ["clinic-pc", "192.168.1.20"], "port": 8443, "check_code": "AAAA-BBBB-CCCC-DDDD"}))
    (tmp_path / "setup-code.txt").write_text("1111-2222-3333-4444\n")
    text = clinic_server.read_about(tmp_path).text()
    assert "Server address:  localhost\n" in text and "Server address:  clinic-pc\n" in text
    assert "AAAA-BBBB-CCCC-DDDD" in text and "1111-2222-3333-4444" in text
    (tmp_path / "setup-code.txt").unlink()
    assert "set-up code" not in clinic_server.read_about(tmp_path).text()
    assert clinic_server.read_about(tmp_path, since=(tmp_path / "connect.json").stat().st_mtime + 5) is None    # from before


def test_d62_the_running_server_writes_how_to_reach_it(clinic):
    about = clinic_server.read_about(clinic.server.files.home)
    assert about.addresses == ("clinic-pc",) and about.setup_code == clinic.setup_code
    clinic.set_up()
    assert clinic_server.read_about(clinic.server.files.home).setup_code is None


@pytest.mark.skipif(__import__("sys").platform in ("win32", "darwin"), reason="installs a real server there")
def test_r1_3_another_system_is_told_what_to_do(tmp_path):
    report = tmp_path / "report.txt"
    assert core.main(["--clinic-server", "install", "--yes", "--report", str(report)]) == 12
    assert "SERVER.md" in report.read_text()


def test_sec5_no_code_or_passphrase_is_ever_an_argument():
    """Command lines are kept by the system and seen by other programs."""
    source = Path(clinic_server.__file__).read_text(encoding="utf-8") + Path(core.__file__).read_text(encoding="utf-8")
    assert "--passphrase" not in source and "--password" not in source and "--pin" not in source
