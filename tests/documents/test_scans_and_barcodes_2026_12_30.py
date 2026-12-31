"""What a page download keeps of a page nobody was shown as text (invariants 7 and 9; D-32, D-45, D-47; an outside review,
2026-12-30). Two ways out were found:

- a scan can bring text of its own, put there invisibly by the program that read it. Wherever that text had a word, the
  pixels of the scan stayed in the download, whatever they showed: a name under the words "stable today";
- a barcode drawn with lines and boxes, as laboratory and label programs draw it, was not looked for: only pictures were.

Every page here is made up and drawn in memory. Most of it needs Tesseract and OpenCV."""

import io
import math
import random
import re

import pytest
from PIL import Image, ImageDraw, ImageFont

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import ImageAdapter, PageDownloadWriter, PdfAdapter, ocr, pages, picture_checks
from documents.pdf_layout import picture_without_text, text_layer
from tests.fixtures.synthetic.generate import (
    _EAN_FIRST, _EAN_G, _EAN_L, _EAN_R, SCAN_STREAM, PdfBuilder, scan_of, text_picture, text_stream,
)

pytestmark = pytest.mark.skipif(not (ocr.available() and picture_checks.available()),
                                reason="Tesseract or OpenCV is not installed")
WRITER = PageDownloadWriter()
DPI = 200                                              # of a page download

NOTE = ["Rheumatology follow-up", "", "Patient: Maria Gonzalez  MRN: 4482913",
        "Assessment: seropositive RA; methotrexate 15 mg weekly.",
        "The patient reports swelling of both wrists and stiffness in the morning.",
        "Laboratory: WBC 7.2, HGB 13.1, PLT 240, ALT 22, AST 19.",
        "Plan: recheck CBC and LFTs in 8 weeks, then return for review."]
OTHER_NOTE = ["Clinic opening hours", "", "Please note stable today and tomorrow", "Bring a list of your medicines to every visit please.",
              "The entrance is on the north side of the building near the garden.", "Parking for two hours is free on weekdays.",
              "Lifts serve every floor and the pharmacy closes at six."]
STABLE = [*NOTE[:2], "Patient: stable today   MRN: 4482913", *NOTE[3:]]
NAME = (112.0, 97.0, 190.0, 112.0)                     # where the scan of NOTE shows the name, in points
NUMBER = (217.0, 97.0, 262.0, 112.0)


def scan(picture, own_text: str) -> bytes:
    """A page that is one picture, with the text the scanning program put over it."""
    pdf = PdfBuilder()
    pdf.page(SCAN_STREAM + " " + own_text, image=pdf.picture(picture))
    return pdf.build()


def handwritten(lines: list[str], number: int):
    """A scan of `lines` whose line `number` has each letter turned another way: plain to a person, not to Tesseract."""
    picture = scan_of([line if i != number else "" for i, line in enumerate(lines)])
    chance, dpi = random.Random(4), 300 / 72
    font, x = ImageFont.load_default(size=int(13 * dpi)), 72 * dpi
    for letter in lines[number]:
        tile = Image.new("L", (90, 90), 0)
        ImageDraw.Draw(tile).text((45, 45), letter, fill=255, font=font, anchor="mm")
        picture.paste(40, (int(x), int((72 + 18 * number) * dpi - 60 + chance.uniform(-9, 9))), tile.rotate(chance.uniform(-38, 38)))
        x += 6.6 * dpi
    return picture


def checked(data: bytes, adapter=None):
    doc = (adapter or PdfAdapter()).read(data, "job-s")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    return doc, result


def shown(data: bytes, doc, result, fmt: str):
    """The page of a download as a person sees it, at DPI."""
    out = WRITER.write(data, doc, result, [], fmt)
    return (pages.render_pdf_page(out, 1, DPI) if fmt == "pdf" else Image.open(io.BytesIO(out))).convert("L")


def behind_the_text(data: bytes, doc, result, fmt: str):
    """What is left of the source's own pixels: of a PDF download, its page without the text that was written on it."""
    out = WRITER.write(data, doc, result, [], fmt)
    return (picture_without_text(out, 1, DPI) if fmt == "pdf" else Image.open(io.BytesIO(out))).convert("L")


def dark(picture, box, dpi: float = DPI) -> int:
    """How many dark pixels an area has, its box in points."""
    area = picture.crop(tuple(int(v * dpi / 72) for v in box))
    return sum(area.histogram()[:140])


