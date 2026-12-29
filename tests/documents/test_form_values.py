"""What was typed or ticked in a PDF form is on the page the reviewer sees and in every page download (R3.5, R5.1,
D-65). Before, a PDF download left it out without a word. Synthetic values only."""

import io

import pytest
from PIL import Image

from documents.form_values import lay_out
from documents.page_writer import PageDownloadWriter
from documents.pdf_adapter import PdfAdapter
from tests.fixtures.synthetic import generate

from .test_pdf_layout import checked, layer

WRITER = PageDownloadWriter()
WIDGET = "<< /Type /Annot /Subtype /Widget {} >>"


def form(*fields: str, lines=("Intake form", "", "Diagnosis:", "", "Diabetes")) -> generate.Fixture:
    pdf = generate.PdfBuilder()
    pdf.page(generate.text_stream(list(lines)), [WIDGET.format(f) for f in fields])
    pdf.catalog_extra = "/AcroForm << /DA (/Helv 0 Tf 0 g) >>"
    return generate.Fixture("form.pdf", pdf.build(), [])


NAME = "/FT /Tx /T (patient_name) /TU (Patient name) /V (Maria Gonzalez) /Rect [150 700 400 720]"
PLAIN = "/FT /Tx /T (diagnosis) /V (Seropositive rheumatoid arthritis) /Rect [150 670 420 690]"
LONG = ("/FT /Tx /Ff 4096 /T (history) /V (Joint pain for six months, worse in the morning. Methotrexate 15 mg weekly since "
        "spring, well tolerated. No fever.) /Rect [150 560 360 660]")
TICKED = "/FT /Btn /T (diabetes) /V /Yes /AS /Yes /Rect [60 500 75 515]"
EMPTY = "/FT /Btn /T (asthma) /V /Off /AS /Off /Rect [60 480 75 495]"


def test_r3_5_a_typed_value_has_its_place_on_the_page():
    doc = PdfAdapter().read(form(NAME).data, "job-a")
    unit = next(u for u in doc.units if u.text == "Maria Gonzalez")
    assert len(unit.char_boxes) == len(unit.text) and unit.column_category == "PATIENT"
    drawn = [b for b in unit.char_boxes if b]
    assert all(150 <= b[0] and b[2] <= 400 and 72 <= b[1] and b[3] <= 92 for b in drawn)       # 792 - 720 to 792 - 700


def test_r5_1_a_pdf_download_holds_what_was_typed_with_names_replaced():
    fixture = form(NAME, PLAIN, LONG)
    doc, result, engine, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    text = " ".join(layer(out).split())
    assert "Seropositive rheumatoid arthritis" in text and "[PATIENT-" in text and "Gonzalez" not in text
    assert "Methotrexate 15 mg weekly" in text and "No fever." in text
    assert engine.rescan_export(WRITER.read_back(out, "pdf"), result) == []


def _ink(picture, box) -> int:
    """Dark pixels inside a box of the page (points from the top-left corner)."""
    k = picture.width / 612
    crop = picture.convert("L").crop(tuple(int(v * k) for v in box))
    return sum(crop.histogram()[:110])


@pytest.mark.parametrize("fmt", ["pdf", "png"])
def test_r5_1_a_ticked_box_is_ticked_in_every_page_download(fmt):
    fixture = form(TICKED, EMPTY)
    doc, result, _, _ = checked(fixture)
    assert doc.pages[0].ticks == ((60.0, 277.0, 75.0, 292.0),)
    out = WRITER.write(fixture.data, doc, result, [], fmt)
    if fmt == "pdf":
        from documents.pages import render_pdf_page

        picture = render_pdf_page(out, 1, 150)
    else:
        picture = Image.open(io.BytesIO(out))
    assert _ink(picture, (61, 278, 74, 291)) > 20 and _ink(picture, (61, 298, 74, 311)) == 0


