"""Release packaging with tiny stand-ins for the Inno Setup compiler and the macOS disk-image tools."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import build_installer as installer


@pytest.mark.parametrize("split,expected", [(False, [False, True]), (True, [True])])
def test_windows_split_when_requested_or_successful_exe_is_too_large(tmp_path, monkeypatch, split, expected):
    app = tmp_path / "ClinicSafeAI"
    app.mkdir()
    (app / "ClinicSafeAI.exe").touch()
    out = tmp_path / "installer"
    monkeypatch.setattr(installer, "DIST", tmp_path)
    monkeypatch.setattr(installer, "OUT", out)
    monkeypatch.setattr(installer, "check_models", lambda path: None)
    monkeypatch.setattr(installer, "MAX_FILE_BYTES", 10)
    calls = []

    def compile_setup(command, **kwargs):
        span = "/DSpan=1" in command
        calls.append(span)
        (out / "ClinicSafeAI-Setup-1.exe").write_bytes(b"x" * (2 if span else 12))
        if span:
            (out / "ClinicSafeAI-Setup-1-1.bin").write_bytes(b"x" * 10)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(installer.subprocess, "run", compile_setup)
    files = installer.windows("compiler", "1", split=split)
    assert calls == expected
    assert {f.suffix for f in files} == {".bin", ".exe"}


def test_windows_slices_fit_in_release_assets():
    settings = Path(installer.ISS).read_text(encoding="utf-8")
    size = settings.split("DiskSliceSize=")[1].splitlines()[0]
    assert 0 < int(size) <= installer.MAX_FILE_BYTES


@pytest.mark.skipif(sys.platform == "win32", reason="the disk image is built on macOS")
@pytest.mark.parametrize("size,files_expected", [(25, 1), (35, 2)])
def test_mac_image_stays_one_file_while_a_release_can_hold_it(tmp_path, monkeypatch, size, files_expected):
    """R1.1: one file to open. An image larger than one part of a split installer, yet within the
    size of one release file, is not split; a larger one is split into parts that each fit."""
    (tmp_path / "ClinicSafeAI.app").mkdir()
    (tmp_path / "models").mkdir()
    out = tmp_path / "installer"
    monkeypatch.setattr(installer, "DIST", tmp_path)
    monkeypatch.setattr(installer, "OUT", out)
    monkeypatch.setattr(installer, "check_models", lambda path: None)
    monkeypatch.setattr(installer, "MAX_FILE_BYTES", 20)
    monkeypatch.setattr(installer, "MAX_WHOLE_BYTES", 30)
    calls = []

    def tool(command, **kwargs):
        calls.append(command[:2])
        if command[:2] == ["hdiutil", "create"]:
            Path(command[-1]).write_bytes(b"x" * size)
        if command[:2] == ["hdiutil", "segment"]:
            stem = command[command.index("-o") + 1]
            Path(stem + ".dmg").write_bytes(b"x" * 20)
            Path(stem + ".002.dmgpart").write_bytes(b"x" * (size - 20))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(installer.subprocess, "run", tool)
    files = installer.macos("1")
    names = {"ClinicSafeAI-1.dmg", "ClinicSafeAI-1.002.dmgpart"} if files_expected == 2 else {"ClinicSafeAI-1.dmg"}
    assert {f.name for f in files} == names
    assert {f.name for f in out.iterdir()} == names
    assert (["hdiutil", "segment"] in calls) is (files_expected == 2)


def test_the_workflow_and_the_script_agree_on_the_size_of_a_release_file():
    """The build stops a file the release cannot hold: the same limit in both places, under 2 GiB."""
    workflow = (Path(installer.ROOT) / ".github" / "workflows" / "installers.yml").read_text(encoding="utf-8")
    assert f"st_size > {installer.MAX_WHOLE_BYTES:_}" in workflow
    assert installer.MAX_FILE_BYTES <= installer.MAX_WHOLE_BYTES < 2 * 1024**3