def nothing_left(page) -> bool:
    """The page is white, but for the code in the place of the record number."""
    return dark(page, (0, 0, 612, 95)) == dark(page, (0, 116, 612, 792)) == dark(page, NAME) == 0


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", text.lower()))


# -- the text a scan brings --------------------------------------------------------------------------
@pytest.mark.parametrize("fmt", ["pdf", "png"])
def test_d32_pixels_do_not_stay_because_the_scans_own_text_has_a_word_there(fmt):
    """The name is plain to a person, Tesseract cannot read it, and the scan's own text says "stable today"."""
    data = scan(handwritten(NOTE, 2), text_stream(STABLE, invisible=True))
    source = pages.render_pdf_page(data, 1, DPI).convert("L")
    assert dark(source, NAME) > 500
    doc, result = checked(data)
    assert not any("Maria" in u.text for u in doc.units)                                  # nobody was shown the name as text
    left = behind_the_text(data, doc, result, fmt)
    assert dark(left, NAME) == 0 and dark(left, (112, 84, 262, 97)) == 0
    assert any("own text" in w for w in doc.warnings) and any("could not be read clearly" in w for w in doc.warnings)
    assert {"rheumatology", "seropositive", "stiffness"} <= words(ocr.read_back(shown(data, doc, result, fmt)))


@pytest.mark.parametrize("fmt", ["pdf", "png"])
@pytest.mark.parametrize("own_text", [
    pytest.param(text_stream(OTHER_NOTE, invisible=True), id="another text"),
    pytest.param(text_stream(STABLE, invisible=True), id="another name"),
    pytest.param(text_stream(NOTE, invisible=True, top=702), id="one line down"),
    pytest.param(text_stream(NOTE, invisible=True).replace("72 720 Td", "112 720 Td"), id="to the right"),
])
def test_d32_where_the_scans_own_text_is_wrong_what_is_read_in_the_scan_is_checked(own_text, fmt):
    data = scan(scan_of(NOTE), own_text)
    doc, result = checked(data)
    ours = [u for u in doc.units if u.locator.kind == "picture"]
    line = next(u for u in ours if "4482913" in u.text)
    assert "Patient:" in line.text and "Maria" in line.text                                # with the words that say what it is
    assert "Maria" not in result.redacted_units[line.unit_id] and "4482913" not in result.redacted_units[line.unit_id]
    left = behind_the_text(data, doc, result, "pdf")
    assert dark(left, NAME) == 0 and dark(left, NUMBER) == 0
    text = ocr.read_back(shown(data, doc, result, fmt)) + (text_layer(WRITER.write(data, doc, result, [], "pdf"))[0] if fmt == "pdf" else "")
    assert not re.search("Maria|Gonzalez|4482913", text)
    assert {"rheumatology", "swelling", "wrists", "laboratory", "recheck"} <= words(text)       # the page stays readable
    assert any("own text" in w for w in doc.warnings) or own_text == text_stream(STABLE, invisible=True)     # two words of sixty differ
    if own_text == text_stream(OTHER_NOTE, invisible=True):
        assert not {"clinic", "entrance", "parking", "pharmacy"} & words(text)                  # and shows no text the scan does not


@pytest.mark.parametrize("beside", [0.0, 3.0], ids=["in place", "a little beside"])
def test_d32_a_scan_with_the_right_text_stays_as_it_is(beside):
    data = scan(scan_of(NOTE), text_stream(NOTE, invisible=True).replace("72 720 Td", f"{72 + beside} {720 - beside / 2} Td"))
    source = pages.render_pdf_page(data, 1, DPI).convert("L")
    doc, result = checked(data)
    assert not [u for u in doc.units if u.locator.kind == "picture"] and doc.warnings == []     # nothing twice, nothing to say
    rest = (60.0, 115.0, 540.0, 200.0)
    for fmt in ("pdf", "png"):
        left = behind_the_text(data, doc, result, fmt)
        assert dark(left, rest) >= 0.97 * dark(source, rest)
        text = ocr.read_back(shown(data, doc, result, fmt))
        assert not re.search("Maria|Gonzalez|4482913", text) and words("\n".join(NOTE[3:])) <= words(text)
    assert dark(behind_the_text(data, doc, result, "pdf"), NAME) == 0                           # to the last edge of a letter


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_d32_a_scan_on_its_side_is_read_the_way_its_own_text_runs(turn):
    matrix, size = {90: ("0 1 -1 0 792 0", (792, 612)), 180: ("-1 0 0 -1 612 792", (612, 792)), 270: ("0 -1 1 0 0 612", (792, 612))}[turn]
    pdf = PdfBuilder()
    picture = pdf.picture(scan_of(NOTE).rotate(turn, expand=True))
    pdf.page(f"q {size[0]} 0 0 {size[1]} 0 0 cm /Im1 Do Q q {matrix} cm {text_stream(NOTE, invisible=True)} Q", image=picture)
    data = pdf.build().replace(b"[0 0 612 792]", b"[0 0 %d %d]" % size)
    doc, result = checked(data)
    assert not [u for u in doc.units if u.locator.kind == "picture"]
    text = ocr.read_back(shown(data, doc, result, "png").rotate(-turn, expand=True))
    assert not re.search("Maria|Gonzalez|4482913", text)
    assert len(words("\n".join(NOTE[3:])) - words(text)) <= 6                                   # a code is written level, over some words


