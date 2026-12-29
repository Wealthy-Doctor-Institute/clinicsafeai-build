"""The PDF download as real text on the page's look (contract 0.7.0, decision D-45).

Each page of a PDF download is a picture of the source page with all of its text removed, with the
redacted text written on it as real text: the words where they were, each replacement in the
place of what it replaces. The file's text layer is the redacted text and nothing else, so the
download re-scan (R5.4) and Restore names read it exactly. Synthetic data only; needs Tesseract.
"""

import ctypes
import re

import pypdfium2 as pdfium
import pypdfium2.raw as raw
import pytest
from contracts import TOKEN_PATTERN, CoveredArea
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import FileRestore, ImageAdapter, PageDownloadWriter, PdfAdapter, ocr
from documents.pdf_layout import LayoutError, standard_font, text_layer, write_pdf_layout
from tests.fixtures.synthetic import generate
from tests.fixtures.synthetic.generate import PdfBuilder, text_stream

pytestmark = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")
WRITER = PageDownloadWriter()


def checked(fixture, adapter=None):
    vault = InMemoryTokenVault()
    doc = (adapter or PdfAdapter()).read(fixture.data, "job-l")
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    return doc, result, engine, vault


def shown(doc, result) -> list[str]:
    """The replacements a page download writes: applied, on a page, not kept."""
    on_page = {u.unit_id for u in doc.units if u.locator.kind in ("page_block", "picture") and u.char_boxes}
    return [f.replacement for f in result.findings
            if f.unit_id in on_page and f.replacement and f.status != "kept_by_user"]


def layer(data: bytes) -> str:
    return "\n".join(text_layer(data))


def visible_values(fixture, text: str) -> list[str]:
    return [v for v in fixture.values() if v.lower() in text.lower()]


def text_objects(data: bytes) -> list[tuple[str, int]]:
    """(base font name, render mode) of every text object."""
    out = []
    pdf = pdfium.PdfDocument(data)
    for page in pdf:
        for obj in page.get_objects(filter=(raw.FPDF_PAGEOBJ_TEXT,), max_depth=4):
            font = raw.FPDFTextObj_GetFont(obj.raw)
            size = raw.FPDFFont_GetBaseFontName(font, None, 0)
            buffer = ctypes.create_string_buffer(size)
            raw.FPDFFont_GetBaseFontName(font, buffer, size)
            out.append((buffer.value.decode("ascii", "replace"), raw.FPDFTextObj_GetTextRenderMode(obj.raw)))
    pdf.close()
    return out


def test_d45_a_typed_pdf_downloads_as_real_text_with_every_code_exact():
    fixture = generate.pdf_note()
    doc, result, engine, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    text = layer(out)
    assert "Rheumatology follow-up" in text and "methotrexate 15 mg weekly" in text
    codes = shown(doc, result)
    assert codes and all(code in text for code in codes)                  # every code is exact text
    assert not visible_values(fixture, text)
    assert engine.rescan_export(WRITER.read_back(out, "pdf"), result) == []


def test_d45_the_download_carries_nothing_from_the_source_but_its_look():
    fixture = generate.pdf_note()
    doc, result, _, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    for marker in (b"/Author", b"/Title", b"/Annots", b"/AcroForm", b"/Outlines", b"/Metadata", b"/URI",
                   b"/FontFile", b"/EmbeddedFiles", b"/JavaScript", b"Synthetic"):
        assert marker not in out
    fonts = {name for name, _ in text_objects(out)}
    assert fonts and fonts <= {"Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique",
                               "Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic",
                               "Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique"}
    assert "5519027" not in layer(out) and layer(out).count("[MRN-") == 2        # what was typed into the form is there (D-65)


def test_d45_words_stay_where_they_were_on_the_page():
    fixture = generate.pdf_note()
    doc, result, _, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    again = PdfAdapter().read(out, "job-a")
    first = next(u for u in doc.units if u.locator.kind == "page_block")
    moved = next(u for u in again.units if u.locator.kind == "page_block" and u.locator.page == first.locator.page)
    assert moved.text.startswith("Rheumatology follow-up")
    for a, b in zip(first.char_boxes[:12], moved.char_boxes[:12]):
        if a and b:
            assert abs(a[0] - b[0]) <= 1.5 and abs(a[3] - b[3]) <= 1.5
    assert [p.width for p in again.pages] == [p.width for p in doc.pages]


