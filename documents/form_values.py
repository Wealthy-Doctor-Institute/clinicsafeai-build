"""Where the text typed into a PDF form stands on its page (R3.5, R5.1, D-65).

A form keeps a value apart from the page's own text and draws it when it is opened. The page pictures and downloads of this
app are drawn without the form (nothing of the source is carried over), so a value has to be given its place here: one
box and one style for every character, in the shape the rest of the page's text has. Then it is marked, replaced,
written and read back like that text.
"""

from __future__ import annotations

import re

from pdfminer.fontmetrics import FONT_METRICS

TYPED = "form_value"                          # the locator field of a value that has a place on its page
FONT = "Helvetica"
PAD = 2.0
LARGEST, SMALLEST = 12.0, 4.0                 # points, for a field that leaves the size to the reader
_LARGEST_SAID = 144.0                         # a field can name any size
LINE = 1.2
_ASCENT, _DESCENT = 0.93, 0.23               # of the font's box, as pdfminer.six measures a character
_WIDTHS = FONT_METRICS[FONT][1]
_SIZE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?|\.\d+)\s+Tf")

Box = tuple[float, float, float, float]


def font_size(appearance: str | None) -> float:
    """The size in a field's default appearance ("/Helv 10 Tf 0 g"); 0 when it is left to the reader."""
    found = _SIZE.search(appearance or "")
    return float(found.group(1)) if found else 0.0


def _wide(text: str) -> float:
    return sum(_WIDTHS.get(ch, 600) for ch in text) / 1000.0


def too_long(text: str, rect: Box) -> bool:
    """Whether a value has to be written closer than it can be read, to stay in a field of one line."""
    return _wide(text) * SMALLEST > 1.4 * max(1.0, rect[2] - rect[0] - 2 * PAD)


def _lines(text: str, width: float, size: float, wrap: bool) -> list[tuple[int, int]]:
    """The lines of `text` as (start, end), broken at its own line breaks and, with `wrap`, where the field ends."""
    out, start = [], 0
    for part in text.split("\n"):
        at, end = start, start + len(part)
        while wrap and at < end:
            stop, used = at, 0.0
            while stop < end and (used := used + _wide(text[stop]) * size) <= width:
                stop += 1
            if stop >= end:
                break
            space = text.rfind(" ", at, stop + 1)
            stop = space + 1 if space > at else max(stop, at + 1)       # a word wider than the field is cut
            out.append((at, stop))
            at = stop
        out.append((at, end))
        start = end + 1
    return out


def lay_out(text: str, rect: Box, size: float, multiline: bool, height: float) -> tuple[list[Box | None], list[tuple | None]]:
    """
    A box and a style for every character of a value.

    Args:
        text (str): The value.
        rect (Box): The field, in points from the top-left corner of the page.
        size (float): The field's own font size; 0 for one that fits.
        multiline (bool): Whether the field has several lines.
        height (float): Of the page.

    Returns:
        tuple: (boxes, styles), None in both for a space or a line break. A style is (font, size, colour, origin from the
        lower-left corner, upright), as pdf_adapter keeps it for the page's own text.
    """
    x0, top, x1, bottom = rect
    width, room = max(1.0, x1 - x0 - 2 * PAD), max(1.0, bottom - top)
    text_lines = text.count("\n") + 1
    if size <= 0:
        size = min(LARGEST, room / text_lines / (LINE if multiline or text_lines > 1 else 1.25))
    size = max(SMALLEST, min(size, room, _LARGEST_SAID))
    while size > SMALLEST:
        lines = _lines(text, width, size, multiline)
        if len(lines) * LINE * size <= max(room, LINE * size) and (multiline or max(_wide(text[a:b]) for a, b in lines) * size <= width):
            break
        size = max(SMALLEST, size - 0.5)
    lines = _lines(text, width, size, multiline)
    first = top + PAD if multiline and len(lines) > 1 else top + (room - len(lines) * LINE * size) / 2
    boxes: list[Box | None] = [None] * len(text)
    styles: list[tuple | None] = [None] * len(text)
    for n, (start, end) in enumerate(lines):
        base = first + (n + 0.5) * LINE * size + (_ASCENT - _DESCENT) / 2 * size
        # A line that is wider than its field at the smallest size is written closer.
        wide = _wide(text[start:end]) * size
        close = min(1.0, width / wide) if wide and not multiline else 1.0
        x = x0 + PAD
        for k in range(start, end):
            step = _wide(text[k]) * size * close
            if not text[k].isspace():
                boxes[k] = (round(x, 2), round(base - _ASCENT * size, 2), round(x + step, 2), round(base + _DESCENT * size, 2))
                styles[k] = (FONT, size, (0, 0, 0), (x, height - base), True)
            x += step
    return boxes, styles