@pytest.mark.parametrize("fmt", ["pdf", "png"])
def test_invariant_7_without_text_recognition_nothing_of_a_scan_is_in_a_page_download(monkeypatch, fmt):
    data = scan(scan_of(NOTE), text_stream(STABLE, invisible=True))
    monkeypatch.setattr(ocr, "available", lambda: False)
    doc, result = checked(data)
    assert any("Only the text layer was checked" in w for w in doc.warnings)
    assert nothing_left(behind_the_text(data, doc, result, fmt))


def test_invariant_7_nothing_of_a_scan_stays_when_text_recognition_stops(monkeypatch):
    def stops(*_):
        raise ocr.OcrUnavailable("tesseract_failed")

    monkeypatch.setattr(ocr, "read_words", stops)
    data = scan(scan_of(NOTE), text_stream(STABLE, invisible=True))
    doc, result = checked(data)
    assert nothing_left(behind_the_text(data, doc, result, "png"))


@pytest.mark.parametrize("fmt", ["pdf", "png"])
def test_d45_typed_text_over_a_picture_stays_and_what_is_behind_it_goes(fmt):
    """"stable today" typed over a name in the picture: the text was checked, and the name showed through."""
    data = scan(handwritten(NOTE, 2), text_stream(STABLE))
    doc, result = checked(data)
    assert dark(behind_the_text(data, doc, result, "pdf"), NAME) == 0
    page = shown(data, doc, result, fmt)
    assert {"patient", "stable", "today"} <= words(ocr.read_back(page.crop((180, 250, 800, 315))))


def test_d32_a_doubtful_reading_is_never_written_in_the_place_of_the_scans_own_text(monkeypatch):
    """Tesseract read "45 mg" where a faint scan and its own text say 15 mg."""
    real = ocr.read_words

    def misread(picture, *turn):
        return [ocr.Word("45", w.box, 72, w.block, w.paragraph, w.line) if w.text == "15" else w for w in real(picture, *turn)]

    data = scan(scan_of(NOTE), text_stream(NOTE, invisible=True))
    with monkeypatch.context() as patched:
        patched.setattr(ocr, "read_words", misread)
        doc, result = checked(data)
    assert not any("45" in u.text for u in doc.units)
    out = WRITER.write(data, doc, result, [], "pdf")
    assert "methotrexate 15 mg" in re.sub(r"\s+", " ", text_layer(out)[0])
    assert "15" in ocr.read_back(pages.render_pdf_page(out, 1, 300))


def test_d58_a_scan_packed_as_pictures_on_one_another_is_read_once(monkeypatch):
    read = []
    real = ocr.read_words
    monkeypatch.setattr(ocr, "read_words", lambda picture, *turn: read.append(picture.size) or real(picture, *turn))
    pdf = PdfBuilder()
    pdf.page(f"{SCAN_STREAM} {SCAN_STREAM} {text_stream(NOTE, invisible=True)}", image=pdf.picture(scan_of(NOTE)))
    doc = PdfAdapter().read(pdf.build(), "job-s")
    assert len(doc.pages[0].pictures) == 2 and len(read) == 1 and doc.warnings == []


