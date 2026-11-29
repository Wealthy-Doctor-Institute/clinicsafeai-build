"""Audit 2026-11-18 #2, driven through Streamlit itself: a BLOCK result must not be downloadable
from the single-note screen, before or after the reviewer's acknowledgement.

Fails on the pre-fix code (download enabled after the acknowledgement), passes after the fix."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit.testing.v1")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


class _Blocked:
    """Engine result with a detector error: gate BLOCK, nothing residual (the case that slipped)."""

    def __init__(self):
        self.text = "Patient: [NAME]\n"
        self.source = "synthetic"
        self.residual, self.review, self.spans, self.replacements = [], [], [], []
        self.gate = {"status": "BLOCK", "reasons": {"detector_error": 1}}
        self.audit = {"entities_found": 1, "total_ms": 1.0, "gate": "BLOCK", "gate_reasons": {"detector_error": 1},
                      "mode": "safe_harbor", "engines": ["rules"], "by_entity": {}, "residual_findings": 0,
                      "review_items": 0, "chars": 10}

    def findings_table(self, *_a, **_k):
        return []


def test_blocked_note_cannot_be_downloaded_even_after_acknowledgement(monkeypatch):
    from deid import pipeline

    monkeypatch.setenv("DEID_ENV", "development")
    # Rules only: the build machines fetch the models after the tests, and this test is about the gate.
    monkeypatch.setenv("DEID_DEFAULT_ENGINES", "rules")
    monkeypatch.setattr(pipeline.Deidentifier, "process", lambda self, *a, **k: _Blocked())
    at = AppTest.from_file(str(APP), default_timeout=120).run()
    next(b for b in at.button if b.label == "De-identify").click().run()
    for ack in [c for c in at.checkbox if "reviewed the flagged" in c.label]:
        ack.check().run()
    assert not at.exception
    downloads = [d for d in at.get("download_button") if "de-identified text" in str(d.proto.label).lower()]
    assert downloads, "the download control is expected to be shown, disabled"
    assert all(d.proto.disabled for d in downloads)