def test_r3_5_the_reviewer_sees_what_was_typed_on_the_page_and_the_shared_page_hides_the_name():
    fixture = form(NAME, PLAIN)
    doc, result, _, _ = checked(fixture)
    before, after = (Image.open(io.BytesIO(WRITER.page_image(fixture.data, doc, result, [], 1, shared))) for shared in (False, True))
    assert _ink(before, (150, 72, 400, 92)) > 100 and _ink(before, (150, 102, 420, 122)) > 100
    assert _ink(after, (150, 102, 420, 122)) > 100
    found = next(f for f in result.findings if f.category == "PATIENT")
    boxes = [box for finding_id, page, box in WRITER.item_boxes(doc, result) if finding_id == found.finding_id]
    assert boxes and all(150 <= b[0] and b[2] <= 400 for b in boxes)


def test_r3_5_a_field_shown_in_two_places_is_shown_in_both():
    pdf = generate.PdfBuilder()
    kids = [WIDGET.format(f"/Parent 90 0 R /Rect [150 {y} 400 {y + 20}]") for y in (700, 640)]
    pdf.page(generate.text_stream(["Form"]), kids)
    while len(pdf.objects) < 89:
        pdf.add("null")
    pdf.add("<< /FT /Tx /T (patient_name) /V (Maria Gonzalez) >>")
    doc = PdfAdapter().read(pdf.build(), "job-a")
    assert [u.locator.bbox[1] for u in doc.units if u.text == "Maria Gonzalez"] == [72.0, 132.0]


def test_r3_6_a_value_in_a_field_nobody_sees_is_hidden_content():
    doc = PdfAdapter().read(form(NAME + " /F 2").data, "job-a")
    assert [u.hidden for u in doc.units if u.text == "Maria Gonzalez"] == [True] and not doc.pages[0].ticks


def test_r5_1_letters_a_page_download_cannot_draw_are_told():
    chinese = "/FT /Tx /T (note) /V <FEFF7CD65C3F75C5> /Rect [150 700 400 720]"
    doc = PdfAdapter().read(form(chinese).data, "job-a")
    assert any("Page 1" in w and "form" in w for w in doc.warnings)


@pytest.mark.parametrize("text,rect,multiline", [
    ("Maria Gonzalez", (150, 72, 400, 92), False), ("A very long line " * 20, (150, 72, 250, 86), False),
    ("one two three " * 60, (150, 72, 350, 200), True), ("first\nsecond", (150, 72, 350, 120), True),
    ("x", (0, 0, 0, 0), False), ("averyveryverylongwordwithoutanyspaceinit" * 5, (10, 10, 60, 40), True)])
def test_a_value_is_laid_out_in_order_with_a_box_for_each_letter(text, rect, multiline):
    boxes, styles = lay_out(text, rect, 0.0, multiline, 792.0)
    assert len(boxes) == len(styles) == len(text)
    drawn = [(ch, b) for ch, b in zip(text, boxes) if b is not None]
    assert "".join(ch for ch, _ in drawn).replace(" ", "") == "".join(text.split())
    for (_, a), (_, b) in zip(drawn, drawn[1:]):
        assert b[0] >= a[2] - 0.01 or b[1] > a[1]                   # further right, or on a line below


# -- what the review of D-65 found: turned and shifted pages, scanned forms, forms other programs fill in ----------------
def _turned(page: str, *fields: str, content: str | None = None) -> generate.Fixture:
    """A form whose page has other keys: turned, or with a corner that is not at 0,0."""
    fixture_pdf = generate.PdfBuilder()
    fixture_pdf.page(content if content is not None else generate.text_stream(["Intake form", "", "Diagnosis:"]), [WIDGET.format(f) for f in fields])
    number = fixture_pdf.pages[0] - 1
    fixture_pdf.objects[number] = fixture_pdf.objects[number].replace(b"/MediaBox [0 0 612 792]", page.encode())
    return generate.Fixture("form.pdf", fixture_pdf.build(), [])


@pytest.mark.parametrize("page,where", [
    ("/MediaBox [0 0 612 792] /Rotate 90", (700, 150)), ("/MediaBox [0 0 612 792] /Rotate 180", (212, 700)),
    ("/MediaBox [0 0 612 792] /Rotate 270", (72, 212)), ("/MediaBox [100 100 712 892]", (50, 172)),
    ("/MediaBox [0 0 612 792] /CropBox [50 50 500 700]", (150, 72))])
