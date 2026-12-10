"""Page downloads: PDF and PNG files that keep the look of the pages (contract 0.3.0, D-32).

Implements contracts.PageWriter. A page download is built from pictures of the original pages
(documents/pages.py), never from the original text, and has nothing but those pictures: no text
layer, no form fields, notes, links or properties. On every page:

1. each picture area (`Page.pictures`: pictures, drawings, the whole of a scan) is painted white,
   except the words read from it, which are put back: what was not read (a photo, a signature,
   handwriting, a word read with low confidence) is never in the download;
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

from PIL import Image, ImageDraw, ImageFont

from contracts import Box, CanonicalDocument, CoveredArea, DocumentResult

from . import ocr, pages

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


def _page_picture(source: bytes, doc: CanonicalDocument, number: int, dpi: float, side: int) -> tuple[Image.Image, float]:
    """The original page and the scale from page units to its pixels."""
    if doc.source_type == "pdf":
        return pages.render_pdf_page(source, number, dpi), dpi / 72.0
    frame = pages.picture_frame(source, number)
    scale = min(1.0, side / max(frame.width, frame.height))
    if scale < 1.0:
        frame = frame.resize((max(1, round(frame.width * scale)), max(1, round(frame.height * scale))))
    return frame, scale


def _font(size: int):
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


def _paint(picture: Image.Image, scale: float, doc: CanonicalDocument, result: DocumentResult,
           areas: list[CoveredArea], number: int) -> None:
    original = picture.copy()
    draw = ImageDraw.Draw(picture)
    page = next((p for p in doc.pages if p.number == number), None)
    units = [u for u in doc.units if u.locator.kind in _ON_PAGE and u.locator.page == number and u.char_boxes]
    read = [box for u in units for box in _words(u.char_boxes)]
    for area in page.pictures if page else ():
        draw.rectangle(_px(area, scale), fill=BLANK)
        for box in read:
            if _inside(box, area):
                spot = _px(box, scale, 1.0)
                picture.paste(original.crop(spot), spot[:2])
    for _kind, box in page.marks if page else ():      # faces and codes, whatever was read in them (D-47)
        draw.rectangle(_px(box, scale, 2.0), fill=BLANK)
    for f, unit, i, box in _item_boxes(doc, result, number, scale):
        spot = _px(box, scale, 1.0)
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
    a page download; a text or Word download keeps every code (contract 0.6.0)."""
    count = 0
    for page in doc.pages:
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


def _png(picture: Image.Image) -> bytes:
    buffer = io.BytesIO()
    pages.pixels_only(picture).save(buffer, format="PNG")    # no text chunks or profile: nothing but the pixels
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
            _paint(picture, scale, doc, result, areas, page)
        return _png(picture)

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
            _paint(picture, scale, doc, result, areas, page.number)
            frames.append(picture)
        return save_pages(frames, fmt)

    def read_back(self, data: bytes, fmt: str, labels: Sequence[str] = ()) -> bytes:
        if not ocr.available():
            raise ocr.OcrUnavailable("tesseract_missing")
        layer = ""
        if fmt == "pdf":
            from .pdf_layout import pictures_without_text, text_layer
            layer = "\n\n".join(text_layer(data))            # exact: the codes need no reading
            texts = [ocr.read_back(picture) for picture in pictures_without_text(data, READ_BACK_DPI)]
        elif fmt in ("png", "jpg", "tiff"):
            texts = [ocr.read_back(frame) for frame in pages.picture_frames(pages.open_picture(data))]
        else:
            raise ValueError("format must be pdf, png, jpg or tiff")
        text = "\n\n".join(texts)
        text = _CODE.sub(lambda m: f"[{m.group(1).upper()}-{m.group(2).upper().translate(_CONFUSED)}]", text)
        text = _restore_labels(text, labels)
        return (layer + "\n\n" + text if layer.strip() else text).encode("utf-8")
