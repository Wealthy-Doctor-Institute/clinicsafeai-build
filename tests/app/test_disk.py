"""R1.6, SEC-4, CLAUDE.md invariant 4: the app refuses to start when full-disk encryption is off.

The probes are replaced by fakes: the tests never call PowerShell or fdesetup. The real probes are
run on Windows and macOS by the desktop workflow (.github/workflows/desktop.yml)."""

from __future__ import annotations

import subprocess
from pathlib import PureWindowsPath

import pytest

from app.engine import disk


def runner(stdout: str = "", returncode: int = 0, raises: Exception | None = None):
    calls = []

    def run(command, timeout):
        calls.append(command)
        if raises:
            raise raises
        return subprocess.CompletedProcess(command, returncode, stdout=stdout, stderr="")

    run.calls = calls
    return run


@pytest.mark.parametrize("value, state", [
    ("1", "on"), ("6", "on"),                        # BitLocker on; on and locked (a data drive)
    ("2", "off"), ("0", "unknown"), ("3", "off"),    # off; says nothing (the system account gets it for every drive); still encrypting
    ("4", "off"), ("5", "off"), ("8", "off"),        # decrypting; suspended; waiting for activation
    ("", "unknown"), ("not a number", "unknown"),
])
def test_r1_6_windows_bitlocker_states(value, state):
    run = runner(stdout=f"{value}\r\n")
    result = disk.check(PureWindowsPath(r"C:\Users\pat\AppData\Local\ClinicSafeAI\vault.db"), platform="win32", run=run)
    assert result.state == state
    command = run.calls[0]
    assert command[0].lower().startswith("powershell") and "'C:'" in command[-1]
    assert "BitLockerProtection" in command[-1]
    assert not any("manage-bde" in part for part in command)            # needs no administrator rights


@pytest.mark.parametrize("answer, state", [("1 1\r\n", "on"), ("0 1", "off"), ("1 2", "off"), ("0 0", "off"), (" ", "unknown"), ("2", "unknown")])
def test_d65_the_system_account_asks_bitlocker_itself(answer, state):
    """The clinic's server runs as the system: when Explorer's property says nothing there, BitLocker is asked."""
    asked = []

    def run(command, timeout):
        asked.append(command[-1])
        return subprocess.CompletedProcess(command, 0, stdout="" if len(asked) == 1 else answer, stderr="")

    assert disk.check(PureWindowsPath(r"C:\ProgramData\ClinicSafeAI Server\vault.db"), platform="win32", run=run).state == state
    assert "Win32_EncryptableVolume" in asked[1] and "DriveLetter='C:'" in asked[1] and asked[1].count('"') == 4


def answering(explorer: dict, itself: dict | None):
    """Windows PowerShell as an account sees it: Explorer's value for each drive, and BitLocker's own answer (None: refused)."""
    def run(command, timeout):
        drive = next(d for d in ("C:", "D:") if f"'{d}'" in command[-1])
        if "Win32_EncryptableVolume" in command[-1]:
            return subprocess.CompletedProcess(command, 0 if itself else 1, stdout=(itself or {}).get(drive, ""), stderr="")
        return subprocess.CompletedProcess(command, 0, stdout=explorer[drive], stderr="")
    return run


SERVER = PureWindowsPath(r"C:\ProgramData\ClinicSafeAI Server\vault.db")


@pytest.mark.parametrize("explorer", ["0", "2", ""])
@pytest.mark.parametrize("itself, state", [("1 1", "on"), ("0 1", "off"), ("1 2", "off"), ("0 0", "off")])
def test_sec4_bitlocker_itself_decides_when_explorer_does_not_say_on(explorer, itself, state):
    """For the system account Explorer says 0 about a drive that is encrypted: no server started on a PC with BitLocker
    (found on a real one, 2027-01-01)."""
    assert disk.check(SERVER, platform="win32", run=answering({"C:": explorer}, {"C:": itself}), environment={}).state == state


