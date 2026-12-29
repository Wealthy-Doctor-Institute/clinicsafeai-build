"""A workbook with a note on a cell (R3.3, R3.7): Excel, LibreOffice and openpyxl all keep the note's box in a .vml part
beside its text. That part was unknown, so every workbook with a note was refused. Synthetic data only."""
import io
import zipfile

import openpyxl
import pytest
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment

from documents import XlsxAdapter
from documents.inventory import CHARTS_NOT_INCLUDED, RESULTS_NOT_SAVED


def with_note() -> bytes:
    book = openpyxl.Workbook()
    book.active.append(["Patient name", "CRP"])
    book.active.append(["Marisol Etxeberria", 22])
    book.active["B2"].comment = Comment("Daughter Iker called from 419-555-0133", "Lena Hart")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def again(data: bytes, change) -> bytes:
    """The package with one part changed: `change(name, raw)` gives (name, raw)."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            new.writestr(*change(name, old.read(name)))
    return out.getvalue()


def hidden(doc) -> str:
    return "\n".join(u.text for u in doc.units if u.hidden)


def test_r3_7_a_workbook_with_a_note_is_read_and_the_note_is_hidden_content():
    data = with_note()
    assert any(n.endswith(".vml") for n in zipfile.ZipFile(io.BytesIO(data)).namelist())
    doc = XlsxAdapter().read(data, "j")
    assert doc.unsupported == [] and "419-555-0133" in hidden(doc) and "Lena Hart" in hidden(doc)


@pytest.mark.parametrize("closed", ["<br/>", "<br>"])           # Excel writes a line break unclosed there
def test_r3_6_words_in_the_box_of_a_note_or_a_button_are_hidden_content(closed):
    def change(name, raw):
        if name.endswith(".vml"):
            raw = raw.replace(b"</xml>", f'''<v:shape id="s2" alt="Scan of Ana Ruiz"><v:textbox><div>Call Bo Li{closed}today</div>
              </v:textbox><x:ClientData ObjectType="Button"><x:MoveWithCells/><x:Anchor>2, 15, 0, 2</x:Anchor><x:AutoFill>False</x:AutoFill>
              </x:ClientData></v:shape></xml>'''.encode())
        return name, raw
    doc = XlsxAdapter().read(again(with_note(), change), "j")
    assert doc.unsupported == [] and "Bo Li" in hidden(doc) and "Ana Ruiz" in hidden(doc)
    assert not {"False", "2, 15, 0, 2", "1"} & set(hidden(doc).split("\n"))


@pytest.mark.parametrize("suffix", ["jpeg", "png", "wmf", "emf"])
def test_r3_7_the_small_picture_of_a_file_is_no_reason_to_refuse_it(suffix):
    out = io.BytesIO(with_note())
    with zipfile.ZipFile(out, "a") as z:
        z.writestr(f"docProps/thumbnail.{suffix}", b"\x01")
    assert XlsxAdapter().read(out.getvalue(), "j").unsupported == []


def test_r3_3_a_formula_without_a_saved_result_is_said():
    book = openpyxl.Workbook()
    book.active.append(["CRP", "Doubled"])
    book.active.append([22, "=A2*2"])
    out = io.BytesIO()
    book.save(out)
    assert XlsxAdapter().read(out.getvalue(), "j").warnings == [RESULTS_NOT_SAVED]
    assert XlsxAdapter().read(with_note(), "j").warnings == []


def with_chart(kind: str) -> bytes:
    book = openpyxl.Workbook()
    for row in (["Month", "CRP"], ["January", 22], ["April", 14]):
        book.active.append(row)
    chart = BarChart()
    chart.title = "CRP of Marisol Etxeberria"
    chart.add_data(Reference(book.active, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    if kind == "sheet":
        book.create_chartsheet("Trend").add_chart(chart)
    else:
        book.active.add_chart(chart, "D2")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.mark.parametrize("kind", ["cell", "sheet"])
def test_d45_charts_left_out_of_the_download_are_said_and_their_words_are_hidden_content(kind):
    doc = XlsxAdapter().read(with_chart(kind), "j")
    assert doc.warnings == [CHARTS_NOT_INCLUDED] and doc.unsupported == [] and "Marisol Etxeberria" in hidden(doc)
    assert "Hidden content" in CHARTS_NOT_INCLUDED                     # the name of that part of the review screen
