"""Page downloads: PDF and PNG files that keep the look of the pages (contract 0.3.0, D-32).
Each test reads the finished file back the way the download re-scan does, with OCR, and looks for
the seeded values. Synthetic data only; needs Tesseract."""

import io

import pytest
from PIL import Image

from contracts import CoveredArea, PageWriter
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import ImageAdapter, PageDownloadWriter, PdfAdapter, ocr, pages
from tests.fixtures.synthetic import generate
from tests.fixtures.synthetic.generate import PdfBuilder, text_picture, text_stream

pytestmark = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")
WRITER = PageDownloadWriter()


def checked(fixture, adapter=PdfAdapter()):
    doc = adapter.read(fixture.data, "job-p")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    return doc, result, engine


def visible(data: bytes, fmt: str) -> str:
    return WRITER.read_back(data, fmt).decode("utf-8")


def test_d32_the_page_writer_implements_the_contract():
    assert isinstance(WRITER, PageWriter) and WRITER.formats == ("pdf", "png", "jpg", "tiff")


def test_d32_a_pdf_download_shows_no_seeded_value_on_typed_or_scanned_pages():
    fixture = generate.pdf_scan()
    doc, result, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    text = visible(out, "pdf")
    assert "Rheumatology follow-up" in text and "Referral note" in text      # the rest of the pages stays
    assert not [v for v in fixture.values() if v.lower() in text.lower()]
    assert "[PHONE-" in text                                                 # the code shows where the phone was


def test_d32_d45_a_pdf_download_has_the_redacted_text_and_nothing_else():
    fixture = generate.pdf_scan()
    doc, result, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    redone = PdfAdapter().read(out, "job-r")
    written = {w for u in redone.units if u.locator.kind == "page_block" for w in u.text.split()}
    redacted = {w for text in result.redacted_units.values() for w in text.split()}
    assert written and written <= redacted                                        # its text is the redacted text
    png = WRITER.write(fixture.data, doc, result, [], "png") if len(doc.pages) == 1 else None
    assert png is None or b"tEXt" not in png
    for marker in (b"/Author", b"/Title", b"/Producer", b"/Annots", b"/AcroForm"):
        assert marker not in out
    assert b"D:2000" in out or b"/CreationDate" not in out                       # no real date


def test_d32_the_unread_part_of_a_picture_is_painted_over():
    words = text_picture(["Referred by Ottoline Varga"], width=1100, size=44)
    photo = Image.new("L", (1100, 300), 255)
    photo.paste(words, (0, 0))
    photo.paste(0, (700, 160, 1000, 290))                    # a dark block, like a photo: nothing to read
    pdf = PdfBuilder()
    pdf.page(text_stream(["Visit summary."]) + " q 330 0 0 90 72 560 cm /Im1 Do Q", image=pdf.picture(photo))
    data = pdf.build()
    doc = PdfAdapter().read(data, "job-p")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    unit = next(u for u in doc.units if u.locator.kind == "picture")
    start = unit.text.index("Ottoline Varga")
    result = engine.add_finding(doc, result, unit.unit_id, start, start + len("Ottoline Varga"), "PERSON")
    out = WRITER.write(data, doc, result, [], "pdf")
    page = pages.render_pdf_page(out, 1, 150).convert("L")
    # the dark block sat at 282-372 x 188-227 points (picture 330 x 90 at 72, 142 from the top)
    block = page.crop((int(300 * 150 / 72), int(200 * 150 / 72), int(350 * 150 / 72), int(220 * 150 / 72)))
    assert min(block.getdata()) > 200                       # painted white
    text = visible(out, "pdf")
    assert "Ottoline" not in text and "Varga" not in text and "Referred by" in text


