"""Faces, barcodes and QR codes in pictures and on drawn pages (contract 0.9.0, decision D-47).

A picture area of a page (a photo, a scan, a pasted label) is searched for:
- faces, with OpenCV's frontal and profile face detectors (Haar cascades shipped inside the pinned
  OpenCV package, so nothing is downloaded or loaded from anywhere else);
- barcodes and QR codes (`find_codes`), with OpenCV's detectors and two rules of shape, `_bars` and
  `_modules`; a code's content is read where it can be.

Laboratory and label programs draw their codes with lines and boxes, which are no picture of the file:
the PDF adapter has `find_codes` look at every page with lines or shapes, drawn without its text.

A code is a mark whether it can be read or not. OpenCV reads the codes of shop goods (EAN, UPC) and QR
codes only; Code 128 and Code 39, which hold record numbers, it finds and cannot read.

What is found becomes a mark of its page (`contracts.Page.marks`), painted over in every page
download whatever was read in it, and is named to the reviewer in a warning. A code's content goes
back to the adapter as text, which becomes a hidden unit so the checks see what it holds; it is
never in a download.

Pictures are searched in memory only; nothing is written to disk or logged (invariant 4).
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

MAX_SIDE = 1600                 # pixels: pictures are searched for faces at most this large
CODE_SIDE = 2400                # and for codes: a letter page at about 200 dots an inch, on which the thinnest bar has two pixels
MIN_FACE = 0.06                 # a face is at least this share of the picture's shorter side ...
MIN_FACE_PIXELS = 36            # ... and at least this many pixels
FACE_NEIGHBOURS = 7             # detections that must agree: few false faces on printed text
MAX_CODE_TEXT = 500


@dataclass(frozen=True)
class Mark:
    kind: str                                       # "face", "barcode" or "qr"
    box: tuple[float, float, float, float]          # left, top, right, bottom in the picture's pixels
    text: str | None = None                         # a code's content, when it could be read


def available() -> bool:
    try:
        import cv2  # noqa: F401
    except Exception:
        return False
    return True


_CASCADES: dict[str, object] = {}
_SEARCH = threading.Lock()


def _cascade(name: str):
    import cv2

    if name not in _CASCADES:
        # Read here and handed over as text: on Windows OpenCV itself opens no file under a folder such as C:\Users\José.
        text = Path(cv2.data.haarcascades, name).read_text(encoding="utf-8")
        cascade = cv2.CascadeClassifier()
        kept = cv2.FileStorage(text, cv2.FILE_STORAGE_READ | cv2.FILE_STORAGE_MEMORY)
        if not cascade.read(kept.getFirstTopLevelNode()) or cascade.empty():
            raise RuntimeError("the face detector could not be loaded")
        _CASCADES[name] = cascade
    return _CASCADES[name]


def _faces(gray, scale: float) -> list[Mark]:
    import cv2

    side = min(gray.shape[:2])
    least = max(MIN_FACE_PIXELS, int(side * MIN_FACE))
    found: list[tuple[int, int, int, int]] = []
    for name, flip in (("haarcascade_frontalface_default.xml", False), ("haarcascade_profileface.xml", False),
                       ("haarcascade_profileface.xml", True)):
        image = cv2.flip(gray, 1) if flip else gray
        for x, y, w, h in _cascade(name).detectMultiScale(image, scaleFactor=1.1, minNeighbors=FACE_NEIGHBOURS,
                                                          minSize=(least, least)):
            if flip:
                x = gray.shape[1] - x - w
            found.append((int(x), int(y), int(w), int(h)))
    marks = []
    for x, y, w, h in found:
        box = (x / scale, y / scale, (x + w) / scale, (y + h) / scale)
        if not any(_overlaps(box, m.box) for m in marks):
            marks.append(Mark("face", box))
    return marks


def _overlaps(a, b) -> bool:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w > 0 and h > 0 and w * h >= 0.3 * min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))


def _box(corners) -> tuple[float, float, float, float]:
    xs, ys = [float(p[0]) for p in corners], [float(p[1]) for p in corners]
    return (min(xs), min(ys), max(xs), max(ys))


def _text(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:MAX_CODE_TEXT] if value else None


DARK = 150                      # of 255: ink, also ink of a dark colour
MIN_BARS = 8                    # the shortest codes have nine
MIN_BAR_HEIGHT = 20             # pixels, a tenth of an inch: taller than the stems of small type
MAX_BAR = 24                    # pixels: the widest bar, and the widest space between two bars
BAR_STEP = 0.25                 # bars follow each other at a tenth to a quarter of their height, the stems of capitals at over half
UNEVEN = 0.4                    # and at uneven steps: the lines of graph paper, of a comb of boxes, of a hatch do not


def _uneven(starts) -> bool:
    """Whether lines that begin at `starts`, in pixels, follow each other at uneven steps."""
    import numpy as np

    low, middle, high = np.percentile(np.diff(starts), (10, 50, 90))
    return high - low >= max(2, UNEVEN * middle)


def _is_hatch(gray, box) -> bool:
    """Whether a barcode found in `box` is a row of lines at even steps: ruled paper, or an area filled with lines."""
    import numpy as np

    left, top, right, bottom = (max(0, int(v)) for v in box)
    area = gray[top:bottom + 1, left:right + 1].astype(int)
    for line in (area[area.shape[0] // 2], area[:, area.shape[1] // 2]):
        starts = np.flatnonzero(np.diff((line < (int(area.min()) + int(area.max())) / 2).astype(int)) == 1)
        if len(starts) >= MIN_BARS and not _uneven(starts):
            return True
    return False


def _bars(gray) -> list[tuple[int, int, int, int]]:
    """Rows of thin upright bars side by side at uneven steps: the shape of every code of bars, however small, whatever
    its kind. Errs on the side of covering."""
    import cv2
    import numpy as np

    dark = (gray < DARK).astype(np.uint8)
    upright = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((MIN_BAR_HEIGHT, 1), np.uint8))
    if not upright.any():
        return []
    found = cv2.connectedComponentsWithStats(upright)[2][1:, :4].tolist()
    rows: list[list] = []                                # still open at x; those that ended with enough bars are in `ended`
    ended: list[list] = []
    for x, y, w, h in sorted(bar for bar in found if bar[2] <= MAX_BAR):
        for row in reversed(rows):
            _, top, _, height = row[-1]
            in_line = min(abs(y - top), abs(y + h - top - height)) <= 0.12 * height          # with one end; the stem of a letter beside it is not
            if x - row[-1][0] - row[-1][2] <= MAX_BAR and in_line and min(h, height) >= 0.6 * max(h, height):
                row.append((x, y, w, h))
                break
        else:
            ended += [row for row in rows if x - row[-1][0] - row[-1][2] > MAX_BAR and len(row) >= MIN_BARS]
            rows = [row for row in rows if x - row[-1][0] - row[-1][2] <= MAX_BAR] + [[(x, y, w, h)]]
    out = []
    for row in ended + [row for row in rows if len(row) >= MIN_BARS]:
        starts = [bar[0] for bar in row]
        if np.median(np.diff(starts)) > BAR_STEP * np.median([bar[3] for bar in row]) or not _uneven(starts):
            continue
        box = (row[0][0], min(bar[1] for bar in row), row[-1][0] + row[-1][2], max(bar[1] + bar[3] for bar in row))
        if _bars_only(dark, box, len(row)):
            out.append(box)
    return out


def _bars_only(dark, box: tuple[int, int, int, int], bars: int) -> bool:
    """A line across the row meets its bars and nothing else, at whatever height: a line across type meets more."""
    import numpy as np

    left, top, right, bottom = box
    for share in (0.2, 0.35, 0.5, 0.65, 0.8):
        line = dark[int(top + share * (bottom - top)), left:right]
        if abs(int(np.count_nonzero(np.diff(line.astype(np.int8)) == 1)) + int(line[0]) - bars) > 1 + bars // 10:
            return False
    return True


MAX_FINDERS = 1500              # corner squares of QR codes on one page; with more, all of them are one code
MAX_QR_READ = 50                # codes of one page whose content is read


def _qr_codes(gray) -> list[Mark]:
    """QR codes, by the three squares in their corners: a ring with a square in it, all of one size, at a right angle and at
    one distance. OpenCV's own search finds few small codes, and takes a minute for a page with a thousand such squares; it
    is given the codes found here, one at a time, to read them."""
    import cv2
    import numpy as np

    shapes, tree = cv2.findContours((gray < DARK).astype(np.uint8), cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if tree is None:
        return []
    child = tree[0][:, 2]
    rings = np.flatnonzero((child >= 0) & (child[child] >= 0))                   # ink around paper around ink
    middles, sides = [], []
    for ring in rings.tolist():
        inner = child[child[ring]]
        whole, hole, square = (max(1.0, cv2.contourArea(shapes[i])) for i in (ring, child[ring], inner))
        if whole < 100 or not (3 <= whole / square <= 11 and 1.3 <= whole / hole <= 3.2):
            continue
        middle, (width, height), _ = cv2.minAreaRect(shapes[ring])
        inside = cv2.minAreaRect(shapes[inner])[0]
        side = max(width, height)
        if min(width, height) > 0.8 * side and whole > 0.75 * width * height and np.hypot(middle[0] - inside[0], middle[1] - inside[1]) < 0.15 * side:
            middles.append(middle)
            sides.append(side)
    if len(middles) < 3:
        return []
    at, size = np.array(middles), np.array(sides)
    if len(at) > MAX_FINDERS:
        reach = size.max()
        return [Mark("qr", (*(at.min(axis=0) - reach).tolist(), *(at.max(axis=0) + reach).tolist()))]
    codes: list[Mark] = []
    for corner in range(len(at)):
        ways = at - at[corner]
        far = np.hypot(ways[:, 0], ways[:, 1])
        near = np.flatnonzero((far > size[corner]) & (far < 26 * size[corner]) & (np.abs(size / size[corner] - 1) < 0.25))
        near = near[np.argsort(far[near])][:8]
        for n, a in enumerate(near):
            for b in near[n + 1:]:
                if abs(far[a] / far[b] - 1) < 0.15 and abs(ways[a] @ ways[b]) < 0.15 * far[a] * far[b]:
                    ends = np.array([at[corner], at[a], at[b], at[a] + ways[b]])
                    reach = 0.72 * size[corner]                                   # half the diagonal of a corner square
                    codes = _joined(codes, Mark("qr", (*(ends.min(axis=0) - reach).tolist(), *(ends.max(axis=0) + reach).tolist())))
    alone = [np.count_nonzero(((at > code.box[:2]) & (at < code.box[2:])).all(axis=1)) == 3 for code in codes]
    return [Mark("qr", code.box, _qr_text(gray, code.box) if one and n < MAX_QR_READ else None) for n, (code, one) in enumerate(zip(codes, alone))]


def _qr_text(gray, box) -> str | None:
    """What the QR code in `box` says, or None."""
    import cv2

    left, top, right, bottom = box
    margin = 0.15 * (right - left)
    area = gray[max(0, int(top - margin)):int(bottom + margin) + 1, max(0, int(left - margin)):int(right + margin) + 1]
    for larger in (1, 2, 3):                             # a small code is read at two or three times its size
        view = area if larger == 1 else cv2.resize(area, None, fx=larger, fy=larger, interpolation=cv2.INTER_CUBIC)
        for reader in (cv2.QRCodeDetectorAruco(), cv2.QRCodeDetector()):
            try:
                text = _text(reader.detectAndDecode(view)[0])
            except cv2.error:
                continue
            if text:
                return text
    return None


BLOCK = 8                       # pixels: ink is counted in blocks of this side ...
AROUND = 3                      # ... and looked at three blocks at a time
MIN_CHANGES = 0.03              # ink and paper change at least this often from pixel to pixel, along rows and along columns
MIN_SQUARES = 24                # a code of ten by ten squares, the smallest there is, is drawn with about so many boxes


def _modules(gray, squares) -> list[tuple[int, int, int, int]]:
    """Areas half ink and half paper that are drawn with many small boxes (`squares`: their middles, in pixels): the codes
    OpenCV does not know (Data Matrix, Aztec, PDF417) and a QR code it misses. Heavy type has as much ink, which is
    why a picture, where the boxes cannot be told, is not searched for them."""
    import cv2
    import numpy as np

    height, width = gray.shape[0] // BLOCK, gray.shape[1] // BLOCK
    if min(height, width) < AROUND or len(squares) < MIN_SQUARES:
        return []
    dark = (gray[:height * BLOCK, :width * BLOCK] < DARK).astype(np.uint8) * 255
    along, down = np.zeros_like(dark), np.zeros_like(dark)
    along[:, 1:], down[1:] = dark[:, 1:] ^ dark[:, :-1], dark[1:] ^ dark[:-1]

    def share(what):
        blocks = cv2.resize(what, (width, height), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
        return cv2.blur(blocks, (AROUND, AROUND), borderType=cv2.BORDER_CONSTANT)

    ink = share(dark)
    dense = (ink > 0.25) & (ink < 0.75) & (np.minimum(share(along), share(down)) > MIN_CHANGES)
    dense = cv2.dilate(dense.astype(np.uint8), np.ones((3, 3), np.uint8))          # one code in one piece
    count, area_of, boxes, _ = cv2.connectedComponentsWithStats(dense)
    at = (np.asarray(squares) // BLOCK).astype(int).clip(0, (width - 1, height - 1))
    drawn_with = np.bincount(area_of[at[:, 1], at[:, 0]], minlength=count)
    return [(x * BLOCK, y * BLOCK, (x + w) * BLOCK, (y + h) * BLOCK)
            for (x, y, w, h, _), number in zip(boxes[1:].tolist(), drawn_with[1:]) if number >= MIN_SQUARES]


def _gray(picture: Image.Image, side: int):
    """The picture in grey, at most `side` pixels large, and its scale."""
    import numpy as np

    scale = min(1.0, side / max(picture.width, picture.height, 1))
    small = picture if scale >= 1.0 else picture.resize((max(1, round(picture.width * scale)), max(1, round(picture.height * scale))))
    return np.asarray(small.convert("L")), scale


def _to_its_ends(gray, box) -> tuple[int, int, int, int]:
    """OpenCV's box of a barcode ends inside the bars, and a strip of bars is a barcode still: the box grows for as long as
    the next line of pixels, above, below or beside it, is like the line through its middle."""
    import numpy as np

    def grown(ink, first: int, last: int, middle):
        while first > 0 and ink[first - 1].any() and np.mean(ink[first - 1] == middle) > 0.9:
            first -= 1
        while last < len(ink) and ink[last].any() and np.mean(ink[last] == middle) > 0.9:
            last += 1
        return first, last

    left, top = max(0, int(box[0])), max(0, int(box[1]))
    right, bottom = min(gray.shape[1], int(box[2]) + 1), min(gray.shape[0], int(box[3]) + 1)
    dark = gray < DARK
    rows, columns = dark[:, left:right], dark[top:bottom].T
    top, bottom = grown(rows, top, bottom, rows[(top + bottom) // 2])
    left, right = grown(columns, left, right, columns[(left + right) // 2])
    return left, top, right, bottom


def _joined(marks: list[Mark], new: Mark) -> list[Mark]:
    """`marks` with `new`; where two of them lie on one another they are one code, as large as both."""
    while (mark := next((m for m in marks if _overlaps(new.box, m.box)), None)) is not None:
        a, b = new.box, mark.box
        new = Mark(mark.kind, (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])), mark.text or new.text)
        marks = [m for m in marks if m is not mark]
    return [*marks, new]


def find_codes(picture: Image.Image, squares: Sequence[tuple[float, float]] = ()) -> list[Mark]:
    """
    Barcodes, QR codes and codes like them in a picture or on a drawn page.

    Args:
        picture (Image.Image): The picture; a page without its text, at about 200 dots an inch or more.
        squares (Sequence): For a drawn page, the middles of its small filled boxes, in the picture's pixels.

    Returns:
        list[Mark]: "qr" and "barcode" marks, boxes in the picture's own pixels, each code once. `text` is None for a
        code that is there and could not be read.
    """
    import cv2
    import numpy as np

    gray, scale = _gray(picture, CODE_SIDE)
    paper = float(np.percentile(gray[::8, ::8], 90))
    if 40 < paper < 245:                                 # a dim photo, or grey paper: ink is dark beside it
        gray = cv2.convertScaleAbs(gray, alpha=255 / paper)
    _, texts, _, corners = cv2.barcode.BarcodeDetector().detectAndDecodeWithType(gray)
    found = [Mark("barcode", _to_its_ends(gray, _box(quad)), _text(text)) for quad, text in zip(corners if corners is not None else (), texts)
             if _text(text) or not _is_hatch(gray, _box(quad))]
    for size in (1, 2):                                  # at half its size too: a label that fills its page has bars of a third of an inch
        view = gray if size == 1 else cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        found += [Mark("barcode", tuple(size * v for v in box)) for box in _bars(view)]
        found += [Mark("barcode", (size * left, size * top, size * right, size * bottom)) for top, left, bottom, right in _bars(view.T.copy())]
    found += _qr_codes(gray)
    found += [Mark("qr", box) for box in _modules(gray, [(x * scale, y * scale) for x, y in squares])]
    marks: list[Mark] = []
    for mark in found:
        marks = _joined(marks, mark)
    return [Mark(mark.kind, tuple(v / scale for v in mark.box), mark.text) for mark in marks]


def find_marks(picture: Image.Image) -> list[Mark]:
    """Faces, barcodes and QR codes in a picture; boxes in the picture's own pixels. Pages are read side by side (D-58),
    but searched for faces one after another: a face detector serves one search at a time."""
    import cv2

    gray, scale = _gray(picture, MAX_SIDE)
    codes = find_codes(picture)
    if not any(code.kind == "qr" for code in codes):                 # OpenCV's own search sees through more blur and grain
        _, texts, corners, _ = cv2.QRCodeDetector().detectAndDecodeMulti(gray)
        for quad, text in zip(corners if corners is not None else (), texts):
            if _text(text):
                codes = _joined(codes, Mark("qr", tuple(v / scale for v in _box(quad)), _text(text)))
    with _SEARCH:
        return codes + _faces(gray, scale)


MIN_RUNS = 3                    # pieces of ink a line meets on average, along and down: a letter has three strokes at most


def words_and_codes(picture: Image.Image, words: list) -> tuple[list, list[Mark]]:
    """
    Tells the words read in a picture from the codes of squares taken for one.

    Text recognition reads a small Data Matrix code as a word such as "BE", and a word read keeps its place in a picture
    download. In a picture the squares cannot be found by themselves (`_modules`); in the box of a short word they can.

    Args:
        picture (Image.Image): The picture that was read.
        words (list): Its words (`ocr.Word`), boxes in its pixels.

    Returns:
        tuple: (the words, the codes among them as "qr" marks).
    """
    import numpy as np

    kept, codes = [], []
    for word in words:
        left, top, right, bottom = (int(v) for v in word.box)
        if 0.4 <= (right - left) / max(1, bottom - top) <= 2.5:
            dark = (np.asarray(picture.crop((left, top, right, bottom)).convert("L")) < DARK).astype(np.int8)
            if min(np.count_nonzero(np.diff(lines, axis=0, prepend=0) == 1) / lines.shape[1] for lines in (dark, dark.T)) >= MIN_RUNS:
                codes.append(Mark("qr", tuple(word.box)))
                continue
        kept.append(word)
    return kept, codes


WORDING = {"face": "a face", "barcode": "a barcode", "qr": "a QR code"}


def warning(page: int | None, kinds: list[str]) -> str:
    """The reviewer's warning for what was found on a page."""
    names = [WORDING[k] for k in ("face", "barcode", "qr") if k in kinds]
    found = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    where = f"Page {page} shows" if page else "This picture shows"
    return (f"{where} {found}. It is painted over in every PDF or picture download and is never in a "
            "text download. Where a code could be read, its content is checked like the rest of the file.")
