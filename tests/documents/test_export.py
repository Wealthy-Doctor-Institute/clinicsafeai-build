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
    for number, extension in ((0, "md"), (10000, "md"), (1, "docx"), (1, "../x"), (True, "md"), ("1", "md")):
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