@pytest.mark.parametrize("explorer, state", [("2", "off"), ("3", "off"), ("5", "off"), ("8", "off"), ("0", "unknown"), ("", "unknown"), ("1", "on")])
def test_r1_6_a_person_who_may_not_ask_bitlocker_gets_the_answer_of_explorer(explorer, state):
    assert disk.check(SERVER, platform="win32", run=answering({"C:": explorer}, None), environment={}).state == state


def test_r1_6_the_message_names_the_drive():
    result = disk.check(SERVER, platform="win32", run=answering({"C:": "1", "D:": "2"}, None), environment={"TEMP": r"D:\Temp"})
    assert result.state == "off" and "drive D: of this computer" in disk.message(result) and "C:" not in disk.message(result)


def test_r1_6_windows_checks_the_drive_that_holds_the_vault():
    run = runner(stdout="1")
    disk.check(PureWindowsPath(r"D:\Profiles\ClinicSafeAI\vault.db"), platform="win32", run=run)
    assert "'D:'" in run.calls[0][-1]


@pytest.mark.parametrize("stdout, state", [
    ("FileVault is On.\n", "on"),
    ("FileVault is Off.\n", "off"),
    ("FileVault is On.\nEncryption in progress: Percent completed = 40\n", "off"),
    ("FileVault is On.\nDecryption in progress: Percent completed = 10\n", "off"),
    ("", "unknown"),
])
def test_r1_6_macos_filevault_states(stdout, state):
    run = runner(stdout=stdout)
    assert disk.check(PureWindowsPath("/Users/pat/vault.db"), platform="darwin", run=run).state == state
    assert run.calls[0] == ["fdesetup", "status"]                       # no sudo needed


def test_r1_6_a_probe_that_fails_or_hangs_is_unknown_never_on():
    for run in (runner(raises=FileNotFoundError()), runner(raises=subprocess.TimeoutExpired("x", 1)),
                runner(stdout="1", returncode=1)):
        assert disk.check(PureWindowsPath(r"C:\v.db"), platform="win32", run=run).state == "unknown"


def test_r1_6_other_systems_are_unknown():
    assert disk.check(PureWindowsPath("/home/pat/v.db"), platform="linux", run=runner()).state == "unknown"


def test_r1_6_only_on_lets_the_app_start(monkeypatch):
    monkeypatch.delenv(disk.DEV_OVERRIDE, raising=False)
    assert disk.allowed(disk.DiskCheck("on", "win32"))
    for state in ("off", "unknown"):
        assert not disk.allowed(disk.DiskCheck(state, "win32"))


def test_r1_6_the_development_override_is_explicit(monkeypatch):
    monkeypatch.setenv(disk.DEV_OVERRIDE, "1")
    assert disk.allowed(disk.DiskCheck("off", "linux"))
    monkeypatch.setenv(disk.DEV_OVERRIDE, "yes")                         # only "1" counts
    assert not disk.allowed(disk.DiskCheck("off", "linux"))


@pytest.mark.parametrize("platform, words", [
    ("win32", ["BitLocker", "Device encryption"]),
    ("darwin", ["FileVault", "System Settings"]),
    ("linux", ["encrypted"]),
])
def test_r1_6_messages_are_plain_and_say_what_to_do(platform, words):
    for state in ("off", "unknown"):
        text = disk.message(disk.DiskCheck(state, platform))
        assert text.startswith("ClinicSafeAI can't start")
        assert all(w in text for w in words)
        assert "PHI" not in text and "invariant" not in text


def test_r1_6_engine_refuses_to_start_with_the_disk_unencrypted(monkeypatch, tmp_path, capsys):
    from app.engine import main
    monkeypatch.delenv(disk.DEV_OVERRIDE, raising=False)
    monkeypatch.setenv("DEID_DEV_MEMORY_KEYSTORE", "1")                  # would be reached only after the check
    monkeypatch.setenv("CLINICSAFEAI_HOME", str(tmp_path))
    monkeypatch.setattr(disk, "check", lambda path, **_: disk.DiskCheck("off", "win32"))
    with pytest.raises(SystemExit) as stop:
        main.run(["--ui", "--no-browser"])
    assert stop.value.code == 4
    assert "BitLocker" in capsys.readouterr().err
    assert not (tmp_path / "vault.db").exists()                          # nothing written before the check