def test_d32_the_letters_of_a_word_that_runs_down_have_their_boxes_one_below_another():
    readings, _ = ocr.blocks([ocr.Word("MRN:44", (100, 0, 120, 120), 95, 1, 1, 1)])
    assert readings[0].char_boxes[0] == (100, 0, 120, 20) and readings[0].char_boxes[-1] == (100, 100, 120, 120)
    readings, _ = ocr.blocks([ocr.Word("MRN:44", (100, 0, 120, 120), 95, 1, 1, 1, turn=90)])
    assert readings[0].char_boxes[0] == (100, 100, 120, 120) and readings[0].char_boxes[-1] == (100, 0, 120, 20)


# -- codes drawn with lines and boxes ----------------------------------------------------------------------
def ean() -> str:
    code = [int(c) for c in "4006381333931"]
    left = "".join((_EAN_L if side == "L" else _EAN_G)[x] for side, x in zip(_EAN_FIRST[code[0]], code[1:7]))
    return "101" + left + "01010" + "".join(_EAN_R[x] for x in code[7:]) + "101"


def widths(bars: str) -> str:
    """The widths of bar, space, bar, ... as modules of ink (1) and paper (0)."""
    return "".join(("0" if i % 2 else "1") * int(w) for i, w in enumerate(bars))


CODE_128 = widths("2112141131232311311133212212312212313112222232113211221232212211322313112331112")       # "MRN4482913"
CODE_39 = widths("13113131111113311131111331113131131131111133111131113311311131131111313133111111131131131311")    # "4482913"


def runs(modules: str) -> list[tuple[int, int]]:
    return [(m.start(), len(m.group())) for m in re.finditer("1+", modules)]


def boxes(modules: str, size: float, height: float, x: float = 72, y: float = 560) -> str:
    return "0 g " + " ".join(f"{x + i * size:.3f} {y} {w * size:.3f} {height} re f" for i, w in runs(modules))


def lines(modules: str, size: float, height: float) -> str:
    return "0 G " + " ".join(f"{w * size:.3f} w {72 + (i + w / 2) * size:.3f} 560 m {72 + (i + w / 2) * size:.3f} {560 + height} l S"
                             for i, w in runs(modules))


def one_dashed_line(modules: str, size: float, height: float) -> str:
    dashes = " ".join(f"{len(m.group()) * size:.3f}" for m in re.finditer("1+|0+", modules))
    return f"0 G {height} w [{dashes} 50] 0 d 72 {560 + height / 2} m {72 + len(modules) * size} {560 + height / 2} l S"


def squares(rows: list[str], size: float, high: float = 0, one_path: bool = False) -> str:
    high = high or size
    each = [f"{72 + i * size:.3f} {560 - r * high:.3f} {w * size:.3f} {high:.3f} re" for r, row in enumerate(rows) for i, w in runs(row)]
    return "0 g " + (" ".join(each) + " f" if one_path else " ".join(box + " f" for box in each))


def qr(text: str) -> list[str]:
    import cv2

    return ["".join("1" if v == 0 else "0" for v in row[2:-2]) for row in cv2.QRCodeEncoder.create().encode(text)[2:-2]]


