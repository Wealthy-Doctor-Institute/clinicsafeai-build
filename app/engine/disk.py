"""Full-disk encryption check before start-up (R1.6, SEC-4, CLAUDE.md invariant 4).

The vault is encrypted with SQLCipher, but the spec also requires the drive itself to be encrypted,
so that temporary files, swap and crash dumps are covered. The app refuses to start, with a plain
message, unless the check says "on":

- Windows: the BitLocker state of the drive that holds the vault, read from the Explorer property
  System.Volume.BitLockerProtection through PowerShell. This needs no administrator rights
  (manage-bde and Get-BitLockerVolume do). Windows "Device encryption" is BitLocker and reports the
  same way. Only 1 (on) and 6 (on, locked) count as on; 8 (waiting for activation) keeps the key
  in the clear, and a drive still encrypting is not yet covered.
- macOS: `fdesetup status` (no sudo needed): "FileVault is On." with no encryption or decryption
  in progress.
- Anything else, a probe that fails or times out, or an answer that cannot be read: "unknown",
  which does not start (fail closed, invariant 7).

DEID_DEV_ALLOW_UNENCRYPTED_DISK=1 skips the refusal for development and the test workflows only,
like DEID_DEV_UNVERIFIED_MODELS. The check never reads files and reports no document content.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import PurePath, PureWindowsPath
from typing import Callable, NamedTuple

DEV_OVERRIDE = "DEID_DEV_ALLOW_UNENCRYPTED_DISK"
_TIMEOUT = 30
_BITLOCKER_ON = {"1", "6"}
_BITLOCKER_ITSELF = ("$v = Get-CimInstance -Namespace root/cimv2/Security/MicrosoftVolumeEncryption -ClassName Win32_EncryptableVolume "
                     "-Filter \"DriveLetter='{drive}'\"; "
                     "\"$($v.ProtectionStatus) $((Invoke-CimMethod -InputObject $v -MethodName GetConversionStatus).ConversionStatus)\"")

Run = Callable[[list, int], subprocess.CompletedProcess]


class DiskCheck(NamedTuple):
    state: str          # "on", "off" or "unknown"
    platform: str


def powershell_environment() -> dict[str, str]:
    """This process's environment for a call of Windows PowerShell, without the list of modules: started from PowerShell 7
    (a script of IT support), the app was handed that one's, whose modules Windows PowerShell cannot load."""
    return {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}


def _run(command: list, timeout: int) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)       # no console window from the launcher
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False,
                          creationflags=flags, stdin=subprocess.DEVNULL, env=powershell_environment())


def check(path: PurePath, *, platform: str = sys.platform, run: Run = _run) -> DiskCheck:
    """Encryption state of the drive that holds `path` (the vault)."""
    try:
        if platform == "win32":
            drive = (PureWindowsPath(str(path)).drive or "C:").rstrip("\\/")
            script = (f"(New-Object -ComObject Shell.Application).NameSpace('{drive}')"
                      ".Self.ExtendedProperty('System.Volume.BitLockerProtection')")
            done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], _TIMEOUT)
            value = (done.stdout or "").strip()
            if done.returncode == 0 and value.isdigit():
                return DiskCheck("on" if value in _BITLOCKER_ON else "off", platform)
            # The clinic's server runs as the system, for which Explorer's property may be empty (D-65). BitLocker itself
            # answers there: (protection, conversion), 1 and 1 when the whole drive is encrypted and protected.
            done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _BITLOCKER_ITSELF.format(drive=drive)], _TIMEOUT)
            states = (done.stdout or "").split()
            if done.returncode != 0 or len(states) != 2 or not all(s.isdigit() for s in states):
                return DiskCheck("unknown", platform)
            return DiskCheck("on" if states == ["1", "1"] else "off", platform)
        if platform == "darwin":
            done = run(["fdesetup", "status"], _TIMEOUT)
            text = done.stdout or ""
            if done.returncode != 0 or "FileVault is" not in text:
                return DiskCheck("unknown", platform)
            on = "FileVault is On." in text and "in progress" not in text
            return DiskCheck("on" if on else "off", platform)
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
        what = ("this computer's drive is not encrypted" if result.state == "off"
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