def test_r3_5_a_value_stands_where_the_page_shows_it(page, where):
    """`where`: left and top of the field on the page as it is shown."""
    doc = PdfAdapter().read(_turned(page, NAME, TICKED.replace("[60 500 75 515]", "[160 500 175 515]")).data, "job-a")
    unit, shown = next(u for u in doc.units if u.text == "Maria Gonzalez"), doc.pages[0]
    assert unit.locator.bbox[:2] == where
    assert all(0 <= b[0] and b[2] <= shown.width and 0 <= b[1] and b[3] <= shown.height for b in unit.char_boxes if b)
    assert len(shown.ticks) == 1 and 0 <= shown.ticks[0][0] and shown.ticks[0][3] <= shown.height


@pytest.mark.parametrize("fmt", ["pdf", "png"])
@pytest.mark.parametrize("page", ["/MediaBox [0 0 612 792] /Rotate 90", "/MediaBox [100 100 712 892]"])
def test_r5_1_a_turned_form_keeps_its_values_and_hides_its_names(page, fmt):
    from documents.pages import render_pdf_page

    fixture = _turned(page, NAME, PLAIN, TICKED.replace("[60 500 75 515]", "[160 500 175 515]"), content="")
    doc, result, engine, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], fmt)
    if fmt == "pdf":
        text = " ".join(layer(out).split())
        assert "Seropositive rheumatoid arthritis" in text and "[PATIENT-" in text and "Gonzalez" not in text
        assert engine.rescan_export(WRITER.read_back(out, "pdf"), result) == []
    picture = render_pdf_page(out, 1, 150) if fmt == "pdf" else Image.open(io.BytesIO(out))
    k, box = picture.width / doc.pages[0].width, next(u for u in doc.units if u.text.startswith("Seropositive")).locator.bbox
    assert sum(picture.convert("L").crop(tuple(int(v * k) for v in box)).histogram()[:110]) > 50
    tick = doc.pages[0].ticks[0]
    assert sum(picture.convert("L").crop(tuple(int(v * k) for v in tick)).histogram()[:110]) > 20


@pytest.mark.parametrize("fmt", ["pdf", "png"])
def test_r5_1_ticks_and_values_stay_on_a_form_that_is_a_scan(fmt):
    from documents import ocr
    from documents.pages import render_pdf_page

    if not ocr.available():
        pytest.skip("Tesseract is not installed")
    pdf = generate.PdfBuilder()
    image = _picture_object(pdf, generate.scan_of(["Intake form", "", "Diagnosis:"]))
    pdf.page("q 612 0 0 792 0 0 cm /Im1 Do Q", [WIDGET.format(f) for f in (PLAIN, TICKED, EMPTY)], image=image)
    fixture = generate.Fixture("form.pdf", pdf.build(), [])
    doc, result, _, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], fmt)
    picture = render_pdf_page(out, 1, 150) if fmt == "pdf" else Image.open(io.BytesIO(out))
    assert _ink(picture, (61, 278, 74, 291)) > 20 and _ink(picture, (61, 298, 74, 311)) == 0
    assert _ink(picture, (150, 102, 420, 122)) > 100


def _picture_object(pdf, picture) -> int:
    import zlib

    grey = picture.convert("L")
    data = zlib.compress(grey.tobytes())
    head = (f"<< /Type /XObject /Subtype /Image /Width {grey.width} /Height {grey.height} /ColorSpace /DeviceGray /BitsPerComponent 8 "
            f"/Filter /FlateDecode /Length {len(data)} >>\nstream\n").encode()
    pdf.objects.append(head + data + b"\nendstream")
    return len(pdf.objects)


def test_r3_5_a_list_shows_the_words_of_its_choice():
    choice = "/FT /Ch /T (doctor) /V (7) /Opt [[(3) (Dr. Ann Wu)] [(7) (Dr. Omar Haddad)]] /Rect [150 700 400 720]"
    doc = PdfAdapter().read(form(choice).data, "job-a")
    assert [u.text for u in doc.units if u.char_boxes and u.locator.field] == ["Dr. Omar Haddad"]