def test_d32_an_area_the_reviewer_covered_is_painted_dark_and_an_item_kept_stays():
    fixture = generate.pdf_note()
    doc, result, engine = checked(fixture)
    phone = next(f for f in result.findings if f.category == "PHONE")
    area = CoveredArea("a1", 1, (60.0, 60.0, 400.0, 90.0))          # over "Rheumatology follow-up"
    out = WRITER.write(fixture.data, doc, result, [area], "pdf")
    page = pages.render_pdf_page(out, 1, 150).convert("L")
    covered = page.crop((int(80 * 150 / 72), int(65 * 150 / 72), int(380 * 150 / 72), int(85 * 150 / 72)))
    assert max(covered.getdata()) < 120
    assert "Rheumatology" not in visible(out, "pdf")
    assert phone.status == "auto"


def test_d32_a_picture_file_download_is_a_png_with_nothing_but_pixels():
    fixture = generate.jpg_photo_of_note()
    doc, result, _ = checked(fixture, ImageAdapter())
    out = WRITER.write(fixture.data, doc, result, [], "png")
    picture = Image.open(io.BytesIO(out))
    assert picture.format == "PNG" and not {k for k in picture.info if k not in ("dpi",)}
    text = visible(out, "png")
    assert "Referral note" in text and not [v for v in fixture.values() if v.lower() in text.lower()]


def test_d32_page_previews_show_the_original_or_the_version_to_share():
    fixture = generate.pdf_scan()
    doc, result, _ = checked(fixture)
    original = WRITER.page_image(fixture.data, doc, result, [], 2, shared=False)
    shared = WRITER.page_image(fixture.data, doc, result, [], 2, shared=True)
    assert "Harriet" in ocr.read_back(Image.open(io.BytesIO(original)))
    assert "Harriet" not in ocr.read_back(Image.open(io.BytesIO(shared)))
    with pytest.raises(ValueError):
        WRITER.page_image(fixture.data, doc, result, [], 9, shared=True)


def test_d32_item_boxes_place_every_item_on_its_page():
    fixture = generate.pdf_scan()
    doc, result, _ = checked(fixture)
    boxes = WRITER.item_boxes(doc, result)
    on_page = {f.finding_id for f in result.findings
               if next(u for u in doc.units if u.unit_id == f.unit_id).locator.kind in ("page_block", "picture")}
    assert {b[0] for b in boxes} == on_page and {b[1] for b in boxes} == {1, 2}


def test_d32_the_read_back_refuses_without_text_recognition(monkeypatch):
    fixture = generate.pdf_scan()
    doc, result, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    monkeypatch.setattr(ocr, "available", lambda: False)
    with pytest.raises(ocr.OcrUnavailable):
        WRITER.read_back(out, "pdf")


def test_d32_codes_misread_by_ocr_are_read_as_codes():
    from documents.page_writer import _CODE, _CONFUSED

    text = "Patient: |patient-7k3q9o} MRN: (MRN-AB12IL]"
    fixed = _CODE.sub(lambda m: f"[{m.group(1).upper()}-{m.group(2).upper().translate(_CONFUSED)}]", text)
    assert fixed == "Patient: [PATIENT-7K3Q90] MRN: [MRN-AB1211]"


def test_d32_replacements_misread_a_little_are_put_back_and_missed_values_are_not():
    from documents.page_writer import _restore_labels

    labels = ["[MRN-V2ADQM]", "[PATIENT-YZMAFR]", "[PHONE-K921BT]", "[ID-4F8RSZ]", "[PATIENT-TVRNHN]"]
    read = ("Patient: (patient-yzmarri MRN: Imen-v2apom)\nPhone: [PHONE-K92lBT]\n"
            "Ref ZQ-77310, MRN 48213977, ID-9KXW7P, Harriet Quill-Ostrander, 1961-03-14")
    fixed = _restore_labels(read, labels)
    assert "[PATIENT-YZMAFR]" in fixed and "MRN: [MRN-V2ADQM]" in fixed and "[PHONE-K921BT]" in fixed
    assert _restore_labels("Seen (Pa tien t-TvRNHnN) today", labels) == "Seen [PATIENT-TVRNHN] today"
    # Values that are not one of the drawn replacements are left as read, for the re-scan to see.
    for value in ("ZQ-77310", "48213977", "ID-9KXW7P", "Harriet Quill-Ostrander", "1961-03-14"):
        assert value in fixed
    assert _restore_labels(read, []) == read
