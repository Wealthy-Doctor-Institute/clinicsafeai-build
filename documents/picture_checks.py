"""Faces, barcodes and QR codes in pictures (contract 0.9.0, decision D-47).

A picture area of a page (a photo, a scan, a pasted label) is searched for:
- faces, with OpenCV's frontal and profile face detectors (Haar cascades shipped inside the pinned
  OpenCV package, so nothing is downloaded or loaded from anywhere else);
- barcodes and QR codes, with OpenCV's detectors; a code's content is read where it can be.

What is found becomes a mark of its page (`contracts.Page.marks`), painted over in every page
download whatever was read in it, and is named to the reviewer in a warning. A code's content goes
back to the adapter as text, which becomes a hidden unit so the checks see what it holds; it is
never in a download.

Pictures are searched in memory only; nothing is written to disk or logged (invariant 4).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

MAX_SIDE = 1600                 # pixels: pictures are searched at most this large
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


def _box(points, scale: float) -> tuple[float, float, float, float]:
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    return (min(xs) / scale, min(ys) / scale, max(xs) / scale, max(ys) / scale)


def _text(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:MAX_CODE_TEXT] if value else None


def _codes(gray, scale: float) -> list[Mark]:
    import cv2

    marks: list[Mark] = []
    try:
        ok, texts, points, _ = cv2.QRCodeDetector().detectAndDecodeMulti(gray)
    except cv2.error:
        ok, texts, points = False, (), None
    if ok and points is not None:
        for text, quad in zip(texts, points):
            marks.append(Mark("qr", _box(quad, scale), _text(text)))
    try:
        ok, texts, _types, points = cv2.barcode.BarcodeDetector().detectAndDecodeWithType(gray)
    except (cv2.error, AttributeError):
        ok, texts, points = False, (), None
    if ok and points is not None:
        for text, quad in zip(texts, points):
            box = _box(quad, scale)
            if not any(_overlaps(box, m.box) for m in marks):
                marks.append(Mark("barcode", box, _text(text)))
    return marks


def find_marks(picture: Image.Image) -> list[Mark]:
    """Faces, barcodes and QR codes in a picture; boxes in the picture's own pixels. Pages are read side
    by side (D-58), but searched one after another: a face detector serves one search at a time."""
    import cv2  # noqa: F401
    import numpy as np

    scale = min(1.0, MAX_SIDE / max(picture.width, picture.height, 1))
    small = picture if scale >= 1.0 else picture.resize((max(1, round(picture.width * scale)),
                                                         max(1, round(picture.height * scale))))
    gray = np.asarray(small.convert("L"))
    with _SEARCH:
        return _codes(gray, scale) + _faces(gray, scale)


WORDING = {"face": "a face", "barcode": "a barcode", "qr": "a QR code"}


def warning(page: int | None, kinds: list[str]) -> str:
    """The reviewer's warning for what was found on a page."""
    names = [WORDING[k] for k in ("face", "barcode", "qr") if k in kinds]
    found = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    where = f"Page {page} shows" if page else "This picture shows"
    return (f"{where} {found}. It is painted over in every PDF or picture download and is never in a "
            "text download. A code's content is checked like the rest of the file.")