def test_r3_5_a_tick_without_an_appearance_state_is_seen():
    assert len(PdfAdapter().read(form("/FT /Btn /T (a) /V /Yes /Rect [60 500 75 515]").data, "j").pages[0].ticks) == 1
    named = "/FT /Btn /T (a) /V /B /AP << /N << /A 1 0 R /Off 1 0 R >> >> /Rect [60 500 75 515]"        # another button of the group
    assert PdfAdapter().read(form(named).data, "j").pages[0].ticks == ()


def test_r3_5_a_field_that_names_its_own_type_still_has_its_parents_value():
    pdf = generate.PdfBuilder()
    pdf.page(generate.text_stream(["Form"]), [WIDGET.format("/FT /Tx /Parent 90 0 R /Rect [150 700 400 720]")])
    while len(pdf.objects) < 89:
        pdf.add("null")
    pdf.add("<< /T (patient_name) /V (Maria Gonzalez) >>")
    assert any(u.text == "Maria Gonzalez" and u.char_boxes for u in PdfAdapter().read(pdf.build(), "job-a").units)


@pytest.mark.parametrize("size", [1e20, 1e6, float("1e300")])
def test_sec10_a_size_no_page_has_ends(size):
    import time

    began = time.monotonic()
    boxes, _ = lay_out("Maria Gonzalez", (150, 72, 400, 92), size, True, 792.0)
    assert time.monotonic() - began < 1 and all(b is None or b[3] - b[1] < 60 for b in boxes)


def test_r5_1_a_value_too_long_for_its_line_is_told():
    long = f"/FT /Tx /T (note) /V ({'A long remark that goes on. ' * 20}) /Rect [150 700 250 714]"
    assert any("Page 1" in w and "very small" in w for w in PdfAdapter().read(form(long).data, "job-a").warnings)


def test_r7_2_names_come_back_into_a_downloaded_form():
    from documents.restore import FileRestore

    fixture = form(NAME, PLAIN)
    doc, result, _, vault = checked(fixture)
    coded = WRITER.write(fixture.data, doc, result, [], "pdf")
    back, restored, unknown = FileRestore().restore(coded, "pdf", lambda code: vault.restore(code)[0])
    text = " ".join(layer(back).split())
    assert "Maria Gonzalez" in text and "Seropositive rheumatoid arthritis" in text and (restored, unknown) == (1, [])


def test_r5_4_an_area_the_reviewer_covers_takes_a_typed_value_with_it():
    from contracts import CoveredArea

    fixture = form(PLAIN)
    doc, result, _, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [CoveredArea("a1", 1, (140, 95, 430, 125))], "pdf")
    assert "rheumatoid" not in layer(out)


# -- what the second review of D-65 found ---------------------------------------------------------------------------------
def _in_a_tree(box: str) -> generate.Fixture:
    """A page that takes its box and turn from the node above it, as many programs write them."""
    pdf = generate.PdfBuilder()
    number = pdf.page(generate.text_stream(["Patient: Rosa Delgado", "", "MRN: 4482913"]), [WIDGET.format(NAME)])
    node = pdf.add(f"<< /Type /Pages /Parent {pdf.pages_id} 0 R /Kids [{number} 0 R] /Count 1 {box} >>")
    pdf.objects[number - 1] = (pdf.objects[number - 1].replace(b" /MediaBox [0 0 612 792]", b"")
                               .replace(f"/Parent {pdf.pages_id} 0 R".encode(), f"/Parent {node} 0 R".encode()))
    pdf.pages = [node]
    return generate.Fixture("form.pdf", pdf.build(), [])


