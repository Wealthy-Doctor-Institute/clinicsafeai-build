"""A detector failure produces no downloadable or copyable file in any workflow: the single-note
screen and the batch zip (Streamlit), the CLI output folder and the desktop export. All of them
decide the gate with deid.release.release_gate. Synthetic data only."""
import pytest

from contracts import GateState
from deid import cli, pipeline
from deid.release import batch_folder, download_allowed, gate_status, release_gate

from .conftest import NOTE, upload


class _DetectorFailed:
    """A pipeline result after a detector error: BLOCK, and nothing residual to explain it."""

    text = "Patient: [NAME]\n"
    residual: list = []
    gate = pipeline.Deidentifier.release_gate([], [{"kind": "detector_error"}])
    audit = {"entities_found": 0, "total_ms": 1.0, "gate": "BLOCK", "gate_reasons": {"detector_error": 1},
             "mode": "safe_harbor", "engines": ["rules"], "by_entity": {}, "residual_findings": 0,
             "review_items": 0, "chars": 10}


def test_the_gate_is_decided_by_one_rule():
    assert release_gate({"detector_error": 1}) is GateState.BLOCK          # a blocking reason among the reasons
    assert release_gate({}, {"timeout": 1}) is GateState.BLOCK             # a block reported on its own
    assert release_gate({"low_confidence": 2}) is GateState.REVIEW
    assert release_gate({}) is GateState.PASS
    assert pipeline.Deidentifier.release_gate([], [{"kind": "detector_error"}])["status"] == "BLOCK"


def test_single_note_and_batch_offer_nothing_after_a_detector_failure():
    status = gate_status(_DetectorFailed())
    assert status == "BLOCK"
    assert not download_allowed(status, acknowledged=True)                # even after the acknowledgement
    assert batch_folder(status, include_review=True) is None              # left out of the zip


def test_the_cli_writes_nothing_after_a_detector_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("DEID_ENV", "development")
    monkeypatch.setattr(pipeline.Deidentifier, "process", lambda self, *a, **k: _DetectorFailed())
    src, dst = tmp_path / "in", tmp_path / "out"
    src.mkdir()
    (src / "note.txt").write_text(NOTE)
    code = cli.main(["deidentify", "--in", str(src), "--out", str(dst), "--engines", "rules"])
    written = [p for p in dst.rglob("*") if p.is_file() and p.name != "audit.jsonl"]
    assert code == cli.EXIT_BLOCKED and written == []


@pytest.mark.parametrize("fmt", ["txt", "md"])
def test_the_desktop_offers_no_download_or_copy_after_a_detector_failure(make_client, monkeypatch, fmt):
    def failing(self, text):
        raise RuntimeError("detector failed")

    monkeypatch.setattr(pipeline.Deidentifier, "detect_with_review", failing)
    api = make_client()
    job = upload(api).json()
    assert job["gate"] == "BLOCK" and job["state"] == "BLOCKED"
    assert api.post(f"/v1/jobs/{job['job_id']}/approve", json={"attestation": True}).status_code == 409
    r = api.post(f"/v1/jobs/{job['job_id']}/export", json={"format": fmt})   # download and copy both export
    assert r.status_code == 409 and r.json()["code"] == "not_approved"
