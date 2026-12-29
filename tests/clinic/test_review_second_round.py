"""What the second round of the review found (2026-12-23, D-62): in what the first round's fixes had added."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path

import pytest

from app.engine.clinic import app as clinic_app
from app.engine.clinic import start
from app.launcher import clinic_server
from deid.vault.clinic import open_clinic_vault, recover_clinic_vault, recovery_opens
from deid.vault.keys import MemoryKeyStore

from .conftest import PASSWORD

CLOSED = "O:BAG:S-1-5-21-1-2-3-513D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"


# -- the server's folder on Windows ---------------------------------------------------------------------------
@pytest.mark.parametrize("rights, stays", [
    (CLOSED, True),
    (CLOSED + "(A;OICI;0x1200a9;;;S-1-5-21-1-2-3-1105)", True),          # IT let a backup account read it
    ("O:BAG:BAD:AI(A;OICIID;FA;;;SY)(A;OICIID;FA;;;BA)(A;OICIID;0x1200a9;;;BU)", True),   # put back from a copy: closed again
    ("O:S-1-5-21-1-2-3-1001G:S-1-5-21-1-2-3-513D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)", False)])       # a user made it
def test_sec4_only_a_folder_that_a_user_made_is_set_aside(tmp_path, monkeypatch, rights, stays):
    home, told = tmp_path / "ClinicSafeAI Server", []
    home.mkdir()
    (home / "vault.db").write_text("the clinic's")
    monkeypatch.setattr(clinic_server, "_sddl", lambda folder: CLOSED if told else rights)
    monkeypatch.setattr(clinic_server, "_quiet", lambda command, ok=(0,): told.append(command) or 0)
    clinic_server.own_folder(home)
    assert (home / "vault.db").exists() is stays and (tmp_path / "ClinicSafeAI Server (found 1)").exists() is not stays
    assert any("/inheritance:r" in command for command in told)                    # and is closed in any case


def test_sec4_a_folder_whose_rights_cannot_be_read_is_left_alone(tmp_path, monkeypatch):
    home = tmp_path / "ClinicSafeAI Server"
    home.mkdir()
    (home / "vault.db").write_text("the clinic's")
    monkeypatch.setattr(clinic_server, "_sddl", lambda folder: "")                 # PowerShell is not allowed here
    monkeypatch.setattr(clinic_server, "_quiet", lambda command, ok=(0,): 0)
    with pytest.raises(OSError):
        clinic_server.own_folder(home)
    assert (home / "vault.db").exists()


# -- putting a copy back -----------------------------------------------------------------------------------------
@pytest.fixture()
def recovering(clinic, tmp_path, monkeypatch):
    """A clinic with a copy, and the command that puts it back with its windows answered."""
    clinic.set_up()
    copy = clinic.server.back_up(again=True)
    home, done, asked = tmp_path / "home", [], {"copy": str(copy), "passphrase": clinic.recovery}
    home.mkdir()
    (home / "vault.db").write_bytes(b"what the server has now")
    monkeypatch.setattr(clinic_server.sys, "platform", "darwin")
    monkeypatch.setattr(start, "server_home", lambda: home)
    monkeypatch.setattr(clinic_server, "_stop", lambda home: done.append("stop"))
    monkeypatch.setattr(clinic_server, "_ask_for_copy", lambda: (asked["copy"], asked["passphrase"]))
    monkeypatch.setattr(clinic_server, "install", lambda *a: done.append("install") or 0)
    return asked, home, done


def test_r75_a_wrong_passphrase_changes_nothing_and_stops_nothing(recovering, tmp_path):
    asked, home, done = recovering
    asked["passphrase"] = "0000-" * 7 + "0000"
    with open(tmp_path / "said.txt", "w") as said:
        assert clinic_server.recover(tmp_path, said) == 12
    assert done == [] and [p.name for p in home.iterdir()] == ["vault.db"] and (home / "vault.db").read_bytes() == b"what the server has now"
    assert "passphrase does not open" in (tmp_path / "said.txt").read_text()


def test_r75_a_copy_without_its_recovery_file_stops_nothing(recovering, tmp_path):
    asked, home, done = recovering
    Path(asked["copy"] + ".recovery").unlink()
    with open(tmp_path / "said.txt", "w") as said:
        assert clinic_server.recover(tmp_path, said) == 12
    assert done == [] and "Nothing was changed" in (tmp_path / "said.txt").read_text()


def test_r75_the_right_passphrase_does_not_stay_on_the_disk(recovering, tmp_path):
    asked, home, done = recovering
    with open(tmp_path / "said.txt", "w") as said:
        assert clinic_server.recover(tmp_path, said) == 0
    assert done == ["stop", "install"] and (home / "vault.db").read_bytes() == Path(asked["copy"]).read_bytes()
    assert not (home / "recovery.txt").exists()                                    # also when the server never took it


def test_r75_what_was_set_aside_is_kept_a_week_from_that_day(clinic, tmp_path):
    clinic.set_up()
    copy, home = clinic.server.back_up(again=True), clinic.server.files.home
    old = home / "elsewhere"
    old.mkdir()
    for name in ("vault.db", "vault-before-2.db"):
        (old / name).write_text(name)
        os.utime(old / name, (time.time() - 30 * 86_400,) * 2)                     # the server stood still for a month
    clinic_server.put_copy(old, copy, clinic.recovery)
    assert {p.name: p.read_text() for p in old.glob("vault-before-*.db")} == {"vault-before-1.db": "vault.db", "vault-before-2.db": "vault-before-2.db"}
    assert time.time() - (old / "vault-before-1.db").stat().st_mtime < 60
    (home / "vault-before-1.db").write_bytes((old / "vault-before-1.db").read_bytes())
    clinic.server.back_up(again=False)
    assert (home / "vault-before-1.db").exists()


# -- upkeep ---------------------------------------------------------------------------------------------------------
def test_sec7_one_failed_write_does_not_end_the_upkeep(clinic, monkeypatch, caplog):
    monkeypatch.setattr("app.engine.main.IDLE_CHECK_SECONDS", 0.01)
    calls = []

    def full(*a, **k):
        calls.append(1)
        raise OSError("no space left")

    monkeypatch.setattr(clinic.server, "look_at_hosts", full)

    async def watch():
        task = asyncio.create_task(clinic_app._look_after(clinic.server))
        until = time.time() + 10
        while len(calls) < 3 and not task.done() and time.time() < until:
            await asyncio.sleep(0.02)
        assert not task.done()
        task.cancel()

    asyncio.run(watch())
    assert len(calls) > 1 and any('"error_type":"OSError"' in r.message for r in caplog.records)


def test_r74_copies_are_made_anew_until_it_works_after_a_deletion(clinic, monkeypatch, tmp_path):
    sarah = clinic.set_up()
    _, coded = sarah.shares()
    clinic.server.back_up(again=True)
    code = re.search(rb"\[PATIENT-\w+\]", coded).group().decode()
    with monkeypatch.context() as full:
        full.setattr(clinic.server.vault, "copy_to", lambda path: (_ for _ in ()).throw(OSError("no space left")))
        answer = sarah.call("POST", "/clinic/patients/delete", json={"token": code, "password": PASSWORD})
        assert answer.status_code == 200 and answer.json()["documents"] == 1       # the deletion was done, and is said so
    clinic.server.keep_up()                                                        # today's copy is new, and is made again
    [copy] = clinic.server._backup_files()
    opened = recover_clinic_vault(copy, MemoryKeyStore(), clinic.recovery)
    assert opened.restore(code)[1] == 0
    opened.close()


def test_r75_a_copy_that_cannot_be_written_does_not_lose_the_new_passphrase(clinic, monkeypatch):
    clinic.set_up()
    replace = Path.replace

    def held(self, target):
        if "backup" in str(target):
            raise PermissionError("a copy program has it open")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", held)
    passphrase = clinic.server.new_recovery()
    assert recovery_opens(clinic.server.files.vault, clinic.server.key_store, passphrase)


def test_r13_starting_again_works_after_an_older_folder_was_deleted(tmp_path):
    files, store = start.ServerFiles(tmp_path, tmp_path / "vault.db"), MemoryKeyStore()
    (tmp_path / "before-2").mkdir()                                                # before-1 was deleted, as the guide says
    open_clinic_vault(files.vault, store).close()
    (tmp_path / start.AGAIN_FILE).write_text("yes")
    start._start_again(files, store)
    assert (tmp_path / "before-1" / "vault.db").is_file() and not (tmp_path / start.AGAIN_FILE).exists()


# -- hidden names, passwords ----------------------------------------------------------------------------------------------
def test_sec8_who_may_not_see_names_cannot_undo_a_hidden_entry(clinic):
    sarah = clinic.set_up()
    ann = clinic.add(sarah, "ann", roles=("check",), name="Ann Wu")
    lists = sarah.call("GET", "/wordlists").json()
    sarah.call("PUT", "/wordlists", json={**lists, "always": [{"text": "Maria Gonzalez", "category": "PATIENT"}]})
    clinic.server.vault.remember("Tamsin Orrel", "PATIENT", "replace", "d" * 12)
    said = set()
    for name in ("Tamsin Orrel", "maria gonzalez"):
        mine = ann.call("GET", "/wordlists").json()
        refused = ann.call("PUT", "/wordlists", json={**mine, "never": [name]})
        assert refused.json()["code"] == "invalid_word_lists"
        said.add(refused.json()["message"])
    assert len(said) == 1 and sarah.call("GET", "/wordlists").json()["remembered"][0]["text"] == "Tamsin Orrel"


def test_sec8_a_call_made_while_the_password_changes_does_not_end_the_sign_in(clinic, monkeypatch):
    sarah = clinic.set_up()
    server, seen = clinic.server, []
    save = server.vault.save_account

    def slow(account):
        save(account)
        import threading

        call = threading.Thread(target=lambda: seen.append(sarah.search().status_code))      # another call of the same screen
        call.start()
        time.sleep(0.3)

    monkeypatch.setattr(server.vault, "save_account", slow)
    done = sarah.call("PUT", "/session/password", json={"current": PASSWORD, "new": "another horse 43"})
    monkeypatch.undo()
    until = time.time() + 5
    while not seen and time.time() < until:
        time.sleep(0.02)
    assert done.status_code == 204 and seen == [200]


# -- addresses ------------------------------------------------------------------------------------------------------------------
def test_sec9_names_are_not_asked_for_every_few_seconds(clinic, monkeypatch):
    """Asking for a computer's names can take a slow name server, or a Mac, half a minute."""
    asked = []
    clinic.server.find_hosts = lambda: asked.append(1) or ["clinic-pc", "10.0.0.5", "localhost", "127.0.0.1"]
    clinic.server.look_at_hosts()
    monkeypatch.setattr("app.engine.clinic.server.own_address", lambda: "10.0.0.5")
    for _ in range(5):
        clinic.server.look_at_hosts(quick=True)
    assert len(asked) == 1
    monkeypatch.setattr("app.engine.clinic.server.own_address", lambda: "10.0.0.77")       # another address: now it asks
    clinic.server.look_at_hosts(quick=True)
    assert len(asked) == 2
    assert "10.0.0.5" in json.loads((clinic.server.files.home / "connect.json").read_text())["addresses"]