BOXES = {"in reverse": "/MediaBox [612 792 0 0]", "in reverse and shifted": "/MediaBox [642 892 30 100]",
         "one side in reverse": "/MediaBox [0 792 612 0]", "crop in reverse": "/MediaBox [0 0 612 792] /CropBox [500 700 50 50]",
         "A4": "/MediaBox [0 0 595 842]", "shifted": "/MediaBox [-20 -30 575 812]",
         "turned by a part": "/MediaBox [0 0 612 792] /Rotate 100", "turned by a fraction": "/MediaBox [0 0 612 792] /Rotate 90.0",
         "turned back": "/MediaBox [612 792 0 0] /Rotate -90"}


@pytest.mark.parametrize("box", BOXES.values(), ids=BOXES)
def test_r3_5_text_and_values_stand_where_the_picture_of_the_page_has_them(box):
    """A page box written in reverse put every name off the page, and one a page inherits was not used for its picture:
    in both, a picture download left the names uncovered."""
    from documents.pages import render_pdf_page
    from documents.pdf_layout import textless

    fixture = _in_a_tree(box)
    doc, result, engine, _ = checked(fixture)
    page, name = doc.pages[0], next(u for u in doc.units if u.text == "Patient: Rosa Delgado")
    picture = render_pdf_page(fixture.data, 1, 144)
    assert (picture.width, picture.height) == pytest.approx((2 * page.width, 2 * page.height), abs=2)
    assert textless(fixture.data, 1, drawn=False)[1:3] == pytest.approx((page.width, page.height), abs=0.1)
    drawn = [b for u in doc.units for b in u.char_boxes or () if b]
    assert all(0 <= b[0] and b[2] <= page.width and 0 <= b[1] and b[3] <= page.height for b in drawn)
    left, top, right, bottom = (int(2 * v) for v in name.locator.bbox)
    assert sum(picture.convert("L").crop((left, top, right, bottom)).histogram()[:110]) > 300
    from documents import ocr

    if ocr.available() and "Rotate" not in box:
        for fmt in ("png", "pdf"):
            back = WRITER.read_back(WRITER.write(fixture.data, doc, result, [], fmt), fmt)
            assert "Delgado" not in str(back) and engine.rescan_export(back, result) == []


def test_r5_1_a_value_typed_over_the_line_of_a_scan_is_in_the_download():
    """The text layer of a scan holds the line it was typed on: the value was taken for a part of that layer, which is
    written so that nobody sees it."""
    from documents.pages import render_pdf_page

    pdf = generate.PdfBuilder()
    image = _picture_object(pdf, generate.scan_of(["Intake form", "", "Diagnosis:"]))
    typed = "/FT /Tx /T (diagnosis) /DA (/Helv 8 Tf 0 g) /V (Seropositive rheumatoid arthritis) /Rect [140 680 330 692]"
    below = generate.text_stream(["Intake form", "", "Diagnosis: " + "_" * 46], invisible=True)
    pdf.page("q 612 0 0 792 0 0 cm /Im1 Do Q " + below, [WIDGET.format(typed)], image=image)
    fixture = generate.Fixture("form.pdf", pdf.build(), [])
    doc, result, _, _ = checked(fixture)
    out = WRITER.write(fixture.data, doc, result, [], "pdf")
    assert "Seropositive rheumatoid arthritis" in layer(out)
    assert _ink(render_pdf_page(out, 1, 150), (141, 101, 329, 111)) > 300


def test_r5_1_two_fields_in_one_place_are_both_real_text():
    other = "/FT /Tx /T (other) /V (Seropositive rheumatoid arthritis) /Rect [150 700 400 720]"
    fixture = form(NAME, other)
    doc, result, _, _ = checked(fixture)
    text = " ".join(layer(WRITER.write(fixture.data, doc, result, [], "pdf")).split())
    assert "Seropositive rheumatoid arthritis" in text and "[PATIENT-" in text


def test_r5_1_how_a_value_is_drawn_is_known_without_the_first_reading():
    """The styles are read again for a document that no longer has them (`page_work`)."""
    from documents._page_work import page_work
    from documents.pdf_adapter import char_styles

    fixture = _turned("/MediaBox [642 892 30 100] /Rotate 90", NAME, LONG)
    doc = PdfAdapter().read(fixture.data, "job-a")
    assert char_styles(fixture.data) == page_work(doc).styles


