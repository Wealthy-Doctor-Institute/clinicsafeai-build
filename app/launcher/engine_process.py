"""The engine in a process of its own, for the app window (D-40; spec 4.2).

Found on a Windows 11 PC: the window froze at "Starting..." (Not Responding) and stayed so. The
window library runs the Windows window on a .NET thread that calls back into Python twice a
second, and the engine loaded torch, spaCy and the models in that same process. The process that
shows the window now never loads the detectors. The engine runs as a second copy of the app,
`--engine-child` (app/launcher/core.py), the way the desktop shell was specified:

- it writes JSON lines to its standard output, a pipe only the window reads: status lines
  {"clinicsafeai_status": ...}, then the one handshake line {"clinicsafeai_engine": {port, token}}
  (app/engine/launch.py `announce`), or {"clinicsafeai_error": {code, message}}. The per-launch
  token travels only through that pipe: it is never written to disk or to a log. The address comes
  before the models are loaded, so the PIN screen can show (D-58); {"clinicsafeai_ready": true}, or
  the error, follows;
- it stops serving, locks the vault and exits when its standard input closes: when the window
  closes it, or when the window's process is gone.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from app.engine import launch
from app.engine.desktop import StartError

START_SECONDS = 600.0          # verifying and loading the models on a slow computer
FIRST_LINE_SECONDS = 120.0     # the child says "Starting" before it loads anything
STOP_SECONDS = 15.0
_UNEXPECTED = ("ClinicSafeAI can't start because of an unexpected problem. Open it again, or ask your IT "
               "support.")


def child_command(rules_only: bool, frozen: bool | None = None, executable: str | None = None) -> list[str]:
    """The same app, started with --engine-child."""
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    executable = executable or sys.executable
    command = [executable, "--engine-child"] if frozen else [executable, "-m", "app.launcher", "--engine-child"]
    return command + (["--rules-only"] if rules_only else [])


class EngineProcess:
    """Starts the engine child and reads its pipe. `start()` waits for the address (or raises
    StartError with the engine's own plain message), `url()` is the screen's address, `stop()` lets
    the child go and waits for it to lock the vault and end."""

    def __init__(self, rules_only: bool = False, status: Callable[[str], None] = lambda message: None,
                 command: list[str] | None = None):
        self.status = status
        self.command = command or child_command(rules_only)
        self.proc: subprocess.Popen | None = None
        self._lines: queue.Queue = queue.Queue()
        self._hello: dict | None = None
        self._heard = False                                         # any line from the child yet
        self._let_go = False                                        # `stop()` was called

    # The same interface as app.engine.desktop.Desktop, which the window used before (D-40).
    def start(self, out=None, ui: bool = True, open_browser: bool = False) -> int:
        cwd = None if getattr(sys, "frozen", False) else str(Path(__file__).resolve().parents[2])
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, cwd=cwd, env=dict(os.environ),
                                     creationflags=flags)
        threading.Thread(target=self._read, name="csa-engine-pipe", daemon=True).start()
        self._hello = self._wait_for("clinicsafeai_engine")
        return int(self._hello["port"])

    def wait_ready(self) -> None:
        """Returns once the engine has verified and loaded its models, or `stop()` has let it go.
        Raises StartError, with the engine's own message, when it cannot check files."""
        self._wait_for("clinicsafeai_ready")

    def _wait_for(self, kind: str):
        """The value of the next line of this kind; status lines on the way are passed on. Raises
        StartError when the engine reports an error, ends, or takes too long."""
        began = time.monotonic()
        while True:
            wait = (START_SECONDS if self._heard else FIRST_LINE_SECONDS) - (time.monotonic() - began)
            try:
                line = self._lines.get(timeout=max(0.05, wait))
            except queue.Empty:
                self.stop()
                raise StartError("ClinicSafeAI can't start: the local service did not start in time. Open it "
                                 "again.", 5) from None
            if line is None:                                        # the child ended
                if self._let_go:
                    return None                                     # because the window closed
                self.stop()
                raise StartError(_UNEXPECTED, 1)
            self._heard = True
            if "clinicsafeai_status" in line:
                self.status(str(line["clinicsafeai_status"]))
            elif "clinicsafeai_error" in line:
                error = line["clinicsafeai_error"]
                self.stop()
                raise StartError(str(error.get("message") or _UNEXPECTED), int(error.get("code") or 1))
            elif kind in line:
                return line[kind]

    def url(self) -> str:
        if self._hello is None:
            raise RuntimeError("the engine has not started")
        return launch.browser_url(int(self._hello["port"]), str(self._hello["token"]))

    def stop(self) -> None:
        self._let_go = True
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()                                  # the child stops and locks the vault
        except OSError:
            pass
        try:
            proc.wait(STOP_SECONDS)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(STOP_SECONDS)
        self.proc = proc                                            # kept for poll() after the stop

    def _read(self) -> None:
        proc = self.proc
        try:
            for raw in proc.stdout:
                try:
                    line = json.loads(raw)
                except ValueError:
                    continue                                        # another library's output
                if isinstance(line, dict):
                    self._lines.put(line)
        except (OSError, ValueError):
            pass
        self._lines.put(None)

