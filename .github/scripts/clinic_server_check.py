"""The clinic's server on a real Windows or Mac, made from the installed app the way the app's own screen does it
(R1.3, R1.6, SEC-4, SEC-9, D-65). Build machines only (CI=true): it installs a server and removes it again.

    python .github/scripts/clinic_server_check.py --app <the installed ClinicSafeAI program>

1. The set-up as the screen starts it (app/launcher/server_setup.py), with the permission of Windows. The build machine's
   disk is not encrypted, so the server has to refuse, and the reason has to reach the screen.
2. The same with the disk check answered for: the task or launch agent runs the installed app, its models load, the
   vault's key is in the system's key store and its folder is closed to others. The app can ask for the set-up code again.
3. Two people in joined apps, over the machine's own network address: one checks a Word file and shares it, the other has
   the names back and the original. A third one does it all in the installed app's own window: joins with an invitation, signs in
   for the first time and presses every button that gives a file (app/launcher/window_check.py `run_clinic`, D-76).
4. The server ends and is started by the system again, and is set up once more as for an update: same names, same check code.
5. It keeps the machine awake; it is removed and stops, and the names stay.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests" / "production")]

from app.engine.clinic import this_computer  # noqa: E402
from app.engine.clinic.start import server_home  # noqa: E402
from app.launcher import clinic_server, server_setup  # noqa: E402
from tests.fixtures.synthetic import generate  # noqa: E402

WINDOWS, SWITCH = sys.platform == "win32", "DEID_DEV_ALLOW_UNENCRYPTED_DISK"


def say(text: str) -> None:
    print(f"ok   {text}", flush=True)


def output(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False, errors="replace")
    return done.stdout + done.stderr


def set_up(program: str, what: str = "install") -> dict:
    """As a press of "Set it up" or "Get the code from this computer": the engine's own class, with the installed program in place
    of this Python."""
    server_setup.sys = SimpleNamespace(executable=program, platform=sys.platform, frozen=True)
    setup, seen, until = server_setup.ServerSetup(), [], time.monotonic() + 1500
    now = setup.start(what)
    while now["state"] in server_setup.RUNNING:
        if now["state"] not in seen:
            seen.append(now["state"])
        assert time.monotonic() < until, f"still {now['state']}"
        time.sleep(0.2)
        now = setup.json()
    print(f"     steps {seen}, then {now['state']}", flush=True)
    return now


def the_answer_can_be_read() -> None:
    """What the program with an administrator's rights writes belongs to the administrators, and this machine's user is one, so
    the steps below would pass either way. A clinic's user is not: the rights have to come from the folder, "(I)", which
    names this user. A Temp folder that passes nothing on, as on the build machine of 2026-12-29, has to make no difference."""
    folder = server_setup.own_folder()
    try:
        (folder / "answer.json").write_text("{}")
        rights = output("icacls", str(folder / "answer.json"))
        me = output("whoami").strip()
        assert any(me.lower() in line.lower() and "(I)" in line and "(F)" in line for line in rights.splitlines()), (me, rights)
        assert "Everyone" not in rights and "BUILTIN\\Users" not in rights, rights
    finally:
        server_setup.clear_folders()
    say("what the set-up answers can be read by the user who asked, by name, and by no other user")


def answer_for_the_disk() -> None:
    """The server's process gets the development switch: through the task on Windows, through the session on a Mac. The system
    starts it with an environment of its own, and an installed app takes the switch only together with CI=true and the
    build's key."""
    given = {"CI": "true", SWITCH: "1", "DEID_BUILD_KEY": os.environ.get("DEID_BUILD_KEY", "none")}
    if not WINDOWS:
        user = str(os.getuid())
        for name, value in given.items():
            said = ["launchctl", "setenv", name, value]
            subprocess.run(said, check=True)
            # The build may run in another session of this user than the one the server is started in: said there too.
            subprocess.run(["sudo", "-n", "launchctl", "asuser", user, "sudo", "-n", "-u", f"#{user}", *said], check=False)
        return
    program, before = str(clinic_server.program_folder() / "ClinicSafeAI.exe"), "".join(f"set {n}={v}&amp;&amp;" for n, v in given.items())
    task = clinic_server.task_xml(program).replace(f"<Command>{program}</Command><Arguments>--clinic-server run</Arguments>",
                                                   f"<Command>cmd.exe</Command><Arguments>/c \"{before}\"{program}\" --clinic-server run\"</Arguments>")
    assert "cmd.exe" in task
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "task.xml"
        path.write_text(task, encoding="utf-16")
        subprocess.run(["schtasks", "/create", "/tn", clinic_server.TASK, "/xml", str(path), "/f"], check=True)


