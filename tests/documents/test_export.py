"""Export writers and neutral file names (R5.2, R5.3, invariant 9). Synthetic data only."""

import csv
import io
import re
from datetime import date

import pytest

from contracts import DocumentResult, ExportWriter
from documents import CsvAdapter, CsvWriter, DocumentWriter, DocxAdapter, MarkdownWriter, TextWriter, TxtAdapter, neutral_name
from tests.fixtures.synthetic import generate


def marked(doc) -> DocumentResult:
    """A stand-in result: every unit's redacted text is a marker, so any original text in an
    export shows that a writer read ContentUnit.text."""
    return DocumentResult(doc.job_id, [], {u.unit_id: f"R{i}" for i, u in enumerate(doc.units)}, "PASS")


def test_r5_3_neutral_name_format_and_limits():
    assert neutral_name(7, "md", date(2026, 11, 10)) == "deidentified_2026-11-10_0007.md"
    assert re.fullmatch(r"deidentified_\d{4}-\d{2}-\d{2}_0042\.csv", neutral_name(42, "csv"))
    assert neutral_name(3, "docx", date(2026, 11, 24)) == "deidentified_2026-11-24_0003.docx"
    assert neutral_name(4, "pdf", date(2026, 11, 24)) == "deidentified_2026-11-24_0004.pdf"
    assert neutral_name(5, "xlsx", date(2026, 11, 25)) == "deidentified_2026-11-25_0005.xlsx"
    for number, extension in ((0, "md"), (10000, "md"), (1, "rtf"), (1, "exe"), (1, "../x"), (True, "md"), ("1", "md")):
        with pytest.raises(ValueError):
            neutral_name(number, extension)


def test_r5_2_writers_use_redacted_text_only_and_leave_out_hidden_units():
    fixture = generate.docx_note()
    doc = DocxAdapter().read(fixture.data, "job-1")
    result = marked(doc)
    assert isinstance(DocumentWriter(), ExportWriter)
    for fmt in ("md", "txt"):
        text = DocumentWriter().write(doc, result, fmt).decode("utf-8")
        for unit in doc.units:
            marker = result.redacted_units[unit.unit_id]
            assert (re.search(rf"\b{marker}\b", text) is None) == unit.hidden
        for value in fixture.values():
            assert value not in text
        assert "Rheumatology" not in text and "methotrexate" not in text


def test_r5_2_markdown_tables_and_paragraphs():
    doc = DocxAdapter().read(generate.docx_note().data, "job-1")
    result = DocumentResult("job-1", [], {u.unit_id: u.text.replace("Maria Gonzalez", "[PATIENT-ABC123]")
                                          for u in doc.units}, "PASS")
    text = MarkdownWriter().write(doc, result).decode("utf-8")
    assert "| Field | Value |\n| --- | --- |\n| DOB | DOB: 03/14/1961 |" in text
    assert "\n\nPatient: [PATIENT-ABC123]  MRN: 4482913\n\n" in text and text.endswith("\n")
    plain = TextWriter().write(doc, result).decode("utf-8")
    assert "Field\tValue\nDOB\tDOB: 03/14/1961" in plain and "|" not in plain


def test_r5_2_markdown_escapes_cell_separators():
    doc = CsvAdapter().read(b"a,b\nx|y,line one\nline two\n", "job-1")
    result = DocumentResult("job-1", [], {u.unit_id: u.text for u in doc.units}, "PASS")
    assert "| x\\|y | line one |" in MarkdownWriter().write(doc, result).decode("utf-8")


def test_r5_2_csv_export_keeps_rows_and_columns():
    doc = CsvAdapter().read(generate.csv_table().data, "job-1")
    result = marked(doc)
    rows = list(csv.reader(io.StringIO(CsvWriter().write(doc, result).decode("utf-8"), newline="")))
    assert len(rows) == 3 and all(len(row) == 9 for row in rows)
    assert rows[0][0] == "R0" and rows[2][8] == "R26"
    quoted = DocumentResult("job-1", [], {**result.redacted_units, "u000009": 'a, "b"\nc'}, "PASS")
    rows = list(csv.reader(io.StringIO(DocumentWriter().write(doc, quoted, "csv").decode("utf-8"), newline="")))
    assert rows[1][0] == 'a, "b"\nc' and len(rows) == 3


def test_r5_2_writers_fail_closed():
    doc = TxtAdapter().read(generate.txt_note().data, "job-1")
    result = marked(doc)
    with pytest.raises(ValueError):
        DocumentWriter().write(doc, result, "docx")
    with pytest.raises(ValueError):
        DocumentWriter().write(doc, result, "csv")                  # CSV export is for CSV files only
    with pytest.raises(ValueError):
        DocumentWriter().write(doc, DocumentResult("job-2", [], result.redacted_units, "PASS"), "md")
    del result.redacted_units[doc.units[1].unit_id]
    with pytest.raises(ValueError):                                 # never falls back to the original text
        DocumentWriter().write(doc, result, "md")
    assert DocumentWriter().write(TxtAdapter().read(b"", "job-3"), DocumentResult("job-3", [], {}, "PASS"), "txt") == b""


# -- R5.5 optional first line (contract 0.2.0) --------------------------------------------------------
HEADER = "Safe Harbor candidate, 2026-11-14, engine 1.1.0"


def test_r5_5_header_is_a_line_of_its_own_before_the_content():
    doc = TxtAdapter().read(b"Patient seen today.\n\nPlan: continue.", "job-h")
    result = marked(doc)
    md = DocumentWriter().write(doc, result, "md", header=HEADER).decode("utf-8")
    txt = DocumentWriter().write(doc, result, "txt", header=HEADER).decode("utf-8")
    assert md.splitlines()[0] == f"<!-- {HEADER} -->" and md.split("\n", 1)[1] == DocumentWriter().write(doc, result, "md").decode()
    assert txt.splitlines()[0] == HEADER and txt.split("\n", 1)[1] == DocumentWriter().write(doc, result, "txt").decode()


def test_r5_5_no_header_by_default_and_never_on_csv():
    fixture = generate.csv_table()
    doc = CsvAdapter().read(fixture.data, "job-c")
    plain = DocumentWriter().write(doc, marked(doc), "csv")
    assert not plain.decode("utf-8").startswith(("Safe Harbor", "<!--"))
    with pytest.raises(ValueError):
        DocumentWriter().write(doc, marked(doc), "csv", header=HEADER)


@pytest.mark.parametrize("bad", ["two\nlines", "close --> comment", ""])
def test_a_header_that_could_break_its_line_is_refused(bad):
    doc = TxtAdapter().read(b"Plan: continue.", "job-b")
    with pytest.raises(ValueError):
        DocumentWriter().write(doc, marked(doc), "md", header=bad)
