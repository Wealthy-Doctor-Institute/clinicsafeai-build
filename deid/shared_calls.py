"""One model call for several short neighbouring texts (NFR-002, R4.3, D-58).

GLiNER2 reads its 25 entity labels (107 word pieces) again with every text it is given, and a line of
a letter or a cell of a sheet is shorter than that. Here the short texts of one file that stand next
to each other are read in one call, so the labels are read once for all of them, and every span is
put back in the text it came from.

A shared call sees other lines around each line, so it can be less sure than a call for that line
alone. A line it is not sure of is asked again alone, as before, and only the answer to that counts: a
line with a candidate between `watch` and `sure` where no surer one stands and the caller cannot
settle it (a rule found the same, or nothing could come of it), or with a span that runs over its end.

Texts and spans are kept in memory only while `over()` lasts.
"""

from __future__ import annotations

import bisect
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

Prediction = tuple[int, int, str, float]          # start, end, label, score

_JOIN = "\n"


@dataclass(frozen=True)
class SharingArgs:
    """
    How texts share a call of one model.

    Attributes:
        size (int): Most characters of text in one shared call; 0 turns sharing off.
        floor (float): Lowest score handed on, the recognizer's own threshold.
        watch (float): Lowest score that makes a line unsure.
        sure (float): A shared span with this score or more needs no second look.
    """
    size: int
    floor: float
    watch: float
    sure: float


@dataclass
class _Work:
    groups: dict[str, list[str]] = field(default_factory=dict)            # text -> the texts of its call
    ready: dict[str, list[Prediction]] = field(default_factory=dict)      # text -> what was found in it
    settled: Callable[[str, int, int, str], bool] = lambda text, start, end, label: False


class SharedCalls:
    """Stands between a model recognizer and its model: answers for one text, asks for several."""

    def __init__(self, ask: Callable[[str], Iterable[Prediction]], args: SharingArgs) -> None:
        """
        Args:
            ask (Callable): One model call: every span of a text with a score of `args.watch` or more.
            args (SharingArgs): How texts share a call.
        """
        self.ask, self.args = ask, args
        self._work: _Work | None = None

    @contextmanager
    def over(self, texts: Iterable[str], settled: Callable[[str, int, int, str], bool] | None = None) -> Iterator[None]:
        """
        While this lasts, a text asked about is read together with its neighbours in `texts`, and a
        text asked about twice is read once.

        Args:
            texts (Iterable[str]): Every text that will be asked about, in the order of the file.
            settled (Callable | None): Whether an unsure candidate (text, start, end, label) needs no second
                look; without it, every one does.
        """
        self._work = _Work(self._groups(texts))
        if settled is not None:
            self._work.settled = settled
        try:
            yield
        finally:
            self._work = None

    def predict(self, text: str) -> list[Prediction]:
        """What the model finds in one text, with a score of `args.floor` or more."""
        work = self._work
        if work is None:
            return self._alone(text)
        if text not in work.ready:
            group = work.groups.get(text, [text])
            found = [self._alone(text)] if len(group) == 1 else self._together(group)
            work.ready.update(zip(group, found))
        return work.ready[text]

    def _groups(self, texts: Iterable[str]) -> dict[str, list[str]]:
        groups: dict[str, list[str]] = {}
        group: list[str] = []
        length = 0
        for text in dict.fromkeys(texts):                                  # the same text once
            if group and length + len(text) > self.args.size:
                group, length = [], 0
            group.append(text)
            length += len(text) + len(_JOIN)
            groups[text] = group
        return groups

    def _alone(self, text: str) -> list[Prediction]:
        return [p for p in self.ask(text) if p[3] >= self.args.floor]

    def _together(self, group: list[str]) -> list[list[Prediction]]:
        """What one call over all texts of a group finds in each of them."""
        starts, position = [], 0
        for text in group:
            starts.append(position)
            position += len(text) + len(_JOIN)
        try:
            spans = list(self.ask(_JOIN.join(group)))
        except Exception:                                                  # the text it fails on fails on its own
            return [self._alone(text) for text in group]
        found: list[list[Prediction]] = [[] for _ in group]
        unsure = set()
        for start, end, label, score in spans:
            first = max(0, bisect.bisect_right(starts, start) - 1)
            last = max(first, bisect.bisect_right(starts, max(start, end - 1)) - 1)
            if label == "__error__" or first != last:
                unsure.update(range(first, last + 1))
            else:
                offset = starts[first]
                found[first].append((start - offset, min(end - offset, len(group[first])), label, score))
        return [self._alone(text) if i in unsure or self._doubtful(text, found[i])
                else [p for p in found[i] if p[3] >= self.args.floor] for i, text in enumerate(group)]

    def _doubtful(self, text: str, spans: list[Prediction]) -> bool:
        """Whether a shared call left something open in a text: a candidate it is not sure of, with a
        letter or digit that is in none it is sure of, and that the caller cannot settle."""
        sure = bytearray(len(text))
        for start, end, _, score in spans:
            if score >= self.args.sure:
                sure[start:end] = b"\x01" * (end - start)
        return any(any(text[i].isalnum() and not sure[i] for i in range(start, end))
                   and not self._work.settled(text, start, end, label) for start, end, label, _ in spans)
