"""Making this computer the clinic's server, so that it starts by itself (R1.3, R1.4, D-62).

    ClinicSafeAI --clinic-server install     # asks once, then sets everything below up
    ClinicSafeAI --clinic-server remove      # stops it; the saved names stay
    ClinicSafeAI --clinic-server recover     # puts a copy back, here or on a new computer: asks for the copy and
                                             # the recovery passphrase
    ClinicSafeAI --clinic-server start-again # an empty server; what was there is set aside
    ClinicSafeAI --clinic-server code        # how to reach the server on this computer, with its set-up code until it is used
    ClinicSafeAI --clinic-server run         # what the system starts

Windows: a scheduled task starts the server with the computer, before anyone signs in to Windows, and again within a
minute whenever it is not running, under the system's own account. The app is installed in a folder its user can write to, and a program with the system's
rights must never run from there, so `install` puts a copy under Program Files, which only administrators
can change. The vault's folder is closed to everyone but the system and administrators.
macOS: a launch agent starts it when the user who installed it logs in, and again if it stops.

Every command of the system is built by a function of its own that runs nothing, so each can be tested anywhere.
"""

from __future__ import annotations

import itertools
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape

from app.engine.disk import powershell_environment
from app.launcher.server_setup import COPYING, DONE, FAILED, STARTING, Answer
from app.launcher.single import SingleInstance

TASK = "ClinicSafeAI clinic server"
AGENT = "org.wealthydoctorinstitute.clinicsafeai.server"
PORT = 8443
CLOCK_STEP_SECONDS = 0.1                # a file's time and the clock tick in steps on Windows, and are rounded differently
READY_SECONDS = 240                     # a first start creates the vault on a slow disk; the models are not waited for
AGAIN = ("Start again with an empty server?\n\nThe names, shared files and people of the server on this computer are set aside in "
         "{home}. They open only with their recovery passphrase. Everyone has to be added again.")
_NOT_IN_PLACE = ("Move ClinicSafeAI to the Applications folder first and open it from there. The server is started from the place "
                 "where the app is now.")
_UNDER_WAY = ("This computer is already being made the clinic's server. That takes a few minutes: please wait for it to end, then try "
              "again.")
QUESTION = ("Make this computer the clinic's server?\n\nIt keeps the names and shared files of everyone who signs in, starts with "
            "the computer, and has to stay on. Each clinic needs one.")


@dataclass(frozen=True)
class About:
    """What a person needs to connect: written by the server beside its vault. `setup_code` until it is set up."""

    addresses: tuple[str, ...]
    port: int
    check_code: str
    setup_code: str | None = None

    def text(self) -> str:
        other = next((a for a in self.addresses if a != "localhost"), "localhost") + ("" if self.port == PORT else f":{self.port}")
        lines = ["ClinicSafeAI's server is running on this computer.", "",
                 "Here: open ClinicSafeAI, choose \"Use the clinic's server\" and type", "    Server address:  localhost"
                 + ("" if self.port == PORT else f":{self.port}"), f"    Check code:      {self.check_code}"]
        if self.setup_code:
            lines += ["", "It then asks for this set-up code, once:", f"    Set-up code:     {self.setup_code}"]
        return "\n".join([*lines, "", "On the clinic's other computers, type the same check code and", f"    Server address:  {other}", "",
                          "Address and check code also stand in the app under Settings."])


def read_about(home: Path, since: float = 0.0) -> About | None:
    """What the server wrote after `since` (a file time); None while it has not."""
    try:
        path = home / "connect.json"
        if path.stat().st_mtime < since - CLOCK_STEP_SECONDS:
            return None
        values = json.loads(path.read_text(encoding="utf-8"))
        code = home / "setup-code.txt"
        return About(tuple(values["addresses"]), int(values["port"]), str(values["check_code"]),
                     code.read_text(encoding="utf-8").strip() if code.is_file() else None)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def first_free(folder: Path, name: str) -> Path:
    """The first of "name 1", "name 2", ... that is not there: nothing set aside before is written over."""
    return next(path for n in itertools.count(1) if not (path := folder / name.format(n)).exists())