def _typed_units(field: str) -> list[str]:
    return [u.text for u in PdfAdapter().read(form(field).data, "job-a").units if u.locator.field == "form_value" and not u.hidden]


@pytest.mark.parametrize("stored,shown", [
    ("4482913", "4482913"), ("-12.50", "-12.5"), ("0.00001", "0.00001"), ("/Rosa#20Delgado", "Rosa Delgado"),
    ("<EFBBBF4A6F73C3A9>", "José"), ("<FFFE4A006F007300E900>", "José"), ("[(Rosa) (Omar)]", "Rosa\nOmar"), ("[7 /B]", "7\nB")])
def test_r3_5_a_value_is_read_however_it_is_stored(stored, shown):
    assert _typed_units(f"/FT /Tx /T (mrn) /V {stored} /Rect [150 700 400 740]") == [shown]


def test_r3_5_the_state_of_a_button_is_no_text():
    assert _typed_units(TICKED) == [] and _typed_units("/FT /Btn /T (a) /V /Yes /Rect [60 500 75 515]") == []


def test_r3_5_a_value_kept_as_rich_text_only_is_read():
    rich = "(<body xmlns=\"http://www.w3.org/1999/xhtml\"><p>Contact: <b>Rosa</b> Delgado</p><p>Tom &amp; Ann</p></body>)"
    assert _typed_units(f"/FT /Tx /Ff 4096 /T (note) /RV {rich} /Rect [150 660 400 720]") == ["Contact: Rosa Delgado\nTom & Ann"]
    doc = PdfAdapter().read(form(f"/FT /Tx /T (note) /V (Stable) /RV {rich} /Rect [150 660 400 720]").data, "job-a")
    assert [u.hidden for u in doc.units if "Rosa Delgado" in u.text] == [True]            # what the field also holds
    same = "/FT /Tx /T (note) /V (Stable) /RV (<p>Stable</p>) /Rect [150 660 400 720]"
    assert [u.text for u in PdfAdapter().read(form(same).data, "job-a").units].count("Stable") == 1


def test_r3_6_a_password_that_the_page_shows_as_stars_is_hidden_content():
    doc = PdfAdapter().read(form("/FT /Tx /Ff 8192 /T (pin) /V (Gonzalez61) /Rect [150 700 400 720]").data, "job-a")
    assert [u.hidden for u in doc.units if u.text == "Gonzalez61"] == [True]


# -- what a field or a note draws on the page (/AP) and does not say
def _with_a_look(entry: str, drawn: str, subtype: str = "Widget") -> bytes:
    pdf = generate.PdfBuilder()
    inner = pdf.stream(f"/Type /XObject /Subtype /Form /BBox [0 0 250 20] /Resources << /Font << /F1 {pdf.font} 0 R >> >>",
                       f"/Tx BMC BT /F1 10 Tf 2 6 Td {drawn} ET EMC")
    look = pdf.stream(f"/Type /XObject /Subtype /Form /BBox [0 0 250 20] /Resources << /XObject << /FRM {inner} 0 R >> >>", "q /FRM Do Q")
    pdf.page(generate.text_stream(["Form"]), [f"<< /Type /Annot /Subtype /{subtype} {entry} /AP << /N {look} 0 R >> /Rect [150 700 400 720] >>"])
    return pdf.build()


@pytest.mark.parametrize("entry,subtype", [
    ("/FT /Tx /T (note) /V (Stable)", "Widget"), ("/FT /Tx /T (note)", "Widget"), ("/FT /Btn /Ff 65536 /T (go)", "Widget"),
    ("/FT /Sig /T (signature) /V << /Type /Sig /Reason (Approval) >>", "Widget"), ("", "Stamp"), ("/Contents (See chart)", "FreeText")])
def test_r3_6_what_the_page_shows_and_no_download_has_is_told(entry, subtype):
    doc = PdfAdapter().read(_with_a_look(entry, "(Signed by Rosa Delgado) Tj", subtype), "job-a")
    assert [(u.hidden, u.locator.page) for u in doc.units if u.text == "Signed by Rosa Delgado"] == [(True, 1)]
    assert any("Page 1" in w and "not in the download" in w for w in doc.warnings)


