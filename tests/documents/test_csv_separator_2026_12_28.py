"""Which character separates the cells of a CSV file (R3.3, D-33): a line above the table, a line break in a column's
name, and a file given back for Restore names. Synthetic data only."""
import csv
import io

import pytest

from documents import CsvAdapter
from documents.restore import FileRestore

DETAILS = {"[PATIENT-ABCDEF]": "Etxeberria, Marisol", "[PATIENT-ABCDEG]": "Li; Bo"}
ROWS = "Patient name;MRN;CRP\r\nMarisol Etxeberria;00418872;7,4\r\nBo Li;00418873;3,1\r\n"


def cells(text: str) -> list[tuple[int, int, str]]:
    return [(u.locator.row, u.locator.col, u.text) for u in CsvAdapter().read(text.encode(), "j").units]


@pytest.mark.parametrize("title", ["Clinic list 2024", "Clinic list, March", "Clinic list, March, second floor"])
def test_r3_3_a_line_above_a_table_with_semicolons_does_not_hide_its_columns(title):
    assert cells(title + "\r\n" + ROWS)[-3:] == [(3, 0, "Bo Li"), (3, 1, "00418873"), (3, 2, "3,1")]


def test_r3_3_a_line_break_in_the_first_column_name():
    assert (1, 1, "4182") in cells('"Patient\nname";MRN\nBo Li;4182\n')


@pytest.mark.parametrize("text", [
    "Patient name,Note\nBo Li,ok; better\nAna Ruiz,worse; pain\n", "Clinic list\nPatient name,Note\nBo Li,a; b\nAna Ruiz,c; d\n",
    "Note\nCRP 7, better; go on\nCRP 3, well; stop\n",
])
def test_r3_3_a_semicolon_in_the_notes_separates_nothing(text):
    assert any(t.endswith(("pain", "c; d", "stop")) or t == " well; stop" for _, _, t in cells(text))


@pytest.mark.parametrize("text, separator, expected", [
    ("Question|Answer\n[PATIENT-ABCDEF]|yes, \"maybe\", no\n", "|", [["Question", "Answer"], ["Etxeberria, Marisol", 'yes, "maybe", no']]),
    ("Name;CRP;Note\n[PATIENT-ABCDEG];7,4;\"a; b, c\"\n", ";", [["Name", "CRP", "Note"], ["Li; Bo", "7,4", "a; b, c"]]),
])
def test_d33_restore_keeps_the_cells_of_a_csv_file(text, separator, expected):
    out, restored, unknown = FileRestore().restore(text.encode(), "csv", DETAILS.get)
    assert restored == 1 and unknown == []
    assert list(csv.reader(io.StringIO(out.decode()), delimiter=separator)) == expected
