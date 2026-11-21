"""Command-line de-identification: neutral output names and a PHI-free audit file (SEC-3, SEC-11, R5.3)."""

import json
import re

from deid import cli

NOTE = "Patient: Maria Gonzalez  MRN: 4482913  DOB: 03/14/1961  Phone: (419) 555-0182\n"


def test_cli_writes_neutral_names_and_a_phi_free_audit(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DEID_ENV", "development")
    src, dst = tmp_path / "in", tmp_path / "out"
    (src / "gonzalez_maria").mkdir(parents=True)
    (src / "gonzalez_maria" / "maria_gonzalez_4482913.txt").write_text(NOTE)
    (src / "second_patient_note.txt").write_text(NOTE)

    assert cli.main(["deidentify", "--in", str(src), "--out", str(dst), "--engines", "rules"]) == 0

    written = sorted(p.name for p in dst.rglob("*") if p.is_file())
    outputs = [n for n in written if n != "audit.jsonl"]
    assert len(outputs) == 2 and all(re.fullmatch(r"deidentified_\d{4}-\d{2}-\d{2}_\d{4}\.txt", n) for n in outputs)
    assert not [p for p in dst.rglob("*") if p.is_dir()]            # no folder names carried over
    for name in outputs:
        text = (dst / name).read_text()
        assert "Maria" not in text and "4482913" not in text

    audit_text = (dst / "audit.jsonl").read_text()
    console = capsys.readouterr()
    for blob in (audit_text, console.out, console.err, " ".join(written)):
        for raw in ("maria", "gonzalez", "4482913", "second_patient", "03/14/1961", "555-0182"):
            assert raw not in blob.lower()
    records = [json.loads(line) for line in audit_text.splitlines()]
    assert len(records) == 2 and all(r["gate"] == "PASS" and r["entities_found"] >= 3 for r in records)
    assert all(not {"doc_id", "spans", "fingerprints", "residual"} & set(r) for r in records)


def test_cli_does_not_offer_surrogate_mode_in_product_builds(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("DEID_RESEARCH_BUILD", raising=False)
    try:
        cli.main(["deidentify", "--in", str(tmp_path), "--out", str(tmp_path / "o"), "--mode", "surrogate"])
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("surrogate mode was accepted")


class _FakeResult:
    def __init__(self, status: str, residual: int = 0):
        self.text = "Patient: [NAME]  MRN: [MRN]\n"
        self.residual = [{"entity": "PERSON"}] * residual
        self.gate = {"status": status, "reasons": {"detector_error": 1} if status == "BLOCK" else {}}
        self.audit = {"entities_found": 2, "total_ms": 1.0, "gate": status, "gate_reasons": self.gate["reasons"],
                      "mode": "safe_harbor", "engines": ["rules"], "by_entity": {}, "residual_findings": residual,
                      "review_items": 0, "chars": 10}


def _run_with_gate(monkeypatch, tmp_path, status: str, residual: int = 0):
    from deid import pipeline

    monkeypatch.setenv("DEID_ENV", "development")
    monkeypatch.setattr(pipeline.Deidentifier, "process", lambda self, *a, **k: _FakeResult(status, residual))
    src, dst = tmp_path / "in", tmp_path / "out"
    src.mkdir()
    (src / "note.txt").write_text(NOTE)
    code = cli.main(["deidentify", "--in", str(src), "--out", str(dst), "--engines", "rules"])
    files = sorted(p.relative_to(dst).parts for p in dst.rglob("*") if p.is_file() and p.name != "audit.jsonl")
    return code, files, dst


def test_cli_blocked_file_is_not_written_and_exits_with_failure(monkeypatch, tmp_path):
    # A detector error gives BLOCK with zero residual findings; that must not look like success (invariant 7).
    code, files, dst = _run_with_gate(monkeypatch, tmp_path, "BLOCK", residual=0)
    assert code == cli.EXIT_BLOCKED and code != 0
    assert files == []
    record = json.loads((dst / "audit.jsonl").read_text().splitlines()[0])
    assert record["gate"] == "BLOCK"


def test_cli_review_file_is_kept_out_of_the_release_folder(monkeypatch, tmp_path):
    code, files, _ = _run_with_gate(monkeypatch, tmp_path, "REVIEW", residual=1)
    assert code == cli.EXIT_REVIEW
    assert len(files) == 1 and files[0][0] == "needs_review" and files[0][1].startswith("needs_review_")
    assert not [f for f in files if f[0].startswith("deidentified_")]


def test_cli_unknown_gate_status_fails_closed(monkeypatch, tmp_path):
    code, files, _ = _run_with_gate(monkeypatch, tmp_path, "READY")
    assert code == cli.EXIT_BLOCKED and files == []
