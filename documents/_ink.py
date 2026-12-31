"""Ink on a PDF page: a signature or handwriting that a tablet or a signing program saved as lines instead of a picture (D-72).

Text recognition reads nothing in it, and the page is not a scan, so a download kept it whole and nobody was told. It is
told apart from what else is drawn on a page by the way it runs: a pen goes back and forth both across and down the page,
again and again. The line of a chart or of an ECG goes one way, a box, a circle or a rounded frame goes round once.

An area found here is handled as a picture: only words read in it stay in a download, and the reviewer is told. A small
logo drawn with curves is taken for ink too, as it is left out when it is a picture.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from pdfminer.layout import LTCurve, LTLine, LTRect

MAX_WIDTH, MAX_HEIGHT = 330.0, 120.0      # points: a larger drawing is a chart or a figure ...
WORD = (120.0, 40.0)                      # ... unless each of its many strokes is no larger than a word: a page of handwriting
MANY_STROKES = 10
MIN_SIDE, MIN_WIDTH = 6.0, 20.0           # points: a lower or shorter one is a tick, an arrow head or an icon
MIN_TURNS = 3                             # how often the pen of an area goes back, both across and down
MIN_LETTERS = 3                           # or how many separate letters stand side by side, each a stroke that goes back one way
LETTER, LETTER_POINTS = 40.0, 5           # a letter is no larger, and a pen gives it more points than a printed tick has
STEP = 0.75                               # points: a smaller move back is no turn
JOINED = 3.0                              # points: strokes of a few points that follow each other so closely are one line
SMALL = 12.0                              # points: such a stroke
BESIDE, BELOW = 10.0, 2.0                 # points between two strokes of one area: letters of a word, but not lines of writing
BAND = 60.0                               # points of a page's height that are looked through at a time
MARGIN = 1.5                              # points around an area, and the thickness of its lines

Point = tuple[float, float]
Box = tuple[float, float, float, float]


def _goes_back(values: Iterable[float]) -> int:
    """How often a row of values changes from rising to falling or the other way round."""
    values = iter(values)
    low = high = next(values, 0.0)
    way, turns = 0, 0
    for v in values:
        low, high = min(low, v), max(high, v)
        if way >= 0 and high - v >= STEP:              # falls from the highest point of this run
            turns, way, low, high = turns + (way > 0), -1, v, v
        elif way <= 0 and v - low >= STEP:
            turns, way, low, high = turns + (way < 0), 1, v, v
    return turns


@dataclass(frozen=True)
class _Stroke:
    box: Box
    turns: int                            # how often it goes back both across and down the page; once round is no turn
    by_hand: bool                         # small and with many points: a letter, or a part of one
    letter: bool                          # and it goes back one way at least, and does not end where it began, as a ring does

    @property
    def width(self) -> float:
        return self.box[2] - self.box[0]

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]


def _stroke(points: list[Point], closed: bool) -> _Stroke:
    across, down = _goes_back(p[0] for p in points), _goes_back(p[1] for p in points)
    box = _box(points)
    by_hand = len(points) >= LETTER_POINTS and max(box[2] - box[0], box[3] - box[1]) <= LETTER
    return _Stroke(box, max(0, min(across, down) - (2 if closed else 0)), by_hand, by_hand and not closed and across + down > 0)


def _box(points: list[Point]) -> Box:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _fits(box: Box) -> bool:
    return box[2] - box[0] <= MAX_WIDTH and box[3] - box[1] <= MAX_HEIGHT


def _close(a: Point, b: Point, size: float = 0.0) -> bool:
    return abs(a[0] - b[0]) <= JOINED + size and abs(a[1] - b[1]) <= JOINED + size


def _lines(shapes: list[LTCurve]) -> list[tuple[list[Point], bool]]:
    """What the pen drew: each curve with its points and whether it ends where it began, and the strokes of a few points
    each that follow one another, as one line."""
    lines: list[tuple[list[Point], bool]] = []
    trail: list[Point] = []
    last = 0.0                            # the size of the piece before, when it was one of a line drawn in filled pieces
    for shape in shapes:
        if isinstance(shape, LTRect):
            continue
        points = [p for _, *step in shape.original_path or () for p in step] or list(shape.pts)
        closed = bool(shape.fill) or _close(points[0], points[-1]) or (shape.original_path or [("",)])[-1][0] == "h"
        if not isinstance(shape, LTLine):
            lines.append((points, closed))
        size = max(shape.width, shape.height)
        if size > SMALL:
            continue
        middle = ((shape.x0 + shape.x1) / 2, (shape.y0 + shape.y1) / 2)
        start, end = (middle, middle) if closed else (points[0], points[-1])
        size = size if closed else 0.0
        if trail and not _close(trail[-1], start, (size + last) / 2):
            lines.append((trail, False))
            trail = []
        trail += [start, end]
        last = size
    return [*lines, (trail, False)] if trail else lines


class _Group:
    """Strokes that lie close to each other, and the box around them."""

    def __init__(self) -> None:
        self.box: Box = (float("inf"), float("inf"), float("-inf"), float("-inf"))
        self.strokes: list[_Stroke] = []

    def take(self, box: Box, strokes: list[_Stroke]) -> None:
        self.box = (min(self.box[0], box[0]), min(self.box[1], box[1]), max(self.box[2], box[2]), max(self.box[3], box[3]))
        self.strokes += strokes

    def is_beside(self, box: Box) -> bool:
        return (self.box[0] - BESIDE <= box[2] and box[0] - BESIDE <= self.box[2]
                and self.box[1] - BELOW <= box[3] and box[1] - BELOW <= self.box[3])


def _bands(box: Box) -> range:
    return range(int((box[1] - BELOW) // BAND), int((box[3] + BELOW) // BAND) + 1)


def _side_by_side(strokes: list[_Stroke]) -> list[_Group]:
    """The strokes in groups that lie close to each other. They are taken from left to right and looked up by their height on
    the page, so that a page with many thousand strokes takes a second."""
    groups: dict[int, _Group] = {}
    at: dict[int, list[_Group]] = {}                          # a band of the page -> the groups in it that a stroke can still join
    for stroke in sorted(strokes, key=lambda s: s.box[0]):
        near: list[_Group] = []
        for band in _bands(stroke.box):
            at[band] = [g for g in at.get(band, ()) if id(g) in groups and g.box[2] >= stroke.box[0] - BESIDE]
            near += [g for g in at[band] if g.is_beside(stroke.box) and all(g is not n for n in near)]
        group = max(near, key=lambda g: len(g.strokes)) if near else _Group()
        groups[id(group)] = group
        for other in near:
            if other is not group:
                group.take(other.box, other.strokes)
                del groups[id(other)]
        group.take(stroke.box, [stroke])
        for band in _bands(group.box):
            here = at.setdefault(band, [])
            if all(g is not group for g in here):
                here.append(group)
    return list(groups.values())


def _is_ink(box: Box, strokes: list[_Stroke]) -> bool:
    width, height = box[2] - box[0], box[3] - box[1]
    if min(width, height) < MIN_SIDE or max(width, height) < MIN_WIDTH:
        return False
    if not _fits(box) and not (len(strokes) >= MANY_STROKES and all(s.width <= WORD[0] and s.height <= WORD[1] for s in strokes)):
        return False
    return sum(s.turns for s in strokes) >= MIN_TURNS or (width > height and sum(s.letter for s in strokes) >= MIN_LETTERS)


def areas(shapes: list[LTCurve]) -> list[Box]:
    """
    The areas of a page that hold ink.

    Args:
        shapes (list[LTCurve]): The lines and curves drawn on the page, in the order they were drawn.

    Returns:
        list[Box]: Their boxes, in the space of `shapes`, with the thickness of the lines.
    """
    lines = _lines(shapes)
    strokes = [s for s in (_stroke(points, closed) for points, closed in lines) if _fits(s.box) and (s.turns or s.by_hand)]
    if sum(s.turns + s.letter for s in strokes) < min(MIN_TURNS, MIN_LETTERS):
        return []
    edge = MARGIN + max((min(float(s.linewidth or 0), 4.0) for s in shapes), default=0.0) / 2
    ink = [g.box for g in _side_by_side(strokes) if _is_ink(g.box, g.strokes)]
    return [(left - edge, top - edge, right + edge, bottom + edge) for left, top, right, bottom in ink]
