"""Page downloads: PDF and PNG files that keep the look of the pages (contract 0.3.0, D-32).

Implements contracts.PageWriter. A page download is built from pictures of the original pages
(documents/pages.py), never from the original text, and has nothing but those pictures: no text
layer, no form fields, notes, links or properties. On every page:

1. each picture area (`Page.pictures`: pictures, drawings, the whole of a scan) is painted white,
   except the words read from it, which are put back: what was not read (a photo, a signature,
   handwriting, a word read with low confidence) is never in the download. Read means read by this app's
   own text recognition: where a scan brings text of its own, that text says nothing about the picture, and a word of it
   puts the picture back only where the same word was read there (`PageWork.seen`). Typed text over a picture stays, and
   what the picture shows behind it goes;
2. each replaced item is covered at its character boxes (`ContentUnit.char_boxes`) with a light
   grey box that shows its replacement (a code such as [PATIENT-7K3Q9F], or the generalized date);
   an item kept by the reviewer stays as it is, and an item that still needs a check is covered;
3. each area the reviewer covered by hand is painted dark grey.

`read_back` reads a finished download with OCR for the download re-scan (R5.4); it raises when
OCR is not available, so a page download is never released unchecked.

A PDF download (D-45) is real text on the page's look instead (documents/pdf_layout.py): the
pictures are painted as above, the text is the redacted text, every code is exact text. Where that
cannot be made (text the built-in fonts cannot show, a rotated page) the PDF has pictures only, as
above. `read_back` of a PDF is its text layer exactly, and OCR of its pages drawn without text.
"""

from __future__ import annotations

import io
import re
import time
from collections.abc import Sequence
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

from contracts import Box, CanonicalDocument, CoveredArea, DocumentResult

from . import ocr, pages
from ._page_work import page_work, places_read
from ._side_by_side import side_by_side
from .form_values import TYPED

OUTPUT_DPI = 200                  # QA-013: at 150 a code in small type was read back wrongly too often
PREVIEW_DPI = 110
READ_BACK_DPI = 300
MAX_PICTURE_SIDE = 3000           # picture files: larger pictures are scaled down in downloads
PREVIEW_SIDE = 1400
LABEL_FILL = 0.9                  # a replacement's drawn height, as a share of its box height
TYPED_FILL = 0.86                 # font size for a box of typed text (a PDF text layer), as a share of the line
# A code is written only where it can be read again (QA-013, QA-014): no smaller than 0.8 of the
# line's type and squeezed sideways to no less than 0.88, so at least 0.7 of its natural width.
# Measured on typed pages: at that size a code is read back and restored; below it, text recognition
# misreads it, the download re-scan takes it for a missed value, and Restore names cannot find it.
# A replacement that does not fit so is written by its type only ("[MRN]"), which always reads back.
SHRINK = (1.0, 0.9, 0.8)
LIGHT_SQUEEZE = 0.92
MIN_SQUEEZE = 0.88
SHORT_SHRINK = (1.0, 0.85, 0.7, 0.6)   # the type alone may be smaller: it is a word, not a code
SHORT_SQUEEZE = 0.75
COVER = (217, 217, 217)           # a replaced item, with its replacement written in it
AREA = (70, 70, 70)               # an area the reviewer covered
BLANK = (255, 255, 255)           # the unread part of a picture
_ON_PAGE = ("page_block", "picture")
_FIXED_DATE = time.gmtime(946684800)      # 2000-01-01: the file carries no real date
# A code read back by OCR with letters the codes never use (I, L, O, U) is read as the code.
_CODE = re.compile(r"[\[(|{]\s*([A-Za-z_]{2,})\s*[-\u2010-\u2015]\s*([0-9A-Za-z]{6})\s*[\])|}]")
_CONFUSED = str.maketrans({"O": "0", "I": "1", "L": "1", "U": "V"})
# A replacement read back loosely: a bracket read as a letter, a category or code with a few letters
# misread. Such a span is put back to the replacement it is closest to, but only when its code is
# within MAX_CODE_SLIPS of a replacement drawn on these pages (6 random characters each), so a value
# that was missed cannot be taken for a replacement.
_LOOSE = re.compile(r"(?<![0-9A-Za-z])(?:[\[(|{!]\s?)?([A-Za-z]{2,14})\s?[-~=_\u2010-\u2015]\s?([0-9A-Za-z]{4,8})"
                    r"(?:\s?[\])|}!])?")
