"""Full-disk encryption check before start-up (R1.6, SEC-4, CLAUDE.md invariant 4).

The vault is encrypted with SQLCipher, but the spec also requires the drive itself to be encrypted,
so that temporary files, swap and crash dumps are covered. The app refuses to start, with a plain
message, unless the check says "on" for every drive concerned: the one with the vault, the one with
Windows (swap, crash dumps) and the one for temporary files, or on a Mac the startup disk and the
volume of the vault when that is another one (D-71).

- Windows: the BitLocker state of a drive, read from the Explorer property
  System.Volume.BitLockerProtection through PowerShell. This needs no administrator rights
  (manage-bde and Get-BitLockerVolume do). Windows "Device encryption" is BitLocker and reports the
  same way. Only 1 (on) and 6 (on, locked) count as on; 8 (waiting for activation) keeps the key
  in the clear, and a drive still encrypting is not yet covered. A program that Windows runs as the
  system, such as the clinic's server, gets 0 there for every drive. So whenever Explorer does not
  say "on", BitLocker itself is asked, which answers the system and administrators, and decides.
- macOS: `fdesetup status` (no sudo needed): "FileVault is On." with no encryption or decryption
  in progress. For another volume `diskutil info` says whether it is encrypted.
- Anything else, a probe that fails or times out, or an answer that cannot be read: "unknown",
  which does not start (fail closed, invariant 7).

DEID_DEV_ALLOW_UNENCRYPTED_DISK=1 skips the refusal for development and the test workflows only,
like DEID_DEV_UNVERIFIED_MODELS. The check never reads files and reports no document content.
"""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import PurePath, PureWindowsPath
from typing import Callable, Mapping, NamedTuple
from xml.parsers.expat import ExpatError

DEV_OVERRIDE = "DEID_DEV_ALLOW_UNENCRYPTED_DISK"
_TIMEOUT = 30
_BITLOCKER_ON = {"1", "6"}
_BITLOCKER_ITSELF = ("$v = Get-CimInstance -Namespace root/cimv2/Security/MicrosoftVolumeEncryption -ClassName Win32_EncryptableVolume "
                     "-Filter \"DriveLetter='{drive}'\"; "
                     "\"$($v.ProtectionStatus) $((Invoke-CimMethod -InputObject $v -MethodName GetConversionStatus).ConversionStatus)\"")

Run = Callable[[list, int], subprocess.CompletedProcess]


class DiskCheck(NamedTuple):
    state: str                        # "on", "off" or "unknown"
    platform: str
    drives: tuple[str, ...] = ()      # on Windows the drives that are not "on"


def powershell_environment() -> dict[str, str]:
    """This process's environment for a call of Windows PowerShell, without the list of modules: started from PowerShell 7
    (a script of IT support), the app was handed that one's, whose modules Windows PowerShell cannot load."""
    return {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}


def _run(command: list, timeout: int) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)       # no console window from the launcher
    # errors: Windows PowerShell writes its messages in the letters of the console, Python reads those of the system. An umlaut
    # (0x81 in cp850) is none in cp1252, and a message nobody reads would have ended the app.
    return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout, check=False,
                          creationflags=flags, stdin=subprocess.DEVNULL, env=powershell_environment())


def _windows_drives(path: PurePath, environment: Mapping[str, str]) -> list[str]:
    """The drives patient details can reach: the vault's, the one with Windows, the one for temporary files."""
    places = [str(path), environment.get("SystemDrive") or "C:", environment.get("TEMP") or "", environment.get("TMP") or ""]
    drives = [PureWindowsPath(place).drive.rstrip("\\/").upper() for place in places]
    return list(dict.fromkeys(drive or "C:" for drive, place in zip(drives, places) if place))


def _windows_drive(drive: str, run: Run) -> str:
    script = (f"(New-Object -ComObject Shell.Application).NameSpace('{drive}')"
              ".Self.ExtendedProperty('System.Volume.BitLockerProtection')")
    done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], _TIMEOUT)
    value = (done.stdout or "").strip() if done.returncode == 0 else ""
    if value in _BITLOCKER_ON:
        return "on"
    # (protection, conversion): 1 and 1 when the whole drive is encrypted and protected.
    done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _BITLOCKER_ITSELF.format(drive=drive)], _TIMEOUT)
    states = (done.stdout or "").split() if done.returncode == 0 else []
    if len(states) == 2 and all(s.isdigit() for s in states):
        return "on" if states == ["1", "1"] else "off"
    return "off" if value.isdigit() and value != "0" else "unknown"


