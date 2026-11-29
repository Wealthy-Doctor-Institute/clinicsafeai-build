"""One release policy for every output path: BLOCK is never downloadable (invariant 7, R4.5)."""

import ast
from pathlib import Path

import pytest

from deid.release import batch_folder, download_allowed, gate_status

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("gate,expected", [
    ({"status": "PASS"}, "PASS"), ({"status": "REVIEW"}, "REVIEW"), ({"status": "BLOCK"}, "BLOCK"),
    ({"status": "READY"}, "BLOCK"), ({}, "BLOCK"), (None, "BLOCK"),
])
def test_gate_status_fails_closed(gate, expected):
    class R:
        pass
    r = R()
    r.gate = gate
    assert gate_status(r) == expected


def test_block_is_never_downloadable_even_after_acknowledgement():
    assert download_allowed("PASS", False)
    assert not download_allowed("REVIEW", False) and download_allowed("REVIEW", True)
    assert not download_allowed("BLOCK", True) and not download_allowed("BLOCK", False)


def test_batch_zip_never_contains_blocked_results():
    assert batch_folder("PASS", False) == "passed_checks"      # passed the checks, not approved
    assert batch_folder("REVIEW", False) is None and batch_folder("REVIEW", True) == "needs_review"
    assert batch_folder("BLOCK", True) is None and batch_folder("BLOCK", False) is None


def test_streamlit_uses_the_shared_policy_for_both_output_paths():
    source = (ROOT / "streamlit_app.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert {"gate_status", "download_allowed", "batch_folder"} <= called
    # The old pattern treated every non-PASS result as reviewable.
    assert 'res.gate["status"] != "PASS"' not in source
    assert 'elif include_review:' not in source