# Then the same with a space read between letters ("Pa tien t-TvRN HnN"), which small type gets.
_SPACED = re.compile(r"(?<![0-9A-Za-z])(?:[\[(|{!]\s?)?([A-Za-z](?: ?[A-Za-z]){1,13})\s?[-~=_\u2010-\u2015]\s?"
                     r"([0-9A-Za-z](?: ?[0-9A-Za-z]){3,7})(?:\s?[\])|}!])?")
_EDGE = "Il1i|!jJ"
_LOOK_ALIKE = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "J": "1", "U": "V",
                             "S": "5", "Z": "2", "B": "8", "G": "6"})
MAX_CODE_SLIPS = 2
MAX_NAME_SLIPS = 2


def _words(char_boxes) -> list[Box]:
    """Boxes of the words of a unit: runs of drawn characters on one line."""
    out, current = [], []
    for box in list(char_boxes or ()) + [None]:
        if box is not None and current and (box[0] < current[-1][0] - 1 or abs(box[1] - current[-1][1]) > (box[3] - box[1]) / 2):
            out.append(current)
            current = []
        if box is None:
            if current:
                out.append(current)
            current = []
        else:
            current.append(box)
    return [(min(b[0] for b in w), min(b[1] for b in w), max(b[2] for b in w), max(b[3] for b in w)) for w in out]


def _lines(char_boxes, start: int, end: int) -> list[Box]:
    """Boxes of an item, one per line it spans (spaces between its words included)."""
    lines: list[list[Box]] = []
    for box in (char_boxes or ())[start:end]:
        if box is None:
            continue
        if lines and abs(box[1] - lines[-1][-1][1]) <= (box[3] - box[1]) / 2 and box[0] >= lines[-1][-1][0] - 1:
            lines[-1].append(box)
        else:
            lines.append([box])
    return [(min(b[0] for b in ln), min(b[1] for b in ln), max(b[2] for b in ln), max(b[3] for b in ln)) for ln in lines]


def _inside(box: Box, area: Box) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return area[0] <= cx <= area[2] and area[1] <= cy <= area[3]


def item_boxes(doc: CanonicalDocument, result: DocumentResult) -> list[tuple[str, int, Box]]:
    """(finding id, page, box) for every line of every item on a page, for the review screen."""
    units = {u.unit_id: u for u in doc.units if u.locator.kind in _ON_PAGE and u.char_boxes and u.locator.page}
    out = []
    for f in result.findings:
        unit = units.get(f.unit_id)
        if unit is not None:
            out += [(f.finding_id, unit.locator.page, box) for box in _lines(unit.char_boxes, f.start, f.end)]
    return out


def _draw_typed(picture: Image.Image, scale: float, doc: CanonicalDocument, number: int) -> None:
    """What was typed into the form of a page, letter by letter in the boxes it was given: what covers an item covers
    all of it (documents/form_values.py)."""
    draw = ImageDraw.Draw(picture)
    for unit in doc.units:
        if unit.hidden or not unit.char_boxes or unit.locator.page != number or unit.locator.field != TYPED:
            continue
        for ch, box in zip(unit.text, unit.char_boxes):
            if box is not None:
                height = (box[3] - box[1]) * scale
                draw.text((box[0] * scale, box[1] * scale + 0.8 * height), ch, fill=(0, 0, 0), font=_font(max(4, round(height / 1.16))),
                          anchor="ls")


def draw_tick(draw: ImageDraw.ImageDraw, scale: float, box: Box) -> None:
    """A cross in the box of a form that is ticked (D-65)."""
    x0, top, x1, bottom = box
    side = 0.55 * min(x1 - x0, bottom - top) * scale / 2
    x, y = (x0 + x1) / 2 * scale, (top + bottom) / 2 * scale
    for dx in (-side, side):
        draw.line((x - dx, y - side, x + dx, y + side), fill=(0, 0, 0), width=max(1, round(side / 3)))


