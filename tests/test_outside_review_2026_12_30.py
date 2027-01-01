"""What an outside review of 1.6.1 found in the service and the start-up, and still held in 1.7.0 (D-71). Synthetic data only."""

import asyncio
import json
import plistlib
import subprocess
from pathlib import PurePosixPath, PureWindowsPath

import pytest

from app.engine import disk, main
from app.engine.problems import Problem
from deid.vault.access import VaultError
from scripts import fetch_models
from tests.app.test_desktop_safety import PIN, _client, access, upload  # noqa: F401 - `access` is the fixture of a vault
from tests.support.vaults import PASSWORD


# -- the automatic lock (SEC-7) --------------------------------------------------------------------------
def test_sec7_one_failed_try_does_not_end_the_automatic_lock(monkeypatch):
    events, tries = [], []

    class Service:
        def lock_if_idle(self):
            tries.append(1)
            if len(tries) == 1:
                raise VaultError("the disk is busy")
            return {} if len(tries) == 2 else None

        def clean_up_if_due(self):
            return None

    monkeypatch.setattr(main, "IDLE_CHECK_SECONDS", 0)
    monkeypatch.setattr(main.audit, "event", lambda name, **fields: events.append((name, fields["outcome"])))

    async def watch():
        task = asyncio.create_task(main._lock_when_idle(Service(), main.audit.Refusals()))
        while len(tries) < 3:
            await asyncio.sleep(0.01)
        task.cancel()

    asyncio.run(asyncio.wait_for(watch(), 5))
    assert events == [("vault_lock", "error"), ("vault_lock", "ok")]


# -- the clinic's word lists (D-47) ------------------------------------------------------------------------
def test_d71_a_file_is_not_checked_without_the_words_the_clinic_always_replaces(access, monkeypatch):  # noqa: F811
    api = _client(access)
    assert api.post("/v1/vault/setup", json={"password": PASSWORD, "pin": PIN, "retention_days": 30}).status_code == 201
    service = api.app.state.service
    store = service._list_store()
    monkeypatch.setattr(type(store), "word_lists", lambda self: (_ for _ in ()).throw(VaultError("cannot be read")))
    service._lists_session = None
    answer = upload(api)
    assert answer.status_code == 503 and answer.json()["code"] == "word_lists_unreadable", answer.text
    monkeypatch.undo()
    assert upload(api).status_code in (200, 201)                 # read again for the next file


def test_d71_a_mode_without_word_lists_checks_files_as_before(access, monkeypatch):  # noqa: F811
    service = _client(access).app.state.service
    monkeypatch.setattr(service, "_list_store", lambda: (_ for _ in ()).throw(Problem("word_lists_not_available")))
    service._lists_session = None
    service._load_word_lists(needed=True)


# -- every drive patient details can reach (R1.6) ------------------------------------------------------------
def windows(states):
    asked = []

    def run(command, timeout):
        drive = command[-1].split("NameSpace('")[1][:2] if "NameSpace" in command[-1] else ""
        asked.append(drive)
        return subprocess.CompletedProcess(command, 0 if drive else 1, stdout=states.get(drive, ""))
    return run, asked


@pytest.mark.parametrize("states,temp,expected", [
    ({"D:": "1", "C:": "1"}, r"C:\Users\x\AppData\Local\Temp", "on"), ({"D:": "1", "C:": "2"}, r"C:\Temp", "off"),
    ({"D:": "1", "C:": "1", "E:": "2"}, r"E:\Temp", "off"), ({"D:": "1", "C:": ""}, "", "unknown"), ({"D:": "2", "C:": "1"}, "", "off")])
def test_r1_6_d71_windows_the_vault_s_drive_the_system_s_and_the_one_for_temporary_files(states, temp, expected):
    run, asked = windows(states)
    result = disk.check(PureWindowsPath(r"D:\Vault\names.db"), platform="win32", run=run, environment={"SystemDrive": "C:", "TEMP": temp})
    assert result.state == expected and "D:" in asked


def test_r1_6_one_drive_is_asked_about_once():
    run, asked = windows({"C:": "1"})
    environment = {"SystemDrive": "C:", "TEMP": r"C:\Users\x\Temp", "TMP": r"c:\tmp"}
    assert disk.check(PureWindowsPath(r"C:\Users\x\names.db"), platform="win32", run=run, environment=environment).state == "on" and asked == ["C:"]


@pytest.mark.parametrize("about,expected", [
    (plistlib.dumps({"Encryption": True}).decode(), "on"), (plistlib.dumps({"Encryption": False}).decode(), "off"), ("no such volume", "unknown")])
def test_r1_6_d71_a_mac_vault_on_another_volume_is_asked_for_by_itself(about, expected):
    def run(command, timeout):
        if command[0] == "fdesetup":
            return subprocess.CompletedProcess(command, 0, stdout="FileVault is On.\n")
        assert command == ["diskutil", "info", "-plist", "/Volumes/Clinic"]
        return subprocess.CompletedProcess(command, 0, stdout=about)

    assert disk.check(PurePosixPath("/Volumes/Clinic/ClinicSafeAI/names.db"), platform="darwin", run=run).state == expected
    assert disk.check(PurePosixPath("/Users/x/Library/names.db"), platform="darwin", run=run).state == "on"


# -- the models are the ones that were tested (SEC-2) ----------------------------------------------------------
def test_sec2_d71_every_pinned_model_names_its_files():
    pins = fetch_models.load_pins()
    for model in ("gliner2", "openmed", "spacy"):
        assert any(name.endswith((".safetensors", "vectors")) or "/vectors" in name for name in pins[model]["files"]), model
        assert all(value.startswith("sha256:") and len(value) == 71 for value in pins[model]["files"].values())


def test_sec2_d71_a_download_that_is_not_the_tested_one_is_refused():
    pin = {"revision": "abc", "files": {"config.json": "sha256:1", "model.safetensors": "sha256:2"}}
    fetch_models.check_pinned({"repo": "x/y", "revision": "abc", "files": dict(pin["files"])}, pin)
    for files in ({**pin["files"], "model.safetensors": "sha256:3"}, {"config.json": "sha256:1"}, {**pin["files"], "extra.py": "sha256:4"}):
        with pytest.raises(SystemExit, match="not the pinned ones"):
            fetch_models.check_pinned({"repo": "x/y", "revision": "abc", "files": files}, pin)


def test_sec2_d71_a_second_download_into_the_same_folder_is_the_same_model(tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text("{}")
    monkeypatch.setattr(fetch_models, "snapshot_download", lambda **_: str(tmp_path))
    first = fetch_models.fetch("x/y", "abc", tmp_path)
    fetch_models.write_openmed_integrity(first)
    assert fetch_models.fetch("x/y", "abc", tmp_path) == first


def test_r1_1_d71_one_version_everywhere():
    import tomllib
    from pathlib import Path

    from deid import __version__
    root = Path(__file__).resolve().parents[1]
    assert tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"] == __version__
    for name in ("package.json", "package-lock.json"):
        assert json.loads((root / "app/ui" / name).read_text(encoding="utf-8"))["version"] == __version__, name
