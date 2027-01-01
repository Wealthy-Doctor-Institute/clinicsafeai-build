"""Models and their manifest cannot be replaced together in a packaged app (F-10)."""

import hashlib
import json
import sys
import types
from pathlib import Path

import pytest

from deid import models
from scripts import build_launcher


def _bundle(folder: Path, content: bytes) -> Path:
    """A model folder whose manifest agrees with its files."""
    (folder / "gliner2").mkdir(parents=True, exist_ok=True)
    (folder / "gliner2" / "model.safetensors").write_bytes(content)
    entry = {"repo": "x/y", "revision": "r", "path": str(folder / "gliner2"),
             "files": {"model.safetensors": "sha256:" + hashlib.sha256(content).hexdigest()}}
    (folder / "MANIFEST.json").write_text(json.dumps([entry]), encoding="utf-8")
    return folder / "gliner2"


def _packaged(monkeypatch, tmp_path: Path, folder: Path | None):
    """The lock that a build of `folder` writes, imported as the packaged app imports it."""
    build_launcher.write_build_lock(folder, tmp_path / "generated", tmp_path / "dev.key")
    lock = types.ModuleType(models.BUILD_LOCK)
    exec((tmp_path / "generated" / f"{models.BUILD_LOCK}.py").read_text(encoding="utf-8"), lock.__dict__)
    monkeypatch.setitem(sys.modules, models.BUILD_LOCK, lock)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    models.reset()
    return lock


@pytest.mark.parametrize("content", [b"weights", b"", bytes(range(256))])
def test_f10_models_and_manifest_altered_together_are_refused(monkeypatch, tmp_path, content):
    folder = tmp_path / "models"
    part = _bundle(folder, content)
    lock = _packaged(monkeypatch, tmp_path, folder)
    assert models.verify_model_dir(str(part))["verified"]
    assert lock.DEV_KEY_SHA256 == hashlib.sha256((tmp_path / "dev.key").read_bytes()).hexdigest()
    _bundle(folder, content + b"other")
    models.reset()
    with pytest.raises(models.ModelIntegrityError, match="not the one this app was built with"):
        models.verify_model_dir(str(part))


def test_f10_an_app_built_without_models_accepts_no_manifest(monkeypatch, tmp_path):
    part = _bundle(tmp_path / "models", b"weights")
    _packaged(monkeypatch, tmp_path, None)
    with pytest.raises(models.ModelIntegrityError):
        models.verify_model_dir(str(part))


def test_f10_from_source_nothing_changes(tmp_path):
    part = _bundle(tmp_path / "models", b"weights")
    models.reset()
    assert models.verify_model_dir(str(part))["verified"]
    _bundle(tmp_path / "models", b"other weights")
    models.reset()
    assert models.verify_model_dir(str(part))["verified"]


def test_f10_a_cached_model_that_is_not_the_pinned_one_is_not_built_in(tmp_path):
    pins = json.loads((build_launcher.ROOT / "model_pins.json").read_text(encoding="utf-8"))["gliner2"]
    entry = {"repo": pins["repo"], "revision": pins["revision"], "files": dict(pins["files"])}
    (tmp_path / "MANIFEST.json").write_text(json.dumps([entry]), encoding="utf-8")
    build_launcher.check_against_pins(tmp_path)
    for change in ({"files": {**pins["files"], "config.json": "sha256:0"}}, {"revision": "0" * 40}):
        (tmp_path / "MANIFEST.json").write_text(json.dumps([{**entry, **change}]), encoding="utf-8")
        with pytest.raises(SystemExit):
            build_launcher.check_against_pins(tmp_path)
