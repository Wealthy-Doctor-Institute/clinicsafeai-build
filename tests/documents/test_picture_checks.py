"""Faces, barcodes and QR codes in pictures (contract 0.9.0, D-47): found, named in a warning,
painted over in page downloads whatever was read in them; a code's content is a hidden unit the
checks see and no download carries. Synthetic pictures only: the face is drawn with shapes."""

import io

import pytest
from PIL import Image

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import ImageAdapter, PageDownloadWriter, PdfAdapter, ocr, picture_checks
from documents.pdf_layout import text_layer
from tests.fixtures.synthetic.generate import (
    PdfBuilder, barcode_picture, drawn_face, qr_picture, text_picture, text_stream,
)

pytestmark = pytest.mark.skipif(not (ocr.available() and picture_checks.available()),
                                reason="Tesseract or OpenCV is not installed")


def png(picture) -> bytes:
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue()


def badge() -> Image.Image:
    """A staff badge: a face, a name label and a QR code holding a record number, side by side."""
    face, qr = drawn_face(200), qr_picture("MRN: 4482913")
    label = text_picture(["Badge for Ottoline Varga"], width=900, size=40)
    picture = Image.new("L", (face.width + qr.width + 60, max(face.height, qr.height) + label.height + 40), 255)
    picture.paste(face, (0, 0))
    picture.paste(qr, (face.width + 60, 0))
    picture.paste(label, (0, max(face.height, qr.height) + 20))
    return picture


def checked(data, adapter):
    doc = adapter.read(data, "job-c")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    return doc, result, engine


def test_d47_faces_and_codes_are_found_and_codes_are_read():
    marks = picture_checks.find_marks(badge())
    assert {m.kind for m in marks} == {"face", "qr"}
    assert next(m for m in marks if m.kind == "qr").text == "MRN: 4482913"
    found = picture_checks.find_marks(barcode_picture())
    assert [(m.kind, m.text) for m in found] == [("barcode", "4006381333931")]
    assert picture_checks.find_marks(text_picture(["Plan: physical therapy twice weekly."] * 6, width=1700)) == []


def test_d47_a_picture_file_lists_its_marks_warns_and_checks_the_code():
    doc, result, _ = checked(png(badge()), ImageAdapter())
    kinds = sorted(k for k, _ in doc.pages[0].marks)
    assert kinds == ["face", "qr"]
    assert any("shows a face and a QR code" in w for w in doc.warnings)
    code = next(u for u in doc.units if u.locator.field == "barcode")
    assert code.hidden and code.text == "MRN: 4482913"
    assert any(f.unit_id == code.unit_id and f.category == "MRN" for f in result.findings)


def test_d47_a_mark_is_painted_over_in_every_page_download():
    data = png(badge())
    doc, result, _ = checked(data, ImageAdapter())
    face = next(box for kind, box in doc.pages[0].marks if kind == "face")
    for fmt in ("png", "pdf"):
        out = PageDownloadWriter().write(data, doc, result, [], fmt)
        if fmt == "png":
            picture = Image.open(io.BytesIO(out)).convert("L")
        else:
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(out)
            page = pdf[0]
            picture = page.render(scale=picture_scale(page, doc)).to_pil().convert("L")
            assert "4482913" not in "\n".join(text_layer(out))
        middle = (int((face[0] + face[2]) / 2), int((face[1] + face[3]) / 2))
        assert picture.getpixel(middle) > 240, f"{fmt}: the face is painted over"


def picture_scale(page, doc) -> float:
    return doc.pages[0].width / page.get_size()[0]


def test_d47_a_pdf_page_with_a_pasted_photo_and_a_barcode():
    pdf = PdfBuilder()
    photo = pdf.picture(drawn_face(150))
    pdf.page(text_stream(["Visit summary for knee pain follow up."]) + " q 150 0 0 150 72 400 cm /Im1 Do Q", image=photo)
    code = pdf.picture(barcode_picture(module=2, height=120, pad=150))
    pdf.page(text_stream(["Specimen label below."]) + " q 300 0 0 210 72 300 cm /Im1 Do Q", image=code)
    doc, result, _ = checked(pdf.build(), PdfAdapter())
    assert [k for k, _ in doc.pages[0].marks] == ["face"]
    assert [k for k, _ in doc.pages[1].marks] == ["barcode"]
    assert any(u.locator.field == "barcode" and u.text == "4006381333931" and u.hidden for u in doc.units)
    assert len([w for w in doc.warnings if "Page" in w and ("face" in w or "barcode" in w)]) == 2
