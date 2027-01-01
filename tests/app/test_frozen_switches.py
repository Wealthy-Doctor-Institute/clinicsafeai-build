"""A packaged app ignores what a user can set in the environment (F-29, F-10)."""

import hashlib
import sys
import types

import pytest

from app.engine import disk
from app.launcher import core
from deid import models
from documents import ocr

SWITCHES = ["DEID_DEV_UNVERIFIED_MODELS", "DEID_DEV_ALLOW_UNENCRYPTED_DISK", "DEID_DEV_MEMORY_KEYSTORE"]
KEY = "0f" * 32


@pytest.fixture
def packaged(monkeypatch, tmp_path):
    lock = types.ModuleType(models.BUILD_LOCK)
    lock.DEV_KEY_SHA256 = hashlib.sha256(KEY.encode()).hexdigest()
    lock.MANIFEST_SHA256 = ""
    monkeypatch.setitem(sys.modules, models.BUILD_LOCK, lock)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "ClinicSafeAI.exe"))
    for name in ("CI", "DEID_BUILD_KEY"):
        monkeypatch.delenv(name, raising=False)
    return lock


@pytest.mark.parametrize("switch", SWITCHES)
@pytest.mark.parametrize("given", [{}, {"CI": "true"}, {"CI": "true", "DEID_BUILD_KEY": ""},
                                   {"CI": "true", "DEID_BUILD_KEY": "guess"}, {"DEID_BUILD_KEY": KEY}])
def test_f29_a_users_environment_turns_nothing_off(packaged, monkeypatch, switch, given):
    monkeypatch.setenv(switch, "1")
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    assert models.dev_switch(switch) is False


@pytest.mark.parametrize("switch", SWITCHES)
def test_f29_the_build_that_made_the_app_may(packaged, monkeypatch, switch):
    for name, value in {switch: "1", "CI": "true", "DEID_BUILD_KEY": KEY}.items():
        monkeypatch.setenv(name, value)
    assert models.dev_switch(switch) is True
    packaged.DEV_KEY_SHA256 = ""                    # an app built without a key accepts none
    assert models.dev_switch(switch) is False


def test_f29_the_disk_check_stays_on(packaged, monkeypatch):
    monkeypatch.setenv(disk.DEV_OVERRIDE, "1")
    monkeypatch.setenv("CI", "true")
    assert not disk.overridden()


def test_f29_a_named_tesseract_is_not_run_by_a_packaged_app(packaged, monkeypatch, tmp_path):
    monkeypatch.setenv("DEID_TESSERACT", str(tmp_path / "planted"))
    assert tmp_path / "planted" not in ocr._candidates()
    monkeypatch.setattr(sys, "frozen", False)
    assert ocr._candidates() == [tmp_path / "planted"]


def test_f10_a_named_model_folder_is_ignored_by_a_packaged_app(packaged, monkeypatch, tmp_path):
    monkeypatch.setenv("CLINICSAFEAI_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(core, "app_dir", lambda: tmp_path / "app")
    monkeypatch.setenv("DEID_MODELS_DIR", str(tmp_path / "planted"))
    assert core.find_models() is None
    core.use_models()
    assert "DEID_MODELS_DIR" not in __import__("os").environ
    (tmp_path / "app" / "models").mkdir(parents=True)
    (tmp_path / "app" / "models" / "MANIFEST.json").write_text("[]", encoding="utf-8")
    monkeypatch.setenv("DEID_MODELS_DIR", str(tmp_path / "planted"))
    core.use_models()
    assert __import__("os").environ["DEID_MODELS_DIR"] == str(tmp_path / "app" / "models")
