"""What the pages of one open file give to every picture and download made of them (NFR-002, D-58).

A PDF download is written again after every decision (its preview), before an approval and for the
download itself. Each time, the whole file was read again to know how every character is drawn, and
every page was drawn again without its text, although neither depends on a decision. Here both are kept
with the document, in memory only, and go when it goes; what does depend on decisions is kept for each
page until one of its own changes.

Holds patient data as the document itself does: fonts, positions and page pictures, never written to disk.
"""

from __future__ import annotations

import threading
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field

from contracts import CanonicalDocument


OFF: tuple = ()          # the text a scan brings is not the scan's: a word of it is on no page, only checked


def moved_to(box, source, target) -> tuple[float, float, float, float]:
    """`box`, a part of `source`, at the same part of `target`: a letter of a word, where the word was read."""
    out = []
    for i in (0, 1, 2, 3):
        axis = i % 2
        width = (source[axis + 2] - source[axis]) or 1.0
        out.append(target[axis] + (box[i] - source[axis]) / width * (target[axis + 2] - target[axis]))
    return tuple(out)


def places_read(answers, char_boxes, start: int, end: int) -> list[tuple]:
    """Where the characters `start` to `end` of a scan's own text stand in the scan, by `answers` (see `PageWork.seen`), for
    its words that were read there: the text's own boxes can lie a little beside them."""
    def around(first: int, last: int):
        boxes = [b for b in char_boxes[first:last] if b]
        return boxes and (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))

    parts = [(around(max(start, i), min(end, j)), around(i, j), place) for i, j, place in answers if place and i < end and start < j]
    return [moved_to(part, word, place) for part, word, place in parts if part]


@dataclass
class Sheet:
    """One page as it is shown, without its text."""
    width: float                                       # points
    height: float
    invisible: list                                    # boxes of its invisible text, from the top-left corner
    painted: tuple | None = None                       # what is painted on `jpeg`
    jpeg: bytes = b""                                  # the background of a download, as it was last written


@dataclass
class PageWork:
    styles: dict | None = None                         # pdf_adapter.char_styles of the file
    # (page, a block's character boxes) -> its words, where a scan brings text of its own and that text was compared with what
    # was read in the scan: (first character, last + 1, answer). The answer is the box the same word was read in; None for a
    # word that is there and was not read, which is written on the page as text; or OFF. Only the first keeps the pixels
    # under a word: one that is not here has none (invariant 7).
    seen: dict[tuple[int, tuple], list[tuple[int, int, tuple | None]]] = field(default_factory=dict)
    sheets: dict[int, Sheet] = field(default_factory=dict)      # page number -> sheet
    plans: dict[int, tuple] = field(default_factory=dict)       # page -> (its text, items and areas, pdf_layout's plan)
    codes_not_shown: dict[int, tuple[list, int]] = field(default_factory=dict)     # page -> (its items, page_writer's count)


_kept: dict[int, tuple[weakref.ref, PageWork]] = {}
_guard = threading.Lock()


def page_work(doc: CanonicalDocument) -> PageWork:
    """The kept work of an open document; made empty at first, dropped with the document."""
    key = id(doc)
    with _guard:
        entry = _kept.get(key)
        if entry is None or entry[0]() is not doc:
            entry = (weakref.ref(doc, _forgetter(key)), PageWork())
            _kept[key] = entry
        return entry[1]


def _forgetter(key: int) -> Callable:
    def forget(gone: weakref.ref) -> None:
        with _guard:
            if key in _kept and _kept[key][0] is gone:
                del _kept[key]
    return forget
