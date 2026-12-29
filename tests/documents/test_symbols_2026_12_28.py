"""Signs written through a picture font (R3.3, R3.4, D-45): µ, ≥, an arrow or a ticked box from "Insert, Symbol" was
left out of a Word file without a word, so "5 µg" was shared as "5 g"; Excel's "µg" in Symbol was read "mg".
Synthetic data only."""
import io
import zipfile

import openpyxl
import pytest
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont

from contracts import DocumentResult
from documents import DocxAdapter, XlsxAdapter
from documents._symbols import SYMBOL
from documents.export import DocumentWriter

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
FONT = '<w:rPr><w:rFonts w:ascii="{0}" w:hAnsi="{0}"/></w:rPr>'


def word(runs: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body><w:p>{runs}</w:p></w:body></w:document>')
    return out.getvalue()


@pytest.mark.parametrize("sign, text", [
    ('<w:sym w:font="Symbol" w:char="F06D"/>', "5 µg"), ('<w:sym w:font="Symbol" w:char="F0B3"/>', "5 ≥g"),
    ('<w:sym w:font="Wingdings" w:char="F0E0"/>', "5 →g"), ('<w:sym w:font="Wingdings" w:char="F0FE"/>', "5 ☑g"),
    ('<w:sym w:font="Arial" w:char="00B5"/>', "5 µg"), ('<w:sym w:font="Odd Pictures" w:char="F041"/>', "5 \ufffdg"),
    ('</w:r><w:r>' + FONT.format("Symbol") + '<w:t>\uf06d</w:t></w:r><w:r>', "5 µg"),
    ('</w:r><w:r>' + FONT.format("Symbol") + '<w:t>m</w:t></w:r><w:r>', "5 µg"),
])
def test_r3_4_a_sign_in_a_word_file_is_read_and_written(sign, text):
    data = word(f'<w:r><w:t xml:space="preserve">5 </w:t>{sign}<w:t>g</w:t></w:r>')
    doc = DocxAdapter().read(data, "j")
    assert [u.text for u in doc.units] == [text]
    out = DocumentWriter().write(doc, DocumentResult("j", [], {u.unit_id: u.text for u in doc.units}, "PASS"), "docx", source=data)
    assert [u.text for u in DocxAdapter().read(out, "j").units if not u.hidden] == [text]
    assert b'"Symbol"' not in zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml")       # there "µ" would show as "∝"


def test_r3_3_a_sign_in_an_excel_cell_is_read():
    book = openpyxl.Workbook()
    book.active["A1"] = CellRichText("Folic acid 400 ", TextBlock(InlineFont(rFont="Symbol"), "m"), "g daily")
    out = io.BytesIO()
    book.save(out)
    assert "Folic acid 400 µg daily" in [u.text for u in XlsxAdapter().read(out.getvalue(), "j").units]


def test_the_signs_of_the_symbol_font_that_charts_use():
    # Checked once against the font's own table (Adobe Symbol): places as Word stores them.
    places = {0x61: "α", 0x62: "β", 0x67: "γ", 0x6D: "µ", 0x44: "Δ", 0xA3: "≤", 0xAB: "↔", 0xAD: "↑", 0xAE: "→", 0xAF: "↓",
              0xB0: "°", 0xB1: "±", 0xB3: "≥", 0xB4: "×", 0xB7: "•", 0xB9: "≠", 0xBB: "≈", 0xC6: "∅", 0xD0: "∠", 0xDE: "⇒", 0xE0: "◊"}
    assert {code: SYMBOL[code] for code in places} == places
