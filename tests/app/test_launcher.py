"""One-click launcher (MVP plan; R1.1-R1.3, R1.6): model folder lookup, start-up refusals, the
self-test used by the build workflow, and no token or document content printed. Synthetic data only."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.engine import desktop, disk
from app.launcher import core

DEV = {"DEID_DEV_UNVERIFIED_MODELS": "1", disk.DEV_OVERRIDE: "1", desktop.MEMORY_KEYSTORE: "1"}


@pytest.fixture
def dev(monkeypatch, tmp_path):
    from app.engine import main
    for name, value in DEV.items():
        monkeypatch.setenv(name, value)
    screen = tmp_path / "ui"                      # the review screen need not be built for these tests
    screen.mkdir()
    (screen / "index.html").write_text('<div id="root"></div>', encoding="utf-8")
    monkeypatch.setattr(main, "UI_DIST", screen)
    monkeypatch.setenv("CLINICSAFEAI_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("DEID_MODELS_DIR", raising=False)
    return tmp_path


def test_r1_1_models_are_found_next_to_the_app(monkeypatch, tmp_path):
    monkeypatch.delenv("DEID_MODELS_DIR", raising=False)
    monkeypatch.setenv("CLINICSAFEAI_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(core, "app_dir", lambda: tmp_path / "app")
    assert core.find_models() is None
    (tmp_path / "app" / "models").mkdir(parents=True)
    assert core.find_models() is None                           # a folder without a manifest is not used
    (tmp_path / "app" / "models" / "MANIFEST.json").write_text("[]", encoding="utf-8")
    assert core.find_models() == tmp_path / "app" / "models"
    monkeypatch.setenv("DEID_MODELS_DIR", str(tmp_path / "elsewhere"))
    assert core.find_models() == tmp_path / "elsewhere"          # an explicit setting wins


def test_r1_1_the_mac_app_looks_beside_the_app_bundle(monkeypatch, tmp_path):
    exe = tmp_path / "Apps" / "ClinicSafeAI.app" / "Contents" / "MacOS" / "ClinicSafeAI"
    exe.parent.mkdir(parents=True)
    exe.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "platform", "darwin")
    assert core.app_dir() == (tmp_path / "Apps").resolve()
    monkeypatch.setattr(sys, "platform", "win32")
    windows_exe = tmp_path / "ClinicSafeAI" / "ClinicSafeAI.exe"
    windows_exe.parent.mkdir()
    windows_exe.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(windows_exe))
    assert core.app_dir() == windows_exe.parent.resolve()


def test_r1_6_launcher_refuses_with_the_disk_message(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv(disk.DEV_OVERRIDE, raising=False)
    monkeypatch.setenv("CLINICSAFEAI_HOME", str(tmp_path))
    monkeypatch.setattr(disk, "check", lambda path, **_: disk.DiskCheck("off", "darwin"))
    assert core.main(["--self-test"]) == 4
    assert "FileVault" in capsys.readouterr().err
    assert not any(tmp_path.iterdir())                           # nothing created before the check


def test_r1_1_launcher_refuses_without_models(dev, monkeypatch, capsys):
    monkeypatch.delenv("DEID_DEV_UNVERIFIED_MODELS")
    monkeypatch.setattr(core, "app_dir", lambda: dev / "empty")
    assert core.main(["--self-test"]) == 3
    err = capsys.readouterr().err
    assert "checking models are missing" in err and "models" in err


def test_self_test_vault_is_refused_outside_the_build_workflow(dev, monkeypatch, capsys):
    monkeypatch.delenv("CI", raising=False)
    assert core.main(["--self-test-vault", "--rules-only"]) == 2
    assert "key store" in capsys.readouterr().err


def test_r1_2_self_test_starts_the_engine_and_prints_no_token(dev, monkeypatch, capsys):
    monkeypatch.setenv("CI", "true")
    assert core.main(["--self-test-vault", "--rules-only"]) == 0
    captured = capsys.readouterr()
    text = captured.out + captured.err
    for line in ("ok   health", "ok   review screen", "ok   vault set up", "ok   synthetic note de-identified"):
        assert line in text
    assert "token" not in text.split("ok   started")[1]             # no address or token after start
    assert "#token=" not in text and "Gonzalez" not in text


def test_launcher_scripts_use_the_project_environment():
    folder = Path(core.__file__).parent
    cmd = (folder / "ClinicSafeAI.cmd").read_text(encoding="utf-8")
    command = (folder / "ClinicSafeAI.command").read_text(encoding="utf-8")
    assert "pythonw.exe\" -m app.launcher" in cmd and ".venv/bin/python -m app.launcher" in command
    assert command.startswith("#!/bin/bash")


def test_r1_2_the_handshake_file_is_refused_outside_the_build_workflow(dev, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("CI", raising=False)
    target = tmp_path / "hello.json"
    assert core.main(["--headless", "--no-browser", "--rules-only", "--handshake-file", str(target)]) == 2
    assert not target.exists() and "CI=true" in capsys.readouterr().err


def test_d28_smart_app_control_block_gets_a_plain_message(monkeypatch):
    """Windows Smart App Control refuses unsigned libraries (spaCy's compiled files first). The
    physician sees what happened and is not told to turn the protection off."""
    import builtins

    from app.engine import desktop

    error = ImportError("DLL load failed while importing strings: An Application Control policy has blocked this file.")
    assert desktop.blocked_by_app_control(error)
    wrapped = RuntimeError("load failed")
    wrapped.__cause__ = OSError(4551, "blocked")
    wrapped.__cause__.winerror = 4551
    assert desktop.blocked_by_app_control(wrapped)
    assert not desktop.blocked_by_app_control(ImportError("No module named 'gliner2'"))

    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "deid.engine":
            raise error
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(desktop, "open_vault", lambda: (object(), False))
    monkeypatch.setattr(builtins, "__import__", blocked)
    with pytest.raises(desktop.StartError) as raised:
        desktop.build(ui=False)
    assert raised.value.code == 6
    assert "Smart App Control" in raised.value.message and "Do not turn Smart App Control off" in raised.value.message


def test_d32_the_self_test_reports_text_recognition_and_can_require_it(dev, monkeypatch, capsys):
    from documents import ocr

    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(ocr, "available", lambda: False)
    assert core.main(["--self-test", "--rules-only"]) == 0
    assert "ok   text recognition not installed" in capsys.readouterr().err
    assert core.main(["--self-test", "--rules-only", "--require-text-recognition"]) == 1
    assert "FAIL text recognition not installed" in capsys.readouterr().err
    monkeypatch.setattr(ocr, "available", lambda: True)
    assert core.main(["--self-test", "--rules-only", "--require-text-recognition"]) == 0
    assert "ok   text recognition\n" in capsys.readouterr().err
