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