@pytest.mark.parametrize("entry,drawn,subtype", [
    ("/FT /Tx /T (n) /V (Rosa Delgado)", "(Rosa Delgado) Tj", "Widget"),
    ("/FT /Tx /Ff 16777216 /MaxLen 7 /T (n) /V (4482913)", "(4) Tj 20 0 Td (4) Tj 20 0 Td (8) Tj 20 0 Td (2) Tj 20 0 Td (913) Tj", "Widget"),
    ("/FT /Tx /Ff 4096 /T (n) /V (Rosa Delgado\\rStable)", "(Rosa Delgado) Tj 0 -12 Td (Stable) Tj", "Widget"),
    ("/FT /Ch /T (n) /V (b) /Opt [[(a) (First)] [(b) (Second)] [(c) (Third)]]", "(First) Tj 0 -12 Td (Second) Tj", "Widget"),
    ("/FT /Tx /Ff 8192 /T (n) /V (secret)", "(******) Tj", "Widget"), ("/FT /Btn /T (n) /V /Yes /AS /Yes", "(4) Tj", "Widget"),
    ("/Contents (Rosa Delgado)", "(Rosa Delgado) Tj", "FreeText")])
def test_r3_6_a_look_that_shows_what_the_field_or_note_says_is_nothing_new(entry, drawn, subtype):
    assert PdfAdapter().read(_with_a_look(entry, drawn, subtype), "job-a").warnings == []


def test_r3_6_the_words_on_a_button_are_hidden_content():
    doc = PdfAdapter().read(form("/FT /Btn /Ff 65536 /T (go) /MK << /CA (Send to Rosa Delgado) >> /Rect [60 500 175 515]").data, "job-a")
    assert [u.hidden for u in doc.units if u.text == "Send to Rosa Delgado"] == [True]


@pytest.mark.parametrize("filters", ["/FlateDecode", "[/FlateDecode /FlateDecode]", "[/ASCIIHexDecode /FlateDecode]"])
@pytest.mark.parametrize("where", ["/V", "/AP", "/Contents"])
def test_sec10_a_field_that_unpacks_to_more_than_a_page_holds_is_not_unpacked(where, filters):
    """A value of 18 MB in an 18 KB file took minutes. What a field draws is never in a download: it is only told."""
    import time
    import zlib

    packed = zlib.compress(b"BT ET " * (3 << 20), 9)
    data = zlib.compress(packed) if "/FlateDecode /" in filters else packed.hex().encode() + b">" if "Hex" in filters else packed
    pdf = generate.PdfBuilder()
    number = pdf.stream(f"/Type /XObject /Subtype /Form /BBox [0 0 9 9] /Filter {filters}", data)
    entry = {"/V": f"/V {number} 0 R", "/AP": f"/V (Stable) /AP << /N {number} 0 R >>", "/Contents": "/V (Stable)"}[where]
    page = pdf.page(generate.text_stream(["Form"]), [WIDGET.format(f"/FT /Tx /T (n) {entry} /Rect [150 700 400 720]")])
    if where == "/Contents":
        pdf.objects[page - 1] = pdf.objects[page - 1].replace(b"/Contents ", f"/Contents {number} 0 R /Was ".encode())
    began = time.monotonic()
    doc = PdfAdapter().read(pdf.build(), "job-a")
    assert time.monotonic() - began < 5
    assert any("not in the download" in w for w in doc.warnings) if where == "/AP" else doc.unsupported and not doc.units


def test_sec10_a_value_longer_than_any_form_holds_is_refused():
    doc = PdfAdapter().read(form(f"/FT /Tx /Ff 4096 /T (n) /V ({'word ' * 60000}) /Rect [150 460 460 680]").data, "job-a")
    assert doc.unsupported and not doc.units