def put_copy(home: Path, copy: Path, passphrase: str) -> None:
    """
    Puts a copy of the clinic's vault in place, for the server to open at its next start.

    Args:
        home (Path): The server's folder.
        copy (Path): vault-<date>.db from a backup folder, with vault-<date>.db.recovery beside it.
        passphrase (str): The recovery passphrase, as typed. The server checks and removes it.

    Raises:
        FileNotFoundError: The copy or its recovery file is not there; nothing is changed.
    """
    record = copy.with_name(copy.name + ".recovery")
    if not copy.is_file() or not record.is_file():
        raise FileNotFoundError(record.name)
    home.mkdir(parents=True, exist_ok=True)
    vault = home / "vault.db"
    if vault.exists():                                       # what was here is kept aside, never written over
        aside = first_free(home, "vault-before-{}.db")
        os.utime(vault)                                      # kept a week from today, not from its last use (server.py)
        vault.replace(aside)
        for suffix in (".recovery", "-journal"):
            beside = vault.with_name(vault.name + suffix)
            if beside.exists():
                beside.replace(aside.with_name(aside.name + suffix))
    shutil.copyfile(copy, vault)
    shutil.copyfile(record, vault.with_name(vault.name + ".recovery"))
    with open(os.open(home / "recovery.txt", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
        out.write(passphrase)


# -- Windows --------------------------------------------------------------------------------------------
def program_folder() -> Path:
    return Path(os.environ.get("ProgramFiles") or r"C:\Program Files") / "ClinicSafeAI Server"


def task_xml(program: str) -> str:
    """
    The scheduled task: at every start of the computer, with no time limit, and again within a minute after it stopped.
    That takes a trigger of its own, every minute (one that runs already is left alone): RestartOnFailure helps only when
    the program could not be started at all. One that ended with an error counts as done, whatever its exit code.

    Args:
        program (str): The full path of ClinicSafeAI.exe under Program Files.

    Returns:
        str: What `schtasks /create /xml` reads.
    """
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>ClinicSafeAI for everyone on the clinic's network</Description></RegistrationInfo>
  <Triggers>
    <BootTrigger><Enabled>true</Enabled></BootTrigger>
    <TimeTrigger>
      <Repetition><Interval>PT1M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals><Principal id="Author"><UserId>S-1-5-18</UserId><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority>
    <RestartOnFailure><Interval>PT1M</Interval><Count>255</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(program)}</Command><Arguments>--clinic-server run</Arguments></Exec></Actions>
</Task>
"""


def close_folder(home: Path) -> list[list[str]]:
    """The vault's folder: for the system and administrators only, by their fixed ids (names differ by language)."""
    return [["icacls", str(home), "/setowner", "*S-1-5-32-544"],
            ["icacls", str(home), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"]]


def made_by_administrators(sddl: str) -> bool:
    """Whether a folder belongs to the administrators or the system: no other user can give it to them. Rights that an
    administrator added since, for a program that takes copies say, do not make it somebody else's."""
    return re.match(r"O:(?:BA|SY)G:", sddl.strip()) is not None


def is_closed(sddl: str) -> bool:
    """
    Whether a folder's security descriptor is the one `close_folder` gives: for the system and administrators only. A folder
    that Python made with mode 0o700 also names its owner (OW), and icacls leaves that entry. The owner is one of the two.

    Args:
        sddl (str): As PowerShell's Get-Acl writes it: O:BAG:...D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)
    """
    parts = re.fullmatch(r"O:(?:BA|SY)G:\S*?D:(\w*)((?:\([^()]*\))+)", sddl.strip())
    return parts is not None and "P" in parts.group(1) and set(re.findall(r"\([^()]*\)", parts.group(2))) - {"(A;OICI;FA;;;OW)"} == {
        "(A;OICI;FA;;;SY)", "(A;OICI;FA;;;BA)"}


def _sddl(folder: Path) -> str:
    command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", "(Get-Acl -LiteralPath $env:CLINICSAFEAI_LOOK_AT).Sddl"]
    return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", check=False, timeout=60,
                          env={**powershell_environment(), "CLINICSAFEAI_LOOK_AT": str(folder)},
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def own_folder(home: Path) -> None:
    """
    Windows: makes the server's folder, or makes sure that it is the server's. Everyone may make folders in
    ProgramData, and who made one can always open it again: a folder that belongs to such a user is set aside, never
    used and never deleted. One of the administrators' stays, and is closed again.

    Raises:
        OSError: The folder could not be made or closed, or Windows does not say whose it is; nothing is moved then.
    """
    rights = _sddl(home) if home.exists() else ""
    if home.exists() and not rights:
        raise OSError(f"Windows does not tell who may open {home}")
    if home.is_symlink() or home.is_junction() or (home.exists() and not made_by_administrators(rights)):
        home.rename(first_free(home.parent, home.name + " (found {})"))
    new = not home.exists()
    if new:
        home.mkdir(mode=0o700)                               # closed from the first moment (Python 3.12.4 and later)
    for command in close_folder(home):
        _quiet(command)
    if new and (any(home.iterdir()) or not is_closed(_sddl(home))):
        raise OSError(f"{home} could not be closed to other users")


def open_port(program: str, port: int = PORT) -> list[list[str]]:
    """Lets the clinic's computers reach the server, on private and company networks and not on public ones."""
    return [forget_port(), ["netsh", "advfirewall", "firewall", "add", "rule", f"name={TASK}", "dir=in", "action=allow",
                            "protocol=TCP", f"localport={port}", "profile=private,domain", f"program={program}"]]


def forget_port() -> list[str]:
    return ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={TASK}"]


def _quiet(command: list[str], ok: tuple[int, ...] | None = (0,)) -> int:
    """Runs a command of the system without a window. Raises OSError for an exit code not in `ok`; None takes any."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    code = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, creationflags=flags, check=False).returncode
    if ok is not None and code not in ok:
        raise OSError(f"{command[0]} answered {code}")
    return code


def _administrator() -> bool:
    import ctypes

    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def _again_as_administrator(arguments: str) -> bool:
    """Windows asks for permission, and the same command runs again with it."""
    import ctypes

    return ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, arguments, None, 1) > 32


def _hold_task() -> None:
    """Ends the server, and keeps Windows from starting it again while its files are changed. No error when there is none."""
    end = ["schtasks", "/end", "/tn", TASK]
    for command in (end, ["schtasks", "/change", "/tn", TASK, "/disable"], end):        # the second end: one begun in between
        _quiet(command, ok=None)


def _release_task() -> None:
    """Leaves the server that is here to Windows again."""
    _quiet(["schtasks", "/change", "/tn", TASK, "/enable"], ok=None)


def _install_windows(home: Path, app: Path) -> None:
    _hold_task()                                                             # an update: let go of the files first
    try:
        _put_in_place(home, app)
    except BaseException:
        _release_task()
        raise


def _put_in_place(home: Path, app: Path) -> None:
    program = program_folder() / "ClinicSafeAI.exe"
    own_folder(home)
    if app.resolve() != program.parent.resolve():
        time.sleep(1)
        _quiet(["robocopy", str(app), str(program.parent), "/MIR", "/NFL", "/NDL", "/NJH", "/NJS", "/R:5", "/W:2"], ok=tuple(range(8)))
    _quiet(open_port(str(program))[0], ok=None)
    _quiet(open_port(str(program))[1])
    with tempfile.TemporaryDirectory() as folder:
        xml = Path(folder) / "task.xml"
        xml.write_text(task_xml(str(program)), encoding="utf-16")
        _quiet(["schtasks", "/create", "/tn", TASK, "/xml", str(xml), "/f"])
    _quiet(["schtasks", "/run", "/tn", TASK])


def _remove_windows() -> None:
    _hold_task()
    _quiet(["schtasks", "/delete", "/tn", TASK, "/f"], ok=None)
    _quiet(forget_port(), ok=None)


# -- macOS -------------------------------------------------------------------------------------------------
def agent_plist(program: str) -> bytes:
    """The launch agent: from this user's login on, and again whenever it stops."""
    return plistlib.dumps({"Label": AGENT, "ProgramArguments": [program, "--clinic-server", "run"], "RunAtLoad": True,
                           "KeepAlive": True, "ThrottleInterval": 30, "ProcessType": "Interactive"})


def _agent_file() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{AGENT}.plist"


def _install_mac() -> None:
    _remove_mac()
    _agent_file().parent.mkdir(parents=True, exist_ok=True)
    _agent_file().write_bytes(agent_plist(sys.executable))
    for left in range(10, -1, -1):                           # the one just stopped may still be on its way out
        try:
            _quiet(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(_agent_file())])
            return
        except OSError:
            if not left:
                raise
            time.sleep(1)


def moved_later(program: str) -> bool:
    """Whether the app runs from a place it will not have tomorrow: its disk image, or the hidden copy macOS runs a
    downloaded app from until it is moved to Applications."""
    return program.startswith("/Volumes/") or "/AppTranslocation/" in program


def _remove_mac() -> None:
    _quiet(["launchctl", "bootout", f"gui/{os.getuid()}/{AGENT}"], ok=None)
    _agent_file().unlink(missing_ok=True)


# -- the commands ---------------------------------------------------------------------------------------------
def _tell(text: str, report, error: bool = False) -> None:
    """Shows a text that can be copied. With `report` (the app's own screen, the build workflow, or an administrator's
    script) it goes there."""
    if report is not None:
        print(text, file=report)
        return
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.title("ClinicSafeAI")
        if error:
            root.withdraw()
            messagebox.showerror("ClinicSafeAI", text, parent=root)
            root.destroy()
            return
        field = tkinter.Text(root, width=68, height=text.count("\n") + 2, padx=18, pady=14, relief="flat")
        field.insert("1.0", text)
        field.configure(state="disabled")
        field.pack()
        tkinter.Button(root, text="Close", command=root.destroy, padx=18).pack(pady=(0, 14))
        root.mainloop()
    except Exception:                                        # noqa: BLE001 - no display: the console instead
        print(text, file=sys.stderr)


def _agreed(yes: bool, question: str = QUESTION) -> bool:
    if yes:
        return True
    import tkinter
    from tkinter import messagebox

    root = tkinter.Tk()
    root.withdraw()
    answer = messagebox.askokcancel("ClinicSafeAI", question, parent=root)
    root.destroy()
    return answer


def _stopped(home: Path, started: float) -> bool:
    """Whether the server ended by itself after `started`, with a reason in its log."""
    try:
        mark = home / "stopped"
        return mark.stat().st_mtime >= started
    except OSError:
        return False


def _last_words(home: Path) -> str:
    """The reason the server gave, in its own plain words."""
    try:
        lines = (home / "server.log").read_text(encoding="utf-8").strip().splitlines()
    except (OSError, UnicodeDecodeError):
        lines = []
    return lines[-1] if lines else f"Nothing was written in {home}. Please ask your IT support."


def _place(home: Path) -> SingleInstance:
    """The place of the one set-up at a time. On Windows beside the server's program, where only administrators may write."""
    beside = program_folder() if sys.platform == "win32" else home
    return SingleInstance(beside.with_name(beside.name + ".lock"))


def install(app: Path, yes: bool, report, answer: Answer = Answer(None)) -> int:
    """
    Sets the server up on this computer and shows how to connect to it.

    Args:
        app (Path): The folder of the installed app.
        yes (bool): Do not ask first (an administrator's script, or the app after it asked).
        report: Where the answer goes; None shows a window.
        answer (Answer): Told each step and the end when the app's own screen started this (server_setup.py).

    Returns:
        int: 0; 11 when it was not wanted or not allowed; 12 when a step of the system failed; 13 when the server
        did not start in time; 14 when another set-up is under way.
    """
    from app.engine.clinic.start import server_home

    if sys.platform not in ("win32", "darwin"):
        _tell("On this system, run `python -m app.engine clinic` as a service of your own (docs/install/SERVER.md).", report, True)
        return 12

    def refused(text: str, code: int) -> int:
        answer.say(FAILED, message=text)
        _tell(text, report, True)
        return code

    if sys.platform == "win32" and not _administrator():
        if answer.awaited:                               # the app asked Windows already: not a second time
            return refused("Only an administrator of this computer can make it the clinic's server.", 12)
        return 0 if _agreed(yes) and _again_as_administrator("--clinic-server install --yes") else 11
    if not _agreed(yes):
        return 11
    if sys.platform == "darwin" and moved_later(sys.executable):
        return refused(_NOT_IN_PLACE, 12)
    home = server_home()
    place = _place(home)
    if not place.acquire(0):
        return refused(_UNDER_WAY, 14)
    try:
        return _set_up(home, app, report, answer, refused)
    finally:
        place.release()


def _set_up(home: Path, app: Path, report, answer: Answer, refused: Callable[[str, int], int]) -> int:
    """What `install` does once nothing speaks against it."""
    started = time.time()
    answer.say(COPYING)
    try:
        _install_windows(home, app) if sys.platform == "win32" else _install_mac()
    except (OSError, subprocess.SubprocessError) as exc:
        return refused(f"The server could not be set up on this computer ({exc}). Nothing was deleted. Please ask your IT support.", 12)
    answer.say(STARTING)
    waiting = time.time()                                    # copying took its own time
    while (about := read_about(home, started)) is None and time.time() - waiting < READY_SECONDS and not _stopped(home, started):
        time.sleep(1)
    if about is None:
        return refused(f"The server is installed and does not start.\n\n{_last_words(home)}", 13)
    _answer_with(about, answer)
    _tell(about.text(), report)
    return 0


def _answer_with(about: About, answer: Answer) -> None:
    answer.say(DONE, address="localhost" + ("" if about.port == PORT else f":{about.port}"), check_code=about.check_code,
               setup_code=about.setup_code)


def show_code(report, answer: Answer = Answer(None)) -> int:
    """How to reach the server on this computer, with its set-up code while nobody has used it: the server's folder is closed to
    everyone but administrators. Changes nothing. Returns 0, 11 when not allowed, or 13 when there is no server."""
    from app.engine.clinic.start import server_home

    if sys.platform == "win32" and not _administrator():
        return 11 if answer.awaited or not _again_as_administrator("--clinic-server code") else 0
    about = read_about(server_home())
    if about is None:
        text = "There is no clinic's server on this computer."
        answer.say(FAILED, message=text)
        _tell(text, report, True)
        return 13
    _answer_with(about, answer)
    _tell(about.text(), report)
    return 0


def remove(report) -> int:
    if sys.platform == "win32" and not _administrator():
        return 0 if _again_as_administrator("--clinic-server remove") else 11
    _remove_windows() if sys.platform == "win32" else _remove_mac()
    _tell("This computer is no longer the clinic's server. The saved names were not deleted.", report)
    return 0


def recover(app: Path, report) -> int:
    """Puts a copy back, here or on a new computer. The copy and the passphrase are asked for in windows: a command
    line would be kept by the system."""
    from app.engine.clinic.start import RECOVERY_FILE, copy_opens, server_home

    if sys.platform == "win32" and not _administrator():
        return 0 if _again_as_administrator("--clinic-server recover") else 11
    copy, passphrase = _ask_for_copy()
    if not passphrase:
        return 11
    home, copy = server_home(), Path(copy)
    # Everything that can be wrong is looked at first: the server in use is stopped and its vault moved only for a copy that opens.
    if not copy.with_name(copy.name + ".recovery").is_file():
        _tell(f"This copy cannot be used: {copy.name}.recovery has to be in the same folder. Nothing was changed.", report, True)
        return 12
    if not copy_opens(copy, passphrase):
        _tell("That recovery passphrase does not open this copy. Nothing was changed.", report, True)
        return 12
    try:
        _stop(home)
        _patiently(put_copy, home, copy, passphrase)
        return install(app, True, report)
    except OSError as exc:
        _tell(f"The copy could not be put in place ({exc}). Please ask your IT support.", report, True)
        return 12
    finally:
        (home / RECOVERY_FILE).unlink(missing_ok=True)       # the server removes it when it starts; if it did not, it goes now
        if sys.platform == "win32":
            _release_task()


def _ask_for_copy() -> tuple[str, str | None]:
    import tkinter
    from tkinter import filedialog, simpledialog

    root = tkinter.Tk()
    root.withdraw()
    copy = filedialog.askopenfilename(title="Choose the newest copy: vault-<date>.db", filetypes=[("Copies", "vault-*.db")], parent=root)
    passphrase = simpledialog.askstring("ClinicSafeAI", "The clinic's recovery passphrase", show="\u2022", parent=root) if copy else None
    root.destroy()
    return copy, passphrase


def start_again(app: Path, yes: bool, report) -> int:
    """An empty server in place of this one, after a trial or when its names are lost. The server does it at its next
    start (app/engine/clinic/start.py): the key is in the key store of the account it runs under."""
    from app.engine.clinic.start import AGAIN_FILE, server_home

    home = server_home()
    if sys.platform == "win32" and not _administrator():
        return 0 if _agreed(yes, AGAIN.format(home=home)) and _again_as_administrator("--clinic-server start-again --yes") else 11
    if not _agreed(yes, AGAIN.format(home=home)):
        return 11
    try:
        _stop(home)
        home.mkdir(parents=True, exist_ok=True)
        (home / AGAIN_FILE).write_text("yes", encoding="utf-8")
    except OSError as exc:
        if sys.platform == "win32":
            _release_task()
        _tell(f"Nothing was changed ({exc}). Please ask your IT support.", report, True)
        return 12
    code = install(app, True, report)
    if code:
        (home / AGAIN_FILE).unlink(missing_ok=True)          # not at some later start that nobody expects
        if sys.platform == "win32":
            _release_task()
    return code


def _stop(home: Path) -> None:
    """Stops the server, so that its files can be changed, and makes sure of its folder."""
    if sys.platform == "win32":
        _hold_task()
        own_folder(home)
    else:
        _remove_mac()


def _patiently(function, *args, seconds: int = 15):
    """Windows keeps the files of a program that was just stopped for a moment."""
    until = time.time() + seconds
    while True:
        try:
            return function(*args)
        except PermissionError:
            if time.time() > until:
                raise
            time.sleep(1)


def serve(rules_only: bool) -> int:
    """What the system starts. Its few lines (address, a reason it could not start) go to a file beside the vault."""
    from app.engine.clinic.start import run, server_home
    from app.engine.clinic.this_computer import stay_awake

    home = server_home()
    home.mkdir(parents=True, exist_ok=True)
    stay_awake()
    before = sys.stderr
    with open(home / "server.log", "w", encoding="utf-8", buffering=1) as log:
        sys.stderr = log
        try:
            code = run(PORT, rules_only)
        except Exception as exc:                             # its kind only: a message can hold what was being read
            print(f"ClinicSafeAI's server stopped: {type(exc).__name__}. Please ask your IT support.", file=log)
            code = 1
        finally:
            sys.stderr = before
    if code:
        (home / "stopped").write_text(str(code), encoding="utf-8")
    return code
