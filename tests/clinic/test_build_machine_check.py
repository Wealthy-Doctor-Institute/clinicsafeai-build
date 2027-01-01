"""The check of the clinic's server on a build machine (.github/scripts/clinic_server_check.py), looked at without one: a mistake
in it costs a whole build (R1.6, D-39, D-65)."""

import hashlib
import importlib.util
import os
import re
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.engine import disk
from deid import models

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "clinic_server_check.py"


@pytest.fixture()
def check(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))                       # the script adds folders of its own
    spec = importlib.util.spec_from_file_location("clinic_server_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("windows", [False, True], ids=["mac", "windows"])
def test_r1_6_an_installed_server_accepts_the_build_machines_answer_for_the_disk(check, monkeypatch, windows):
    """The system starts the installed server with an environment of its own, not with the build's. An installed app takes a
    development switch only with CI=true and the build's key (deid.models.dev_switch), so all three have to reach it."""
    given = {}
    lock = SimpleNamespace(DEV_KEY_SHA256=hashlib.sha256(b"thisbuild").hexdigest())
    monkeypatch.setitem(sys.modules, models.BUILD_LOCK, lock)
    monkeypatch.setenv("DEID_BUILD_KEY", "thisbuild")

    def run(command, **_):
        if "setenv" in command:                                            # launchctl setenv NAME VALUE
            given.update([command[-2:]])
        elif "/xml" in command:
            task = ElementTree.fromstring(Path(command[command.index("/xml") + 1]).read_text(encoding="utf-16").split("?>", 1)[1])
            arguments = task.find(".//{*}Exec/{*}Arguments").text
            assert arguments.endswith('ClinicSafeAI.exe" --clinic-server run"')
            given.update(re.findall(r"set (\w+)=(\w+)&&", arguments))

    monkeypatch.setattr(check, "WINDOWS", windows)
    monkeypatch.setattr(check.subprocess, "run", run)
    monkeypatch.setattr(os, "getuid", lambda: 501, raising=False)
    check.answer_for_the_disk()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    for name in ("CI", disk.DEV_OVERRIDE, "DEID_BUILD_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert not disk.overridden()
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    assert disk.overridden(), given

