"""The clinic's server, set up from the app's own screen (R1.3, D-65).

The screen asks the engine to start; the engine starts the same command as the Start menu entry
(app/launcher/clinic_server.py `install`), with the permission Windows asks for, and tells the screen how far it is.

The installing program runs with an administrator's rights, and maybe as another user, so the two have no pipe in
common: it writes each step to a file in a folder made for this one time, which only this user and administrators can
open. The file ends with how to reach the server and its set-up code, and is deleted then. An app that was closed
meanwhile goes on following it when it is opened again, and deletes what a program that has ended left there.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Sequence

from app.launcher.single import SingleInstance

ASKING, COPYING, STARTING, DONE, DECLINED, FAILED = "asking", "copying", "starting", "done", "declined", "failed"
RUNNING = (ASKING, COPYING, STARTING)
_NOT_ALLOWED = 11                       # clinic_server.install: not wanted or not allowed
_NO_ANSWER = "The server could not be set up on this computer. Nothing was deleted. Please ask your IT support."
_CANCELLED = 1223                       # Windows: the person said no
_FOLDER, _ANSWER, _BUSY = "clinicsafeai-server-", "answer.json", "busy"
PATIENCE_SECONDS = 5                    # with a file that another program has open for a moment
INSTALL, CODE = "install", "code"       # what is run: the set-up, or only a look at how to reach the server that is there


class Answer:
    """What the installing program tells the app: a small file, written whole each time."""

    def __init__(self, path: Path | None) -> None:
        """
        Args:
            path (Path | None): The file; None tells nobody (the command was not started by the app).
        """
        self._path = path
        if path is not None:            # held until this program ends, however it ends (`_at_work`)
            self._busy = SingleInstance(path.with_name(_BUSY))
            self._busy.acquire(0)

    @property
    def awaited(self) -> bool:
        return self._path is not None

    def say(self, state: str, **more) -> None:
        if self._path is None:
            return
        waiting, until = self._path.with_suffix(".tmp"), time.monotonic() + PATIENCE_SECONDS
        while True:
            try:
                waiting.write_text(json.dumps({"state": state, **more}), encoding="utf-8")
                os.replace(waiting, self._path)
                return
            except PermissionError:     # Windows, while the app reads the file: a moment later it is free
                if time.monotonic() > until:
                    return
                time.sleep(0.05)
            except OSError:             # the app was closed meanwhile: the server is set up all the same
                return


def read(path: Path) -> dict | None:
    """The newest thing said, or None."""
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
        return said if isinstance(said, dict) and isinstance(said.get("state"), str) else None
    except (OSError, ValueError):
        return None


def own_folder() -> Path:
    """
    A new folder for the answer. On Windows not `tempfile.mkdtemp`: its folders are open to the *owner* of what is in them, and what
    an administrator's program writes belongs to the administrators. This user could then never read the answer.
    """
    if sys.platform != "win32":
        return Path(tempfile.mkdtemp(prefix=_FOLDER))
    folder = Path(tempfile.gettempdir()) / (_FOLDER + secrets.token_hex(8))
    folder.mkdir()
    _give_to_this_user(folder)
    return folder


def _give_to_this_user(folder: Path) -> None:
    """
    Windows: the empty folder, and all that comes into it, is open to this user, by their fixed id, and to the system and the
    administrators. A user's Temp folder passes the same rights on, but not one that a program made anew. When Windows does not say
    who the user is, the folder stays as it is.
    """
    def ask(*command: str) -> str:
        done = subprocess.run(list(command), stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", check=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return done.stdout if done.returncode == 0 else ""

    user = re.search(r'"(S-1-[0-9-]+)"\s*$', ask("whoami", "/user", "/fo", "csv", "/nh"))
    if user:
        ask("icacls", str(folder), "/inheritance:r", "/grant:r", *(f"*{sid}:(OI)(CI)F" for sid in (user[1], "S-1-5-18", "S-1-5-32-544")))


def _at_work(folder: Path) -> bool:
    """Whether the program that answers in this folder has not ended yet."""
    busy = folder / _BUSY
    place = SingleInstance(busy)
    if busy.is_file() and not place.acquire(0):
        return True
    place.release()
    return False


def clear_folders() -> Path | None:
    """
    Deletes the answers nobody read, because the app was closed: they can hold a set-up code.

    Returns:
        Path | None: The folder of a program that is still at work and answers there; it stays.
    """
    working = None
    for folder in Path(tempfile.gettempdir()).glob(_FOLDER + "*"):
        if _at_work(folder):
            working = folder
        else:
            shutil.rmtree(folder, ignore_errors=True)
    return working


def run_with_permission(arguments: Sequence[str]) -> int | None:
    """
    Runs this app again with an administrator's rights and waits for its end (Windows).

    Returns:
        int | None: Its exit code; None when the person did not allow it.

    Raises:
        OSError: Windows could not start it.
    """
    import ctypes
    from ctypes import wintypes

    class Execute(ctypes.Structure):    # SHELLEXECUTEINFOW
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    shell, kernel = ctypes.WinDLL("shell32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = wintypes.HWND
    shell.ShellExecuteExW.argtypes, shell.ShellExecuteExW.restype = [ctypes.POINTER(Execute)], wintypes.BOOL
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    ctypes.WinDLL("ole32").CoInitializeEx(None, 0x2 | 0x4)       # this thread's; what ShellExecuteEx asks for
    asked = Execute(cbSize=ctypes.sizeof(Execute), fMask=0x40 | 0x100, lpVerb="runas", lpFile=sys.executable, nShow=0,
                    lpParameters=subprocess.list2cmdline(arguments),
                    hwnd=user.GetForegroundWindow())             # the app's window: the question comes in front of it
    if not shell.ShellExecuteExW(ctypes.byref(asked)):
        code = ctypes.get_last_error()
        if code == _CANCELLED:
            return None
        raise OSError(f"Windows answered {code}")
    try:
        kernel.WaitForSingleObject(asked.hProcess, 0xFFFFFFFF)
        code = wintypes.DWORD()
        kernel.GetExitCodeProcess(asked.hProcess, ctypes.byref(code))
        return code.value
    finally:
        kernel.CloseHandle(asked.hProcess)


def _run(arguments: Sequence[str]) -> int | None:
    if sys.platform == "win32":
        return run_with_permission(arguments)
    return subprocess.run([sys.executable, *arguments], stdin=subprocess.DEVNULL, capture_output=True, check=False).returncode


class ServerSetup:
    """One set-up at a time, started and followed by the screen."""

    def __init__(self, run: Callable[[Sequence[str]], int | None] | None = None, available: bool | None = None) -> None:
        """
        Args:
            run (Callable): Runs this app with arguments and waits: its exit code, None when not allowed (tests).
            available (bool | None): Whether this computer can be a server this way; None: an installed app on Windows
                or macOS.
        """
        self._run = run or _run
        self.available = bool(getattr(sys, "frozen", False)) and sys.platform in ("win32", "darwin") if available is None else available
        self._lock, self._file = threading.Lock(), None
        self._state: dict = {"state": "none"}
        if self.available and (working := clear_folders()) is not None:       # the app was closed and is opened again
            self._begin(working / _ANSWER, lambda: self._wait_for(working))

    def json(self) -> dict:
        """How far it is: {available, state, ...}. When done: address, check_code and, until it is used, setup_code."""
        with self._lock:
            said = read(self._file) if self._file is not None and self._state["state"] in RUNNING else None
            if said is not None and said["state"] in RUNNING:    # the end is told by the program's own end
                self._state = {"state": said["state"]}
            return {"available": self.available, **self._state}

    def start(self, what: str = INSTALL) -> dict:
        """
        Starts, unless one is under way.

        Args:
            what (str): INSTALL, also to bring the server on this computer to this version; CODE only asks how to reach the
                server that is here, with its set-up code while nobody has used it.

        Returns:
            dict: As `json`.
        """
        with self._lock:
            if self.available and self._state["state"] not in RUNNING:
                file = own_folder() / _ANSWER
                self._begin(file, lambda: self._run(["--clinic-server", what, "--yes", "--answer", str(file)]))
        return self.json()

    def _begin(self, file: Path, run: Callable[[], int | None]) -> None:
        self._state, self._file = {"state": ASKING}, file
        threading.Thread(target=self._follow, args=(file, run), name="clinicsafeai-server-setup", daemon=True).start()

    @staticmethod
    def _wait_for(folder: Path) -> int:
        """Until a program that another copy of the app started has ended. How it ended is in its answer."""
        while _at_work(folder):
            time.sleep(0.5)
        return 0

    def _follow(self, file: Path, run: Callable[[], int | None]) -> None:
        try:
            code = run()
            said = read(file) or {}
        except Exception:               # noqa: BLE001 - whatever it was, the screen must not go on waiting
            code, said = 1, {}
        finally:
            shutil.rmtree(file.parent, ignore_errors=True)
        if code is None or code == _NOT_ALLOWED:
            end = {"state": DECLINED}
        elif said.get("state") == DONE:
            end = {k: said[k] for k in ("state", "address", "check_code", "setup_code") if said.get(k)}
        else:
            end = {"state": FAILED, "message": said.get("message") or _NO_ANSWER}
        with self._lock:
            self._state, self._file = end, None


__all__ = ["CODE", "INSTALL", "Answer", "ServerSetup", "read"]
