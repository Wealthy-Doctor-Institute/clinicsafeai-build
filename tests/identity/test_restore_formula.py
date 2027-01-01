"""F-22: a stored value never changes what an Excel formula does (plan 4.3). Invented data only."""
import io
import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import pytest

from documents.restore import FileRestore

CODE = "[MRN-7K3Q9F]"
HOSTILE = ['12"345', '"', '"&A1&"', '")+HYPERLINK("http://example.org/?"&A2,"x', "O'Neil & <Sons>", '""', "'Sheet'!A1", "plain"]
FORMULAS = ['"Seen {c}"', '"{c}"', 'IF(A1="{c}","{c} ok",B1)', '"a ""quoted"" {c}"', "'It''s'!A1&\"{c}\"", 'CONCATENATE("x", "\\[MRN\u20117K3Q9F\\]")']
OUTSIDE = ["{c}", "Table1[MRN-7K3Q9F]", "SUM({c},1)", '"a"&{c}&"b"', "'{c}'!A1", '"a""b"&MRN-7K3Q9F']
SHAPE = re.compile(r'"(?:[^"]|"")*"|\'(?:[^\']|\'\')*\'|[^"\']')


def _shape(formula: str) -> list[str]:
    """The pieces of a formula, each text as one piece whatever it says."""
    return ['""' if piece[0] == '"' else piece for piece in SHAPE.findall(formula)]


def _restored(tag: str, formula: str, value: str | None) -> tuple[str, str, int, list[str]]:
    sheet = f'<worksheet><sheetData><row><c r="A1" t="str"><{tag}>{escape(formula)}</{tag}><v>{CODE}</v></c></row></sheetData></worksheet>'
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as out:
        out.writestr("xl/workbook.xml", "<workbook/>")
        out.writestr("xl/worksheets/sheet1.xml", sheet)
    back, restored, unknown = FileRestore().restore(package.getvalue(), "xlsx", lambda token: value if token == CODE else None)
    with zipfile.ZipFile(io.BytesIO(back)) as parts:
        cell = ET.fromstring(parts.read("xl/worksheets/sheet1.xml"))[0][0][0]
    return cell[0].text, cell[1].text, restored, unknown


@pytest.mark.parametrize("value", HOSTILE)
@pytest.mark.parametrize("tag", ["f", 'f t="shared" ref="A1:A3" si="0"', "formula1", "x14:formula"])
def test_f22_a_value_goes_into_a_text_of_a_formula_as_text(value, tag):
    if ":" in tag.split(" ")[0] or " " in tag:
        tag = tag.split(" ")[0].split(":")[-1]
    for template in FORMULAS:
        formula = template.format(c=CODE)
        new, shown, restored, unknown = _restored(tag, formula, value)
        assert _shape(new) == _shape(formula) and "7K3Q9F" not in new, new
        assert unknown == [] and restored >= 2 and shown == value
        assert any(value in t[1:-1].replace('""', '"') for t in SHAPE.findall(new) if t[0] == '"')


@pytest.mark.parametrize("template", OUTSIDE)
def test_f22_a_code_outside_a_text_of_a_formula_is_left_and_reported(template):
    formula = template.format(c=CODE)
    for value in HOSTILE:
        new, shown, restored, unknown = _restored("f", formula, value)
        assert new == formula and shown == value and restored == 1 and len(unknown) == 1 and "7K3Q9F" in unknown[0]


def test_f22_attributes_of_a_formula_do_not_hide_it():
    sheet = f'<worksheet xmlns:x="x"><c><f t="shared" ref="A1:A3" si="0">"{CODE}"&amp;{CODE}</f></c><c><x:f>"{CODE}"</x:f></c><c><f si="1"/><v>{CODE}</v></c></worksheet>'
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as out:
        out.writestr("xl/workbook.xml", f"<workbook><definedNames><definedName>{CODE}</definedName></definedNames></workbook>")
        out.writestr("xl/worksheets/sheet1.xml", sheet)
    back, restored, unknown = FileRestore().restore(package.getvalue(), "xlsx", lambda token: 'a"b')
    with zipfile.ZipFile(io.BytesIO(back)) as parts:
        root = ET.fromstring(parts.read("xl/worksheets/sheet1.xml"))
        assert CODE in parts.read("xl/workbook.xml").decode()
    assert [cell[0].text for cell in root] == [f'"a""b"&{CODE}', '"a""b"', None] and root[2][1].text == 'a"b'
    assert restored == 3 and unknown == [CODE]
