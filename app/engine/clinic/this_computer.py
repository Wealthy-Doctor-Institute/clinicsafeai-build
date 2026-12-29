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
_NETWORKS = "Get-NetConnectionProfile | ForEach-Object { [int]$_.NetworkCategory }"      # 0 public, 1 private, 2 of a company
_looked: tuple[float, bool] = (0.0, False)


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


def all_public(answer: str) -> bool:
    """
    Whether every network this computer is on is one Windows calls public, where it keeps the server's port shut.

    Args:
        answer (str): One number a line, as _NETWORKS writes them.
    """
    kinds = [line.strip() for line in answer.splitlines() if line.strip()]
    return bool(kinds) and all(kind == "0" for kind in kinds)


def on_a_public_network() -> bool:
    """As `all_public`, of this computer now, looked at again after LOOK_AGAIN_SECONDS. False where nobody can tell."""
    global _looked
    if sys.platform != "win32":
        return False
    if time.monotonic() - _looked[0] > LOOK_AGAIN_SECONDS or not _looked[0]:
        _looked = (time.monotonic(), all_public(_look()))
    return _looked[1]


def _look() -> str:
    try:
        return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _NETWORKS], capture_output=True,
                              text=True, check=False, timeout=20, stdin=subprocess.DEVNULL, env=powershell_environment(),
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