@pytest.mark.parametrize("paint,colour", [(1, "/Pattern cs /P1 scn"), (2, "/Uncoloured cs 0 /P1 scn")])
def test_r3_5_text_in_the_pattern_a_box_is_filled_with_is_read(paint, colour):
    """It is on the page and in every page download, and was in no unit: a box is a plain box only when its colour is."""
    from documents import ocr

    if not ocr.available():
        pytest.skip("Tesseract is not installed")
    pdf = generate.PdfBuilder()
    pattern = pdf.stream(f"/Type /Pattern /PatternType 1 /PaintType {paint} /TilingType 1 /BBox [0 0 612 792] /XStep 612 /YStep 792 "
                         f"/Resources << /Font << /F1 {pdf.font} 0 R >> >>", "BT /F1 14 Tf 80 612 Td (Patient: Rosa Delgado) Tj ET")
    page = pdf.page(generate.text_stream(["Form"]) + f" {colour} 72 600 300 40 re f 0 g 72 500 300 40 re f")
    pdf.objects[page - 1] = pdf.objects[page - 1].replace(
        b"/Resources << ", f"/Resources << /ColorSpace << /Uncoloured [/Pattern /DeviceGray] >> /Pattern << /P1 {pattern} 0 R >> ".encode())
    fixture = generate.Fixture("form.pdf", pdf.build(), [])
    doc, result, _, _ = checked(fixture)
    assert [u.text for u in doc.units if u.locator.kind == "picture"] == ["Patient: Rosa Delgado"] and len(doc.pages[0].drawings) == 1
    for fmt in ("pdf", "png"):
        assert b"Delgado" not in WRITER.read_back(WRITER.write(fixture.data, doc, result, [], fmt), fmt)


def test_r3_5_a_gradient_or_a_hatch_of_lines_is_no_drawing_to_read():
    """They are patterns too, often behind a whole page, and hold no text."""
    pdf = generate.PdfBuilder()
    shade = pdf.add("<< /Type /Pattern /PatternType 2 /Shading << /ShadingType 2 /ColorSpace /DeviceGray /Coords [0 0 0 792] "
                    "/Function << /FunctionType 2 /Domain [0 1] /C0 [1] /C1 [0.8] /N 1 >> >> >>")
    hatch = pdf.stream("/Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 8 8] /XStep 8 /YStep 8 /Resources << >>",
                       "0 0 m 8 8 l S")
    page = pdf.page("/Pattern cs /P1 scn 0 0 612 792 re f /P2 scn 72 500 300 40 re f 0 g " + generate.text_stream(["Form"]))
    pdf.objects[page - 1] = pdf.objects[page - 1].replace(
        b"/Resources << ", f"/Resources << /Pattern << /P1 {shade} 0 R /P2 {hatch} 0 R >> ".encode())
    doc = PdfAdapter().read(pdf.build(), "job-a")
    assert [u.text for u in doc.units] == ["Form"] and doc.pages[0].drawings == ()


@pytest.mark.parametrize("damaged", ["/AP 7", "/AP [1 2]", "/AP << /N 7 >>", "/MK 7 /Ff 65536", "/AP << /N 1 0 R >>"])
@pytest.mark.parametrize("kind", ["Tx", "Btn"])
def test_r3_7_a_damaged_look_of_a_field_is_no_reason_to_refuse_the_file(kind, damaged):
    doc = PdfAdapter().read(form(f"/FT /{kind} /T (n) {damaged} /Rect [150 700 400 720]", PLAIN).data, "job-a")
    assert doc.unsupported == [] and any(u.text == "Seropositive rheumatoid arthritis" for u in doc.units)


def test_r3_6_a_look_that_cannot_be_unpacked_is_told():
    pdf = generate.PdfBuilder()
    look = pdf.stream("/Type /XObject /Subtype /Form /BBox [0 0 9 9] /Filter /FlateDecode", b"not packed at all")
    pdf.page(generate.text_stream(["Form"]), [WIDGET.format(f"/FT /Tx /T (n) /V (Stable) /AP << /N {look} 0 R >> /Rect [150 700 400 720]")])
    doc = PdfAdapter().read(pdf.build(), "job-a")
    assert doc.unsupported == [] and any("not in the download" in w for w in doc.warnings)