def test_sec9_certificates_change_while_people_connect(tmp_path, monkeypatch):
    """Changed on another thread than the one that answers, a certificate could take the whole server down."""
    import threading

    from app.engine.clinic import tls
    from app.engine.clinic.network import Address, Link

    from .test_review_2026_12_23 import _start

    running = _start(tmp_path, monkeypatch, MemoryKeyStore()).start()
    try:
        server, over, lost = running.server, threading.Event(), []
        link = Link(Address("localhost", server.port), server.identity.authority)

        def connect():
            while not over.is_set():
                try:
                    link.call("GET", "/v1/session")
                except Exception as exc:                              # noqa: BLE001
                    lost.append(repr(exc))

        people = [threading.Thread(target=connect) for _ in range(3)]
        [p.start() for p in people]
        for _ in range(60):
            server.new_certificate(tls.renewed(server.identity, server.hosts))
        over.set()
        [p.join(10) for p in people]
        assert lost == [] and link.call("GET", "/v1/session").status == 200
    finally:
        running.stop()


def test_r74_a_word_that_only_retention_removed_leaves_the_engine_too(clinic, monkeypatch):
    clinic.set_up()
    vault, server = clinic.server.vault, clinic.server
    vault.remember("Tamsin Orrel", "PATIENT", "replace", "d" * 12)
    server._keeper.reload_lists()
    assert "tamsin orrel" in server.engine._always.keys
    with vault.batch() as db:
        db.execute("UPDATE remembered SET last_used_at = '2020-01-01T00:00:00+00:00'")
        db.execute("DELETE FROM meta WHERE name = 'last_purge'")
    server.keep_up()
    assert vault.word_lists()["remembered"] == [] and "tamsin orrel" not in server.engine._always.keys
