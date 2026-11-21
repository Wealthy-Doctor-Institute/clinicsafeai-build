"""Regressions for the 2026-11-21 production safety review (CSV export, CSV size, CLI batches).
Synthetic data only."""
import csv
import io
import shutil
import subprocess
import time

import pytest

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import csv_adapter
from documents.csv_adapter import CsvAdapter
from documents.export import CsvWriter, MarkdownWriter, spreadsheet_literal


def _engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def _download(data: bytes, job_id: str = "job-x") -> bytes:
    engine = _engine()
    doc = CsvAdapter().read(data, job_id)
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    out = CsvWriter().write(doc, result)
    assert engine.rescan_export(out, job_id=job_id) == []
    return out


# --- finding 7: a downloaded CSV opens with the reviewed text, never a formula ---------------------

FORMULAS = ["=1+1", "@SUM(1)", '=HYPERLINK("#top","open")', "+ref", "-cmd", "\tlabel"]


def test_formula_like_text_is_written_as_literal_text_and_amounts_stay_numbers():
    amounts = ["-320.08", "+5", "1,200.50", "-$40.00", "7", "-"]
    src = io.StringIO()
    csv.writer(src, lineterminator="\n").writerows([["note", "total_charges"], *zip(FORMULAS, amounts)])
    rows = list(csv.reader(io.StringIO(_download(src.getvalue().encode()).decode())))
    assert [r[0] for r in rows[1:]] == ["'" + f for f in FORMULAS]
    assert [r[1] for r in rows[1:]] == amounts


@pytest.mark.parametrize("value,expected", [
    ("=A1", "'=A1"), ("-320.08", "-320.08"), ("-", "-"), ("+1 419 555 0182", "'+1 419 555 0182"),
    ("Paid", "Paid"), ("", ""), ("-.5", "-.5"), ("@x", "'@x"),
])
def test_spreadsheet_literal(value, expected):
    assert spreadsheet_literal(value) == expected


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice not installed")
def test_a_spreadsheet_opens_the_download_with_the_reviewed_values(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")

    data = b'note,total_charges\n"=1+1",-320.08\n"@SUM(1)",+5\n'
    (tmp_path / "download.csv").write_bytes(_download(data))
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir", str(tmp_path),
                    str(tmp_path / "download.csv")], check=True, capture_output=True, timeout=120)
    sheet = openpyxl.load_workbook(tmp_path / "download.xlsx").active
    cells = [(c.value, c.data_type) for row in sheet.iter_rows(min_row=2) for c in row]
    assert cells == [("'=1+1", "s"), (-320.08, "n"), ("'@SUM(1)", "s"), (5, "n")]


# --- finding 8: CSV size: a cell budget, and each row keeps its own width -------------------------

def test_a_csv_with_more_cells_than_the_app_checks_is_blocked(monkeypatch):
    monkeypatch.setattr(csv_adapter, "MAX_CELLS", 3000)
    at_limit = ("a,b,c\n" * 1000).encode()                        # 3,000 cells
    assert CsvAdapter().read(at_limit, "j1").unsupported == []
    over = at_limit + b"d\n"
    doc = CsvAdapter().read(over, "j2")
    assert doc.units == [] and doc.unsupported
    assert _engine().process_document(doc).gate == "BLOCK"


def test_one_long_row_does_not_widen_the_other_rows_of_the_download():
    rows = [["claim_id", "status", "total_charges"]] + [[str(700001 + i), "Paid", str(100 + i)] for i in range(2000)]
    rows[5] = rows[5] + [""] * 20000                               # one ragged row: 20,003 fields
    src = io.StringIO()
    csv.writer(src, lineterminator="\n").writerows(rows)
    t0 = time.monotonic()
    out = _download(src.getvalue().encode())
    got = list(csv.reader(io.StringIO(out.decode())))
    assert [len(r) for r in got] == [len(r) for r in rows]
    assert len(out) < 3 * len(src.getvalue()) and time.monotonic() - t0 < 60


def test_document_tables_are_still_padded_in_markdown():
    from contracts import CanonicalDocument, ContentUnit, DocumentResult, Locator

    units = [ContentUnit("u1", "a", Locator("docx_table_cell", part="body", table=0, row=0, col=0)),
             ContentUnit("u2", "b", Locator("docx_table_cell", part="body", table=0, row=0, col=1)),
             ContentUnit("u3", "c", Locator("docx_table_cell", part="body", table=0, row=1, col=0))]
    doc = CanonicalDocument("j", "docx", "0" * 64, units, [])
    result = DocumentResult("j", [], {u.unit_id: u.text for u in units}, "PASS", {}, "test")
    assert MarkdownWriter().write(doc, result).decode() == "| a | b |\n| --- | --- |\n| c |  |\n"


# --- finding 9: two CLI batches writing to one folder keep both outputs ------------------------

def test_two_overlapping_cli_batches_into_one_folder_keep_every_output(monkeypatch, tmp_path):
    from deid import cli, pipeline

    from .test_cli import _FakeResult

    monkeypatch.setenv("DEID_ENV", "development")
    out = tmp_path / "out"
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "note.txt").write_text(name)
    started = []

    def process(self, text, *a, **k):
        res = _FakeResult("PASS")
        res.text = f"output of batch {text}\n"
        if text == "a" and not started:             # batch B runs while batch A is still checking
            started.append(1)
            assert cli.main(["deidentify", "--in", str(tmp_path / "b"), "--out", str(out), "--engines", "rules"]) == 0
        return res

    monkeypatch.setattr(pipeline.Deidentifier, "process", process)
    assert cli.main(["deidentify", "--in", str(tmp_path / "a"), "--out", str(out), "--engines", "rules"]) == 0
    written = sorted(p.read_text() for p in out.glob("deidentified_*.txt"))
    assert written == ["output of batch a\n", "output of batch b\n"]