def _page_picture(source: bytes, doc: CanonicalDocument, number: int, dpi: float, side: int) -> tuple[Image.Image, float]:
    """The original page and the scale from page units to its pixels."""
    if doc.source_type == "pdf":
        picture, scale = pages.render_pdf_page(source, number, dpi), dpi / 72.0
        _draw_typed(picture, scale, doc, number)
        for box in next((p.ticks for p in doc.pages if p.number == number), ()):
            draw_tick(ImageDraw.Draw(picture), scale, box)
        return picture, scale
    frame = pages.picture_frame(source, number)
    scale = min(1.0, side / max(frame.width, frame.height))
    if scale < 1.0:
        frame = frame.resize((max(1, round(frame.width * scale)), max(1, round(frame.height * scale))))
    return frame, scale


@lru_cache(maxsize=256)
def _font(size: int):
    """Pillow's own font at one size, made once: it is unpacked from text each time (D-58)."""
    return ImageFont.load_default(size=max(6, size))


def _fitted_font(text: str, height: int, fill: float = LABEL_FILL, typed: bool = False):
    """The font whose drawn text (brackets included) is about `fill` of the box height, so a
    replacement is as large as the words around it and can be read back."""
    if typed:                                  # a typed line's box: size the font by the line, as the text is
        return _font(max(6, int(height * fill)))
    probe = _font(max(6, height))
    top, bottom = probe.getbbox(text)[1::2]
    drawn = max(1, bottom - top)
    return _font(max(6, int(height * fill * max(6, height) / drawn)))


def _typed(unit) -> bool:
    """A box read with OCR is as tall as the letters; a typed character's box is a whole line
    (ascent to descent), so there the font is sized by the line, as the text around it is."""
    return unit.locator.kind != "picture"


def _fill(unit) -> float:
    return TYPED_FILL if _typed(unit) else LABEL_FILL


def _measure(font, text: str) -> float:
    return float(font.getlength(text))


def _choose(text: str, short: str, width: float, height: int, fill: float, typed: bool):
    """What is written in a replacement's box of `width` by `height` pixels: (label, font, natural
    width), or None when not even the type fits. The whole replacement where it stays readable
    (see SHRINK), else its type alone."""
    tries = ([(text, fill * k, LIGHT_SQUEEZE) for k in SHRINK] + [(text, fill * k, MIN_SQUEEZE) for k in SHRINK]
             + [(short, fill * k, SHORT_SQUEEZE) for k in SHORT_SHRINK])
    for label, size, squeeze in tries:
        font = _fitted_font(label, height, size, typed)
        natural = _measure(font, label)
        if natural > 0 and width / natural >= squeeze:
            return label, font, natural
    return None


def _item_boxes(doc: CanonicalDocument, result: DocumentResult, number: int, scale: float):
    """(finding, unit, line index, box in page units) for every line of every item on page `number`
    that is covered in a page download. The first line's box has grown into the blank space to its
    right when its replacement needs more room than the original, up to the next character drawn
    on that line. Nothing on the page moves: a covered area stays over what the reviewer saw."""
    page = next((p for p in doc.pages if p.number == number), None)
    units = [u for u in doc.units if u.locator.kind in _ON_PAGE and u.locator.page == number and u.char_boxes]
    by_id = {u.unit_id: u for u in units}
    drawn = [b for u in units for b in u.char_boxes if b]
    width = page.width if page else max((b[2] for b in drawn), default=0.0)
    out = []
    for f in result.findings:
        unit = by_id.get(f.unit_id)
        if unit is None or f.status == "kept_by_user":
            continue
        for i, box in enumerate(_lines(unit.char_boxes, f.start, f.end)):
            if i == 0 and f.replacement:
                font = _fitted_font(f.replacement, int((box[3] - box[1]) * scale), _fill(unit), _typed(unit))
                needed = (_measure(font, f.replacement) + 4) / scale
                if needed > box[2] - box[0]:
                    after = [b[0] for b in drawn if b[0] >= box[2] - 0.5 and b[1] < box[3] and b[3] > box[1]]
                    limit = min(after, default=width - 2) - max(1.5, (box[3] - box[1]) * 0.35)
                    box = (box[0], box[1], max(box[2], min(box[0] + needed, limit)), box[3])
            out.append((f, unit, i, box))
    return out


