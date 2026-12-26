"""Text turned on a PDF page (R3.5, R5.4): a page shown turned (/Rotate) over level text, a block of
text turned by its own matrix on a level page, text upside down. Read one character per line, a
name in it was not found and a text download carried it (found 2026-12-09 while testing D-45).
Turned text is now read in lines along its own direction. Synthetic data only."""

import re
import sys

import pytest

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import DocumentWriter, PageDownloadWriter, PdfAdapter, ocr
from tests.fixtures.synthetic.generate import PdfBuilder, _pdf_string, text_stream

NAME, MRN = "Maria Gonzalez", "4482913"
LINE = f"Patient: {NAME}  MRN: {MRN}"
SECOND = "Phone: (419) 555-0182"


def rotated_page() -> bytes:
    pdf = PdfBuilder()
    pdf.page(text_stream(["Rheumatology follow-up", "", LINE, SECOND]))
    return pdf.build().replace(b"/MediaBox [0 0 612 792]", b"/MediaBox [0 0 612 792] /Rotate 90")


def turned_block(matrix: str) -> bytes:
    """A level page with two lines of text turned by `matrix` (a b c d e f)."""
    turned = (f"q {matrix} cm BT /F1 11 Tf 0 0 Td {_pdf_string(LINE)} Tj 0 -14 Td {_pdf_string(SECOND)} Tj ET Q")
    pdf = PdfBuilder()
    pdf.page(text_stream(["Rheumatology follow-up", "", "Assessment: stable."]) + " " + turned)
    return pdf.build()


CASES = {
    "page turned a quarter": rotated_page,
    "block turned up": lambda: turned_block("0 1 -1 0 500 120"),          # reads bottom to top
    "block turned down": lambda: turned_block("0 -1 1 0 100 700"),        # reads top to bottom
    "block upside down": lambda: turned_block("-1 0 0 -1 500 300"),
}


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


@pytest.mark.parametrize("case", list(CASES))
def test_r3_5_turned_text_is_read_in_lines(case):
    doc = PdfAdapter().read(CASES[case](), "job-t")
    text = "\n".join(flat(u.text) for u in doc.units if u.locator.kind == "page_block")
    assert flat(LINE) in text and SECOND in text, text
    for unit in doc.units:
        assert len(unit.char_boxes) in (0, len(unit.text))
        assert all(box is not None for ch, box in zip(unit.text, unit.char_boxes) if not ch.isspace())


@pytest.mark.parametrize("case", list(CASES))
def test_r5_4_a_name_in_turned_text_is_replaced_in_every_download(case):
    data = CASES[case]()
    doc = PdfAdapter().read(data, "job-t")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    shared = DocumentWriter().write(doc, result, "txt").decode("utf-8")
    assert NAME not in flat(shared) and MRN not in shared and "555-0182" not in shared
    if ocr.available():
        writer = PageDownloadWriter()
        out = writer.write(data, doc, result, [], "pdf")
        labels = [f.replacement for f in result.findings if f.replacement and f.status != "kept_by_user"]
        read = writer.read_back(out, "pdf", labels)                       # as the download re-scan reads it
        assert "Gonzalez" not in read.decode("utf-8") and MRN not in read.decode("utf-8")
        found = engine.rescan_export(read, result)
        if found and sys.platform != "linux" and case == "block upside down" and all(f.review_reason == "verifier" for f in found):
            # macOS build machine, 2026-12-12: Homebrew's Tesseract reads the upside-down block's page with a
            # word the final check takes for a user name, so that PDF download is stopped (fails closed).
            pytest.xfail(f"Tesseract on {sys.platform} reads the upside-down block differently: {[f.category for f in found]}")
        assert found == []


def upright_on_a_turned_page() -> bytes:
    """A page shown turned a quarter (/Rotate 90) whose text is drawn turned back, so it reads level
    as shown: how a landscape page is often made."""
    lines = ["Rheumatology follow-up", LINE, SECOND, "Assessment: stable."]
    rows = " ".join(f"{_pdf_string(line)} Tj 0 -18 Td" for line in lines)
    pdf = PdfBuilder()
    pdf.page(f"q 0 1 -1 0 0 0 cm BT /F1 11 Tf 72 -100 Td {rows} ET Q")
    return pdf.build().replace(b"/MediaBox [0 0 612 792]", b"/MediaBox [0 0 612 792] /Rotate 90")


@pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")
def test_d45_a_page_shown_turned_is_written_as_real_text_as_it_is_shown():
    from documents.pdf_layout import text_layer, write_pdf_layout

    data = upright_on_a_turned_page()
    doc = PdfAdapter().read(data, "job-u")
    assert (doc.pages[0].width, doc.pages[0].height) == (792.0, 612.0)
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    out = write_pdf_layout(data, doc, result, [])                       # no fall-back to pictures
    layer = text_layer(out)[0]
    assert "Rheumatology follow-up" in layer and NAME not in layer and MRN not in layer
    again = PdfAdapter().read(out, "job-v")
    assert (again.pages[0].width, again.pages[0].height) == (792.0, 612.0)
    first = next(u for u in doc.units if u.text.startswith("Rheumatology"))
    moved = next(u for u in again.units if u.text.startswith("Rheumatology"))
    assert abs(first.char_boxes[0][0] - moved.char_boxes[0][0]) <= 1.5
    assert abs(first.char_boxes[0][3] - moved.char_boxes[0][3]) <= 1.5