def running(since: float, seconds: int = 300) -> clinic_server.About:
    home, until = server_home(), time.monotonic() + seconds
    while (about := clinic_server.read_about(home, since)) is None:
        if time.monotonic() > until:
            log = home / "server.log"
            raise SystemExit(f"FAIL the server did not start: {log.read_text(errors='replace')[-600:] if log.exists() else 'no log'}")
        time.sleep(1)
    return about


def end_programs() -> None:
    """Here the task starts the server through cmd.exe (`answer_for_the_disk`), and ending the task may leave its child."""
    subprocess.run(["taskkill", "/f", "/im", "ClinicSafeAI.exe"], check=False, capture_output=True)
    time.sleep(3)


def restart() -> clinic_server.About:
    """The server's program is killed; the system has to start it again by itself."""
    since = time.time()
    if WINDOWS:
        end_programs()
        try:
            return running(since, 180)                    # the task looks every minute
        except SystemExit as late:
            print(f"::warning::Windows did not start the server again by itself: {late}", flush=True)
        since = time.time()
        subprocess.run(["schtasks", "/run", "/tn", clinic_server.TASK], check=True)
    else:
        subprocess.run(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{clinic_server.AGENT}"], check=True)
    return running(since)


def in_the_window(program: str, invitation: str) -> None:
    """A person at another computer: the installed app in its real window, with records of its own, joined to the server. Nothing
    is checked on that computer, so its own models stay unloaded: this machine has the server's in memory already."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        given, report = Path(folder) / "invitation.txt", Path(folder) / "report.txt"
        given.write_text(invitation, encoding="utf-8")
        env = {**os.environ, SWITCH: "1", "DEID_DEV_MEMORY_KEYSTORE": "1", "DEID_DEV_UNVERIFIED_MODELS": "1", "CLINICSAFEAI_HOME": str(Path(folder) / "home")}
        done = subprocess.run([program, "--self-test-window", "--rules-only", "--invitation", str(given), "--report", str(report)], env=env,
                              timeout=900, check=False)
        said = report.read_text(encoding="utf-8") if report.exists() else "no report"
        print(said, flush=True)
    assert done.returncode == 0 and "window: Shared files: the original, to the byte" in said, done.returncode
    say("in the app's own window a new person joins, and saves every kind of file the server gives")


def tell_everything() -> None:
    """What a person would look at after a failure, so that one run is enough to know why. All of it is invented data."""
    home = server_home()
    looks = [["schtasks", "/query", "/tn", clinic_server.TASK, "/v", "/fo", "list"], ["netsh", "advfirewall", "firewall", "show", "rule", f"name={clinic_server.TASK}"],
             ["powershell", "-NoProfile", "-Command", "Get-NetConnectionProfile | Format-List; Get-NetTCPConnection -LocalPort 8443 -ErrorAction SilentlyContinue | Format-Table;"
              " Get-Process ClinicSafeAI -ErrorAction SilentlyContinue | Format-Table Id,StartTime,WorkingSet64,Path"], ["icacls", str(home)],
             ["cmd", "/c", "dir", str(clinic_server.program_folder())]] if WINDOWS else \
        [["launchctl", "print", f"gui/{os.getuid()}/{clinic_server.AGENT}"], ["lsof", "-nP", "-iTCP:8443"], ["ps", "ax", "-o", "pid,etime,rss,command"], ["ls", "-la", str(home)]]
    for command in looks:
        print(f"---- {' '.join(command)[:120]}\n{output(*command)[-3000:]}", flush=True)
    for log in sorted(home.glob("*.log")):
        print(f"---- {log.name}\n{log.read_text(errors='replace')[-6000:]}", flush=True)


def main() -> int:
    if os.environ.get("CI") != "true":
        print("Build machines only: this makes the computer a clinic's server.", file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True)
    program = str(Path(parser.parse_args().app).resolve())
    os.environ.pop(SWITCH, None)

    # 1 -- as the screen does it; the disk is not encrypted
    if WINDOWS:
        the_answer_can_be_read()
    first = set_up(program)
    assert first["state"] == "failed" and ("BitLocker" if WINDOWS else "FileVault") in first["message"], first
    say("a server on a disk that is not encrypted is refused, and the screen is told why")

    # 2 -- with the disk answered for
    since = time.time()
    answer_for_the_disk()
    if WINDOWS:
        subprocess.run(["schtasks", "/run", "/tn", clinic_server.TASK], check=True)
        about = running(since)
        assert clinic_server.is_closed(clinic_server._sddl(server_home())), "the server's folder is open to others"
        assert clinic_server.TASK in output("netsh", "advfirewall", "firewall", "show", "rule", f"name={clinic_server.TASK}"), "no firewall rule"
        say("the server runs from Program Files under the system's account; its folder is closed; its port is open to the clinic")
    else:
        done = set_up(program)
        assert done["state"] == "done" and done["setup_code"], done
        about = running(0)
        say("the server runs as a launch agent, set up from the screen alone")

    asked = set_up(program, "code")
    assert asked["state"] == "done" and asked["setup_code"] == about.setup_code and asked["check_code"] == about.check_code, asked
    say("an app that was closed before the first set-up gets the set-up code again")

    # 3 -- two people, over the network address
    from lab import add_person, invite, joined

    host = next(a for a in about.addresses if a[0].isdigit())
    boss = joined(host, about.check_code, "sarah.lee")
    begun = boss.json("POST", "/clinic/setup", {"setup_code": about.setup_code, "clinic": "Hill Street Clinic", "name": "Dr. Sarah Lee",
                                                "login": "sarah.lee", "password": "correct horse 42", "retention_days": 365})
    assert boss.first_sign_in(begun)["recovery_passphrase"]
    began = time.monotonic()
    while (health := boss.json("GET", "/health"))["models_loading"]:
        assert time.monotonic() - began < 900, "the models are still loading"
        time.sleep(2)
    assert health["models_verified"], health
    say(f"the installed models were checked and loaded {time.monotonic() - began:.0f} s after the set-up")
    omar = add_person(boss, host, about.check_code, "omar.diaz")
    fixture = generate.docx_note()
    name, coded = boss.share("letter.docx", fixture.data, "docx")
    found = omar.json("POST", "/shared/search", {"query": "gonzalez"})["items"]
    assert [f["name"] for f in found] == [name]
    status, headers, _ = omar.call("POST", f"/shared/{found[0]['file_id']}/names")
    assert status == 200 and int(headers["x-restored-count"]) > 0 and int(headers["x-unknown-count"]) == 0, headers
    assert omar.call("POST", f"/shared/{found[0]['file_id']}/original")[2] == fixture.data
    say("a second person finds the file by its patient and has it with the names, and as it was")
    in_the_window(program, invite(boss, host, about.check_code, "rosa.kim"))
    told = boss.json("GET", "/clinic")
    print(f"     addresses {len(told['addresses'])}, public network {told['public_network']}, last copy {told['last_backup']}", flush=True)
    if WINDOWS:
        networks = this_computer._look()
        assert any(host in line.split()[1:] for line in networks.splitlines()), f"Windows does not name the network of {host}: {networks!r}"
        say("Windows says of the network the others come by whether it is public")
    awake = output("powercfg", "/requests") if WINDOWS else output("pmset", "-g", "assertions")
    assert ("ClinicSafeAI" if WINDOWS else "caffeinate") in awake, awake
    say("the computer does not fall asleep under its server")

    # 4 -- ended and started again by the system; set up again, as for a new version
    again = restart()
    assert again.check_code == about.check_code and again.setup_code is None
    boss.sign_in()
    assert boss.json("POST", "/shared/search", {"query": "gonzalez"})["total"] == 1
    say("after a restart it opens its vault by itself, and everything is there")
    if not WINDOWS:                                       # on Windows the update puts the plain task back, which refuses this disk
        updated = set_up(program)
        assert updated["state"] == "done" and updated["check_code"] == about.check_code and "setup_code" not in updated, updated
        say("set up again, as for a new version: the same server")

    # 5 -- removed
    assert clinic_server.remove(open(os.devnull, "w")) == 0
    if WINDOWS:
        assert "ClinicSafeAI" not in output("schtasks", "/query", "/tn", clinic_server.TASK, "/fo", "list"), "the task is still there"
        assert "8443" not in output("netsh", "advfirewall", "firewall", "show", "rule", f"name={clinic_server.TASK}"), "the port is still open"
        end_programs()
    time.sleep(3)
    assert (server_home() / "vault.db").exists()
    from app.engine.problems import Problem

    try:
        joined(host, about.check_code, "x")
        raise SystemExit("FAIL it still answers")
    except Problem as gone:
        assert gone.code == "clinic_unreachable", gone.code
    say("removed: it no longer answers, and the names are still there")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BaseException as failure:
        if not isinstance(failure, SystemExit) or failure.code not in (0, 2):
            try:
                tell_everything()
            except Exception as also:       # noqa: BLE001 - the failure itself is what counts
                print(f"---- could not look further: {also!r}", flush=True)
        raise