def _px(box: Box, scale: float, pad: float = 0.0) -> tuple[int, int, int, int]:
    return (int((box[0] - pad) * scale), int((box[1] - pad) * scale),
            int((box[2] + pad) * scale + 0.999), int((box[3] + pad) * scale + 0.999))


def _typed_only(source: bytes, picture: Image.Image, scale: float, number: int, spots: list[tuple[int, int, int, int]]) -> None:
    """Writes the page's typed text again at `spots`, on the colour most of each has, in black, or in white on a dark one:
    nothing the picture shows behind the text is left, not even where the two cross."""
    from .pdf_layout import text_alone, textless

    without_text, text = textless(source, number, scale * 72.0, strict=False)[0], text_alone(source, number, scale * 72.0)
    for spot in spots:
        colour = tuple(ImageStat.Stat(without_text.crop(spot)).median)
        tile = Image.new("RGB", (spot[2] - spot[0], spot[3] - spot[1]), colour)
        tile.paste((0, 0, 0) if sum(colour) > 330 else BLANK, mask=ImageChops.invert(text.crop(spot)))
        picture.paste(tile, spot[:2])


def _paint(source: bytes, picture: Image.Image, scale: float, doc: CanonicalDocument, result: DocumentResult,
           areas: list[CoveredArea], number: int) -> None:
    original = picture.copy()
    draw = ImageDraw.Draw(picture)
    page = next((p for p in doc.pages if p.number == number), None)
    units = [u for u in doc.units if u.locator.kind in _ON_PAGE and u.locator.page == number and u.char_boxes]
    seen = {u.unit_id: page_work(doc).seen.get((number, u.char_boxes), ()) for u in units}
    read = [box for u in units if u.locator.kind == "picture" for box in _words(u.char_boxes)]
    read += [box for u in units for _, _, box in seen[u.unit_id] if box]
    found = {u.unit_id: {n for i, j, place in seen[u.unit_id] if place for n in range(i, j)} for u in units}
    typed = [box for u in units if u.locator.kind != "picture"
             for box in _words([None if n in found[u.unit_id] else box for n, box in enumerate(u.char_boxes)])
             if any(_inside(box, area) for area in (page.pictures if page else ()))]
    for area in page.pictures if page else ():
        draw.rectangle(_px(area, scale), fill=BLANK)
    if typed:
        _typed_only(source, picture, scale, number, [_px(box, scale, 1.0) for box in typed])
        _draw_typed(picture, scale, doc, number)                  # a form is no text of the page
    for area in page.pictures if page else ():
        for spot in (_px(box, scale, 1.0) for box in read if _inside(box, area)):
            picture.paste(original.crop(spot), spot[:2])
    for box in page.ticks if page else ():             # once more: a scanned form was painted over with the rest of its picture
        draw_tick(draw, scale, box)
    for _kind, box in page.marks if page else ():      # faces and codes, whatever was read in them (D-47)
        draw.rectangle(_px(box, scale, 2.0), fill=BLANK)
    for f, unit, i, box in _item_boxes(doc, result, number, scale):
        spot = _px(box, scale, 1.0)
        if i == 0:
            for place in places_read(seen[unit.unit_id], unit.char_boxes, f.start, f.end):
                draw.rectangle(_px(place, scale, 1.0), fill=COVER)
        draw.rectangle(spot, fill=COVER)
        if i == 0 and f.replacement:
            _label(picture, spot, f.replacement, f"[{f.category}]", _fill(unit), _typed(unit))
    for area in areas:
        if area.page == number:
            draw.rectangle(_px(area.bbox, scale), fill=AREA)


def _label(picture: Image.Image, spot: tuple[int, int, int, int], text: str, short: str,
           fill: float = LABEL_FILL, typed: bool = False) -> None:
    """Write the replacement in its box (see `_choose`): squeezed lightly to the box's width when
    needed; its type alone ("[MRN]") when the whole of it would be too small to read; else the box
    stays plain."""
    width, height = spot[2] - spot[0] - 2, spot[3] - spot[1]
    chosen = _choose(text, short, width, height, fill, typed)
    if chosen is None:
        return
    label, font, natural = chosen
    top, bottom = font.getbbox(label)[1::2]
    tile = Image.new("RGB", (max(1, int(natural) + 2), height), COVER)
    ImageDraw.Draw(tile).text((1, (height - (bottom - top)) / 2 - top), label, fill=(0, 0, 0), font=font)
    if natural > width:
        tile = tile.resize((max(1, width), height))
    picture.paste(tile, (spot[0] + 1, spot[1]))