def test_d45_a_scanned_page_gets_an_invisible_text_layer_and_visible_codes():
    fixture = generate.pdf_scan()
    doc, result, engine, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    pages_text = text_layer(out)
    assert "Referral" in pages_text[1] and "therapy" in pages_text[1]
    assert not visible_values(fixture, layer(out))
    assert any(code in pages_text[1] for code in shown(doc, result))
    modes = [mode for _, mode in text_objects(out)]
    assert raw.FPDF_TEXTRENDERMODE_INVISIBLE in modes                    # words read from the scan
    read = WRITER.read_back(out, "pdf")
    assert not visible_values(fixture, read.decode("utf-8"))
    assert engine.rescan_export(read, result) == []


def test_d45_a_scan_with_its_own_text_layer_keeps_the_scan_and_lays_the_text_invisibly():
    fixture = generate.pdf_scan_with_text_layer()
    doc, result, engine, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    assert not visible_values(fixture, layer(out))
    kept = [(name, mode) for name, mode in text_objects(out)]
    assert kept and any(mode == raw.FPDF_TEXTRENDERMODE_INVISIBLE for _, mode in kept)
    picture = pdfium.PdfDocument(out)[0].render(scale=150 / 72).to_pil().convert("L")
    assert not visible_values(fixture, ocr.read_back(picture))
    assert "Rheumatology" in ocr.read_back(picture)                       # the scan itself is still there


def test_d45_text_under_an_area_the_reviewer_covered_is_not_written():
    fixture = generate.pdf_note()
    doc, result, _, _ = checked(fixture)
    unit = next(u for u in doc.units if u.locator.kind == "page_block" and "Assessment" in u.text)
    boxes = [b for b in unit.char_boxes if b]
    area = CoveredArea(area_id="a1", page=unit.locator.page,
                       bbox=(min(b[0] for b in boxes) - 1, min(b[1] for b in boxes) - 1,
                             max(b[2] for b in boxes) + 1, max(b[3] for b in boxes) + 1))
    out = WRITER.write(fixture.data, doc, result, [area], "pdf")
    assert "methotrexate" not in layer(out) and "Rheumatology" in layer(out)
    picture = pdfium.PdfDocument(out)[0].render(scale=1).to_pil().convert("L")
    x, y = int((area.bbox[0] + area.bbox[2]) / 2), int((area.bbox[1] + area.bbox[3]) / 2)
    assert picture.getpixel((x, y)) < 100                                 # painted dark


def test_d45_names_are_restored_from_the_text_layer():
    fixture = generate.pdf_scan()
    doc, result, _, vault = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")

    def lookup(token):
        text, count, _ = vault.restore(token)
        return text if count == 1 else None

    restored_file, restored, unknown = FileRestore().restore(out, "pdf", lookup)
    codes = set(re.findall(TOKEN_PATTERN, layer(out)))
    assert codes and restored == len(re.findall(TOKEN_PATTERN, layer(out))) and unknown == []
    text = layer(restored_file)
    assert "Maria Gonzalez" in text and "Harriet Vance" in text
    assert not re.search(TOKEN_PATTERN, text)


def test_d45_a_page_the_built_in_fonts_cannot_show_falls_back_to_pictures():
    pdf = PdfBuilder()
    pdf.page(text_stream(["Rheumatology follow-up in Zagreb", "", "Assessment: stable."]))
    data = pdf.build().replace(b"/Encoding /WinAnsiEncoding",                  # every g drawn as a g with a breve
                               b"/Encoding << /BaseEncoding /WinAnsiEncoding /Differences [103 /gbreve] >>")
    fixture = generate.Fixture("symbol.pdf", data, [])
    doc, result, _, _ = checked(fixture)
    with pytest.raises(LayoutError):
        write_pdf_layout(data, doc, result, [])
    out = WRITER.write(data, doc, result, [], "pdf")                   # the picture download (D-32)
    assert layer(out).strip() == "" and len(text_layer(out)) == 1