def _mac_startup_disk(run: Run) -> str:
    done = run(["fdesetup", "status"], _TIMEOUT)
    text = done.stdout or ""
    if done.returncode != 0 or "FileVault is" not in text:
        return "unknown"
    return "on" if "FileVault is On." in text and "in progress" not in text else "off"


def _mac_volume(path: PurePath, run: Run) -> str:
    """The volume that holds the vault: covered by FileVault on the startup disk, otherwise asked for by itself."""
    place = os.path.realpath(path) if sys.platform == "darwin" else str(path)      # a folder can be a link to another disk
    if not place.startswith("/Volumes/"):
        return "on"                                          # on the startup disk, which FileVault answers for
    volume = "/".join(place.split("/")[:3])
    done = run(["diskutil", "info", "-plist", volume], _TIMEOUT)
    try:
        about = plistlib.loads((done.stdout or "").encode())
    except (ValueError, plistlib.InvalidFileException, ExpatError):
        return "unknown"
    if done.returncode != 0 or not isinstance(about, dict):
        return "unknown"
    return "on" if about.get("Encryption") is True or about.get("Encrypted") is True or about.get("FileVault") is True else "off"


def _together(states: list[str]) -> str:
    return "off" if "off" in states else "unknown" if "unknown" in states or not states else "on"


def check(path: PurePath, *, platform: str = sys.platform, run: Run = _run, environment: Mapping[str, str] = os.environ) -> DiskCheck:
    """
    Whether every drive that patient details can reach is encrypted.

    Args:
        path (PurePath): The vault.
        platform (str): For tests.
        run (Run): For tests.
        environment (Mapping[str, str]): For tests.

    Returns:
        DiskCheck: "on" only when each of them is; "off" when one is not; "unknown" when one does not say.
    """
    try:
        if platform == "win32":
            states = {drive: _windows_drive(drive, run) for drive in _windows_drives(path, environment)}
            together = _together(list(states.values()))
            return DiskCheck(together, platform, tuple(d for d, state in states.items() if state == together != "on"))
        if platform == "darwin":
            return DiskCheck(_together([_mac_startup_disk(run), _mac_volume(path, run)]), platform)
    except (OSError, subprocess.SubprocessError):
        return DiskCheck("unknown", platform)
    return DiskCheck("unknown", platform)


def overridden() -> bool:
    from deid.models import dev_switch      # here, not at the top: importing deid loads the detectors

    return dev_switch(DEV_OVERRIDE)


def allowed(result: DiskCheck) -> bool:
    return result.state == "on" or overridden()


def message(result: DiskCheck) -> str:
    """Plain words for the physician (spec 7.3): what is wrong and what to do."""
    if result.platform == "win32":
        which = " and ".join(result.drives)
        what = (f"drive {which} of this computer, which ClinicSafeAI uses, is not encrypted" if result.state == "off" and which
                else "a drive of this computer that ClinicSafeAI uses is not encrypted" if result.state == "off"
                else f"it could not confirm that drive {which} of this computer is encrypted" if which
                else "it could not confirm that this computer's drive is encrypted")
        todo = ("Turn on BitLocker or Device encryption (in Windows Settings, search for \"encryption\"), "
                "or ask your IT support, then open ClinicSafeAI again.")
    elif result.platform == "darwin":
        what = ("FileVault is off or still working on this Mac" if result.state == "off"
                else "it could not confirm that FileVault is on")
        todo = ("Turn on FileVault in System Settings > Privacy & Security > FileVault and let it finish, "
                "or ask your IT support, then open ClinicSafeAI again.")
    else:
        what = "it could not confirm that this computer's drive is encrypted"
        todo = "ClinicSafeAI runs on Windows with BitLocker or on macOS with FileVault."
    return f"ClinicSafeAI can't start: {what}. Patient information must only be kept on an encrypted drive. {todo}"
