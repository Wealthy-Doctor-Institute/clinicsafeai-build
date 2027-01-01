"""What the clinic's server needs of the computer it runs on (R1.3, D-65): that it stays awake, and that Windows lets
the clinic's other computers reach it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

from ..disk import powershell_environment

LOOK_AGAIN_SECONDS = 20
# A line for each network: 0 public, 1 private, 2 of a company, and the addresses this computer has on it.
_NETWORKS = ("$all = Get-NetIPAddress -AddressFamily IPv4; Get-NetConnectionProfile | ForEach-Object { $n = $_.InterfaceIndex; "
             "\"$([int]$_.NetworkCategory) $(($all | Where-Object { $_.InterfaceIndex -eq $n }).IPAddress -join ' ')\" }")
_looked: tuple[float, str] = (0.0, "")


def stay_awake() -> None:
    """
    Keeps this computer from going to sleep by itself while the calling thread lives; its screen may go dark. A closed
    lid or the Sleep command still puts it to sleep.
    """
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)     # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    elif sys.platform == "darwin":
        subprocess.Popen(awake_command(os.getpid()), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def awake_command(pid: int) -> list[str]:
    """macOS: no sleep from idling for as long as the process lives."""
    return ["/usr/bin/caffeinate", "-i", "-w", str(pid)]


def is_public(answer: str, address: str | None) -> bool:
    """
    Whether Windows calls the network public by which the others reach this computer: there it keeps the server's port shut. A
    virtual adapter or a VPN beside it is a network too, often a private one, and says nothing about that.

    Args:
        answer (str): As _NETWORKS writes it.
        address (str | None): The address the server gives to others. When no network has it, all of them have to be public.
    """
    networks = [line.split() for line in answer.splitlines() if line.strip()]
    theirs = [n for n in networks if address in n[1:]] or networks
    return bool(theirs) and all(n[0] == "0" for n in theirs)


def on_a_public_network(address: str | None) -> bool:
    """As `is_public`, of this computer now, looked at again after LOOK_AGAIN_SECONDS. False where nobody can tell."""
    global _looked
    if sys.platform != "win32":
        return False
    if time.monotonic() - _looked[0] > LOOK_AGAIN_SECONDS or not _looked[0]:
        _looked = (time.monotonic(), _look())
    return is_public(_looked[1], address)


def _look() -> str:
    try:
        return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _NETWORKS], capture_output=True,
                              text=True, errors="replace", check=False, timeout=20, stdin=subprocess.DEVNULL, env=powershell_environment(),
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