def test_d45_a_picture_file_downloads_as_pdf_with_a_text_layer():
    fixture = generate.png_scan()
    doc, result, engine, _ = checked(fixture, ImageAdapter())
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    text = layer(out)
    assert "Referral" in text and not visible_values(fixture, text)
    assert any(code in text for code in shown(doc, result))
    assert engine.rescan_export(WRITER.read_back(out, "pdf"), result) == []


@pytest.mark.parametrize("name, expected", [
    ("ABCDEF+Calibri-Bold", "Helvetica-Bold"), ("Times-Roman", "Times-Roman"), ("TimesNewRomanPS-ItalicMT", "Times-Italic"),
    ("CourierNewPSMT", "Courier"), ("ArialMT", "Helvetica"), ("Georgia-BoldItalic", "Times-BoldItalic"),
    ("SourceSansPro-Semibold", "Helvetica-Bold"), ("Consolas", "Courier"), ("", "Helvetica"),
])
def test_d45_each_font_is_drawn_in_the_closest_built_in_font(name, expected):
    assert standard_font(name) == expected


def test_r5_4_the_final_check_reads_only_what_the_intake_read_with_ocr(monkeypatch):
    """Installer build of 2026-12-12: Tesseract 5.5 (Windows, macOS) read rules and borders on the page
    drawn without its text as words, and the final check stopped every PDF download. On an upright typed
    page only the areas the intake read with OCR are read again; a page not named is still read whole."""
    from documents.page_writer import ocr_areas
    fixture = generate.pdf_note()
    doc, result, engine, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    areas = ocr_areas(fixture.data, doc)
    assert set(areas) == {p.number for p in doc.pages}
    real = ocr.read_back
    noise = "jdoe@example.com"                           # what a misread border could look like

    def tesseract_55(picture):
        whole = picture.width > 1500                      # the whole page at 300 dpi
        return (real(picture) + "\n" + noise) if whole else real(picture)

    monkeypatch.setattr(ocr, "read_back", tesseract_55)
    assert noise not in WRITER.read_back(out, "pdf", shown(doc, result), areas).decode()
    assert engine.rescan_export(WRITER.read_back(out, "pdf", shown(doc, result), areas), result) == []
    assert noise in WRITER.read_back(out, "pdf", shown(doc, result)).decode()   # not named: read whole


def test_r5_4_a_painted_over_picture_is_not_read_again(monkeypatch):
    """Installer build of 2026-12-13 (macOS): the note's unreadable picture is painted over in the
    download, and Tesseract 5.5 stopped with an error on that blank area, so the final check could not
    finish. An area of one colour holds no text; it is not read. Another failure still stops the check."""
    from documents.page_writer import ocr_areas
    fixture = generate.pdf_note()
    doc, result, engine, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    areas = ocr_areas(fixture.data, doc)
    real = ocr.read_back

    def tesseract_55(picture):
        low, high = picture.convert("L").getextrema()
        if low == high:
            raise ocr.OcrUnavailable("tesseract_failed")  # what 5.5 does on a blank picture
        return real(picture)

    monkeypatch.setattr(ocr, "read_back", tesseract_55)
    assert engine.rescan_export(WRITER.read_back(out, "pdf", shown(doc, result), areas), result) == []

    def broken(picture):
        raise ocr.OcrUnavailable("tesseract_failed")

    monkeypatch.setattr(ocr, "read_back", broken)
    with pytest.raises(ocr.OcrUnavailable):            # fail closed on a page that has pixels to read
        WRITER.read_back(out, "pdf", shown(doc, result), {1: [(0.0, 0.0, 600.0, 800.0)]})


def test_r5_4_a_small_area_tesseract_refuses_is_read_on_a_margin(monkeypatch):
    """Tesseract refuses a very small picture; read on a white margin it reads it."""
    from PIL import Image, ImageDraw
    from documents.page_writer import _read_area
    small = Image.new("RGB", (30, 12), "white")
    ImageDraw.Draw(small).rectangle((4, 4, 20, 8), fill="black")
    seen = []

    def picky(picture):
        seen.append(picture.size)
        if picture.width < 40:
            raise ocr.OcrUnavailable("tesseract_failed")
        return ""

    monkeypatch.setattr(ocr, "read_back", picky)
    assert _read_area(small) == "" and seen[0] == (30, 12) and min(seen[1]) >= 40