def data_matrix(count: int) -> list[str]:
    """Squares as a Data Matrix code has them: two solid edges, two dotted ones, and a filling by chance."""
    chance = random.Random(3)
    rows = [["1"] + [chance.choice("01") for _ in range(count - 2)] + ["01"[r % 2]] for r in range(count)]
    rows[0], rows[-1] = list("10" * (count // 2)), ["1"] * count
    return ["".join(row) for row in rows]


def on_its_side(drawing: str) -> str:
    return f"0 1 -1 0 700 260 cm {drawing}"


BARS = {
    "shop goods, boxes": boxes(ean(), 1.0, 50), "shop goods, lines": lines(ean(), 1.0, 50),
    "shop goods, one dashed line": one_dashed_line(ean(), 1.0, 50),
    "Code 128": boxes(CODE_128, 0.8, 36), "Code 128, small": boxes(CODE_128, 0.54, 18), "Code 39": lines(CODE_39, 0.8, 36),
}
SQUARES = {
    "QR": squares(qr("MRN: 4482913"), 2.0), "QR, small": squares(qr("MRN: 4482913"), 1.2), "QR, one path": squares(qr("MRN: 4482913"), 2.0, one_path=True),
    "Data Matrix": squares(data_matrix(18), 1.0), "Data Matrix, large": squares(data_matrix(14), 4.0),
    "PDF417": squares(data_matrix(12), 0.9, 2.7),
}
CODES = [(name, kind, drawing) for kind, group in (("barcode", BARS), ("qr", SQUARES)) for name, drawing in group.items()]


def label(drawing: str) -> bytes:
    """A typed page with something drawn in the middle of it, away from the text."""
    pdf = PdfBuilder()
    pdf.page(text_stream(["Specimen label for the laboratory.", "Collected this morning, fasting."]) + f" q {drawing} Q")
    return pdf.build()


@pytest.mark.parametrize("side", [False, True], ids=["upright", "on its side"])
@pytest.mark.parametrize(("name", "kind", "drawing"), CODES, ids=[name for name, _, _ in CODES])
def test_d47_a_code_drawn_with_lines_and_boxes_is_painted_over(name, kind, drawing, side):
    data = label(on_its_side(drawing) if side else drawing)
    drawn_there = (0.0, 110.0, 612.0, 792.0)                                 # the whole page below the two typed lines
    assert dark(pages.render_pdf_page(data, 1, DPI).convert("L"), drawn_there) > 800
    doc, result = checked(data)
    assert {k for k, _ in doc.pages[0].marks} == {kind} and any("Page 1 shows a" in w for w in doc.warnings)
    for fmt in ("pdf", "png"):
        page = shown(data, doc, result, fmt)
        assert dark(page, drawn_there) == 0, fmt                             # not a strip of it: a strip of bars is a barcode
        assert {"specimen", "collected", "fasting"} <= words(ocr.read_back(page))


SLANTED = "0.9848 0.1736 -0.1736 0.9848 200 -40 cm "              # ten degrees


@pytest.mark.parametrize("drawing", [
    pytest.param(SLANTED + BARS["Code 128"], id="slanted bars"), pytest.param(SLANTED + SQUARES["Data Matrix"], id="slanted squares"),
    pytest.param("1 0.9 0.3 rg 60 550 160 60 re f " + BARS["Code 128"], id="on a yellow label"),
    pytest.param(boxes(ean(), 4.0, 200, y=300), id="as wide as the page"),
])
def test_d47_a_drawn_code_is_found_slanted_coloured_or_large(drawing):
    data = label(drawing)
    doc, result = checked(data)
    assert doc.pages[0].marks and dark(shown(data, doc, result, "pdf"), (0.0, 110.0, 612.0, 792.0)) == 0


def test_d47_what_a_drawn_code_says_is_checked_like_that_of_a_pictured_one():
    doc, result = checked(label(SQUARES["QR"]))
    code = next(u for u in doc.units if u.locator.field == "barcode")
    assert code.hidden and code.text == "MRN: 4482913" and any(f.unit_id == code.unit_id and f.category == "MRN" for f in result.findings)
    doc, _ = checked(label(BARS["shop goods, boxes"]))
    assert [u.text for u in doc.units if u.locator.field == "barcode"] == ["4006381333931"]


def grid(xs, ys) -> str:
    return " ".join([f"{x} {min(ys)} m {x} {max(ys)} l S" for x in xs] + [f"{min(xs)} {y} m {max(xs)} {y} l S" for y in ys])


ORDINARY = {
    "table": grid([72, 130, 220, 250, 330, 390, 420, 540], range(300, 561, 20)),
    "table of thin boxes": "0 g " + " ".join(f"{x} 300 0.5 260 re f" for x in range(72, 540, 36)) + " "
                           + " ".join(f"72 {y} 468 0.5 re f" for y in range(300, 561, 13)),
    "graph paper": grid(range(72, 523, 9), range(300, 561, 9)),
    "ECG paper": "0.9 0.6 0.6 RG " + " ".join(f"{1.0 if i % 5 == 0 else 0.3} w {72 + i * 2.835:.2f} 300 m {72 + i * 2.835:.2f} 558 l S "
                                              f"72 {300 + i * 2.835:.2f} m 332 {300 + i * 2.835:.2f} l S" for i in range(92)),
    "area filled with lines": " ".join(f"0.6 w {72 + i * 3} 300 m {72 + i * 3} 560 l S" for i in range(100)),
    "boxes for letters": " ".join(f"{72 + 12 * i} 500 12 14 re S" for i in range(36)),
    "boxes to tick": " ".join(f"{72 + 100 * c} {560 - 18 * r} 8 8 re S" for r in range(12) for c in range(4)),
    "bar chart": "0.2 g " + " ".join(f"{72 + 12 * i} 300 9 {20 + 37 * i % 90} re f" for i in range(30)),
    "letterhead": "2 w 72 760 m 540 760 l S 0.5 w 72 757 m 540 757 l S 72 640 m 200 640 l S 72 80 m 540 80 l S",
    "underlines": " ".join(f"0.7 w 72 {600 - 18 * i} m {200 + 23 * i % 300} {600 - 18 * i} l S" for i in range(16)),
    "striped rows": "0.88 g " + " ".join(f"72 {300 + 24 * i} 450 12 re f" for i in range(12)),
}


@pytest.mark.parametrize("name", list(ORDINARY))
def test_d47_tables_and_forms_are_no_barcodes(name):
    data = label(ORDINARY[name])
    doc, result = checked(data)
    assert doc.pages[0].marks == () and doc.warnings == [] and doc.unsupported == []
    drawn_there = (0.0, 110.0, 612.0, 792.0) if name != "letterhead" else (0.0, 0.0, 612.0, 792.0)
    source = pages.render_pdf_page(data, 1, DPI).convert("L")
    assert dark(behind_the_text(data, doc, result, "pdf"), drawn_there) >= 0.9 * dark(source, (0.0, 110.0, 612.0, 792.0))


def test_d47_scanned_type_is_no_barcode():
    capitals = ["PATIENT IDENTIFICATION AND MEDICAL HISTORY FORM", "HILL MILL WILLIAM HILLMANN ILLINOIS MINNEHAHA", "INITIAL VISIT: ALLERGIES NIL"]
    for size in (30, 46, 70, 110):
        assert picture_checks.find_marks(text_picture(capitals * 5, width=2550, size=size, height=3300)) == []


def test_invariant_7_a_page_that_could_not_be_searched_for_codes_is_not_released(monkeypatch):
    def stops(*_):
        raise RuntimeError

    monkeypatch.setattr(picture_checks, "find_codes", stops)
    doc = PdfAdapter().read(label(BARS["Code 128"]), "job-s")
    assert len(doc.unsupported) == 1 and "Page 1" in doc.unsupported[0] and "barcodes" in doc.unsupported[0]
    typed = PdfBuilder()
    typed.page(text_stream(["Seen today."]))
    assert PdfAdapter().read(typed.build(), "job-s").unsupported == []                # a page of text alone needs no search


# -- the same in picture files ------------------------------------------------------------------------------
def beside_text(code) -> tuple[bytes, tuple[int, int, int, int]]:
    """A picture file with a code in the middle of a line of type, and where the code is."""
    font = ImageFont.load_default(size=48)
    picture = Image.new("L", (1700, 700), 255)
    draw, x = ImageDraw.Draw(picture), 80 + int(font.getlength("Specimen "))
    middle = 300 + code.height // 2 - 24
    draw.text((80, middle), "Specimen ", fill=0, font=font)
    draw.text((x + code.width + 14, middle), "collected today, fasting", fill=0, font=font)
    draw.text((80, 520), "The patient reports intermittent swelling.", fill=0, font=font)
    picture.paste(code, (x, 300))
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue(), (x + 4, 300, x + code.width - 4, 300 + code.height)


def picture_of(rows: list[str], size: int, high: int = 0):
    picture = Image.new("L", (len(rows[0]), len(rows)), 255)
    picture.putdata([0 if module == "1" else 255 for row in rows for module in row])
    return picture.resize((picture.width * size, picture.height * (high or size)), Image.Resampling.NEAREST)


@pytest.mark.parametrize("code", [
    pytest.param(picture_of([CODE_128], 4, 100), id="Code 128"), pytest.param(picture_of([CODE_39], 3, 60), id="Code 39"),
    pytest.param(picture_of(data_matrix(12), 4), id="Data Matrix, small"), pytest.param(picture_of(data_matrix(18), 6), id="Data Matrix"),
])
def test_d47_bars_read_as_letters_do_not_stay_in_a_picture(code):
    """Tesseract reads bars as "| | |" and a small Data Matrix code as "BE", and what is read stays where it was read."""
    data, there = beside_text(code)
    doc, result = checked(data, ImageAdapter())
    out = Image.open(io.BytesIO(WRITER.write(data, doc, result, [], "png"))).convert("L")
    assert dark(out, there, 72) == 0
    assert "intermittent" in words(ocr.read_back(out))


def test_sec_10_a_page_full_of_bars_or_corner_squares_is_searched_in_seconds():
    """OpenCV's search for QR codes took a minute for one page with 900 of the squares that mark their corners."""
    import time

    chance, bars = random.Random(1), []
    for row in range(60):
        x = 20.0
        while x < 590:
            width = chance.choice((0.5, 1, 1.5, 2))
            bars.append(f"{x:.1f} {30 + 11 * row} {width} 9 re f")
            x += width + chance.choice((0.6, 1, 1.7, 2.4))
    corners = " ".join(f"0 g {x} {y} 10.5 10.5 re f 1 g {x + 1.5} {y + 1.5} 7.5 7.5 re f 0 g {x + 3} {y + 3} 4.5 4.5 re f"
                       for x in range(20, 580, 19) for y in range(30, 670, 21))
    for drawing in ("0 g " + " ".join(bars), corners):
        page = pages.render_pdf_page(label(drawing), 1, DPI)
        started = time.monotonic()
        picture_checks.find_marks(page)
        assert time.monotonic() - started < 10


# -- a signature saved as lines ------------------------------------------------------------------------
def pen(x: float, y: float, letters: int = 9, size: float = 9.0) -> list[tuple[float, float]]:
    """The way of a pen that writes a name in loops, from left to right."""
    chance, out = random.Random(11), []
    for i in range(letters):
        high, wide = size * chance.uniform(0.6, 1.9), size * chance.uniform(0.35, 0.6)
        out += [(x + i * size * 1.05 + t * size * 0.105 + wide * math.sin(t * math.pi / 5), y + high * (1 - math.cos(t * math.pi / 5)) / 2)
                for t in range(10)]
    return out


def one_line(points) -> str:
    return f"1.2 w {points[0][0]:.2f} {points[0][1]:.2f} m " + " ".join(f"{a:.2f} {b:.2f} l" for a, b in points[1:]) + " S"


def many_lines(points) -> str:
    return "1.2 w " + " ".join(f"{a:.2f} {b:.2f} m {c:.2f} {d:.2f} l S" for (a, b), (c, d) in zip(points, points[1:], strict=False))


def as_curves(points) -> str:
    return (f"1.2 w {points[0][0]:.2f} {points[0][1]:.2f} m "
            + " ".join(" ".join(f"{a:.2f} {b:.2f}" for a, b in points[i:i + 3]) + " c" for i in range(1, len(points) - 2, 3)) + " S")


def thick_and_thin(points) -> str:
    """As signing programs save the pressure of a pen: a filled piece for each step."""
    return " ".join(f"{a:.2f} {b + 0.7:.2f} m {c:.2f} {d + 0.9:.2f} l {c:.2f} {d - 0.9:.2f} l {a:.2f} {b - 0.7:.2f} l h f"
                    for (a, b), (c, d) in zip(points, points[1:], strict=False))


def printed(points) -> str:
    """The name MARIA in capitals, a line for each stroke."""
    x, y = points[0]
    letters = [[[(0, 0), (0, 14), (5, 5), (10, 14), (10, 0)]], [[(0, 0), (5, 14), (10, 0)], [(2, 5), (8, 5)]],
               [[(0, 0), (0, 14), (7, 13), (8, 9), (1, 7), (9, 0)]], [[(3, 0), (3, 14)]], [[(0, 0), (5, 14), (10, 0)], [(2, 5), (8, 5)]],
               [[(9, 13), (3, 14), (0, 7), (3, 0), (9, 2), (9, 6), (5, 6)]], [[(5, 0), (0, 7), (5, 14), (10, 7), (5, 0), (3, 2)]]]
    def drawn(i, stroke):                              # a pen gives a place every point or two
        return [(x + 13 * i + a + (c - a) * t / 6, y + b + (d - b) * t / 6) for (a, b), (c, d) in zip(stroke, stroke[1:], strict=False)
                for t in range(7)]

    return " ".join(one_line(drawn(i, stroke)) for i, strokes in enumerate(letters) for stroke in strokes)


SIGNED = (72.0, 150.0, 220.0, 182.0)                   # where the pen writes, in points from the top-left corner


def signed(drawing: str, turned: bool = False) -> bytes:
    pdf = PdfBuilder()
    line = "0.7 w 72 607 m 260 607 l S "
    pdf.page(text_stream(["Assessment: seropositive RA; methotrexate 15 mg weekly.", "Signature of the physician:"]) + " " + line
             + (f"q 0 1 -1 0 760 540 cm {drawing} Q" if turned else drawing))
    return pdf.build()


@pytest.mark.parametrize("fmt", ["pdf", "png"])
@pytest.mark.parametrize("way", [one_line, many_lines, as_curves, thick_and_thin, printed], ids=lambda way: way.__name__)
def test_invariant_7_a_signature_saved_as_lines_is_in_no_page_download(way, fmt):
    data = signed(way(pen(76, 612)))
    assert dark(pages.render_pdf_page(data, 1, DPI).convert("L"), SIGNED) > 300
    doc, result = checked(data)
    read = [u.text for u in doc.units if u.locator.kind == "picture"]      # another Tesseract may read a word in it: then it is checked
    assert len(doc.pages[0].pictures) == 1
    assert read or dark(behind_the_text(data, doc, result, fmt), (72, 150, 220, 180)) == 0
    assert read or any("no readable text" in w or "could not be read clearly" in w for w in doc.warnings)
    assert {"assessment", "methotrexate", "signature"} <= words(ocr.read_back(shown(data, doc, result, fmt)))


def test_invariant_7_a_signature_on_a_page_that_lies_on_its_side_is_found():
    doc, _ = checked(signed(one_line(pen(76, 612)), turned=True))
    assert len(doc.pages[0].pictures) == 1


def ring(x: float, y: float, r: float) -> str:
    c = 0.5523 * r
    return (f"{x + r:.2f} {y:.2f} m {x + r:.2f} {y + c:.2f} {x + c:.2f} {y + r:.2f} {x:.2f} {y + r:.2f} c "
            f"{x - c:.2f} {y + r:.2f} {x - r:.2f} {y + c:.2f} {x - r:.2f} {y:.2f} c {x - r:.2f} {y - c:.2f} {x - c:.2f} {y - r:.2f} "
            f"{x:.2f} {y - r:.2f} c {x + c:.2f} {y - r:.2f} {x + r:.2f} {y - c:.2f} {x + r:.2f} {y:.2f} c")


def frame(x: float, y: float, wide: float, high: float, r: float = 6) -> str:
    """A box with round corners."""
    right, top = x + wide, y + high
    return (f"0.8 w {x + r} {y} m {right - r} {y} l {right} {y} {right} {y} {right} {y + r} c {right} {top - r} l {right} {top} {right} "
            f"{top} {right - r} {top} c {x + r} {top} l {x} {top} {x} {top} {x} {top - r} c {x} {y + r} l {x} {y} {x} {y} {x + r} {y} c h S")


BEATS = {5: 6, 9: -6, 10: 45, 11: -14, 16: 11, 17: 11}
SERIES = [[(80 + 24 * i, 380 + 26 * n + 9 * (i * (n + 2) % 4)) for i in range(10)] for n in range(3)]
DRAWN = {
    "line chart": one_line([(72 + 9 * i, 420 + 40 * math.sin(i)) for i in range(28)]) + " 72 370 m 330 370 l S 72 370 m 72 480 l S",
    "ECG": one_line([(72 + 2.2 * i, 430 + BEATS.get(i % 27, 0)) for i in range(140)]),
    "ECG in short lines": many_lines([(72 + 2.2 * i, 430 + BEATS.get(i % 27, 0) / 5) for i in range(140)]),
    "chart with round points": " ".join(f"{one_line(points)} {' '.join(ring(x, y, 2.5) + ' f' for x, y in points)}" for points in SERIES),
    "round frames": " ".join(frame(72 + 160 * i, 420 - 60 * n, 140, 40) for i in range(3) for n in range(3)),
    "rings around a choice": " ".join(ring(90 + 40 * i, 430, 9) + " S" for i in range(8)),
    "ticks": " ".join(f"1.2 w {80 + 60 * i} 430 m {84 + 60 * i} 425 l {92 + 60 * i} 438 l S" for i in range(7)),
    "ticks under one another": " ".join(f"1.2 w 80 {470 - 12 * i} m 82 {467 - 12 * i} l 84 {465 - 12 * i} l 88 {470 - 12 * i} l "
                                        f"92 {475 - 12 * i} l S" for i in range(9)),
    "dashed frame": " ".join(f"{72 + 6 * i} {y} m {75 + 6 * i} {y} l S" for i in range(40) for y in (400, 450)),
}


@pytest.mark.parametrize("name", list(DRAWN))
def test_d72_charts_frames_and_ticks_are_no_ink(name):
    doc, _ = checked(signed(DRAWN[name]))
    assert doc.pages[0].pictures == () and doc.warnings == []
