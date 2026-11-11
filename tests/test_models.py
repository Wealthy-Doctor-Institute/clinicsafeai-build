"""Model integrity and offline enforcement (SEC-1, SEC-2; CLAUDE.md invariant 2). No model files needed."""

import hashlib
import json
import os
import socket

import pytest

from deid import DeidConfig, Deidentifier, models
from deid.recognizers import Gliner2Recognizer, NvidiaGlinerRecognizer, OpenMedRecognizer


def sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def bundle(tmp_path, name="gliner2", files=None, revision="a" * 40):
    """A model directory with a MANIFEST.json next to it, as scripts/fetch_models.py writes them."""
    files = files or {"config.json": b"{}", "weights/model.safetensors": b"synthetic weights"}
    root = tmp_path / name
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    entry = {"repo": f"example/{name}", "revision": revision, "path": str(root),
             "files": {rel: sha(data) for rel, data in files.items()}}
    (tmp_path / "MANIFEST.json").write_text(json.dumps([entry]))
    return root


@pytest.fixture(autouse=True)
def clean_registry():
    models.reset()
    yield
    models.reset()


def test_sec2_verified_model_is_recorded_with_revision_and_digest(tmp_path):
    root = bundle(tmp_path)
    record = models.verify_model_dir(str(root))
    assert record["name"] == "example/gliner2" and record["revision"] == "a" * 40
    assert len(record["sha256"]) == 64 and record["verified"] is True
    assert models.records() == [{"name": "example/gliner2", "revision": "a" * 40, "sha256": record["sha256"]}]
    assert models.all_verified() is True


@pytest.mark.parametrize("damage", ["changed", "missing", "extra", "no_manifest", "not_listed", "repo_id"])
def test_sec2_refuses_to_load_on_any_mismatch(tmp_path, damage):
    root = bundle(tmp_path)
    target = str(root)
    if damage == "changed":
        (root / "weights/model.safetensors").write_bytes(b"tampered weights")
    elif damage == "missing":
        (root / "config.json").unlink()
    elif damage == "extra":
        (root / "extra.bin").write_bytes(b"not in the manifest")
    elif damage == "no_manifest":
        (tmp_path / "MANIFEST.json").unlink()
    elif damage == "not_listed":
        (tmp_path / "MANIFEST.json").write_text("[]")
    elif damage == "repo_id":
        target = "fastino/gliner2-privacy-filter-PII-multi"      # a Hub id would mean a download
    with pytest.raises(models.ModelIntegrityError):
        models.verify_model_dir(target)
    assert models.records() == []


def test_sec2_download_cache_and_openmed_sidecar_are_not_extra_files(tmp_path):
    root = bundle(tmp_path, "openmed")
    (root / ".openmed-integrity.json").write_text("{}")
    (root / ".cache").mkdir()
    (root / ".cache" / "download.lock").write_text("")
    assert models.verify_model_dir(str(root))["verified"] is True


@pytest.mark.parametrize("recognizer", [Gliner2Recognizer, NvidiaGlinerRecognizer, OpenMedRecognizer])
def test_sec2_every_model_recognizer_verifies_before_loading(recognizer, tmp_path):
    rec = recognizer.__new__(recognizer)
    rec.model_id = str(tmp_path / "no-such-model")
    rec._extract = None
    with pytest.raises(models.ModelIntegrityError):
        recognizer.load(rec)


def test_model_paths_default_to_the_bundle_directory(monkeypatch, tmp_path):
    for name in ("DEID_GLINER2_MODEL", "DEID_NVIDIA_MODEL", "DEID_OPENMED_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEID_MODELS_DIR", str(tmp_path))
    assert models.model_path("gliner2") == str(tmp_path / "gliner2")
    monkeypatch.setenv("DEID_GLINER2_MODEL", "/opt/models/gliner2")
    assert models.model_path("gliner2") == "/opt/models/gliner2"
    monkeypatch.delenv("DEID_MODELS_DIR")
    monkeypatch.delenv("DEID_GLINER2_MODEL")
    with pytest.raises(models.ModelIntegrityError):
        models.model_path("gliner2")


def test_sec2_spacy_is_verified_against_the_manifest(monkeypatch, tmp_path):
    package = tmp_path / "site" / "en_core_web_lg"
    (package / "__pycache__").mkdir(parents=True)
    (package / "meta.json").write_bytes(b'{"version": "3.8.0"}')
    (package / "__pycache__" / "x.pyc").write_bytes(b"compiled at run time, not part of the model")
    entry = {"repo": "spacy/en_core_web_lg", "package": "en_core_web_lg", "revision": "3.8.0",
             "path": str(package), "files": {"meta.json": sha(b'{"version": "3.8.0"}')}}
    (tmp_path / "MANIFEST.json").write_text(json.dumps([entry]))
    monkeypatch.setattr(models, "_package_dir", lambda name: package)
    monkeypatch.setenv("DEID_MODELS_DIR", str(tmp_path))
    monkeypatch.delenv("DEID_DEV_UNVERIFIED_MODELS", raising=False)
    assert models.verify_spacy("en_core_web_lg")["verified"] is True
    (package / "meta.json").write_bytes(b'{"version": "tampered"}')
    models.reset()
    with pytest.raises(models.ModelIntegrityError):
        models.verify_spacy("en_core_web_lg")


def test_sec2_spacy_without_a_manifest_is_refused_unless_development_opt_in(monkeypatch):
    monkeypatch.delenv("DEID_MODELS_DIR", raising=False)
    monkeypatch.delenv("DEID_DEV_UNVERIFIED_MODELS", raising=False)
    with pytest.raises(models.ModelIntegrityError):
        models.verify_spacy("en_core_web_lg")
    monkeypatch.setenv("DEID_DEV_UNVERIFIED_MODELS", "1")
    record = models.verify_spacy("en_core_web_lg")
    assert record["verified"] is False and record["sha256"] == ""
    assert models.all_verified() is False            # reported by the engine health check


def test_invariant2_offline_flags_are_set_when_the_engine_is_imported():
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "OPENMED_OFFLINE", "HF_HUB_DISABLE_TELEMETRY"):
        assert os.environ.get(name) == "1", name
    os.environ["HF_HUB_OFFLINE"] = "0"
    models.enforce_offline()
    assert os.environ["HF_HUB_OFFLINE"] == "1"


def test_sec1_processing_opens_no_network_connection(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network connection attempted during processing")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    deid = Deidentifier(DeidConfig(engines=("rules",), secret="k1"))
    # Email and URL recognizers look up domain suffixes; the list must come from the bundled copy.
    res = deid.process("Patient: Maria Gonzalez  Email: maria@example.co.uk  Portal: https://portal.example.org/a")
    assert "maria@example.co.uk" not in res.text