def _download_scale(doc: CanonicalDocument, page) -> float:
    """Pixels per page unit in a download, without opening the file: a PDF page is drawn at
    OUTPUT_DPI; a picture keeps its size up to MAX_PICTURE_SIDE."""
    if doc.source_type == "pdf":
        return OUTPUT_DPI / 72.0
    return min(1.0, MAX_PICTURE_SIDE / max(page.width, page.height, 1.0))


def drawable(doc: CanonicalDocument) -> bool:
    """Every page can be drawn at the size of a page download (SEC-10): a page 200 inches wide, or with no
    size at all, cannot, and the file is then offered as text only."""
    for page in doc.pages:
        scale = _download_scale(doc, page)
        if page.width <= 0 or page.height <= 0 or page.width * page.height * scale * scale > pages.MAX_PIXELS:
            return False
    return True


def codes_not_shown(doc: CanonicalDocument, result: DocumentResult) -> int:
    """How many replaced items a page download shows by their type only ("[PATIENT]") because the
    whole code does not fit at a readable size where the item stands. Those cannot be restored from
    a page download; a text or Word download keeps every code (contract 0.6.0). Kept for each page
    until one of its own items changes (D-58): this is asked after every decision."""
    page_of = {u.unit_id: u.locator.page for u in doc.units if u.locator.kind in _ON_PAGE and u.char_boxes}
    items: dict[int, list[tuple]] = {}
    for f in result.findings:
        if f.unit_id in page_of:
            items.setdefault(page_of[f.unit_id], []).append(
                (f.unit_id, f.start, f.end, f.category, f.status == "kept_by_user", f.replacement))
    kept = page_work(doc).codes_not_shown
    count = 0
    for page in doc.pages:
        state = items.get(page.number, [])
        if page.number not in kept or kept[page.number][0] != state:
            kept[page.number] = (state, _codes_not_shown(doc, result, page))
        count += kept[page.number][1]
    return count


def _codes_not_shown(doc: CanonicalDocument, result: DocumentResult, page) -> int:
    count = 0
    scale = _download_scale(doc, page)
    for f, unit, i, box in _item_boxes(doc, result, page.number, scale):
        if i != 0 or not f.replacement or not _CODE.fullmatch(f.replacement):
            continue
        spot = _px(box, scale, 1.0)
        chosen = _choose(f.replacement, f"[{f.category}]", spot[2] - spot[0] - 2, spot[3] - spot[1],
                         _fill(unit), _typed(unit))
        count += chosen is None or chosen[0] != f.replacement
    return count


def save_pages(frames: list[Image.Image], fmt: str) -> bytes:
    """Pages as one file of pictures only: no text layer, no EXIF, XMP or text chunks, and a fixed
    date in a PDF, so nothing but the pixels is in it."""
    buffer = io.BytesIO()
    frames = [pages.pixels_only(frame) for frame in frames]   # a picture's own comment or profile stays behind
    if fmt == "png":
        return _png(frames[0])
    if fmt == "jpg":
        frames[0].convert("RGB").save(buffer, format="JPEG", quality=92)
    elif fmt == "tiff":
        frames[0].save(buffer, format="TIFF", save_all=True, append_images=frames[1:], compression="tiff_lzw")
    elif fmt == "pdf":
        frames[0].save(buffer, format="PDF", save_all=True, append_images=frames[1:], resolution=OUTPUT_DPI,
                       quality=90, creationDate=_FIXED_DATE, modDate=_FIXED_DATE)
    else:
        raise ValueError("format must be pdf, png, jpg or tiff")
    return buffer.getvalue()


def _png(picture: Image.Image, quick: bool = False) -> bytes:
    """`quick`: for the screen of this computer, packed less tightly; the pixels are the same."""
    buffer = io.BytesIO()
    pages.pixels_only(picture).save(buffer, format="PNG", compress_level=1 if quick else 6)   # nothing but the pixels
    return buffer.getvalue()


def _slips(a: str, b: str) -> int:
    """Edit distance (insert, delete, change one character)."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


def _variants(word: str, front: bool) -> set[str]:
    out = {word}
    if len(word) > 2 and (word[0] if front else word[-1]) in _EDGE:
        out.add(word[1:] if front else word[:-1])
    return out


def _restore_labels(text: str, labels: Sequence[str]) -> str:
    known = []
    for label in set(labels):
        m = _CODE.fullmatch(label)
        if m:
            known.append((label, m.group(1).upper(), m.group(2).upper().translate(_LOOK_ALIKE)))
    if not known:
        return text

    def put_back(m: re.Match) -> str:
        if _CODE.fullmatch(m.group(0).strip()) and m.group(0).strip() in labels:
            return m.group(0)
        best = None
        read_name, read_code = m.group(1).replace(" ", ""), m.group(2).replace(" ", "")
        for label, name, code in known:
            name_slips = min(_slips(v.upper(), name) for v in _variants(read_name, front=True))
            code_slips = min(_slips(v.upper().translate(_LOOK_ALIKE), code) for v in _variants(read_code, front=False))
            if name_slips <= MAX_NAME_SLIPS and code_slips <= MAX_CODE_SLIPS:
                score = (code_slips, name_slips)
                if best is None or score < best[0]:
                    best = (score, label)
        return best[1] if best else m.group(0)

    return _SPACED.sub(put_back, _LOOSE.sub(put_back, text))


def ocr_areas(source: bytes, doc: CanonicalDocument) -> dict:
    """For each upright PDF page with a text layer, the areas the intake read with OCR (its pictures
    and drawings), for `PageDownloadWriter.read_back`. Pages left out (scans, turned pages) are read whole."""
    if not source.startswith(b"%PDF"):
        return {}
    import pypdfium2 as pdfium

    typed = {u.locator.page for u in doc.units if u.locator.kind == "page_block"}
    out = {}
    with pages._PDFIUM:
        pdf = pdfium.PdfDocument(source)
        try:
            for page in doc.pages:
                if page.number in typed and 0 < page.number <= len(pdf) and pdf[page.number - 1].get_rotation() % 360 == 0:
                    out[page.number] = [tuple(b) for b in (*page.pictures, *page.drawings)]
        finally:
            pdf.close()
    return out


MIN_READ_PX = 64                          # a picture this small is read on a white margin


def _read_area(picture) -> str:
    """OCR text of one area of a download for the final check (R5.4). An area of one colour (a
    picture painted over, D-32; an empty page) holds no text and is not read: Tesseract 5.5 stops
    with an error on it. Tesseract also refuses very small pictures; such an area is read once more
    on a white margin. Any other failure raises OcrUnavailable, so the check fails closed."""
    low, high = picture.convert("L").getextrema()
    if low == high:
        return ""
    try:
        return ocr.read_back(picture)
    except ocr.OcrUnavailable as exc:
        if exc.args[:1] != ("tesseract_failed",) or min(picture.size) >= MIN_READ_PX:
            raise
    margin = Image.new("RGB", (max(picture.width, MIN_READ_PX) + 2 * MIN_READ_PX,
                               max(picture.height, MIN_READ_PX) + 2 * MIN_READ_PX), "white")
    margin.paste(picture.convert("RGB"), (MIN_READ_PX, MIN_READ_PX))
    return ocr.read_back(margin)


class PageDownloadWriter:
    """Implements contracts.PageWriter for PDF and picture files."""

    formats = ("pdf", "png", "jpg", "tiff")
    single_page = ("png", "jpg")                 # one picture; a TIFF holds every page (D-33)

    def item_boxes(self, doc: CanonicalDocument, result: DocumentResult) -> list[tuple[str, int, Box]]:
        return item_boxes(doc, result)

    def codes_not_shown(self, doc: CanonicalDocument, result: DocumentResult) -> int:
        return codes_not_shown(doc, result)

    def drawable(self, doc: CanonicalDocument) -> bool:
        return drawable(doc)

    def page_image(self, source: bytes, doc: CanonicalDocument, result: DocumentResult,
                   areas: list[CoveredArea], page: int, shared: bool) -> bytes:
        if not any(p.number == page for p in doc.pages):
            raise ValueError("no such page")
        picture, scale = _page_picture(source, doc, page, PREVIEW_DPI, PREVIEW_SIDE)
        if shared:
            _paint(source, picture, scale, doc, result, areas, page)
        return _png(picture, quick=True)

    def download_page(self, source: bytes, doc: CanonicalDocument, result: DocumentResult, areas: list[CoveredArea],
                      page: int) -> tuple[bytes, int]:
        """A PDF that shows one page as the "pdf" download will, and that page's number in it. An optional
        ability (D-58): the screen shows a page or two, and the whole file is written once, to be checked."""
        from .pdf_layout import LayoutError, write_pdf_page

        if not any(p.number == page for p in doc.pages):
            raise ValueError("no such page")
        try:
            return write_pdf_page(source, doc, result, areas, page), 1
        except LayoutError:                      # pictures only, as `write` makes it then
            picture, scale = _page_picture(source, doc, page, OUTPUT_DPI, MAX_PICTURE_SIDE)
            _paint(source, picture, scale, doc, result, areas, page)
            return save_pages([picture], "pdf"), 1

    def write(self, source: bytes, doc: CanonicalDocument, result: DocumentResult,
              areas: list[CoveredArea], fmt: str) -> bytes:
        if result.job_id != doc.job_id:
            raise ValueError("result does not belong to this document")
        if fmt not in self.formats or not doc.pages or (fmt in self.single_page and len(doc.pages) != 1):
            raise ValueError("this format is not available for this file")
        if fmt == "pdf":
            from .pdf_layout import LayoutError, write_pdf_layout
            try:
                return write_pdf_layout(source, doc, result, areas)
            except LayoutError:
                pass                             # pictures only, as for the other page formats
        frames = []
        for page in doc.pages:
            picture, scale = _page_picture(source, doc, page.number, OUTPUT_DPI, MAX_PICTURE_SIDE)
            _paint(source, picture, scale, doc, result, areas, page.number)
            frames.append(picture)
        return save_pages(frames, fmt)

    def read_back(self, data: bytes, fmt: str, labels: Sequence[str] = (), areas: dict | None = None) -> bytes:
        """The text of a page download as the final check reads it. `areas` (from `ocr_areas`) names, for
        each page of a PDF written as text, the areas the intake read with OCR: only those are read again
        (2026-12-12: on a typed page Tesseract 5.5 read rules and borders as words, and the final check
        stopped every PDF download on Windows and macOS). A page not named is read whole."""
        if not ocr.available():
            raise ocr.OcrUnavailable("tesseract_missing")
        layer = ""
        if fmt == "pdf":
            from .pdf_layout import picture_without_text, text_layer
            pages_text = text_layer(data)
            layer = "\n\n".join(pages_text)                  # exact: the codes need no reading
            scale = READ_BACK_DPI / 72.0

            def look(number: int) -> list[str]:
                boxes = (areas or {}).get(number)
                whole = boxes is None or not pages_text[number - 1].strip()   # a scan, a page of pictures, or not named
                if not whole and not boxes:
                    return []                                  # typed text alone: it is in the layer
                picture = picture_without_text(data, number, READ_BACK_DPI)
                if whole:
                    return [_read_area(picture)]
                crops = [picture.crop((max(0, int((left - 2) * scale)), max(0, int((top - 2) * scale)),
                                       min(picture.width, int((right + 2) * scale) + 1),
                                       min(picture.height, int((bottom + 2) * scale) + 1)))
                         for left, top, right, bottom in boxes]
                return [_read_area(crop) for crop in crops if crop.width > 1 and crop.height > 1]

            texts = [text for _, read in side_by_side(look, range(1, len(pages_text) + 1)) for text in read]
        elif fmt in ("png", "jpg", "tiff"):
            texts = [text for _, text in side_by_side(_read_area, pages.picture_frames(pages.open_picture(data)))]
        else:
            raise ValueError("format must be pdf, png, jpg or tiff")
        text = "\n\n".join(texts)
        text = _CODE.sub(lambda m: f"[{m.group(1).upper()}-{m.group(2).upper().translate(_CONFUSED)}]", text)
        text = _restore_labels(text, labels)
        return (layer + "\n\n" + text if layer.strip() else text).encode("utf-8")
